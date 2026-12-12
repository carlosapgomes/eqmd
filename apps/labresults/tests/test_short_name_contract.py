"""R1/R2: optional exam_short_name contract and projection-only persistence."""

import uuid
from datetime import UTC, datetime, timedelta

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
from apps.labresults.services.materialization import materialize_release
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


def _rev(
    record: str,
    released_at: datetime,
    rid: uuid.UUID,
    *,
    admission_id: uuid.UUID | None = None,
    exam_short_name: object = None,
) -> dict[str, object]:
    if exam_short_name is None:
        return make_revision_payload(
            record=record,
            exam_name="Hemoglobina",
            value_text="11,8",
            released_at=released_at,
            result_id=rid,
            admission_id=admission_id,
        )
    return make_revision_payload(
        record=record,
        exam_name="Hemoglobina",
        value_text="11,8",
        released_at=released_at,
        result_id=rid,
        admission_id=admission_id,
        exam_short_name=exam_short_name,
    )


class ShortNameContractTests(TestCase):
    def test_snapshot_parses_with_short_name(self) -> None:
        item = _rev("123", RELEASED_AT, uuid.uuid4(), exam_short_name="Hb")
        page = parse_snapshot_page(
            make_snapshot_payload(record="123", results=[item]), "123"
        )
        self.assertEqual(page.results[0].exam_short_name, "Hb")

    def test_snapshot_parses_without_short_name_as_none(self) -> None:
        item = _rev("123", RELEASED_AT, uuid.uuid4())
        page = parse_snapshot_page(
            make_snapshot_payload(record="123", results=[item]), "123"
        )
        self.assertIsNone(page.results[0].exam_short_name)

    def test_feed_parses_with_and_without_short_name(self) -> None:
        with_short = make_feed_change(
            record="123",
            sequence=1,
            change_type="created",
            exam_name="Hemoglobina",
            value_text="11,8",
            released_at=RELEASED_AT,
            exam_short_name="Hb",
        )
        without = make_feed_change(
            record="123",
            sequence=2,
            change_type="created",
            exam_name="PCR",
            value_text="3,2",
            released_at=RELEASED_AT,
        )
        feed = parse_feed_page(
            make_feed_payload(
                record="123",
                changes=[with_short, without],
                next_cursor="c1",
                has_more=False,
            ),
            "123",
        )
        self.assertEqual(feed.changes[0].result.exam_short_name, "Hb")
        self.assertIsNone(feed.changes[1].result.exam_short_name)

    def test_equality_ignores_short_name(self) -> None:
        rid, adm = uuid.uuid4(), uuid.uuid4()
        first = _rev("123", RELEASED_AT, rid, admission_id=adm, exam_short_name="Hb")
        second = _rev("123", RELEASED_AT, rid, admission_id=adm, exam_short_name="Hgb")
        p1 = parse_snapshot_page(
            make_snapshot_payload(record="123", results=[first]), "123"
        )
        p2 = parse_snapshot_page(
            make_snapshot_payload(record="123", results=[second]), "123"
        )
        self.assertEqual(p1.results[0], p2.results[0])

    def test_invalid_short_name_type_rejected(self) -> None:
        item = _rev("123", RELEASED_AT, uuid.uuid4(), exam_short_name=123)
        with self.assertRaises(LabSchemaError):
            parse_snapshot_page(
                make_snapshot_payload(record="123", results=[item]), "123"
            )


class ShortNamePersistenceTests(TestCase):
    doctor: EqmdCustomUser
    patient: Patient

    @classmethod
    def setUpTestData(cls) -> None:
        cls.doctor = make_user("short-persist-doc")
        cls.patient = make_patient(cls.doctor)

    def _bootstrap_short(
        self, rec: str
    ) -> tuple[SelectedPatientContext, datetime, uuid.UUID]:
        patient, _ = make_admitted_patient(
            self.doctor, record_number=f"00{rec}", admission_datetime=B0
        )
        rel_at, rid = B0 + timedelta(hours=2), uuid.uuid4()
        item = _rev(rec, rel_at, rid, exam_short_name="Hb")
        ctx = bootstrap_ready_context(
            patient, rec, B0, items=[item], changes_cursor="c0"
        )
        return ctx, rel_at, rid

    def test_stored_only_on_current_projection_not_revision(self) -> None:
        rev_fields = {f.name for f in LaboratoryResultRevision._meta.get_fields()}
        self.assertNotIn("exam_short_name", rev_fields)
        with_short = make_items(1, "Hemoglobina", exam_short_name="Hb")
        without = make_items(1, "PCR")
        release = materialize_release(self.patient, RELEASED_AT, with_short + without)
        rows = {
            r.current_name: r for r in LaboratoryResult.objects.filter(release=release)
        }
        self.assertEqual(rows["Hemoglobina 0"].exam_short_name, "Hb")
        self.assertIsNone(rows["PCR 0"].exam_short_name)

    def test_redelivery_with_different_short_name_is_noop_without_rewrite(self) -> None:
        ctx, rel_at, rid = self._bootstrap_short("801")
        self.assertEqual(
            LaboratoryResult.objects.get(external_result_id=rid).exam_short_name, "Hb"
        )
        change = make_feed_change(
            record="801",
            sequence=2,
            change_type="updated",
            exam_name="Hemoglobina",
            value_text="11,8",
            released_at=rel_at,
            revision=1,
            result_id=rid,
            published_at=rel_at,
            exam_short_name="Hgb",
        )
        feed = make_feed_payload(
            record="801", has_more=False, next_cursor="c1", changes=[change]
        )
        client = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(lambda *_: json_response(feed))
        )
        self.assertEqual(sync_patient_context_incremental(client, ctx).status, "noop")
        row = LaboratoryResult.objects.get(external_result_id=rid)
        release = LaboratoryRelease.objects.get(results=row)
        self.assertIsNone(release.last_content_update_at)
        self.assertEqual(row.exam_short_name, "Hb")

    def test_newer_revision_with_content_change_updates_short_name(self) -> None:
        ctx, rel_at, rid = self._bootstrap_short("802")
        change = make_feed_change(
            record="802",
            sequence=2,
            change_type="updated",
            exam_name="Hemoglobina",
            value_text="12,1",
            released_at=rel_at,
            revision=2,
            result_id=rid,
            published_at=rel_at + timedelta(minutes=10),
            exam_short_name="Hgb",
        )
        feed = make_feed_payload(
            record="802", has_more=False, next_cursor="c1", changes=[change]
        )
        client = HgproxyLaboratoryClient(
            CONFIG, transport=FakeHttpTransport(lambda *_: json_response(feed))
        )
        self.assertEqual(
            sync_patient_context_incremental(client, ctx).status, "updated"
        )
        row = LaboratoryResult.objects.get(external_result_id=rid)
        self.assertEqual(row.current_value, "12,1")
        self.assertEqual(row.exam_short_name, "Hgb")
