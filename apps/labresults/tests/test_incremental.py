"""R1, R3, R4: incremental catch-up, late releases, enrichment & atomic checkpoints."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from django.test import TestCase

from apps.accounts.models import EqmdCustomUser
from apps.labresults.contracts import (
    HgproxyClientConfig,
    HttpResponse,
    LabCursorSigningUnavailableError,
)
from apps.labresults.models import (
    LaboratoryRelease,
    LaboratoryReleaseEvent,
    LaboratoryResult,
    LaboratoryResultRevision,
    LaboratorySyncState,
)
from apps.labresults.services.client import HgproxyLaboratoryClient
from apps.labresults.services.incremental import sync_patient_context_incremental
from apps.labresults.tests.helpers import (
    FakeHttpTransport,
    bootstrap_ready_context,
    err_response,
    json_response,
    make_admitted_patient,
    make_feed_change,
    make_feed_payload,
    make_user,
)
from apps.labresults.tests.helpers import rev_item as _rev
from apps.labresults.tests.helpers import snap_page as _snap

CONFIG = HgproxyClientConfig(
    base_url="https://hgproxy.internal",
    api_key="test-key",
    attempts=2,
    max_pages_per_patient=50,
)
B0 = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)


def _chg(
    rec: str,
    seq: int,
    ctype: str,
    name: str,
    val: str,
    at: datetime,
    *,
    rev: int = 1,
    rid: uuid.UUID | None = None,
) -> dict[str, Any]:
    return make_feed_change(
        record=rec,
        sequence=seq,
        change_type=ctype,
        exam_name=name,
        value_text=val,
        released_at=at,
        revision=rev,
        result_id=rid,
    )


def _feed(
    rec: str,
    changes: list[dict[str, Any]],
    next_cursor: str,
    *,
    has_more: bool = False,
) -> dict[str, Any]:
    return make_feed_payload(
        record=rec, changes=changes, next_cursor=next_cursor, has_more=has_more
    )


class IncrementalCatchUpTests(TestCase):
    doctor: EqmdCustomUser

    @classmethod
    def setUpTestData(cls) -> None:
        cls.doctor = make_user("inc-doctor")

    def test_imports_backlog_and_late_release_with_earlier_timestamp(self) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00501", admission_datetime=B0
        )
        r_boot = B0 + timedelta(hours=8)
        r_new = B0 + timedelta(hours=10)
        r_late = B0 + timedelta(hours=4)
        r_pre = B0 - timedelta(hours=1)
        ctx = bootstrap_ready_context(
            patient,
            "501",
            B0,
            items=[_rev("501", "Hb", "12.0", r_boot)],
            changes_cursor="c-boot",
        )
        id_new, id_late = uuid.uuid4(), uuid.uuid4()
        p1 = _feed(
            "501",
            [
                _chg("501", 11, "created", "Sódio", "140", r_new, rid=id_new),
                _chg("501", 12, "created", "Pré", "99", r_pre),
            ],
            "c-p2",
            has_more=True,
        )
        p2 = _feed(
            "501",
            [_chg("501", 13, "created", "PCR Tardio", "18", r_late, rid=id_late)],
            "c-p3",
        )

        def responder(url: str, *_: object) -> HttpResponse:
            qs = parse_qs(urlparse(url).query)
            if urlparse(url).path.endswith("/laboratory-changes"):
                return json_response(p1 if qs["cursor"] == ["c-boot"] else p2)
            rf = qs["released_from"][0]
            item = (
                _rev("501", "Sódio", "140", r_new, id_new)
                if rf == r_new.isoformat()
                else _rev("501", "PCR Tardio", "18", r_late, id_late)
            )
            return json_response(_snap("501", [item]))

        client = HgproxyLaboratoryClient(CONFIG, transport=FakeHttpTransport(responder))
        outcome = sync_patient_context_incremental(client, ctx)
        self.assertEqual((outcome.status, outcome.pages_processed), ("updated", 2))
        releases = set(
            LaboratoryRelease.objects.filter(patient=patient).values_list(
                "released_at", flat=True
            )
        )
        self.assertEqual(releases, {r_boot, r_new, r_late})
        state = LaboratorySyncState.objects.get(patient=patient)
        self.assertEqual(state.changes_cursor, "c-p3")

    def test_terminal_empty_feed_same_cursor_is_noop_across_runs(self) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00502", admission_datetime=B0
        )
        ctx = bootstrap_ready_context(
            patient,
            "502",
            B0,
            items=[_rev("502", "Hb", "13.0", B0 + timedelta(hours=3))],
            changes_cursor="c-end",
        )
        empty = _feed("502", [], "c-end")
        client = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(lambda *_: json_response(empty))
        )
        for _ in range(2):
            outcome = sync_patient_context_incremental(client, ctx)
            self.assertEqual((outcome.status, outcome.pages_processed), ("noop", 1))
        rel = LaboratoryRelease.objects.get(patient=patient)
        self.assertIsNone(rel.last_content_update_at)
        self.assertEqual(
            LaboratorySyncState.objects.get(patient=patient).changes_cursor, "c-end"
        )

    def test_leading_zero_record_preserves_context_key_and_queries_stripped_record(
        self,
    ) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00655951", admission_datetime=B0
        )
        r_boot = B0 + timedelta(hours=2)
        r_new = B0 + timedelta(hours=4)
        ctx = bootstrap_ready_context(
            patient,
            "655951",
            B0,
            items=[_rev("655951", "Hb", "12.0", r_boot)],
            changes_cursor="c-0",
        )
        self.assertEqual(ctx.normalized_record, "00655951")
        id_new = uuid.uuid4()
        feed = _feed(
            "655951",
            [_chg("655951", 1, "created", "Sódio", "140", r_new, rid=id_new)],
            "c-1",
        )
        enrich = _snap("655951", [_rev("655951", "Sódio", "140", r_new, id_new)])

        def responder(url: str, *_: object) -> HttpResponse:
            if urlparse(url).path.endswith("/laboratory-changes"):
                return json_response(feed)
            return json_response(enrich)

        transport = FakeHttpTransport(responder)
        client = HgproxyLaboratoryClient(CONFIG, transport=transport)
        outcome = sync_patient_context_incremental(client, ctx)
        self.assertEqual(outcome.status, "updated")
        self.assertEqual(
            [urlparse(call["url"]).path for call in transport.calls],
            [
                "/api/v1/patients/655951/laboratory-changes",
                "/api/v1/patients/655951/laboratory-results",
            ],
        )
        state = LaboratorySyncState.objects.get(patient=patient)
        self.assertEqual(state.normalized_record, "00655951")


class OmittedGroupAndEnrichmentTests(TestCase):
    doctor: EqmdCustomUser

    @classmethod
    def setUpTestData(cls) -> None:
        cls.doctor = make_user("enrich-doctor")

    def test_isolated_update_of_omitted_group_creates_no_card_and_advances(
        self,
    ) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00503", admission_datetime=B0
        )
        ctx = bootstrap_ready_context(
            patient,
            "503",
            B0,
            items=[_rev("503", "Glicose", "95", B0 + timedelta(hours=5))],
            changes_cursor="c-1",
        )
        chg = _chg(
            "503",
            20,
            "updated",
            "Omitido",
            "corrigido",
            B0 + timedelta(hours=1),
            rev=2,
        )
        feed = _feed("503", [chg], "c-2")
        client = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(lambda *_: json_response(feed))
        )
        self.assertEqual(sync_patient_context_incremental(client, ctx).status, "noop")
        self.assertEqual(LaboratoryRelease.objects.filter(patient=patient).count(), 1)
        self.assertEqual(
            LaboratorySyncState.objects.get(patient=patient).changes_cursor, "c-2"
        )

    def test_created_in_omitted_group_enriches_across_pages_keeping_feed_cursor(
        self,
    ) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00504", admission_datetime=B0
        )
        r_omitted = B0 + timedelta(hours=2)
        ctx = bootstrap_ready_context(
            patient,
            "504",
            B0,
            items=[_rev("504", "Hb", "14.1", B0 + timedelta(hours=6))],
            changes_cursor="c-feed-1",
        )
        id_a, id_b = uuid.uuid4(), uuid.uuid4()
        feed = _feed(
            "504",
            [_chg("504", 30, "created", "Item B", "20", r_omitted, rid=id_b)],
            "c-feed-2",
        )
        expected_before = (r_omitted + timedelta(microseconds=1)).isoformat()

        def responder(url: str, *_: object) -> HttpResponse:
            parsed = urlparse(url)
            qs = parse_qs(parsed.query)
            if parsed.path.endswith("/laboratory-changes"):
                return json_response(feed)
            self.assertEqual(qs["released_from"], [r_omitted.isoformat()])
            self.assertEqual(qs["released_before"], [expected_before])
            if "cursor" not in qs:
                return json_response(
                    _snap(
                        "504",
                        [_rev("504", "Item A", "10", r_omitted, id_a)],
                        next_cursor="snap-p2",
                        changes_cursor="c-enrich-ahead",
                    )
                )
            return json_response(
                _snap(
                    "504",
                    [_rev("504", "Item B", "20", r_omitted, id_b)],
                    changes_cursor="c-enrich-ahead",
                )
            )

        client = HgproxyLaboratoryClient(CONFIG, transport=FakeHttpTransport(responder))
        outcome = sync_patient_context_incremental(client, ctx, enrichment_page_size=1)
        self.assertEqual(outcome.status, "updated")
        omitted_rel = LaboratoryRelease.objects.get(
            patient=patient, released_at=r_omitted
        )
        self.assertIsNone(omitted_rel.last_content_update_at)
        ids = set(
            LaboratoryResult.objects.filter(release=omitted_rel).values_list(
                "external_result_id", flat=True
            )
        )
        self.assertEqual(ids, {id_a, id_b})
        self.assertEqual(
            LaboratorySyncState.objects.get(patient=patient).changes_cursor, "c-feed-2"
        )

    def test_enrichment_failure_prevents_page_commit(self) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00505", admission_datetime=B0
        )
        ctx = bootstrap_ready_context(patient, "505", B0, changes_cursor="c-feed-1")
        feed = _feed(
            "505",
            [_chg("505", 1, "created", "TGO", "30", B0 + timedelta(hours=2))],
            "c-feed-2",
        )

        def responder(url: str, *_: object) -> HttpResponse:
            if urlparse(url).path.endswith("/laboratory-changes"):
                return json_response(feed)
            return err_response("boom", status_code=500)

        client = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(responder), sleep_fn=lambda _: None
        )
        self.assertEqual(sync_patient_context_incremental(client, ctx).status, "failed")
        self.assertEqual(LaboratoryRelease.objects.filter(patient=patient).count(), 0)
        self.assertEqual(
            LaboratorySyncState.objects.get(patient=patient).changes_cursor, "c-feed-1"
        )

    def test_updated_unknown_item_for_existing_group_adds_item(self) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00506", admission_datetime=B0
        )
        r_existing = B0 + timedelta(hours=4)
        ctx = bootstrap_ready_context(
            patient,
            "506",
            B0,
            items=[_rev("506", "Ureia", "32", r_existing)],
            changes_cursor="c-1",
        )
        new_id = uuid.uuid4()
        feed = _feed(
            "506",
            [
                _chg(
                    "506",
                    5,
                    "updated",
                    "Creatinina",
                    "1.1",
                    r_existing,
                    rev=2,
                    rid=new_id,
                )
            ],
            "c-2",
        )
        client = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(lambda *_: json_response(feed))
        )
        self.assertEqual(
            sync_patient_context_incremental(client, ctx).status, "updated"
        )
        rel = LaboratoryRelease.objects.get(patient=patient, released_at=r_existing)
        self.assertIsNotNone(rel.last_content_update_at)
        rel_items = LaboratoryResult.objects.filter(release=rel)
        self.assertEqual(rel_items.count(), 2)
        self.assertTrue(rel_items.filter(external_result_id=new_id).exists())


class AtomicPageAndReplayTests(TestCase):
    doctor: EqmdCustomUser

    @classmethod
    def setUpTestData(cls) -> None:
        cls.doctor = make_user("atom-doctor")

    def test_failure_on_page_2_preserves_page_1_and_rolls_back_page_2(self) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00507", admission_datetime=B0
        )
        r1, r2 = B0 + timedelta(hours=2), B0 + timedelta(hours=4)
        id1, id2 = uuid.uuid4(), uuid.uuid4()
        ctx = bootstrap_ready_context(patient, "507", B0, changes_cursor="c-0")
        p1 = _feed(
            "507",
            [_chg("507", 1, "created", "P1", "10", r1, rid=id1)],
            "c-1",
            has_more=True,
        )
        p2 = _feed("507", [_chg("507", 2, "created", "P2", "20", r2, rid=id2)], "c-2")

        def responder(url: str, *_: object) -> HttpResponse:
            parsed = urlparse(url)
            qs = parse_qs(parsed.query)
            if parsed.path.endswith("/laboratory-changes"):
                return json_response(p1 if qs["cursor"] == ["c-0"] else p2)
            rf = qs["released_from"][0]
            item = (
                _rev("507", "P1", "10", r1, id1)
                if rf == r1.isoformat()
                else _rev("507", "P2", "20", r2, id2)
            )
            return json_response(_snap("507", [item]))

        client = HgproxyLaboratoryClient(CONFIG, transport=FakeHttpTransport(responder))
        original_save: Any = (
            LaboratorySyncState.save
        )  # django-stubs disabled: Model.save kwargs
        calls = {"n": 0}

        def fail_second(self_state: LaboratorySyncState, *a: Any, **kw: Any) -> None:
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("simulated crash before checkpoint commit")
            original_save(self_state, *a, **kw)

        with (
            patch.object(LaboratorySyncState, "save", new=fail_second),
            self.assertRaises(RuntimeError),
        ):
            sync_patient_context_incremental(client, ctx)

        self.assertEqual(LaboratoryRelease.objects.filter(patient=patient).count(), 1)
        self.assertTrue(
            LaboratoryRelease.objects.filter(patient=patient, released_at=r1).exists()
        )
        self.assertFalse(
            LaboratoryRelease.objects.filter(patient=patient, released_at=r2).exists()
        )
        self.assertEqual(
            LaboratorySyncState.objects.get(patient=patient).changes_cursor, "c-1"
        )

    def test_replay_of_uuid_and_revision_does_not_duplicate(self) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00508", admission_datetime=B0
        )
        r1, rid = B0 + timedelta(hours=3), uuid.uuid4()
        ctx = bootstrap_ready_context(
            patient,
            "508",
            B0,
            items=[_rev("508", "Ferro", "80", r1, rid)],
            changes_cursor="c-1",
        )
        replay = _feed(
            "508", [_chg("508", 2, "created", "Ferro", "80", r1, rid=rid)], "c-2"
        )
        client = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(lambda *_: json_response(replay))
        )
        self.assertEqual(sync_patient_context_incremental(client, ctx).status, "noop")
        self.assertEqual(
            LaboratoryReleaseEvent.objects.filter(patient=patient).count(), 1
        )
        self.assertEqual(LaboratoryResult.objects.count(), 1)
        self.assertEqual(LaboratoryResultRevision.objects.count(), 1)

    def test_503_cursor_signing_unavailable_aborts_globally_without_touching_checkpoint(
        self,
    ) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00509", admission_datetime=B0
        )
        ctx = bootstrap_ready_context(patient, "509", B0, changes_cursor="c-keep")
        client = HgproxyLaboratoryClient(
            CONFIG,
            transport=FakeHttpTransport(
                lambda *_: err_response("cursor_signing_unavailable", status_code=503)
            ),
            sleep_fn=lambda _: None,
        )
        with self.assertRaises(LabCursorSigningUnavailableError):
            sync_patient_context_incremental(client, ctx)
        state = LaboratorySyncState.objects.get(patient=patient)
        self.assertEqual(state.changes_cursor, "c-keep")
        self.assertEqual(state.last_error_code, "")


class PolV1EnrichmentAndRegroupingTests(TestCase):
    doctor: EqmdCustomUser

    @classmethod
    def setUpTestData(cls) -> None:
        cls.doctor = make_user("pol-inc-doctor")

    def test_non_lab_created_items_trigger_zero_enrichment_http_calls(self) -> None:
        from apps.labresults.tests.helpers import (
            make_pol_feed_change,
            make_pol_revision_payload,
        )

        patient, _ = make_admitted_patient(
            self.doctor, record_number="00510", admission_datetime=B0
        )
        t_shared = B0 + timedelta(hours=3)
        ctx = bootstrap_ready_context(patient, "510", B0, changes_cursor="c-0")
        img_id, path_id, other_id, lab_id = (
            uuid.uuid4(),
            uuid.uuid4(),
            uuid.uuid4(),
            uuid.uuid4(),
        )
        feed = make_feed_payload(
            record="510",
            has_more=False,
            next_cursor="c-1",
            changes=[
                make_pol_feed_change(
                    record="510",
                    sequence=1,
                    change_type="created",
                    category="imaging",
                    modality="usg",
                    exam_name="USG ABDOMEN",
                    released_at=t_shared,
                    result_id=img_id,
                    report_text="Fígado normal.",
                    content_hash="1" * 64,
                ),
                make_pol_feed_change(
                    record="510",
                    sequence=2,
                    change_type="created",
                    category="pathology",
                    exam_name="BIÓPSIA GÁSTRICA",
                    released_at=t_shared,
                    result_id=path_id,
                    report_text="Mucosa sem atipias.",
                    content_hash="2" * 64,
                ),
                make_pol_feed_change(
                    record="510",
                    sequence=3,
                    change_type="created",
                    category="other",
                    exam_name="ECOCARDIOGRAMA",
                    released_at=t_shared + timedelta(minutes=10),
                    result_id=other_id,
                    report_text="FE 65%.",
                    content_hash="3" * 64,
                ),
            ],
        )
        transport = FakeHttpTransport(lambda *_: json_response(feed))
        client = HgproxyLaboratoryClient(CONFIG, transport=transport)
        outcome = sync_patient_context_incremental(client, ctx)
        self.assertEqual(outcome.status, "updated")
        # Only the /laboratory-changes call — zero /laboratory-results calls.
        self.assertEqual(len(transport.calls), 1)
        self.assertTrue(
            urlparse(transport.calls[0]["url"]).path.endswith("/laboratory-changes")
        )
        self.assertEqual(LaboratoryRelease.objects.filter(patient=patient).count(), 3)

        # Now a laboratory item at the SAME t_shared triggers enrichment with category=laboratory
        # because group_key lab:<utc_iso> does not exist locally yet!
        lab_feed = make_feed_payload(
            record="510",
            has_more=False,
            next_cursor="c-2",
            changes=[
                make_pol_feed_change(
                    record="510",
                    sequence=4,
                    change_type="created",
                    category="laboratory",
                    exam_name="SÓDIO",
                    released_at=t_shared,
                    result_id=lab_id,
                    content_hash="4" * 64,
                )
            ],
        )
        lab_enrich = _snap(
            "510",
            [
                make_pol_revision_payload(
                    record="510",
                    category="laboratory",
                    exam_name="SÓDIO",
                    released_at=t_shared,
                    result_id=lab_id,
                    content_hash="4" * 64,
                )
            ],
        )

        def lab_responder(url: str, *_: object) -> HttpResponse:
            parsed = urlparse(url)
            if parsed.path.endswith("/laboratory-changes"):
                return json_response(lab_feed)
            qs = parse_qs(parsed.query)
            self.assertEqual(qs.get("category"), ["laboratory"])
            return json_response(lab_enrich)

        lab_transport = FakeHttpTransport(lab_responder)
        lab_client = HgproxyLaboratoryClient(CONFIG, transport=lab_transport)
        self.assertEqual(
            sync_patient_context_incremental(lab_client, ctx).status, "updated"
        )
        self.assertEqual(len(lab_transport.calls), 2)
        self.assertEqual(LaboratoryRelease.objects.filter(patient=patient).count(), 4)

    def test_imaging_released_at_refinement_updates_release_and_event_in_place(
        self,
    ) -> None:
        from apps.labresults.tests.helpers import (
            make_pol_feed_change,
            make_pol_revision_payload,
        )

        patient, _ = make_admitted_patient(
            self.doctor, record_number="00511", admission_datetime=B0
        )
        t_date = datetime(2026, 11, 21, 0, 0, tzinfo=UTC)
        t_min = datetime(2026, 11, 21, 14, 35, tzinfo=UTC)
        img_id = uuid.uuid4()
        initial_img = make_pol_revision_payload(
            record="511",
            category="imaging",
            modality="ct",
            exam_name="TC TÓRAX",
            released_at=t_date,
            released_at_precision="date",
            result_id=img_id,
            content_hash="a" * 64,
        )
        ctx = bootstrap_ready_context(
            patient, "511", B0, items=[initial_img], changes_cursor="c-0"
        )
        release = LaboratoryRelease.objects.get(patient=patient)
        event = LaboratoryReleaseEvent.objects.get(release=release)
        orig_release_id, orig_event_id = release.pk, event.pk
        self.assertEqual(release.released_at_precision, "date")

        feed = make_feed_payload(
            record="511",
            has_more=False,
            next_cursor="c-1",
            changes=[
                make_pol_feed_change(
                    record="511",
                    sequence=1,
                    change_type="updated",
                    category="imaging",
                    modality="ct",
                    exam_name="TC TÓRAX",
                    released_at=t_min,
                    released_at_precision="minute",
                    revision=2,
                    result_id=img_id,
                    report_text="Sem derrame pleural.",
                    content_hash="b" * 64,
                )
            ],
        )
        client = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(lambda *_: json_response(feed))
        )
        self.assertEqual(
            sync_patient_context_incremental(client, ctx).status, "updated"
        )
        release.refresh_from_db()
        event.refresh_from_db()
        self.assertEqual(release.pk, orig_release_id)
        self.assertEqual(event.pk, orig_event_id)
        self.assertEqual(release.released_at, t_min)
        self.assertEqual(release.released_at_precision, "minute")
        self.assertEqual(event.event_datetime, t_min)
        self.assertIsNotNone(release.last_content_update_at)
        self.assertEqual(
            LaboratoryResult.objects.get(
                external_result_id=img_id
            ).released_at_precision,
            "minute",
        )

    def test_laboratory_regrouping_in_place_and_move_with_soft_delete(self) -> None:
        from apps.labresults.tests.helpers import (
            make_pol_feed_change,
            make_pol_revision_payload,
        )

        patient, _ = make_admitted_patient(
            self.doctor, record_number="00512", admission_datetime=B0
        )
        t_date = datetime(2026, 11, 21, 0, 0, tzinfo=UTC)
        t_refined = datetime(2026, 11, 21, 11, 20, tzinfo=UTC)
        t_target = datetime(2026, 11, 21, 15, 0, tzinfo=UTC)
        id_a, id_b = uuid.uuid4(), uuid.uuid4()
        item_a = make_pol_revision_payload(
            record="512",
            category="laboratory",
            exam_name="HEMOGRAMA",
            released_at=t_date,
            released_at_precision="date",
            result_id=id_a,
            content_hash="1" * 64,
        )
        ctx = bootstrap_ready_context(
            patient, "512", B0, items=[item_a], changes_cursor="c-0"
        )
        rel_a = LaboratoryRelease.objects.get(patient=patient)
        ev_a = LaboratoryReleaseEvent.objects.get(release=rel_a)

        # Single item in source release, target group_key does not exist -> update in place.
        feed1 = make_feed_payload(
            record="512",
            has_more=False,
            next_cursor="c-1",
            changes=[
                make_pol_feed_change(
                    record="512",
                    sequence=1,
                    change_type="updated",
                    category="laboratory",
                    exam_name="HEMOGRAMA",
                    released_at=t_refined,
                    released_at_precision="minute",
                    revision=2,
                    result_id=id_a,
                    content_hash="2" * 64,
                )
            ],
        )
        client1 = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(lambda *_: json_response(feed1))
        )
        self.assertEqual(
            sync_patient_context_incremental(client1, ctx).status, "updated"
        )
        rel_a.refresh_from_db()
        ev_a.refresh_from_db()
        self.assertEqual(rel_a.released_at, t_refined)
        self.assertEqual(rel_a.released_at_precision, "minute")
        self.assertEqual(
            rel_a.group_key, f"lab:{t_refined.astimezone(UTC).isoformat()}"
        )
        self.assertEqual(ev_a.event_datetime, t_refined)
        self.assertIsNotNone(rel_a.last_content_update_at)

        # Create item B at t_target, then move item A from rel_a to t_target -> rel_a event soft-deleted.
        feed2 = make_feed_payload(
            record="512",
            has_more=False,
            next_cursor="c-2",
            changes=[
                make_pol_feed_change(
                    record="512",
                    sequence=2,
                    change_type="created",
                    category="laboratory",
                    exam_name="GLICOSE",
                    released_at=t_target,
                    result_id=id_b,
                    content_hash="3" * 64,
                )
            ],
        )
        enrich2 = _snap(
            "512",
            [
                make_pol_revision_payload(
                    record="512",
                    category="laboratory",
                    exam_name="GLICOSE",
                    released_at=t_target,
                    result_id=id_b,
                    content_hash="3" * 64,
                )
            ],
        )

        def resp2(url: str, *_: object) -> HttpResponse:
            if urlparse(url).path.endswith("/laboratory-changes"):
                return json_response(feed2)
            return json_response(enrich2)

        self.assertEqual(
            sync_patient_context_incremental(
                HgproxyLaboratoryClient(CONFIG, transport=FakeHttpTransport(resp2)), ctx
            ).status,
            "updated",
        )
        self.assertEqual(
            LaboratoryReleaseEvent.objects.filter(patient=patient).count(), 2
        )

        feed3 = make_feed_payload(
            record="512",
            has_more=False,
            next_cursor="c-3",
            changes=[
                make_pol_feed_change(
                    record="512",
                    sequence=3,
                    change_type="updated",
                    category="laboratory",
                    exam_name="HEMOGRAMA",
                    released_at=t_target,
                    released_at_precision="minute",
                    revision=3,
                    result_id=id_a,
                    content_hash="4" * 64,
                )
            ],
        )
        client3 = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(lambda *_: json_response(feed3))
        )
        self.assertEqual(
            sync_patient_context_incremental(client3, ctx).status, "updated"
        )
        # Active events: only target release remains active; emptied source event is soft-deleted.
        self.assertEqual(
            LaboratoryReleaseEvent.objects.filter(patient=patient).count(), 1
        )
        deleted_ev = LaboratoryReleaseEvent.all_objects.get(pk=ev_a.pk)
        self.assertTrue(deleted_ev.is_deleted)
        target_rel = LaboratoryRelease.objects.get(
            patient=patient, group_key=f"lab:{t_target.astimezone(UTC).isoformat()}"
        )
        self.assertEqual(LaboratoryResult.objects.filter(release=target_rel).count(), 2)
        self.assertIsNotNone(target_rel.last_content_update_at)

    def test_multi_item_lab_release_does_not_downgrade_minute_to_date(self) -> None:
        from apps.labresults.tests.helpers import (
            make_pol_feed_change,
            make_pol_revision_payload,
        )

        patient, _ = make_admitted_patient(
            self.doctor, record_number="00513", admission_datetime=B0
        )
        t_shared = datetime(2026, 11, 22, 0, 0, tzinfo=UTC)
        id_a, id_b = uuid.uuid4(), uuid.uuid4()
        item_a = make_pol_revision_payload(
            record="513",
            category="laboratory",
            exam_name="HEMOGRAMA",
            released_at=t_shared,
            released_at_precision="minute",
            result_id=id_a,
            content_hash="a" * 64,
        )
        item_b = make_pol_revision_payload(
            record="513",
            category="laboratory",
            exam_name="GLICOSE",
            released_at=t_shared,
            released_at_precision="minute",
            result_id=id_b,
            content_hash="b" * 64,
        )
        ctx = bootstrap_ready_context(
            patient, "513", B0, items=[item_a, item_b], changes_cursor="c-0"
        )
        feed = make_feed_payload(
            record="513",
            has_more=False,
            next_cursor="c-1",
            changes=[
                make_pol_feed_change(
                    record="513",
                    sequence=1,
                    change_type="updated",
                    category="laboratory",
                    exam_name="GLICOSE",
                    released_at=t_shared,
                    released_at_precision="date",
                    revision=2,
                    result_id=id_b,
                    content_hash="c" * 64,
                )
            ],
        )
        client = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(lambda *_: json_response(feed))
        )
        self.assertEqual(
            sync_patient_context_incremental(client, ctx).status, "updated"
        )
        release = LaboratoryRelease.objects.get(patient=patient)
        self.assertEqual(release.released_at_precision, "minute")

    def test_restoring_soft_deleted_release_aligns_precision(self) -> None:
        from apps.labresults.tests.helpers import (
            make_pol_feed_change,
            make_pol_revision_payload,
        )

        patient, _ = make_admitted_patient(
            self.doctor, record_number="00514", admission_datetime=B0
        )
        t_shared = datetime(2026, 11, 23, 0, 0, tzinfo=UTC)
        id_a, id_b = uuid.uuid4(), uuid.uuid4()
        item_a = make_pol_revision_payload(
            record="514",
            category="laboratory",
            exam_name="HEMOGRAMA",
            released_at=t_shared,
            released_at_precision="minute",
            result_id=id_a,
            content_hash="d" * 64,
        )
        ctx = bootstrap_ready_context(
            patient, "514", B0, items=[item_a], changes_cursor="c-0"
        )
        release = LaboratoryRelease.objects.get(patient=patient)
        event = LaboratoryReleaseEvent.objects.get(release=release)
        event.delete(deleted_by=self.doctor)
        self.assertEqual(release.released_at_precision, "minute")

        feed = make_feed_payload(
            record="514",
            has_more=False,
            next_cursor="c-1",
            changes=[
                make_pol_feed_change(
                    record="514",
                    sequence=1,
                    change_type="created",
                    category="laboratory",
                    exam_name="GLICOSE",
                    released_at=t_shared,
                    released_at_precision="date",
                    result_id=id_b,
                    content_hash="e" * 64,
                )
            ],
        )
        enrich = _snap(
            "514",
            [
                make_pol_revision_payload(
                    record="514",
                    category="laboratory",
                    exam_name="GLICOSE",
                    released_at=t_shared,
                    released_at_precision="date",
                    result_id=id_b,
                    content_hash="e" * 64,
                )
            ],
        )

        def responder(url: str, *_: object) -> HttpResponse:
            if urlparse(url).path.endswith("/laboratory-changes"):
                return json_response(feed)
            return json_response(enrich)

        self.assertEqual(
            sync_patient_context_incremental(
                HgproxyLaboratoryClient(CONFIG, transport=FakeHttpTransport(responder)),
                ctx,
            ).status,
            "updated",
        )
        release.refresh_from_db()
        event = LaboratoryReleaseEvent.all_objects.get(pk=event.pk)
        self.assertFalse(event.is_deleted)
        self.assertEqual(release.released_at_precision, "date")
