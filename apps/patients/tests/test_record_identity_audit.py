"""R2/R3: read-only retrospective audit command behaviour.

These are TransactionTestCase (not TestCase) tests: the command sets
REPEATABLE READ READ ONLY as the first statement of its transaction,
which is impossible inside TestCase's already-started outer transaction.
TransactionTestCase also gives the snapshot test a real second connection.
"""

import threading
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.db import close_old_connections
from django.test import TransactionTestCase

from apps.patients.models import Patient, PatientRecordNumber

from ..services.record_identity import audit as audit_module
from ..services.record_identity.audit import build_audit_report
from .test_patient_record_constraint_database import (
    _canonical_constraint_disabled,
    _create_doctor,
    _create_patient,
    _create_record,
)


def _run_command(*flags: str) -> tuple[str, int | None]:
    """Run the audit command, returning (output, SystemExit code or None)."""
    out = StringIO()
    try:
        call_command("audit_patient_record_numbers", *flags, stdout=out)
    except SystemExit as exc:
        return out.getvalue(), exc.code
    return out.getvalue(), None


def _set_cache(patient: Patient, value: str) -> None:
    Patient.all_objects.filter(pk=patient.pk).update(current_record_number=value)


def _snapshot():
    return {
        "patients": list(
            Patient.all_objects.order_by("pk").values(
                "pk", "name", "current_record_number", "is_deleted"
            )
        ),
        "records": list(
            PatientRecordNumber.objects.order_by("pk").values(
                "pk", "patient_id", "record_number", "is_current"
            )
        ),
    }


class AuditFindingTests(TransactionTestCase):
    """R2: collisions, retained rows, caches, and legacy inventories."""

    def setUp(self):
        self.user = _create_doctor()
        self.alice = _create_patient(self.user, name="Alice Synthetic")
        self.bob = _create_patient(self.user, name="Bob Synthetic")

    def test_different_owners_with_slash_zero_variants_collide(self):
        with _canonical_constraint_disabled():
            try:
                _create_record(self.alice, "0012345/6", self.user)
                _create_record(self.bob, "123456", self.user)
                report = build_audit_report()
                self.assertEqual(report.different_owner_group_count, 1)
                self.assertEqual(report.same_patient_group_count, 0)
                self.assertTrue(report.has_actionable_findings)
                _, code = _run_command()
                self.assertEqual(code, 1)
            finally:
                PatientRecordNumber.objects.all().delete()

    def test_same_patient_repeated_rows_are_distinguished_from_collision(self):
        with _canonical_constraint_disabled():
            try:
                _create_record(self.alice, "200001", self.user, is_current=True)
                _create_record(self.alice, "200-001", self.user, is_current=False)
                report = build_audit_report()
                self.assertEqual(report.same_patient_group_count, 1)
                self.assertEqual(report.different_owner_group_count, 0)
                self.assertTrue(report.has_actionable_findings)
            finally:
                PatientRecordNumber.objects.all().delete()

    def test_soft_deleted_owner_claim_is_still_audited(self):
        with _canonical_constraint_disabled():
            try:
                _create_record(self.alice, "300001", self.user)
                self.alice.delete(deleted_by=self.user, reason="audit fixture")
                _create_record(self.bob, "300-001", self.user)
                report = build_audit_report()
                self.assertEqual(report.different_owner_group_count, 1)
                self.assertTrue(report.has_actionable_findings)
            finally:
                PatientRecordNumber.objects.all().delete()

    def test_orphan_and_divergent_caches_are_inconsistencies(self):
        _set_cache(self.alice, "999001")
        _create_record(self.bob, "888002", self.user)
        _set_cache(self.bob, "888001")
        report = build_audit_report()
        self.assertEqual(report.orphan_cache_count, 1)
        self.assertEqual(report.divergent_cache_count, 1)
        self.assertTrue(report.has_actionable_findings)
        _, code = _run_command()
        self.assertEqual(code, 1)

    def test_matching_cache_is_not_an_inconsistency(self):
        _create_record(self.alice, "777001", self.user)
        _set_cache(self.alice, "777-001")
        report = build_audit_report()
        self.assertEqual(report.cache_inconsistency_count, 0)

    def test_all_zero_legacy_is_actionable_and_preserved(self):
        record = _create_record(self.alice, "0000", self.user)
        report = build_audit_report()
        self.assertEqual(report.all_zero_count, 1)
        self.assertTrue(report.has_actionable_findings)
        _, code = _run_command()
        self.assertEqual(code, 1)
        record.refresh_from_db()
        self.assertEqual(record.record_number, "0000")
        self.assertTrue(record.is_current)

    def test_slash_formatting_alone_is_informational_only(self):
        _create_record(self.alice, "123/456", self.user)
        _set_cache(self.alice, "123/456")
        report = build_audit_report()
        self.assertEqual(report.legacy_separator_count, 1)
        self.assertFalse(report.has_actionable_findings)
        _, code = _run_command()
        self.assertIsNone(code)

    def test_unexpected_format_is_actionable(self):
        _create_record(self.alice, "ABC-123", self.user)
        report = build_audit_report()
        self.assertEqual(report.unexpected_format_count, 1)
        self.assertTrue(report.has_actionable_findings)

    def test_internal_and_voided_rows_are_counted_separately_not_as_hospital(self):
        _create_record(self.alice, "TMP-ABC123", self.user, is_current=False)
        _create_record(self.alice, "DUP-0001", self.user, is_current=False)
        _create_record(self.alice, "123456::voided::plan:aaa", self.user, is_current=False)
        _create_record(self.bob, "123456::voided::plan:bbb", self.user, is_current=False)
        report = build_audit_report()
        self.assertEqual(report.temporary_count, 1)
        self.assertEqual(report.duplicate_count, 1)
        self.assertEqual(report.voided_count, 2)
        self.assertEqual(report.invalidated_count, 0)
        self.assertEqual(report.different_owner_group_count, 0)
        self.assertFalse(report.has_actionable_findings)

    def test_clean_database_exits_zero(self):
        _create_record(self.alice, "654321", self.user)
        _set_cache(self.alice, "654321")
        _, code = _run_command()
        self.assertIsNone(code)


class AuditPrivacyAndReadOnlyTests(TransactionTestCase):
    """R3: aggregate default output, private flags, and zero writes."""

    def setUp(self):
        self.user = _create_doctor()
        self.alice = _create_patient(self.user, name="Alice Private Synthetic")
        self.bob = _create_patient(self.user, name="Bob Private Synthetic")
        self._dirty_constraint = _canonical_constraint_disabled()
        self._dirty_constraint.__enter__()
        self.addCleanup(self._finish_dirty_fixture)
        _create_record(self.alice, "0012345/6", self.user)
        _create_record(self.bob, "123456", self.user)
        Patient.all_objects.filter(pk=self.alice.pk).update(
            fiscal_number="11144477735", healthcard_number="123456789012345"
        )

    def _finish_dirty_fixture(self) -> None:
        PatientRecordNumber.objects.all().delete()
        self._dirty_constraint.__exit__(None, None, None)

    def test_default_output_is_aggregate_only(self):
        output, code = _run_command()
        self.assertEqual(code, 1)
        for forbidden in (
            "Alice Private Synthetic",
            "Bob Private Synthetic",
            "0012345/6",
            "123456",
            str(self.alice.pk),
            str(self.bob.pk),
            "11144477735",
            "123456789012345",
        ):
            self.assertNotIn(forbidden, output)
        self.assertIn("collision", output.lower())

    def test_show_records_adds_records_without_names_or_tax_ids(self):
        output, _ = _run_command("--show-records")
        self.assertIn("123456", output)
        self.assertNotIn("Alice Private Synthetic", output)
        self.assertNotIn("11144477735", output)
        self.assertNotIn("123456789012345", output)

    def test_show_patients_implies_detail_and_never_shows_tax_ids(self):
        output, _ = _run_command("--show-patients")
        self.assertIn("Alice Private Synthetic", output)
        self.assertIn("123456", output)
        self.assertNotIn("11144477735", output)
        self.assertNotIn("123456789012345", output)

    def test_audit_mutates_no_tables(self):
        before = _snapshot()
        _run_command()
        self.assertEqual(_snapshot(), before)

    def test_audit_performs_no_http_calls(self):
        with (
            patch("urllib.request.urlopen") as urlopen,
            patch("http.client.HTTPConnection") as http_conn,
        ):
            _run_command()
        urlopen.assert_not_called()
        http_conn.assert_not_called()

    def test_finding_and_clean_exit_statuses_are_distinct(self):
        _, finding_code = _run_command()
        self.assertEqual(finding_code, 1)
        PatientRecordNumber.objects.all().delete()
        _, clean_code = _run_command()
        self.assertIsNone(clean_code)


def _commit_divergent_cache_from_second_connection(patient_pk) -> None:
    """Commit a divergent cache from a thread's own DB connection."""

    def _update() -> None:
        close_old_connections()
        try:
            Patient.all_objects.filter(pk=patient_pk).update(
                current_record_number="999999"
            )
        finally:
            close_old_connections()

    thread = threading.Thread(target=_update)
    thread.start()
    thread.join()


class AuditSnapshotConsistencyTests(TransactionTestCase):
    """R3: one consistent snapshot even if another connection commits."""

    def test_intervening_commit_after_first_query_is_not_in_report(self):
        user = _create_doctor(username="snapshotdoctor")
        alice = _create_patient(user, name="Snapshot Synthetic")
        _create_record(alice, "654321", user)
        _set_cache(alice, "654321")
        original_collision_groups = audit_module._collision_groups

        def commit_between_assignment_and_cache_queries(rows):
            _commit_divergent_cache_from_second_connection(alice.pk)
            return original_collision_groups(rows)

        with patch(
            "apps.patients.services.record_identity.audit._collision_groups",
            side_effect=commit_between_assignment_and_cache_queries,
        ):
            output, code = _run_command("--show-patients")

        # The intervening commit really persisted on its own connection.
        self.assertEqual(
            Patient.all_objects.get(pk=alice.pk).current_record_number, "999999"
        )
        # But the audit snapshot was taken before it, so the report is clean:
        # under READ COMMITTED the later cache query would see 999999 as a
        # divergent cache and exit 1.
        self.assertIsNone(code)
        self.assertIn("cache inconsistencies: 0", output)
        self.assertIn("actionable findings: none", output)
