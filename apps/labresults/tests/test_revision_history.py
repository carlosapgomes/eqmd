"""R2, R5: same-card revisions, observed history, cache & conflict rejection."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import cast
from urllib.parse import parse_qs, urlparse

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import EqmdCustomUser
from apps.labresults.contracts import HgproxyClientConfig, HttpResponse
from apps.labresults.models import (
    LaboratoryRelease,
    LaboratoryReleaseEvent,
    LaboratoryResult,
    LaboratoryResultRevision,
    LaboratorySyncState,
)
from apps.labresults.services.actors import ensure_laboratory_integration
from apps.labresults.services.client import HgproxyLaboratoryClient
from apps.labresults.services.incremental import sync_patient_context_incremental
from apps.labresults.services.presentation import build_copy_text
from apps.labresults.tests.helpers import (
    FakeHttpTransport,
    bootstrap_ready_context,
    json_response,
    make_admitted_patient,
    make_feed_change,
    make_feed_payload,
    make_revision_payload,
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


class SameCardRevisionHistoryTests(TestCase):
    doctor: EqmdCustomUser

    @classmethod
    def setUpTestData(cls) -> None:
        cls.doctor = make_user("rev-doctor")

    def _prime_caches(self, patient_id: uuid.UUID) -> list[str]:
        keys = [
            f"timeline_filters_{patient_id}",
            f"event_counts_{patient_id}",
            f"event_creators_{patient_id}",
            f"event_type_counts_{patient_id}",
        ]
        for key in keys:
            cache.set(key, "stale", timeout=300)
        return keys

    def test_correction_and_additional_item_update_same_card_and_preserve_history(
        self,
    ) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00601", admission_datetime=B0
        )
        r_rel = B0 + timedelta(hours=3)
        id_hb, id_leu = uuid.uuid4(), uuid.uuid4()
        ctx = bootstrap_ready_context(
            patient,
            "601",
            B0,
            items=[_rev("601", "Hemoglobina", "11.2", r_rel, id_hb)],
            changes_cursor="c-0",
        )
        release = LaboratoryRelease.objects.get(patient=patient)
        release_event = LaboratoryReleaseEvent.objects.get(release=release)
        orig_event_id, orig_created_at = release_event.pk, release_event.created_at
        self.assertIsNone(release.last_content_update_at)

        pub_v2 = r_rel + timedelta(minutes=25)
        feed_update = make_feed_payload(
            record="601",
            has_more=False,
            next_cursor="c-1",
            changes=[
                make_feed_change(
                    record="601",
                    sequence=2,
                    change_type="updated",
                    exam_name="Hemoglobina",
                    value_text="12.8",
                    released_at=r_rel,
                    revision=2,
                    result_id=id_hb,
                    published_at=pub_v2,
                ),
                make_feed_change(
                    record="601",
                    sequence=3,
                    change_type="created",
                    exam_name="Leucócitos",
                    value_text="8100",
                    released_at=r_rel,
                    revision=1,
                    result_id=id_leu,
                    published_at=pub_v2,
                ),
            ],
        )
        cache_keys = self._prime_caches(patient.pk)
        client = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(lambda *_: json_response(feed_update))
        )
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(
                sync_patient_context_incremental(client, ctx).status, "updated"
            )
        for key in cache_keys:
            self.assertIsNone(cache.get(key), key)

        release.refresh_from_db()
        release_event.refresh_from_db()
        self.assertEqual(
            (release_event.pk, release_event.created_at, release.released_at),
            (orig_event_id, orig_created_at, r_rel),
        )
        first_update_ts = release.last_content_update_at
        self.assertIsNotNone(first_update_ts)
        self.assertEqual(
            LaboratoryReleaseEvent.objects.filter(patient=patient).count(), 1
        )
        self.assertEqual(
            release_event.updated_by, ensure_laboratory_integration().technical_user
        )

        for key in cache_keys:
            cache.set(key, "stale", timeout=300)
        feed_replay = make_feed_payload(
            record="601",
            has_more=False,
            next_cursor="c-2",
            changes=[feed_update["changes"][0]],
        )
        replay_client = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(lambda *_: json_response(feed_replay))
        )
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(
                sync_patient_context_incremental(replay_client, ctx).status, "noop"
            )
        release.refresh_from_db()
        self.assertEqual(release.last_content_update_at, first_update_ts)
        for key in cache_keys:
            self.assertEqual(cache.get(key), "stale", key)
        cache.delete_many(cache_keys)

        self.client.force_login(self.doctor)
        timeline_html = self.client.get(
            reverse(
                "apps.patients:patient_events_timeline",
                kwargs={"patient_id": patient.pk},
            )
        ).content.decode()
        self.assertIn("Hemoglobina: 12.8", timeline_html)
        self.assertIn("Leucócitos: 8100", timeline_html)
        self.assertIn("Atualizado em", timeline_html)
        detail_html = self.client.get(
            reverse("labresults:release_detail", kwargs={"pk": orig_event_id})
        ).content.decode()
        for expected in ("Revisão 1", "11.2", "Revisão 2", "12.8"):
            self.assertIn(expected, detail_html)
        copy_text = build_copy_text(release)
        self.assertIn("Hemoglobina: 12.8", copy_text)
        self.assertNotIn("11.2", copy_text)

    def test_initial_multi_item_group_not_marked_updated(self) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00602", admission_datetime=B0
        )
        r_new = B0 + timedelta(hours=5)
        ctx = bootstrap_ready_context(patient, "602", B0, changes_cursor="c-0")
        id1, id2 = uuid.uuid4(), uuid.uuid4()
        feed = make_feed_payload(
            record="602",
            has_more=False,
            next_cursor="c-1",
            changes=[
                make_feed_change(
                    record="602",
                    sequence=1,
                    change_type="created",
                    exam_name="Ex1",
                    value_text="v1",
                    released_at=r_new,
                    result_id=id1,
                ),
                make_feed_change(
                    record="602",
                    sequence=2,
                    change_type="created",
                    exam_name="Ex2",
                    value_text="v2",
                    released_at=r_new,
                    result_id=id2,
                ),
            ],
        )

        def responder(url: str, *_: object) -> HttpResponse:
            if urlparse(url).path.endswith("/laboratory-changes"):
                return json_response(feed)
            return json_response(
                _snap(
                    "602",
                    [
                        _rev("602", "Ex1", "v1", r_new, id1),
                        _rev("602", "Ex2", "v2", r_new, id2),
                    ],
                )
            )

        client = HgproxyLaboratoryClient(CONFIG, transport=FakeHttpTransport(responder))
        sync_patient_context_incremental(client, ctx)
        self.assertIsNone(
            LaboratoryRelease.objects.get(
                patient=patient, released_at=r_new
            ).last_content_update_at
        )


class RevisionMonotonicityAndConflictTests(TestCase):
    doctor: EqmdCustomUser

    @classmethod
    def setUpTestData(cls) -> None:
        cls.doctor = make_user("mono-doctor")

    def test_enrichment_ahead_of_feed_does_not_downgrade_on_rev2_or_rev3(self) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00603", admission_datetime=B0
        )
        r_omitted = B0 + timedelta(hours=2)
        ctx = bootstrap_ready_context(patient, "603", B0, changes_cursor="c-0")
        id_a, id_b = uuid.uuid4(), uuid.uuid4()

        feed_p1 = make_feed_payload(
            record="603",
            has_more=False,
            next_cursor="c-1",
            changes=[
                make_feed_change(
                    record="603",
                    sequence=10,
                    change_type="created",
                    exam_name="B",
                    value_text="b1",
                    released_at=r_omitted,
                    result_id=id_b,
                )
            ],
        )
        snap_rev3 = _snap(
            "603",
            [
                make_revision_payload(
                    record="603",
                    exam_name="A",
                    value_text="v3",
                    released_at=r_omitted,
                    revision=3,
                    result_id=id_a,
                ),
                _rev("603", "B", "b1", r_omitted, id_b),
            ],
        )
        feed_p2 = make_feed_payload(
            record="603",
            has_more=False,
            next_cursor="c-2",
            changes=[
                make_feed_change(
                    record="603",
                    sequence=11,
                    change_type="updated",
                    exam_name="A",
                    value_text="v2",
                    released_at=r_omitted,
                    revision=2,
                    result_id=id_a,
                ),
                make_feed_change(
                    record="603",
                    sequence=12,
                    change_type="updated",
                    exam_name="A",
                    value_text="v3",
                    released_at=r_omitted,
                    revision=3,
                    result_id=id_a,
                ),
            ],
        )

        def responder(url: str, *_: object) -> HttpResponse:
            parsed = urlparse(url)
            if parsed.path.endswith("/laboratory-results"):
                return json_response(snap_rev3)
            cursor = parse_qs(parsed.query)["cursor"][0]
            return json_response(feed_p1 if cursor == "c-0" else feed_p2)

        client = HgproxyLaboratoryClient(CONFIG, transport=FakeHttpTransport(responder))
        self.assertEqual(
            sync_patient_context_incremental(client, ctx).status, "updated"
        )
        self.assertEqual(sync_patient_context_incremental(client, ctx).status, "noop")
        res_a = LaboratoryResult.objects.get(external_result_id=id_a)
        self.assertEqual(res_a.current_value, "v3")
        self.assertIsNone(cast(LaboratoryRelease, res_a.release).last_content_update_at)
        self.assertEqual(
            list(
                LaboratoryResultRevision.objects.filter(result=res_a).values_list(
                    "revision", flat=True
                )
            ),
            [2, 3],
        )

    def test_conflicting_payload_for_same_revision_rolls_back_page(self) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00604", admission_datetime=B0
        )
        r1, rid, other_id = B0 + timedelta(hours=3), uuid.uuid4(), uuid.uuid4()
        ctx = bootstrap_ready_context(
            patient,
            "604",
            B0,
            items=[_rev("604", "Potássio", "4.0", r1, rid)],
            changes_cursor="c-0",
        )
        feed = make_feed_payload(
            record="604",
            has_more=False,
            next_cursor="c-1",
            changes=[
                make_feed_change(
                    record="604",
                    sequence=1,
                    change_type="created",
                    exam_name="Cálcio",
                    value_text="9.2",
                    released_at=r1,
                    result_id=other_id,
                ),
                make_feed_change(
                    record="604",
                    sequence=2,
                    change_type="updated",
                    exam_name="Potássio",
                    value_text="9.9",
                    released_at=r1,
                    revision=1,
                    result_id=rid,
                ),
            ],
        )
        client = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(lambda *_: json_response(feed))
        )
        outcome = sync_patient_context_incremental(client, ctx)
        self.assertEqual(
            (outcome.status, outcome.reason_code),
            ("failed", "revision_payload_conflict"),
        )
        self.assertFalse(
            LaboratoryResult.objects.filter(external_result_id=other_id).exists()
        )
        self.assertEqual(
            LaboratoryResult.objects.get(external_result_id=rid).current_value, "4.0"
        )
        self.assertEqual(
            LaboratorySyncState.objects.get(patient=patient).changes_cursor, "c-0"
        )

    def test_immutable_patient_or_release_change_rejects_and_rolls_back(self) -> None:
        p1, _ = make_admitted_patient(
            self.doctor, record_number="00605", admission_datetime=B0
        )
        p2, _ = make_admitted_patient(
            self.doctor, record_number="00606", admission_datetime=B0
        )
        r1, rid = B0 + timedelta(hours=2), uuid.uuid4()
        bootstrap_ready_context(
            p1,
            "605",
            B0,
            items=[_rev("605", "Na", "139", r1, rid)],
            changes_cursor="c1",
        )
        ctx2 = bootstrap_ready_context(p2, "606", B0, changes_cursor="c2")
        bad_feed = make_feed_payload(
            record="606",
            has_more=False,
            next_cursor="c2-next",
            changes=[
                make_feed_change(
                    record="606",
                    sequence=1,
                    change_type="updated",
                    exam_name="Na",
                    value_text="140",
                    released_at=r1,
                    revision=2,
                    result_id=rid,
                )
            ],
        )
        client = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(lambda *_: json_response(bad_feed))
        )
        outcome = sync_patient_context_incremental(client, ctx2)
        self.assertEqual(
            (outcome.status, outcome.reason_code),
            ("failed", "immutable_association_conflict"),
        )
        self.assertEqual(
            LaboratorySyncState.objects.get(patient=p2).changes_cursor, "c2"
        )


class PolV1RevisionReconciliationTests(TestCase):
    doctor: EqmdCustomUser

    @classmethod
    def setUpTestData(cls) -> None:
        cls.doctor = make_user("pol-rev-doctor")

    def test_pol_v1_content_hash_replay_conflict_and_revision_bump(self) -> None:
        from apps.labresults.tests.helpers import (
            make_analyte_payload,
            make_pol_feed_change,
            make_pol_revision_payload,
        )

        patient, _ = make_admitted_patient(
            self.doctor, record_number="00610", admission_datetime=B0
        )
        r_rel = B0 + timedelta(hours=3)
        rid = uuid.uuid4()
        hash_v1 = "1" * 64
        hash_v2 = "2" * 64
        initial_item = make_pol_revision_payload(
            record="610",
            exam_name="HEMOGRAMA COMPLETO",
            released_at=r_rel,
            revision=1,
            result_id=rid,
            analytes=[
                make_analyte_payload(
                    name="Hemoglobina", short_name="Hb", value_text="11.2"
                )
            ],
            content_hash=hash_v1,
        )
        ctx = bootstrap_ready_context(
            patient, "610", B0, items=[initial_item], changes_cursor="c-0"
        )
        release = LaboratoryRelease.objects.get(patient=patient)
        self.assertIsNone(release.last_content_update_at)
        rev1 = LaboratoryResultRevision.objects.get(result__external_result_id=rid)
        self.assertEqual(rev1.content_hash, hash_v1)
        self.assertIsNotNone(rev1.payload_snapshot)

        # Replay same (id, revision) with same content_hash -> noop, no update timestamp bump.
        replay_feed = make_feed_payload(
            record="610",
            has_more=False,
            next_cursor="c-1",
            changes=[
                make_pol_feed_change(
                    record="610",
                    sequence=1,
                    change_type="updated",
                    released_at=r_rel,
                    revision=1,
                    result_id=rid,
                    analytes=[
                        make_analyte_payload(
                            name="Hemoglobina", short_name="Hb", value_text="11.2"
                        )
                    ],
                    content_hash=hash_v1,
                )
            ],
        )
        client_replay = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(lambda *_: json_response(replay_feed))
        )
        self.assertEqual(
            sync_patient_context_incremental(client_replay, ctx).status, "noop"
        )
        release.refresh_from_db()
        self.assertIsNone(release.last_content_update_at)
        self.assertEqual(
            LaboratoryResultRevision.objects.filter(
                result__external_result_id=rid
            ).count(),
            1,
        )

        # Same (id, revision) with different content_hash -> revision_payload_conflict.
        conflict_feed = make_feed_payload(
            record="610",
            has_more=False,
            next_cursor="c-bad",
            changes=[
                make_pol_feed_change(
                    record="610",
                    sequence=2,
                    change_type="updated",
                    released_at=r_rel,
                    revision=1,
                    result_id=rid,
                    content_hash="9" * 64,
                )
            ],
        )
        client_conflict = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(lambda *_: json_response(conflict_feed))
        )
        conflict_out = sync_patient_context_incremental(client_conflict, ctx)
        self.assertEqual(
            (conflict_out.status, conflict_out.reason_code),
            ("failed", "revision_payload_conflict"),
        )
        self.assertEqual(
            LaboratorySyncState.objects.get(patient=patient).changes_cursor, "c-1"
        )

        # revision + 1 with same content_hash -> unchanged, no update timestamp bump.
        same_hash_feed = make_feed_payload(
            record="610",
            has_more=False,
            next_cursor="c-2",
            changes=[
                make_pol_feed_change(
                    record="610",
                    sequence=3,
                    change_type="updated",
                    released_at=r_rel,
                    revision=2,
                    result_id=rid,
                    analytes=[
                        make_analyte_payload(
                            name="Hemoglobina", short_name="Hb", value_text="11.2"
                        )
                    ],
                    content_hash=hash_v1,
                )
            ],
        )
        client_same_hash = HgproxyLaboratoryClient(
            CONFIG,
            transport=FakeHttpTransport(lambda *_: json_response(same_hash_feed)),
        )
        self.assertEqual(
            sync_patient_context_incremental(client_same_hash, ctx).status, "noop"
        )
        release.refresh_from_db()
        self.assertIsNone(release.last_content_update_at)

        # revision + 1 (rev 3) with different content_hash -> updated, snapshot stored, card updated.
        update_feed = make_feed_payload(
            record="610",
            has_more=False,
            next_cursor="c-3",
            changes=[
                make_pol_feed_change(
                    record="610",
                    sequence=4,
                    change_type="updated",
                    released_at=r_rel,
                    revision=3,
                    result_id=rid,
                    analytes=[
                        make_analyte_payload(
                            name="Hemoglobina", short_name="Hb", value_text="13.1"
                        )
                    ],
                    report_text="LAUDO ATUALIZADO",
                    content_hash=hash_v2,
                )
            ],
        )
        client_update = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(lambda *_: json_response(update_feed))
        )
        self.assertEqual(
            sync_patient_context_incremental(client_update, ctx).status, "updated"
        )
        release.refresh_from_db()
        self.assertIsNotNone(release.last_content_update_at)
        result = LaboratoryResult.objects.get(external_result_id=rid)
        self.assertEqual(result.content_hash, hash_v2)
        self.assertEqual(result.report_text, "LAUDO ATUALIZADO")
        self.assertEqual(result.analytes[0]["value_text"], "13.1")
        rev3 = LaboratoryResultRevision.objects.get(result=result, revision=3)
        self.assertEqual(rev3.content_hash, hash_v2)
        self.assertIsInstance(rev3.payload_snapshot, dict)
        self.assertEqual(rev3.payload_snapshot["analytes"][0]["value_text"], "13.1")
