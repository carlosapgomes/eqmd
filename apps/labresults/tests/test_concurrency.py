"""R6: real PostgreSQL concurrency and in-flight context-change tests."""

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from django.db import connections
from django.test import TransactionTestCase

from apps.accounts.models import EqmdCustomUser
from apps.labresults.contracts import (
    HgproxyClientConfig,
    HttpResponse,
    SelectedPatientContext,
)
from apps.labresults.models import (
    LaboratoryRelease,
    LaboratoryReleaseEvent,
    LaboratoryResult,
    LaboratoryResultRevision,
    LaboratorySyncState,
)
from apps.labresults.services.bootstrap import bootstrap_patient_context
from apps.labresults.services.client import HgproxyLaboratoryClient
from apps.labresults.services.incremental import sync_patient_context_incremental
from apps.labresults.services.selection import select_inpatient_contexts
from apps.labresults.tests.helpers import (
    FakeHttpTransport,
    json_response,
    make_admitted_patient,
    make_feed_change,
    make_feed_payload,
    make_user,
)
from apps.labresults.tests.helpers import rev_item as _rev
from apps.labresults.tests.helpers import snap_page as _snap
from apps.patients.models import Patient, PatientAdmission, PatientRecordNumber
from apps.patients.services.record_identity.invalidation import (
    correct_current_assignment,
    invalidate_assignment,
)

CONFIG = HgproxyClientConfig(
    base_url="https://hgproxy.internal",
    api_key="test-key",
    attempts=1,
    max_pages_per_patient=20,
)
B0 = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)


class IncrementalConcurrencyTests(TransactionTestCase):
    doctor: EqmdCustomUser

    def setUp(self) -> None:
        super().setUp()
        self.doctor = make_user("conc-doctor")
        self.doctor.is_superuser = True
        self.doctor.is_staff = True
        self.doctor.save(update_fields=["is_superuser", "is_staff"])

    def _ctx(self, patient: Patient) -> SelectedPatientContext:
        return select_inpatient_contexts(patient_id=patient.pk).selected[0]

    def test_concurrent_consumers_on_same_ready_state_never_duplicate(self) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00701", admission_datetime=B0
        )
        r_boot, rid = B0 + timedelta(hours=2), uuid.uuid4()
        ctx = self._ctx(patient)
        boot_client = HgproxyLaboratoryClient(
            CONFIG,
            transport=FakeHttpTransport(
                lambda *_: json_response(
                    _snap(
                        "00701",
                        [_rev("00701", "Hb", "12.0", r_boot, rid)],
                        changes_cursor="c-0",
                    )
                )
            ),
        )
        self.assertEqual(bootstrap_patient_context(boot_client, ctx).status, "imported")

        barrier = threading.Barrier(2, timeout=10)
        feed = make_feed_payload(
            record="00701",
            has_more=False,
            next_cursor="c-1",
            changes=[
                make_feed_change(
                    record="00701",
                    sequence=5,
                    change_type="updated",
                    exam_name="Hb",
                    value_text="13.4",
                    released_at=r_boot,
                    revision=2,
                    result_id=rid,
                )
            ],
        )

        def worker() -> str:
            connections.close_all()
            try:

                def responder(*_: object) -> HttpResponse:
                    barrier.wait()
                    return json_response(feed)

                client = HgproxyLaboratoryClient(
                    CONFIG, transport=FakeHttpTransport(responder)
                )
                return sync_patient_context_incremental(client, ctx).status
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(worker)
            f2 = pool.submit(worker)
            outcomes = sorted([f1.result(timeout=15), f2.result(timeout=15)])

        self.assertEqual(outcomes, ["concurrency_conflict", "updated"])
        self.assertEqual(LaboratoryRelease.objects.filter(patient=patient).count(), 1)
        self.assertEqual(
            LaboratoryReleaseEvent.objects.filter(patient=patient).count(), 1
        )
        self.assertEqual(LaboratoryResult.objects.count(), 1)
        self.assertEqual(LaboratoryResultRevision.objects.count(), 2)
        state = LaboratorySyncState.objects.get(patient=patient)
        self.assertEqual(state.changes_cursor, "c-1")
        self.assertEqual(state.generation, 3)

    def test_in_flight_discharge_during_incremental_fetch_cancels_commit(self) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00702", admission_datetime=B0
        )
        r_boot, rid = B0 + timedelta(hours=2), uuid.uuid4()
        ctx = self._ctx(patient)
        boot_client = HgproxyLaboratoryClient(
            CONFIG,
            transport=FakeHttpTransport(
                lambda *_: json_response(
                    _snap(
                        "00702",
                        [_rev("00702", "Ureia", "30", r_boot, rid)],
                        changes_cursor="c-0",
                    )
                )
            ),
        )
        bootstrap_patient_context(boot_client, ctx)

        entered_http = threading.Event()
        discharge_done = threading.Event()

        def responder(*_: object) -> HttpResponse:
            entered_http.set()
            if not discharge_done.wait(timeout=10):
                raise TimeoutError("discharge thread did not complete")
            return json_response(
                make_feed_payload(
                    record="00702",
                    has_more=False,
                    next_cursor="c-1",
                    changes=[
                        make_feed_change(
                            record="00702",
                            sequence=3,
                            change_type="updated",
                            exam_name="Ureia",
                            value_text="45",
                            released_at=r_boot,
                            revision=2,
                            result_id=rid,
                        )
                    ],
                )
            )

        def sync_worker() -> str:
            connections.close_all()
            try:
                client = HgproxyLaboratoryClient(
                    CONFIG, transport=FakeHttpTransport(responder)
                )
                return sync_patient_context_incremental(client, ctx).status
            finally:
                connections.close_all()

        def discharge_worker() -> None:
            connections.close_all()
            try:
                if not entered_http.wait(timeout=10):
                    raise TimeoutError("sync worker did not enter HTTP")
                fresh_patient = Patient.objects.get(pk=patient.pk)
                fresh_patient.discharge_patient(
                    discharge_datetime=B0 + timedelta(hours=6),
                    discharge_type=PatientAdmission.DischargeType.MEDICAL,
                    user=self.doctor,
                )
            finally:
                discharge_done.set()
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_sync = pool.submit(sync_worker)
            f_dis = pool.submit(discharge_worker)
            f_dis.result(timeout=15)
            status = f_sync.result(timeout=15)

        self.assertEqual(status, "context_changed")
        self.assertEqual(
            LaboratoryResult.objects.get(external_result_id=rid).current_value, "30"
        )
        self.assertEqual(LaboratoryResultRevision.objects.count(), 1)
        self.assertEqual(
            LaboratorySyncState.objects.get(patient=patient).changes_cursor, "c-0"
        )

    def test_in_flight_s3_correction_during_fetch_cancels_commit(self) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00703", admission_datetime=B0
        )
        r_boot, rid = B0 + timedelta(hours=2), uuid.uuid4()
        ctx = self._ctx(patient)
        boot_client = HgproxyLaboratoryClient(
            CONFIG,
            transport=FakeHttpTransport(
                lambda *_: json_response(
                    _snap(
                        "00703",
                        [_rev("00703", "Ureia", "30", r_boot, rid)],
                        changes_cursor="c-0",
                    )
                )
            ),
        )
        bootstrap_patient_context(boot_client, ctx)
        state_before = LaboratorySyncState.objects.get(patient=patient)
        generation_before = state_before.generation

        corrected = {"done": False}

        def responder(*_: object) -> HttpResponse:
            # Actual S3 correction invoked inside the fake HTTP fetch, on
            # the same connection, before the feed payload is returned.
            current = PatientRecordNumber.objects.get(
                patient_id=patient.pk, is_current=True
            )
            correct_current_assignment(
                current,
                actor=self.doctor,
                reason="correcao em voo",
                new_record_number="00799",
            )
            corrected["done"] = True
            return json_response(
                make_feed_payload(
                    record="00703",
                    has_more=False,
                    next_cursor="c-1",
                    changes=[
                        make_feed_change(
                            record="00703",
                            sequence=3,
                            change_type="updated",
                            exam_name="Ureia",
                            value_text="45",
                            released_at=r_boot,
                            revision=2,
                            result_id=rid,
                        )
                    ],
                )
            )

        client = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(responder)
        )
        outcome = sync_patient_context_incremental(client, ctx)

        self.assertTrue(corrected["done"])
        self.assertEqual(outcome.status, "context_changed")
        # The intended correction writes persist; importer writes must not.
        patient.refresh_from_db()
        self.assertEqual(patient.current_record_number, "00799")
        self.assertEqual(
            LaboratoryResult.objects.get(external_result_id=rid).current_value, "30"
        )
        self.assertEqual(LaboratoryResultRevision.objects.count(), 1)
        state = LaboratorySyncState.objects.get(patient=patient)
        self.assertEqual(state.changes_cursor, "c-0")
        self.assertEqual(state.generation, generation_before)

    def test_unrelated_historical_invalidation_preserves_valid_context(self) -> None:
        # Existing-context preservation (R6): the context is selected
        # and bootstrapped FIRST, and only then is the unrelated
        # historical assignment invalidated. Invalidation alone must
        # not reset that already-selected/checkpointed context, and
        # normal incremental sync using the ORIGINAL context must
        # advance without any bootstrap/reset in between.
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00704", admission_datetime=B0
        )
        historical = PatientRecordNumber.objects.create(
            patient=patient,
            record_number="00755",
            is_current=False,
            created_by=self.doctor,
            updated_by=self.doctor,
        )
        r_boot, rid = B0 + timedelta(hours=2), uuid.uuid4()
        ctx = self._ctx(patient)
        boot_client = HgproxyLaboratoryClient(
            CONFIG,
            transport=FakeHttpTransport(
                lambda *_: json_response(
                    _snap(
                        "00704",
                        [_rev("00704", "Ureia", "30", r_boot, rid)],
                        changes_cursor="c-0",
                    )
                )
            ),
        )
        bootstrap_patient_context(boot_client, ctx)
        state_before = LaboratorySyncState.objects.get(patient=patient)
        generation_before = state_before.generation
        cursor_before = state_before.changes_cursor
        ctx_before = ctx
        patient.refresh_from_db()
        cache_before = patient.current_record_number
        # Invalidate the unrelated historical assignment AFTER the
        # context exists and is checkpointed.
        invalidate_assignment(
            historical, actor=self.doctor, reason="historico irrelevante"
        )
        historical.refresh_from_db()
        self.assertTrue(historical.invalidated_at is not None)
        # Invalidation alone leaves context/phase/cursor/generation
        # and the valid current cache untouched.
        self.assertEqual(ctx, ctx_before)
        self.assertEqual(ctx.patient_id, ctx_before.patient_id)
        self.assertEqual(ctx.admission_id, ctx_before.admission_id)
        self.assertEqual(ctx.admission_started_at, ctx_before.admission_started_at)
        self.assertEqual(ctx.normalized_record, "00704")
        state_after = LaboratorySyncState.objects.get(patient=patient)
        self.assertEqual(state_after.generation, generation_before)
        self.assertEqual(state_after.changes_cursor, cursor_before)
        patient.refresh_from_db()
        self.assertEqual(patient.current_record_number, cache_before)
        self.assertEqual(
            LaboratoryResult.objects.get(external_result_id=rid).current_value, "30"
        )
        client = HgproxyLaboratoryClient(
            CONFIG,
            transport=FakeHttpTransport(
                lambda *_: json_response(
                    make_feed_payload(
                        record="00704",
                        has_more=False,
                        next_cursor="c-1",
                        changes=[
                            make_feed_change(
                                record="00704",
                                sequence=3,
                                change_type="updated",
                                exam_name="Ureia",
                                value_text="45",
                                released_at=r_boot,
                                revision=2,
                                result_id=rid,
                            )
                        ],
                    )
                )
            ),
        )
        # Sync with the ORIGINAL context: no re-selection, no bootstrap.
        outcome = sync_patient_context_incremental(client, ctx)
        self.assertEqual(outcome.status, "updated")
        self.assertEqual(
            LaboratoryResult.objects.get(external_result_id=rid).current_value, "45"
        )
        self.assertEqual(LaboratoryResult.objects.count(), 1)
        self.assertEqual(LaboratoryResultRevision.objects.count(), 2)
        state_final = LaboratorySyncState.objects.get(patient=patient)
        self.assertEqual(state_final.changes_cursor, "c-1")
        self.assertEqual(state_final.generation, generation_before + 1)
