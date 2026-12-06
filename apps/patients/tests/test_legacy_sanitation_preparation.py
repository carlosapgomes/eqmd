"""Synthetic preparation only: historical integration audit and generated TMP."""

from unittest.mock import patch

from django.contrib.admin.models import LogEntry
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client, TestCase, TransactionTestCase
from django.utils import timezone

from apps.events.models import RecordNumberChangeEvent
from apps.patients.models import Patient, PatientRecordNumber
from apps.patients.services.patient_identity import find_record_number_conflict
from apps.patients.services.record_identity.audit import build_audit_report
from apps.patients.services.record_identity.invalidation import (
    correct_current_assignment,
)

from .test_patient_record_constraint_database import (
    _canonical_constraint_disabled,
    _create_doctor,
    _create_patient,
    _create_record,
)
from .test_record_admin_invalidation import _user
from .test_record_identity_audit import _run_command, _set_cache, _snapshot

FIREBASE_KEY = "-AbCdEfGhIjKlMnOpQrs"
IMPORT_REASON = "Firebase key (old registration number)"
TMP_PATTERN = r"^TMP-[0-9A-F]{8}$"


class FirebaseAuditPreparationTests(TransactionTestCase):
    def setUp(self):
        self.actor = _create_doctor("prepaudit")
        self.patient = _create_patient(self.actor, name="Preparation Synthetic")
        _create_record(self.patient, "456789", self.actor)
        _set_cache(self.patient, "456789")

    def _reference(self, value=FIREBASE_KEY, reason=IMPORT_REASON, current=False):
        return PatientRecordNumber.objects.create(
            patient=self.patient, record_number=value, is_current=current,
            change_reason=reason, created_by=self.actor, updated_by=self.actor,
        )

    def test_known_historical_reference_is_informational_and_reserved(self):
        row = self._reference()
        report = build_audit_report()
        self.assertEqual(getattr(report, "legacy_integration_count", 0), 1)
        self.assertEqual(report.legacy_count, 1)
        self.assertEqual(report.unexpected_format_count, 0)
        self.assertFalse(report.has_actionable_findings)
        self.assertEqual(find_record_number_conflict(FIREBASE_KEY).pk, row.pk)
        row.refresh_from_db()
        self.assertEqual(row.record_number, FIREBASE_KEY)
        self.assertIsNone(row.invalidated_at)

    def test_both_existing_import_provenances_are_recognized(self):
        self._reference()
        self._reference(
            value=FIREBASE_KEY[:-1] + "0",
            reason="Importação inicial - chave do sistema antigo",
        )
        report = build_audit_report()
        self.assertEqual(getattr(report, "legacy_integration_count", 0), 2)
        self.assertEqual(report.unexpected_format_count, 0)

    def test_unknown_provenance_stays_actionable(self):
        self._reference(reason="unknown source")
        report = build_audit_report()
        self.assertEqual(getattr(report, "legacy_integration_count", 0), 0)
        self.assertEqual(report.unexpected_format_count, 1)
        self.assertTrue(report.has_actionable_findings)

    def test_invalid_shape_with_known_reason_stays_actionable(self):
        values = (FIREBASE_KEY + "x", FIREBASE_KEY[:-1],
                  "_" + FIREBASE_KEY[1:], FIREBASE_KEY[:-1] + "é")
        for value in values:
            self._reference(value=value)
        report = build_audit_report()
        self.assertEqual(report.unexpected_format_count, len(values))
        self.assertEqual(getattr(report, "legacy_integration_count", 0), 0)

    def test_current_integration_shaped_value_stays_actionable(self):
        self._reference(current=True)
        _set_cache(self.patient, FIREBASE_KEY)
        report = build_audit_report()
        self.assertEqual(getattr(report, "legacy_integration_count", 0), 0)
        self.assertEqual(report.unexpected_format_count, 1)

    def test_explicit_external_whitespace_is_preserved(self):
        value = "\t" + FIREBASE_KEY + "\u00a0"
        row = self._reference(value=value)
        self.assertEqual(getattr(build_audit_report(), "legacy_integration_count", 0), 1)
        row.refresh_from_db()
        self.assertEqual(row.record_number, value)

    def test_invalidated_reference_is_only_in_invalidation_inventory(self):
        row = self._reference()
        PatientRecordNumber.objects.filter(pk=row.pk).update(
            invalidated_at=timezone.now(), invalidated_by=self.actor,
            invalidation_reason="synthetic invalidation",
        )
        report = build_audit_report()
        self.assertEqual(report.invalidated_count, 1)
        self.assertEqual(getattr(report, "legacy_integration_count", 0), 0)
        self.assertEqual(report.unexpected_format_count, 0)

    def test_informational_reference_does_not_hide_unknown_or_cache_findings(self):
        self._reference()
        self._reference(value="UNKNOWN-123", reason="unknown")
        _set_cache(self.patient, "999888")
        report = build_audit_report()
        self.assertEqual(getattr(report, "legacy_integration_count", 0), 1)
        self.assertEqual(report.unexpected_format_count, 1)
        self.assertEqual(report.divergent_cache_count, 1)
        _, code = _run_command()
        self.assertEqual(code, 1)

    def test_informational_reference_does_not_hide_hospital_collisions(self):
        self._reference()
        other = _create_patient(self.actor, name="Other Synthetic")
        with _canonical_constraint_disabled("45678/9"):
            _create_record(other, "45678/9", self.actor)
            report = build_audit_report()
            self.assertEqual(report.different_owner_group_count, 1)
            self.assertEqual(getattr(report, "legacy_integration_count", 0), 1)
            self.assertTrue(report.has_actionable_findings)

    def test_clean_command_is_private_read_only_and_reports_inventory(self):
        self._reference()
        before = _snapshot()
        with patch("urllib.request.urlopen") as urlopen:
            output, code = _run_command()
        self.assertIsNone(code)
        self.assertIn("legacy integration references (informational): 1", output)
        for forbidden in (FIREBASE_KEY, self.patient.name, str(self.patient.pk)):
            self.assertNotIn(forbidden, output)
        self.assertEqual(_snapshot(), before)
        urlopen.assert_not_called()


class TemporaryCorrectionPreparationTests(TestCase):
    def setUp(self):
        self.owner = _user("prepowner", is_superuser=True, is_staff=True)
        self.staff = _user("prepstaff", is_staff=True)
        self.patient = _create_patient(self.owner, name="Temporary Synthetic")
        self.old = _create_record(self.patient, "000000", self.owner)
        _set_cache(self.patient, "000000")
        self.url = f"/admin/patients/patientrecordnumber/{self.old.pk}/correct/"
        self.client.force_login(self.owner)

    def _correct(self, **kwargs):
        return correct_current_assignment(
            self.old, actor=self.owner, reason="legacy temporary",
            replacement_type="temporary", **kwargs,
        )

    def test_service_generates_tmp_and_preserves_original_history(self):
        old_event = RecordNumberChangeEvent.objects.get(record_change=self.old)
        old_event_value = old_event.new_record_number
        new = self._correct(new_record_number="TMP-ATTACKER")
        self.assertRegex(new.record_number, TMP_PATTERN)
        self.assertNotEqual(new.record_number, "TMP-ATTACKER")
        self.assertTrue(new.is_current)
        self.assertEqual(new.change_kind, "error_correction")
        self.assertEqual(new.previous_record_number, "000000")
        self.old.refresh_from_db()
        self.assertEqual(self.old.record_number, "000000")
        self.assertFalse(self.old.is_current)
        self.assertEqual(self.old.invalidated_by_id, self.owner.pk)
        self.assertEqual(self.old.invalidation_reason, "legacy temporary")
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.current_record_number, new.record_number)
        self.assertTrue(self.patient.is_temporary_record)
        old_event.refresh_from_db()
        self.assertEqual(old_event.new_record_number, old_event_value)
        self.assertTrue(LogEntry.objects.filter(object_id=str(self.old.pk)).exists())
        self.assertIsNone(find_record_number_conflict("000000"))
        report = build_audit_report()
        self.assertEqual(report.temporary_count, 1)
        self.assertEqual(report.all_zero_count, 0)
        self.assertEqual(report.cache_inconsistency_count, 0)

    def test_generator_retries_an_already_reserved_tmp(self):
        other = _create_patient(self.owner, name="Other Temporary Synthetic")
        _create_record(other, "TMP-ABCDEF12", self.owner)
        with patch(
            "apps.patients.services.temporary_record._new_candidate",
            side_effect=["TMP-ABCDEF12", "TMP-ABCDEF34"],
        ):
            new = self._correct()
        self.assertEqual(new.record_number, "TMP-ABCDEF34")

    def test_generator_failure_does_not_invalidate_current_assignment(self):
        with (
            patch("apps.patients.services.temporary_record.generate_temporary_record_number",
                  side_effect=RuntimeError("generator unavailable")),
            self.assertRaisesMessage(RuntimeError, "generator unavailable"),
        ):
            self._correct()
        self.old.refresh_from_db()
        self.patient.refresh_from_db()
        self.assertTrue(self.old.is_current)
        self.assertIsNone(self.old.invalidated_at)
        self.assertEqual(self.patient.current_record_number, "000000")

    def test_browser_form_exposes_explicit_generated_tmp_choice(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'value="temporary"')
        self.assertContains(response, "TMP-")
        self.old.refresh_from_db()
        self.assertIsNone(self.old.invalidated_at)

    def test_admin_post_generates_tmp_and_redirects_to_patient_scope(self):
        response = self.client.post(self.url, {
            "replacement_type": "temporary", "invalidation_reason": "legacy temporary",
            "new_record_number": "TMP-ATTACKER",
        })
        self.assertEqual(response.status_code, 302)
        self.assertIn(f"patient__id__exact={self.patient.pk}", response.url)
        self.patient.refresh_from_db()
        self.assertRegex(self.patient.current_record_number, TMP_PATTERN)
        self.old.refresh_from_db()
        self.assertIsNotNone(self.old.invalidated_at)

    def test_staff_cannot_choose_temporary_destination(self):
        self.client.force_login(self.staff)
        response = self.client.post(self.url, {
            "replacement_type": "temporary", "invalidation_reason": "x",
        })
        self.assertEqual(response.status_code, 403)
        self.old.refresh_from_db()
        self.assertTrue(self.old.is_current)
        self.assertIsNone(self.old.invalidated_at)

    def test_inactive_superuser_cannot_use_service(self):
        self.owner.is_active = False
        with self.assertRaises(PermissionDenied):
            self._correct()
        self.old.refresh_from_db()
        self.assertIsNone(self.old.invalidated_at)

    def test_csrf_is_required_for_temporary_correction(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        response = client.post(self.url, {
            "replacement_type": "temporary", "invalidation_reason": "x",
        })
        self.assertEqual(response.status_code, 403)

    def test_blank_reason_and_unknown_mode_do_not_write(self):
        for mode, reason in (("temporary", " \t\u00a0"), ("unknown", "x")):
            response = self.client.post(self.url, {
                "replacement_type": mode, "invalidation_reason": reason,
            })
            self.assertEqual(response.status_code, 400)
            self.old.refresh_from_db()
            self.assertTrue(self.old.is_current)
            self.assertIsNone(self.old.invalidated_at)

    def test_conflicting_legacy_flag_and_mode_are_rejected(self):
        with self.assertRaises(ValidationError):
            self._correct(use_duplicate_destination=True)
        self.old.refresh_from_db()
        self.assertIsNone(self.old.invalidated_at)

    def test_audit_failure_rolls_back_tmp_old_row_and_cache(self):
        before = PatientRecordNumber.objects.count()
        with (
            patch("django.contrib.admin.models.LogEntry.objects.create",
                  side_effect=RuntimeError("audit unavailable")),
            self.assertRaisesMessage(RuntimeError, "audit unavailable"),
        ):
            self._correct()
        self.assertEqual(PatientRecordNumber.objects.count(), before)
        self.old.refresh_from_db()
        self.patient.refresh_from_db()
        self.assertTrue(self.old.is_current)
        self.assertIsNone(self.old.invalidated_at)
        self.assertEqual(self.patient.current_record_number, "000000")

    def test_repeat_keeps_first_decision_and_creates_no_second_tmp(self):
        new = self._correct()
        first_at = PatientRecordNumber.objects.get(pk=self.old.pk).invalidated_at
        again = self._correct()
        self.assertEqual(again.pk, self.old.pk)
        self.assertEqual(PatientRecordNumber.objects.filter(is_current=True).count(), 1)
        self.old.refresh_from_db()
        self.patient.refresh_from_db()
        self.assertEqual(self.old.invalidated_at, first_at)
        self.assertEqual(self.patient.current_record_number, new.record_number)

    def test_soft_deleted_owner_is_not_restored_and_cache_matches_tmp(self):
        self.patient.delete(deleted_by=self.owner, reason="synthetic retention")
        new = self._correct()
        patient = Patient.all_objects.get(pk=self.patient.pk)
        self.assertTrue(patient.is_deleted)
        self.assertEqual(patient.current_record_number, new.record_number)

    def test_manual_tmp_stays_forbidden_without_explicit_generated_choice(self):
        with self.assertRaises(ValidationError):
            correct_current_assignment(
                self.old, actor=self.owner, reason="not an internal choice",
                new_record_number="TMP-ABCDEF12",
            )
        self.old.refresh_from_db()
        self.assertIsNone(self.old.invalidated_at)
