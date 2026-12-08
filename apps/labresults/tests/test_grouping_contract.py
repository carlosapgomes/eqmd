"""R1/R2/R3: optional clinical classification contract and projection persistence."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from django.test import TestCase

from apps.accounts.models import EqmdCustomUser
from apps.labresults.contracts import (
    HgproxyClientConfig,
    LabSchemaError,
    SelectedPatientContext,
    parse_feed_page,
    parse_snapshot_page,
)
from apps.labresults.models import (
    LaboratoryRelease,
    LaboratoryResult,
    LaboratoryResultRevision,
)
from apps.labresults.services.client import HgproxyLaboratoryClient
from apps.labresults.services.incremental import sync_patient_context_incremental
from apps.labresults.services.materialization import (
    bootstrap_mutation_status,
    materialize_release,
    materialize_release_with_stats,
)
from apps.labresults.services.releases import (
    bootstrap_mutation_status as reexported_status,
)
from apps.labresults.services.releases import (
    materialize_release as reexported_materialize,
)
from apps.labresults.services.releases import (
    materialize_release_with_stats as reexported_with_stats,
)
from apps.labresults.tests.helpers import (
    RELEASED_AT,
    FakeHttpTransport,
    bootstrap_ready_context,
    json_response,
    make_admitted_patient,
    make_feed_change,
    make_feed_payload,
    make_items,
    make_patient,
    make_revision_payload,
    make_snapshot_payload,
    make_user,
)
from apps.patients.models import Patient

CONFIG = HgproxyClientConfig(
    base_url="https://hgproxy.internal",
    api_key="test-key",
    attempts=1,
    max_pages_per_patient=20,
)
B0 = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)


def _classified_rev(
    record: str,
    released_at: datetime,
    rid: uuid.UUID,
    **extra: Any,
) -> dict[str, Any]:
    return make_revision_payload(
        record=record,
        exam_name="Glicose",
        value_text="95",
        released_at=released_at,
        result_id=rid,
        **extra,
    )


class GroupingContractTests(TestCase):
    def test_snapshot_parses_with_classification(self) -> None:
        rid = uuid.uuid4()
        item = _classified_rev(
            "123",
            RELEASED_AT,
            rid,
            exam_group="hemograma",
            exam_group_label="Hemograma",
            exam_group_order=0,
            exam_item_order=0,
        )
        page = parse_snapshot_page(make_snapshot_payload(record="123", results=[item]), "123")
        self.assertEqual(page.results[0].exam_group, "hemograma")
        self.assertEqual(page.results[0].exam_group_label, "Hemograma")
        self.assertEqual(page.results[0].exam_group_order, 0)
        self.assertEqual(page.results[0].exam_item_order, 0)

    def test_snapshot_parses_without_classification(self) -> None:
        item = make_revision_payload(
            record="123",
            exam_name="PCR",
            value_text="4.5",
            released_at=RELEASED_AT,
        )
        page = parse_snapshot_page(make_snapshot_payload(record="123", results=[item]), "123")
        self.assertIsNone(page.results[0].exam_group)
        self.assertIsNone(page.results[0].exam_group_label)
        self.assertIsNone(page.results[0].exam_group_order)
        self.assertIsNone(page.results[0].exam_item_order)

    def test_equality_ignores_classification_fields(self) -> None:
        rid, adm = uuid.uuid4(), uuid.uuid4()
        first = _classified_rev(
            "123",
            RELEASED_AT,
            rid,
            admission_id=adm,
            exam_group="eletrolitos",
            exam_group_label="Eletrólitos",
            exam_group_order=2,
            exam_item_order=1,
        )
        second = _classified_rev(
            "123",
            RELEASED_AT,
            rid,
            admission_id=adm,
            exam_group="outros",
            exam_group_label="Outros",
            exam_group_order=999,
            exam_item_order=999,
        )
        p1 = parse_snapshot_page(make_snapshot_payload(record="123", results=[first]), "123")
        p2 = parse_snapshot_page(make_snapshot_payload(record="123", results=[second]), "123")
        self.assertEqual(p1.results[0], p2.results[0])

    def test_invalid_classification_types_rejected(self) -> None:
        bad_cases: list[dict[str, object]] = [
            {"exam_group_order": -1},
            {"exam_item_order": -2},
            {"exam_group_order": "1"},
            {"exam_item_order": True},
            {"exam_group": 123},
            {"exam_group_label": 456},
        ]
        for extra in bad_cases:
            item = _classified_rev("123", RELEASED_AT, uuid.uuid4(), **extra)
            with self.assertRaises(LabSchemaError):
                parse_snapshot_page(make_snapshot_payload(record="123", results=[item]), "123")

    def test_feed_change_parses_classification(self) -> None:
        change = make_feed_change(
            record="123",
            sequence=1,
            change_type="created",
            exam_name="Potássio",
            value_text="4.2",
            released_at=RELEASED_AT,
            exam_group="eletrolitos",
            exam_group_label="Eletrólitos",
            exam_group_order=2,
            exam_item_order=3,
        )
        feed = parse_feed_page(
            make_feed_payload(record="123", changes=[change], next_cursor="c1", has_more=False),
            "123",
        )
        self.assertEqual(feed.changes[0].result.exam_group, "eletrolitos")
        self.assertEqual(feed.changes[0].result.exam_item_order, 3)


class GroupingPersistenceTests(TestCase):
    doctor: EqmdCustomUser
    patient: Patient

    @classmethod
    def setUpTestData(cls) -> None:
        cls.doctor = make_user("grp-persist-doc")
        cls.patient = make_patient(cls.doctor)

    def _bootstrap_classified(
        self, rec: str
    ) -> tuple[SelectedPatientContext, datetime, uuid.UUID]:
        patient, _ = make_admitted_patient(
            self.doctor, record_number=f"00{rec}", admission_datetime=B0
        )
        rel_at, rid = B0 + timedelta(hours=2), uuid.uuid4()
        item = _classified_rev(
            rec,
            rel_at,
            rid,
            exam_group="bioquimica",
            exam_group_label="Bioquímica",
            exam_group_order=3,
            exam_item_order=1,
        )
        ctx = bootstrap_ready_context(patient, rec, B0, items=[item], changes_cursor="c0")
        return ctx, rel_at, rid

    def test_materialization_reexports_and_nullable_columns(self) -> None:
        self.assertIs(materialize_release, reexported_materialize)
        self.assertIs(materialize_release_with_stats, reexported_with_stats)
        self.assertIs(bootstrap_mutation_status, reexported_status)
        rev_fields = {f.name for f in LaboratoryResultRevision._meta.get_fields()}
        self.assertNotIn("exam_group", rev_fields)
        self.assertNotIn("exam_group_label", rev_fields)
        self.assertNotIn("exam_group_order", rev_fields)
        self.assertNotIn("exam_item_order", rev_fields)

    def test_persisted_on_result_and_nullable_when_absent(self) -> None:
        classified = make_items(
            1,
            "Hb",
            exam_group="hemograma",
            exam_group_label="Hemograma",
            exam_group_order=0,
            exam_item_order=1,
        )
        unclassified = make_items(1, "PCR")
        release = materialize_release(self.patient, RELEASED_AT, classified + unclassified)
        rows = {r.current_name: r for r in LaboratoryResult.objects.filter(release=release)}
        self.assertEqual(rows["Hb 0"].exam_group, "hemograma")
        self.assertEqual(rows["Hb 0"].exam_group_label, "Hemograma")
        self.assertEqual(rows["Hb 0"].exam_group_order, 0)
        self.assertEqual(rows["Hb 0"].exam_item_order, 1)
        self.assertIsNone(rows["PCR 0"].exam_group)
        self.assertIsNone(rows["PCR 0"].exam_group_order)

    def test_reclassification_redelivery_is_unchanged_without_rewrite(self) -> None:
        ctx, rel_at, rid = self._bootstrap_classified("701")
        change = make_feed_change(
            record="701",
            sequence=2,
            change_type="updated",
            exam_name="Glicose",
            value_text="95",
            released_at=rel_at,
            revision=1,
            result_id=rid,
            published_at=rel_at,
            exam_group="metabolico",
            exam_group_label="Metabólico",
            exam_group_order=1,
            exam_item_order=2,
        )
        feed = make_feed_payload(record="701", has_more=False, next_cursor="c1", changes=[change])
        client = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(lambda *_: json_response(feed))
        )
        self.assertEqual(sync_patient_context_incremental(client, ctx).status, "noop")
        row = LaboratoryResult.objects.get(external_result_id=rid)
        release = LaboratoryRelease.objects.get(results=row)
        self.assertIsNone(release.last_content_update_at)
        self.assertEqual((row.exam_group, row.exam_group_order), ("bioquimica", 3))

    def test_newer_revision_with_content_change_updates_classification(self) -> None:
        ctx, rel_at, rid = self._bootstrap_classified("702")
        change = make_feed_change(
            record="702",
            sequence=2,
            change_type="updated",
            exam_name="Glicose",
            value_text="110",
            released_at=rel_at,
            revision=2,
            result_id=rid,
            published_at=rel_at + timedelta(minutes=10),
            exam_group="metabolico",
            exam_group_label="Metabólico",
            exam_group_order=1,
            exam_item_order=2,
        )
        feed = make_feed_payload(record="702", has_more=False, next_cursor="c1", changes=[change])
        client = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(lambda *_: json_response(feed))
        )
        self.assertEqual(sync_patient_context_incremental(client, ctx).status, "updated")
        row = LaboratoryResult.objects.get(external_result_id=rid)
        release = LaboratoryRelease.objects.get(results=row)
        self.assertEqual(row.current_value, "110")
        self.assertEqual(
            (row.exam_group, row.exam_group_label, row.exam_group_order, row.exam_item_order),
            ("metabolico", "Metabólico", 1, 2),
        )
        self.assertIsNotNone(release.last_content_update_at)
