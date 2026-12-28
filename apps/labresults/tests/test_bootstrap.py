"""R3-R6: snapshot bootstrap, strict boundary, atomic handoff, coverage & context."""

import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import EqmdCustomUser
from apps.labresults.contracts import (
    HgproxyClientConfig,
    HttpResponse,
    LabCursorSigningUnavailableError,
    SelectedPatientContext,
)
from apps.labresults.models import (
    LaboratoryRelease,
    LaboratoryReleaseEvent,
    LaboratoryResult,
    LaboratoryResultRevision,
    LaboratorySyncState,
)
from apps.labresults.services.bootstrap import (
    bootstrap_patient_context,
    bootstrap_selected_inpatients,
)
from apps.labresults.services.client import HgproxyLaboratoryClient
from apps.labresults.services.selection import select_inpatient_contexts
from apps.labresults.tests.helpers import (
    FakeHttpTransport,
    err_response,
    json_response,
    make_admitted_patient,
    make_feed_payload,
    make_meta_payload,
    make_user,
)
from apps.labresults.tests.helpers import (
    rev_item as _rev,
)
from apps.labresults.tests.helpers import (
    snap_page as _snap,
)
from apps.patients.models import Patient, PatientAdmission

CONFIG = HgproxyClientConfig(
    base_url="https://hgproxy.internal",
    api_key="test-key",
    attempts=2,
    max_pages_per_patient=50,
)
B0 = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)


def _run(payload: dict, ctx: SelectedPatientContext) -> str:
    client = HgproxyLaboratoryClient(
        CONFIG, transport=FakeHttpTransport(lambda *_: json_response(payload))
    )
    return bootstrap_patient_context(client, ctx).status


def _ctx_for(patient: Patient) -> SelectedPatientContext:
    return select_inpatient_contexts(patient_id=patient.pk).selected[0]


class BootstrapLatestReleaseTests(TestCase):
    doctor: EqmdCustomUser

    @classmethod
    def setUpTestData(cls) -> None:
        cls.doctor = make_user("boot-doctor")

    def _assert_timeline_and_detail(
        self, patient: Patient, release: LaboratoryRelease
    ) -> None:
        self.client.force_login(self.doctor)
        timeline_html = self.client.get(
            reverse(
                "apps.patients:patient_events_timeline",
                kwargs={"patient_id": patient.pk},
            )
        ).content.decode()
        self.assertIn("Hemoglobina: 13.5", timeline_html)
        self.assertIn("Leucócitos: 7200", timeline_html)
        self.assertNotIn("Exato em B", timeline_html)
        self.assertNotIn("Pré-admissão", timeline_html)
        event = LaboratoryReleaseEvent.objects.get(release=release)
        detail = self.client.get(
            reverse("labresults:release_detail", kwargs={"pk": event.pk})
        )
        self.assertEqual(detail.status_code, 200)
        self.assertIn("Hemoglobina", detail.content.decode())

    def _two_page_latest_transport(
        self, r_latest: datetime, id1: uuid.UUID, id2: uuid.UUID
    ) -> FakeHttpTransport:
        p1 = _snap(
            "555",
            [
                _rev("555", "Hemoglobina", "13.5", r_latest, id1),
                _rev("555", "Antigo", "1", B0 + timedelta(hours=3)),
            ],
            next_cursor="snap-p2",
            changes_cursor="feed-cur-cut",
            count=5,
        )
        p2 = _snap(
            "555",
            [
                _rev("555", "Leucócitos", "7200", r_latest, id2),
                _rev("555", "Exato em B", "2", B0),
                _rev("555", "Pré-admissão", "3", B0 - timedelta(hours=2)),
            ],
            changes_cursor="feed-cur-cut",
            count=5,
        )
        return FakeHttpTransport(
            lambda url, *_: json_response(
                p1 if "cursor" not in parse_qs(urlparse(url).query) else p2
            )
        )

    def test_imports_only_latest_release_strictly_after_b_across_pages(self) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00-555", admission_datetime=B0
        )
        r_latest = B0 + timedelta(hours=8)
        id1, id2 = uuid.uuid4(), uuid.uuid4()
        client = HgproxyLaboratoryClient(
            CONFIG, transport=self._two_page_latest_transport(r_latest, id1, id2)
        )
        outcome = bootstrap_patient_context(client, _ctx_for(patient), page_size=2)
        self.assertEqual((outcome.status, outcome.imported_items), ("imported", 2))
        release = LaboratoryRelease.objects.get(patient=patient)
        self.assertEqual(release.released_at, r_latest)
        items = LaboratoryResult.objects.filter(release=release).order_by(
            "current_name"
        )
        self.assertEqual([r.external_result_id for r in items], [id1, id2])
        self.assertEqual(LaboratoryResultRevision.objects.count(), 2)
        state = LaboratorySyncState.objects.get(patient=patient)
        self.assertEqual(state.phase, LaboratorySyncState.Phase.READY)
        self.assertEqual(state.changes_cursor, "feed-cur-cut")
        self._assert_timeline_and_detail(patient, release)

    def test_late_page_failure_leaves_no_partial_release_or_cursor(self) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00777", admission_datetime=B0
        )
        page1 = _snap(
            "777",
            [_rev("777", "Sódio", "140", B0 + timedelta(hours=2))],
            next_cursor="snap-p2",
        )

        def responder(url: str, *_: object) -> HttpResponse:
            if "cursor" not in parse_qs(urlparse(url).query):
                return json_response(page1)
            return err_response("invalid_cursor", status_code=400)

        client = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(responder), sleep_fn=lambda _: None
        )
        ctx = select_inpatient_contexts(patient_id=patient.pk).selected[0]
        outcome = bootstrap_patient_context(client, ctx)
        self.assertEqual(
            (outcome.status, outcome.reason_code), ("failed", "cursor_invalid")
        )
        self.assertEqual(LaboratoryRelease.objects.filter(patient=patient).count(), 0)
        self.assertEqual(LaboratoryResult.objects.count(), 0)
        state = LaboratorySyncState.objects.get(patient=patient)
        self.assertEqual(state.phase, LaboratorySyncState.Phase.BOOTSTRAP)
        self.assertIsNone(state.changes_cursor)
        self.assertEqual(state.last_error_code, "cursor_invalid")

    def _concurrent_transport(self, late_id: uuid.UUID) -> FakeHttpTransport:
        r1, r2 = B0 + timedelta(hours=1), B0 + timedelta(hours=2)
        calls = {"n": 0}

        def responder(url: str, *_: object) -> HttpResponse:
            parsed = urlparse(url)
            if parsed.path.endswith("/laboratory-results"):
                calls["n"] += 1
                if calls["n"] == 1:
                    return json_response(
                        _snap(
                            "888",
                            [_rev("888", "Potássio", "4.2", r1)],
                            next_cursor="p2",
                            changes_cursor="cut-seq-10",
                        )
                    )
                return json_response(_snap("888", changes_cursor="cut-seq-10"))
            self.assertEqual(parse_qs(parsed.query)["cursor"], ["cut-seq-10"])
            change = {
                "id": str(uuid.uuid4()),
                "sequence": 11,
                "change_type": "created",
                "result_id": str(late_id),
                "revision": 1,
                "published_at": (r2 + timedelta(minutes=1)).isoformat(),
                "result": _rev("888", "Ureia", "35", r2, late_id),
            }
            return json_response(
                make_feed_payload(
                    record="888",
                    has_more=False,
                    next_cursor="cut-seq-11",
                    changes=[change],
                )
            )

        return FakeHttpTransport(responder)

    def test_concurrent_publication_after_cut_remains_discoverable(self) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00888", admission_datetime=B0
        )
        late_id = uuid.uuid4()
        client = HgproxyLaboratoryClient(
            CONFIG, transport=self._concurrent_transport(late_id)
        )
        self.assertEqual(
            bootstrap_patient_context(client, _ctx_for(patient)).status, "imported"
        )
        state = LaboratorySyncState.objects.get(patient=patient)
        feed_page = client.fetch_laboratory_changes_page(
            record="00888", cursor=state.changes_cursor
        )
        self.assertEqual([c.result_id for c in feed_page.changes], [late_id])

    def test_leading_zero_record_preserves_context_key_and_queries_stripped_record(
        self,
    ) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00655951", admission_datetime=B0
        )
        ctx = _ctx_for(patient)
        self.assertEqual(ctx.normalized_record, "00655951")
        snap = _snap(
            "655951",
            [_rev("655951", "Hemoglobina", "12.5", B0 + timedelta(hours=2))],
            changes_cursor="cur-00655951",
        )
        transport = FakeHttpTransport(lambda *_: json_response(snap))
        client = HgproxyLaboratoryClient(CONFIG, transport=transport)
        outcome = bootstrap_patient_context(client, ctx)
        self.assertEqual(outcome.status, "imported")
        self.assertEqual(
            urlparse(transport.calls[0]["url"]).path,
            "/api/v1/patients/655951/laboratory-results",
        )
        state = LaboratorySyncState.objects.get(patient=patient)
        self.assertEqual(state.normalized_record, "00655951")


class BootstrapCoverageAndCensusTests(TestCase):
    doctor: EqmdCustomUser

    @classmethod
    def setUpTestData(cls) -> None:
        cls.doctor = make_user("cov-doctor")

    def test_empty_baseline_requires_available_and_coverage_before_gt_b(self) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="1001", admission_datetime=B0
        )
        ctx = _ctx_for(patient)
        pending_metas = (
            make_meta_payload(
                record="1001",
                data_state="available",
                covered_from=B0 - timedelta(days=2),
                covered_before=B0,
            ),
            make_meta_payload(record="1001", data_state="uninitialized"),
        )
        for meta in pending_metas:
            payload = _snap("1001", changes_cursor="cur-old", meta=meta)
            self.assertEqual(_run(payload, ctx), "pending_coverage")
            state = LaboratorySyncState.objects.get(patient=patient)
            self.assertEqual(state.phase, LaboratorySyncState.Phase.BOOTSTRAP)
            self.assertIsNone(state.changes_cursor)

        ready_payload = _snap(
            "1001",
            changes_cursor="cur-empty-ready",
            meta=make_meta_payload(
                record="1001",
                data_state="available",
                covered_from=B0 - timedelta(hours=1),
                covered_before=B0 + timedelta(minutes=30),
            ),
        )
        self.assertEqual(_run(ready_payload, ctx), "empty_ready")
        state = LaboratorySyncState.objects.get(patient=patient)
        self.assertEqual(state.phase, LaboratorySyncState.Phase.READY)
        self.assertEqual(state.changes_cursor, "cur-empty-ready")
        self.assertEqual(LaboratoryRelease.objects.filter(patient=patient).count(), 0)

    def test_readmission_pending_then_first_collection_imports_only_latest(
        self,
    ) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="1002", admission_datetime=B0
        )
        ctx = _ctx_for(patient)
        old_cov = _snap(
            "1002",
            changes_cursor="cur-stale",
            meta=make_meta_payload(
                record="1002",
                data_state="available",
                covered_from=B0 - timedelta(days=10),
                covered_before=B0 - timedelta(days=1),
            ),
        )
        self.assertEqual(_run(old_cov, ctx), "pending_coverage")
        r1, r2, r3 = (
            B0 + timedelta(hours=1),
            B0 + timedelta(hours=2),
            B0 + timedelta(hours=3),
        )
        multi = _snap(
            "1002",
            [
                _rev("1002", "E1", "1", r1),
                _rev("1002", "E2", "2", r2),
                _rev("1002", "E3", "3", r3),
            ],
            changes_cursor="cur-after-first",
        )
        self.assertEqual(_run(multi, ctx), "imported")
        self.assertEqual(LaboratoryRelease.objects.filter(patient=patient).count(), 1)
        self.assertEqual(LaboratoryRelease.objects.get(patient=patient).released_at, r3)

    def test_eligible_results_imported_despite_uninitialized_or_census_absence(
        self,
    ) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="1003", admission_datetime=B0
        )
        payload = _snap(
            "1003",
            [_rev("1003", "Creatinina", "0.9", B0 + timedelta(hours=1))],
            changes_cursor="cur-uninit-with-data",
            meta=make_meta_payload(
                record="1003",
                data_state="uninitialized",
                eligible_for_collection=False,
                current_admission_ready=False,
                admission_id=str(uuid.uuid4()),
            ),
        )
        self.assertEqual(_run(payload, _ctx_for(patient)), "imported")
        self.assertEqual(LaboratoryRelease.objects.filter(patient=patient).count(), 1)

    def test_503_cursor_signing_unavailable_aborts_batch_globally(self) -> None:
        make_admitted_patient(self.doctor, record_number="2001")
        make_admitted_patient(self.doctor, record_number="2002")
        transport = FakeHttpTransport(
            lambda *_: err_response("cursor_signing_unavailable", status_code=503)
        )
        client = HgproxyLaboratoryClient(
            CONFIG, transport=transport, sleep_fn=lambda _: None
        )
        with self.assertRaises(LabCursorSigningUnavailableError):
            bootstrap_selected_inpatients(client)
        self.assertEqual(len(transport.calls), 1)


class BootstrapContextRevalidationTests(TestCase):
    doctor: EqmdCustomUser

    @classmethod
    def setUpTestData(cls) -> None:
        cls.doctor = make_user("ctx-doctor")

    def test_discharge_in_flight_cancels_write_and_preserves_state(self) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="3001", admission_datetime=B0
        )
        ctx = select_inpatient_contexts(patient_id=patient.pk).selected[0]

        def discharge_during_http(*_: object) -> HttpResponse:
            patient.discharge_patient(
                discharge_datetime=B0 + timedelta(hours=5),
                discharge_type=PatientAdmission.DischargeType.MEDICAL,
                user=self.doctor,
            )
            return json_response(
                _snap("3001", [_rev("3001", "PCR", "12", B0 + timedelta(hours=2))])
            )

        client = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(discharge_during_http)
        )
        self.assertEqual(
            bootstrap_patient_context(client, ctx).status, "context_changed"
        )
        self.assertEqual(LaboratoryRelease.objects.filter(patient=patient).count(), 0)
        state = LaboratorySyncState.objects.get(patient=patient)
        self.assertEqual(state.phase, LaboratorySyncState.Phase.BOOTSTRAP)
        self.assertIsNone(state.changes_cursor)

    def test_b_change_in_flight_cancels_write(self) -> None:
        patient, adm1 = make_admitted_patient(
            self.doctor, record_number="4000", admission_datetime=B0
        )
        ctx = select_inpatient_contexts(patient_id=patient.pk).selected[0]

        def change_b_in_flight(*_: object) -> HttpResponse:
            PatientAdmission.objects.filter(pk=adm1.pk).update(
                admission_datetime=B0 + timedelta(minutes=10)
            )
            return json_response(
                _snap("4000", [_rev("4000", "HbX", "9", B0 + timedelta(hours=5))])
            )

        client = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(change_b_in_flight)
        )
        self.assertEqual(
            bootstrap_patient_context(client, ctx).status, "context_changed"
        )
        self.assertEqual(LaboratoryRelease.objects.filter(patient=patient).count(), 0)
        state = LaboratorySyncState.objects.get(patient=patient)
        self.assertEqual(state.phase, LaboratorySyncState.Phase.BOOTSTRAP)
        self.assertIsNone(state.changes_cursor)

    def test_new_contexts_and_status_resume_preserve_prior_cards(self) -> None:
        patient, adm1 = make_admitted_patient(
            self.doctor, record_number="4001", admission_datetime=B0
        )
        p1 = _snap(
            "4001",
            [_rev("4001", "Hb1", "10", B0 + timedelta(hours=3))],
            changes_cursor="c1",
        )
        self.assertEqual(_run(p1, _ctx_for(patient)), "imported")

        patient.status = Patient.Status.OUTPATIENT
        patient.save(update_fields=["status", "updated_at"])
        patient.status = Patient.Status.INPATIENT
        patient.save(update_fields=["status", "updated_at"])
        self.assertEqual(_run(p1, _ctx_for(patient)), "already_ready")

        b_alt = B0 + timedelta(minutes=10)
        adm1.admission_datetime = b_alt
        adm1.save(update_fields=["admission_datetime", "updated_at"])
        p2 = _snap(
            "4001",
            [_rev("4001", "Hb2", "11", b_alt + timedelta(hours=6))],
            changes_cursor="c2",
        )
        self.assertEqual(_run(p2, _ctx_for(patient)), "imported")

        patient.update_current_record_number("4002", self.doctor, reason="correção")
        p3 = _snap(
            "4002",
            [_rev("4002", "Hb3", "12", b_alt + timedelta(hours=9))],
            changes_cursor="c3",
        )
        self.assertEqual(_run(p3, _ctx_for(patient)), "imported")
        self.assertEqual(LaboratorySyncState.objects.filter(patient=patient).count(), 3)
        self.assertEqual(LaboratoryRelease.objects.filter(patient=patient).count(), 3)
        self.assertEqual(
            LaboratoryReleaseEvent.objects.filter(patient=patient).count(), 3
        )

    def test_new_context_reconciles_existing_release_with_additional_item(
        self,
    ) -> None:
        patient, adm1 = make_admitted_patient(
            self.doctor, record_number="4003", admission_datetime=B0
        )
        r_rel = B0 + timedelta(hours=4)
        id_hb, id_k = uuid.uuid4(), uuid.uuid4()
        p1 = _snap(
            "4003", [_rev("4003", "Hb", "10.5", r_rel, id_hb)], changes_cursor="c-old"
        )
        self.assertEqual(_run(p1, _ctx_for(patient)), "imported")

        adm1.admission_datetime = B0 + timedelta(minutes=25)
        adm1.save(update_fields=["admission_datetime", "updated_at"])
        p2 = _snap(
            "4003",
            [
                _rev("4003", "Hb", "10.5", r_rel, id_hb),
                _rev("4003", "Potássio", "4.3", r_rel, id_k),
            ],
            changes_cursor="c-new",
        )
        client = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(lambda *_: json_response(p2))
        )
        outcome = bootstrap_patient_context(client, _ctx_for(patient))
        self.assertEqual(outcome.status, "updated")
        self.assertEqual(
            (
                outcome.created_releases,
                outcome.updated_releases,
                outcome.created_items,
                outcome.updated_items,
                outcome.imported_items,
            ),
            (0, 1, 1, 0, 1),
        )
        self.assertEqual(LaboratoryRelease.objects.filter(patient=patient).count(), 1)
        self.assertEqual(
            LaboratoryReleaseEvent.objects.filter(patient=patient).count(), 1
        )
        self.assertEqual(
            LaboratoryResult.objects.filter(release__patient=patient).count(), 2
        )
        self.assertIsNotNone(
            LaboratoryRelease.objects.get(patient=patient).last_content_update_at
        )
        self.assertEqual(LaboratorySyncState.objects.filter(patient=patient).count(), 2)
        new_state = (
            LaboratorySyncState.objects.filter(patient=patient).order_by("-id").first()
        )
        assert new_state is not None
        self.assertEqual(
            (new_state.phase, new_state.changes_cursor), ("ready", "c-new")
        )

    def test_bootstrap_conflicts_fail_patient_and_preserve_checkpoint(self) -> None:
        patient, adm1 = make_admitted_patient(
            self.doctor, record_number="4004", admission_datetime=B0
        )
        r_rel = B0 + timedelta(hours=4)
        id_hb = uuid.uuid4()
        p1 = _snap(
            "4004", [_rev("4004", "Hb", "10.5", r_rel, id_hb)], changes_cursor="c-old"
        )
        self.assertEqual(_run(p1, _ctx_for(patient)), "imported")

        adm1.admission_datetime = B0 + timedelta(minutes=30)
        adm1.save(update_fields=["admission_datetime", "updated_at"])
        ctx = _ctx_for(patient)

        conflict_rev = _snap(
            "4004", [_rev("4004", "Hb", "99.9", r_rel, id_hb)], changes_cursor="c-bad"
        )
        client1 = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(lambda *_: json_response(conflict_rev))
        )
        out1 = bootstrap_patient_context(client1, ctx)
        self.assertEqual(
            (out1.status, out1.reason_code), ("failed", "revision_payload_conflict")
        )
        new_state = (
            LaboratorySyncState.objects.filter(patient=patient).order_by("-id").first()
        )
        assert new_state is not None
        self.assertEqual(new_state.phase, LaboratorySyncState.Phase.BOOTSTRAP)
        self.assertIsNone(new_state.changes_cursor)
        self.assertEqual(new_state.last_error_code, "revision_payload_conflict")
        self.assertEqual(
            LaboratoryResult.objects.get(external_result_id=id_hb).current_value, "10.5"
        )

        r_other = r_rel + timedelta(hours=2)
        conflict_assoc = _snap(
            "4004",
            [_rev("4004", "Hb", "10.5", r_other, id_hb)],
            changes_cursor="c-bad2",
        )
        client2 = HgproxyLaboratoryClient(
            CONFIG,
            transport=FakeHttpTransport(lambda *_: json_response(conflict_assoc)),
        )
        out2 = bootstrap_patient_context(client2, ctx)
        self.assertEqual(
            (out2.status, out2.reason_code),
            ("failed", "immutable_association_conflict"),
        )
        self.assertEqual(LaboratoryRelease.objects.filter(patient=patient).count(), 1)
        new_state.refresh_from_db()
        self.assertEqual(new_state.last_error_code, "immutable_association_conflict")

    def test_bootstrap_concurrency_conflict_returns_without_failing_state(self) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="4005", admission_datetime=B0
        )
        ctx = _ctx_for(patient)

        def bump_generation(*_: object) -> HttpResponse:
            LaboratorySyncState.objects.filter(patient=patient).update(generation=99)
            return json_response(
                _snap("4005", [_rev("4005", "Hb", "12.0", B0 + timedelta(hours=1))])
            )

        client = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(bump_generation)
        )
        outcome = bootstrap_patient_context(client, ctx)
        self.assertEqual(
            (outcome.status, outcome.reason_code),
            ("concurrency_conflict", "state_generation_conflict"),
        )
        state = LaboratorySyncState.objects.get(patient=patient)
        self.assertEqual(state.phase, LaboratorySyncState.Phase.BOOTSTRAP)
        self.assertEqual(state.last_error_code, "")


class PolV1PerCategoryBootstrapTests(TestCase):
    doctor: EqmdCustomUser

    @classmethod
    def setUpTestData(cls) -> None:
        cls.doctor = make_user("pol-boot-doctor")

    def test_bootstrap_imports_newest_lab_and_newest_per_non_lab_category(
        self,
    ) -> None:
        from apps.labresults.tests.helpers import make_pol_revision_payload

        patient, _ = make_admitted_patient(
            self.doctor, record_number="00901", admission_datetime=B0
        )
        t1 = B0 + timedelta(hours=1)
        t2 = B0 + timedelta(hours=2)
        t3 = B0 + timedelta(hours=3)
        lab_old_id = uuid.uuid4()
        lab_new_1_id = uuid.uuid4()
        lab_new_2_id = uuid.uuid4()
        img_old_id = uuid.uuid4()
        img_new_id = uuid.uuid4()
        path_id = uuid.uuid4()
        other_id = uuid.uuid4()

        p1 = _snap(
            "901",
            [
                make_pol_revision_payload(
                    record="901",
                    category="laboratory",
                    exam_name="UREIA",
                    released_at=t1,
                    result_id=lab_old_id,
                    content_hash="1" * 64,
                ),
                make_pol_revision_payload(
                    record="901",
                    category="laboratory",
                    exam_name="HEMOGRAMA",
                    released_at=t3,
                    result_id=lab_new_1_id,
                    content_hash="2" * 64,
                ),
                make_pol_revision_payload(
                    record="901",
                    category="imaging",
                    modality="xray",
                    exam_name="RX TÓRAX",
                    released_at=t1,
                    result_id=img_old_id,
                    content_hash="3" * 64,
                ),
            ],
            next_cursor="p2",
            changes_cursor="cur-pol-boot",
        )
        p2 = _snap(
            "901",
            [
                make_pol_revision_payload(
                    record="901",
                    category="laboratory",
                    exam_name="SÓDIO",
                    released_at=t3,
                    result_id=lab_new_2_id,
                    content_hash="4" * 64,
                ),
                make_pol_revision_payload(
                    record="901",
                    category="imaging",
                    modality="ct",
                    exam_name="TC CRÂNIO",
                    released_at=t2,
                    result_id=img_new_id,
                    content_hash="5" * 64,
                ),
                make_pol_revision_payload(
                    record="901",
                    category="pathology",
                    exam_name="ANATOMO",
                    released_at=t1,
                    result_id=path_id,
                    content_hash="6" * 64,
                ),
                make_pol_revision_payload(
                    record="901",
                    category="other",
                    exam_name="ECO",
                    released_at=t2,
                    result_id=other_id,
                    content_hash="7" * 64,
                ),
            ],
            changes_cursor="cur-pol-boot",
        )
        transport = FakeHttpTransport(
            lambda url, *_: json_response(
                p1 if "cursor" not in parse_qs(urlparse(url).query) else p2
            )
        )
        client = HgproxyLaboratoryClient(CONFIG, transport=transport)
        outcome = bootstrap_patient_context(client, _ctx_for(patient))
        self.assertEqual(outcome.status, "imported")
        self.assertEqual(outcome.created_releases, 4)
        self.assertEqual(outcome.created_items, 5)
        imported_ids = set(
            LaboratoryResult.objects.filter(release__patient=patient).values_list(
                "external_result_id", flat=True
            )
        )
        self.assertEqual(
            imported_ids,
            {lab_new_1_id, lab_new_2_id, img_new_id, path_id, other_id},
        )
        self.assertNotIn(lab_old_id, imported_ids)
        self.assertNotIn(img_old_id, imported_ids)
        state = LaboratorySyncState.objects.get(patient=patient)
        self.assertEqual(state.phase, LaboratorySyncState.Phase.READY)
        self.assertEqual(state.changes_cursor, "cur-pol-boot")

    def test_bootstrap_non_lab_tie_break_is_deterministic_across_page_orders(
        self,
    ) -> None:
        from apps.labresults.services.bootstrap import traverse_bootstrap_snapshot
        from apps.labresults.tests.helpers import make_pol_revision_payload

        t_same = B0 + timedelta(hours=2)
        id_low = uuid.UUID("00000000-0000-0000-0000-000000000001")
        id_high = uuid.UUID("00000000-0000-0000-0000-000000000002")

        selected_ids = []
        for idx, order in enumerate(
            [
                ("90001001_1", id_low, "90001001_2", id_high),
                ("90001001_2", id_high, "90001001_1", id_low),
            ]
        ):
            rec = f"90{idx + 2}"
            patient, _ = make_admitted_patient(
                self.doctor, record_number=f"00{rec}", admission_datetime=B0
            )
            snap = _snap(
                rec,
                [
                    make_pol_revision_payload(
                        record=rec,
                        category="imaging",
                        modality="usg",
                        exam_name="USG 1",
                        source_key=order[0],
                        released_at=t_same,
                        result_id=order[1],
                        content_hash="a" * 64,
                    ),
                    make_pol_revision_payload(
                        record=rec,
                        category="imaging",
                        modality="usg",
                        exam_name="USG 2",
                        source_key=order[2],
                        released_at=t_same,
                        result_id=order[3],
                        content_hash="b" * 64,
                    ),
                ],
                changes_cursor=f"cur-{rec}",
            )
            client = HgproxyLaboratoryClient(
                CONFIG, transport=FakeHttpTransport(lambda *_, s=snap: json_response(s))
            )
            _, groups = traverse_bootstrap_snapshot(client, _ctx_for(patient))
            self.assertEqual(len(groups), 1)
            self.assertEqual(len(groups[0][1]), 1)
            selected_ids.append(groups[0][1][0].id)
        self.assertEqual(selected_ids[0], id_high)
        self.assertEqual(selected_ids[0], selected_ids[1])
