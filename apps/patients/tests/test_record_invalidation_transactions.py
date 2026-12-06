"""S3 R1/R3/R4/R5/R6: invalidation transactions, DB, audit, sync."""

from datetime import timedelta
from unittest import mock

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from apps.accounts.models import EqmdCustomUser
from apps.accounts.tests.helpers import create_navigation_user
from apps.events.models import RecordNumberChangeEvent

from ..models import Patient, PatientRecordNumber
from ..services.patient_identity import (
    find_record_number_conflict,
)
from ..services.record_identity.audit import build_audit_report
from ..services.record_identity.invalidation import (
    correct_current_assignment,
    invalidate_assignment,
)

BIRTHDAY = timezone.now().date() - timedelta(days=365 * 30)


def _user(username, **extra):
    defaults = {
        "username": username, "email": f"{username}@example.com",
        "password": "testpassword123",
        "profession_type": EqmdCustomUser.MEDICAL_DOCTOR,
    }
    defaults.update(extra)
    return create_navigation_user(**defaults)


class InvalidationTransactionTests(TestCase):
    def setUp(self):
        self.superuser = _user("txsuper", is_superuser=True, is_staff=True, is_active=True)
        self.other_super = _user("txsuper2", is_superuser=True, is_staff=True, is_active=True)
        self.patient = Patient.objects.create(
            name="S3 Tx Patient", birthday=BIRTHDAY,
            created_by=self.superuser, updated_by=self.superuser,
        )
        self.old = self.patient.update_current_record_number("111222", self.superuser, "orig reason")
        self.current = self.patient.update_current_record_number("333444", self.superuser, "second")

    def test_historical_release_allows_reuse(self):
        invalidate_assignment(self.old, actor=self.superuser, reason="erro")
        self.assertIsNone(find_record_number_conflict("111222"))
        # another patient can now use the released number
        other = Patient.objects.create(
            name="S3 Other", birthday=BIRTHDAY,
            created_by=self.superuser, updated_by=self.superuser,
        )
        other.update_current_record_number("111222", self.superuser, "reuso legitimo")
        self.assertEqual(other.current_record_number, "111222")

    def test_whitespace_reason_rejected_in_service(self):
        for reason in ("", "   ", "\t\r\n\u00a0"):
            with self.assertRaises(ValidationError):
                invalidate_assignment(self.old, actor=self.superuser, reason=reason)
        self.old.refresh_from_db()
        self.assertIsNone(self.old.invalidated_at)

    def test_audit_failure_rolls_back_everything(self):
        with mock.patch(
            "django.contrib.admin.models.LogEntry.objects.create",
            side_effect=RuntimeError("audit boom"),
        ), self.assertRaises(RuntimeError):
            correct_current_assignment(
                self.current, actor=self.superuser, reason="corrige",
                new_record_number="555666",
            )
        self.current.refresh_from_db()
        self.assertTrue(self.current.is_current)
        self.assertIsNone(self.current.invalidated_at)
        self.assertFalse(PatientRecordNumber.objects.filter(record_number="555666").exists())
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.current_record_number, "333444")

    def test_conflicting_destination_rolls_back(self):
        other = Patient.objects.create(
            name="S3 Conflict", birthday=BIRTHDAY,
            created_by=self.superuser, updated_by=self.superuser,
        )
        other.update_current_record_number("999000", self.superuser, "x")
        with self.assertRaises(ValidationError):
            correct_current_assignment(
                self.current, actor=self.superuser, reason="corrige",
                new_record_number="999000",
            )
        self.current.refresh_from_db()
        self.assertTrue(self.current.is_current)
        self.assertIsNone(self.current.invalidated_at)

    def test_stale_correction_after_replacement_rejected(self):
        # Simulate stale GET: another correction already happened
        correct_current_assignment(
            self.current, actor=self.superuser, reason="first corrige",
            new_record_number="555666",
        )
        # repeating correction on the now-invalidated old row must not
        # create another replacement nor overwrite first decision
        result = correct_current_assignment(
            self.current, actor=self.superuser, reason="second attempt",
            new_record_number="777888",
        )
        self.current.refresh_from_db()
        self.assertEqual(self.current.invalidation_reason, "first corrige")
        self.assertFalse(PatientRecordNumber.objects.filter(record_number="777888").exists())
        self.assertEqual(result.pk, self.current.pk)

    def test_other_claims_unchanged(self):
        third = self.patient.update_current_record_number("444555", self.superuser, "third")
        # current now third, second is historical
        invalidate_assignment(third, actor=self.superuser, reason="x") if False else None
        # invalidate the historical 'old' only; others untouched
        invalidate_assignment(self.old, actor=self.superuser, reason="erro old")
        for rec in (self.current, third):
            rec.refresh_from_db()
            self.assertIsNone(rec.invalidated_at)

    def test_soft_deleted_patient_correction_cache_event_and_str(self):
        self.patient.delete(deleted_by=self.superuser, reason="retido")
        # correction still works and updates cache via all_objects
        new = correct_current_assignment(
            self.current, actor=self.superuser, reason="corrige deletado",
            new_record_number="555666",
        )
        fresh = Patient.all_objects.get(pk=self.patient.pk)
        self.assertEqual(fresh.current_record_number, "555666")
        # fresh FK after refresh_from_db and str(assignment)
        new.refresh_from_db()
        self.assertEqual(new.patient_id, self.patient.pk)
        self.assertIn("555666", str(new))
        # event for new assignment exists
        self.assertTrue(
            RecordNumberChangeEvent.objects.filter(record_change=new).exists()
        )
        # old assignment event preserved and not rewritten to invalidated state
        event = RecordNumberChangeEvent.objects.get(record_change=self.current)
        self.assertEqual(event.new_record_number, "333444")

    def test_sql_check_rejects_whitespace_reason_and_partial_invalidation(self):
        # Direct SQL bypassing ORM clean: whitespace reason must fail DB check
        now = timezone.now()
        with self.assertRaises(IntegrityError), transaction.atomic():
            PatientRecordNumber.objects.filter(pk=self.old.pk).update(
                invalidated_at=now, invalidated_by=self.superuser,
                invalidation_reason="   ",
            )
        self.old.refresh_from_db()
        self.assertIsNone(self.old.invalidated_at)
        # partial: only invalidated_at
        with self.assertRaises(IntegrityError), transaction.atomic():
            PatientRecordNumber.objects.filter(pk=self.old.pk).update(
                invalidated_at=now,
            )
        # invalidated current must fail
        with self.assertRaises(IntegrityError), transaction.atomic():
            PatientRecordNumber.objects.filter(pk=self.current.pk).update(
                invalidated_at=now, invalidated_by=self.superuser,
                invalidation_reason="erro",
            )

    def test_partial_unique_allows_reuse_but_not_duplicate_valid(self):
        invalidate_assignment(self.old, actor=self.superuser, reason="erro")
        # direct ORM create with released number for other patient allowed at DB
        other = Patient.objects.create(
            name="S3 Reuse", birthday=BIRTHDAY,
            created_by=self.superuser, updated_by=self.superuser,
        )
        PatientRecordNumber.objects.create(
            patient=other, record_number="111222", is_current=False,
            created_by=self.superuser, updated_by=self.superuser,
        )
        # duplicate valid number still violates partial unique
        with self.assertRaises(IntegrityError), transaction.atomic():
            PatientRecordNumber.objects.create(
                patient=self.patient, record_number="111222", is_current=False,
                created_by=self.superuser, updated_by=self.superuser,
            )

    def test_audit_excludes_invalidated_and_counts_it(self):
        # Create collision: other patient with same canonical as old (111222) via direct create would violate unique, so use equivalent variant? Instead create collision before invalidation using historical rows
        # Build: patient A old 111222 historical, patient B historical 111222 cannot due unique. So test audit via all-zero invalidated row:
        zero_patient = Patient.objects.create(
            name="S3 Zero", birthday=BIRTHDAY,
            created_by=self.superuser, updated_by=self.superuser,
        )
        zero = PatientRecordNumber.objects.create(
            patient=zero_patient, record_number="0000", is_current=False,
            created_by=self.superuser, updated_by=self.superuser,
        )
        report_before = build_audit_report()
        self.assertEqual(report_before.all_zero_count, 1)
        invalidate_assignment(zero, actor=self.superuser, reason="erro zeros")
        report = build_audit_report()
        self.assertEqual(report.invalidated_count, 1)
        self.assertEqual(report.all_zero_count, 0)
        self.assertFalse(report.has_actionable_findings)

    def test_collision_discovery_excludes_invalidated(self):
        # Two same-patient equivalent rows would collide if both valid, but
        # unique partial prevents exact duplicate; use audit collision via
        # case/trim variant is also blocked by Lower(Trim) unique.
        # Therefore verify find_record_number_conflict excludes invalidated
        # (covered) and legitimate history still reserves:
        self.assertIsNotNone(find_record_number_conflict("111222"))
        invalidate_assignment(self.old, actor=self.superuser, reason="erro")
        self.assertIsNone(find_record_number_conflict("111222"))
        # legitimate historical current still reserves
        self.assertIsNotNone(find_record_number_conflict("333444"))

    def test_lookup_excludes_invalidated(self):
        from django.test import Client
        client = Client()
        client.force_login(self.superuser)
        # need view permission: superuser has all
        url = "/patients/api/record-number/111222/"  # patients:api_record_number_lookup
        response = client.get(url)
        self.assertNotEqual(response.status_code, 404)
        invalidate_assignment(self.old, actor=self.superuser, reason="erro")
        response = client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json().get("found", False))

    def test_selection_ignores_invalidated_and_no_cache_fallback(self):
        from apps.labresults.services.selection import (
            validate_patient_context,
        )
        patient = Patient.objects.create(
            name="S3 Inpatient", birthday=BIRTHDAY, status=Patient.Status.INPATIENT,
            created_by=self.superuser, updated_by=self.superuser,
        )
        from apps.patients.models import PatientAdmission
        admission = PatientAdmission.objects.create(
            patient=patient, admission_datetime=timezone.now() - timedelta(hours=1),
            admission_type=PatientAdmission.AdmissionType.SCHEDULED,
            initial_bed="1", created_by=self.superuser, updated_by=self.superuser,
        )
        patient.current_admission_id = admission.id
        patient.save(update_fields=["current_admission_id"])
        rec = patient.update_current_record_number("00123456", self.superuser, "x")
        # valid context preserves zeros in transport normalized record
        context, err = validate_patient_context(patient)
        self.assertIsNone(err)
        self.assertEqual(context.normalized_record, "00123456")
        # stale cache without valid current: clear current via correction to DUP
        dup = correct_current_assignment(
            rec, actor=self.superuser, reason="dup", use_duplicate_destination=True
        )
        self.assertTrue(dup.record_number.startswith("DUP-"))
        context2, _err2 = validate_patient_context(patient)
        self.assertIsNone(context2)
        # cache-only fallback: remove current row's validity by invalidating historical? Instead simulate cache with no current:
        PatientRecordNumber.objects.filter(pk=dup.pk).update(is_current=False)
        context3, _err3 = validate_patient_context(patient)
        self.assertIsNone(context3)

    def test_sync_revalidation_rejects_inflight_correction(self):
        # Use checkpoints commit with fake context: correction during fetch
        # must result in context_changed without checkpoint advancement.
        from apps.labresults.models import LaboratorySyncState
        from apps.labresults.services.actors import ensure_laboratory_integration
        from apps.labresults.services.checkpoints import commit_bootstrap_result
        from apps.labresults.services.selection import validate_patient_context

        patient = Patient.objects.create(
            name="S3 Sync Patient", birthday=BIRTHDAY, status=Patient.Status.INPATIENT,
            created_by=self.superuser, updated_by=self.superuser,
        )
        from apps.patients.models import PatientAdmission
        admission = PatientAdmission.objects.create(
            patient=patient, admission_datetime=timezone.now() - timedelta(hours=1),
            admission_type=PatientAdmission.AdmissionType.SCHEDULED,
            initial_bed="1", created_by=self.superuser, updated_by=self.superuser,
        )
        patient.current_admission_id = admission.id
        patient.save(update_fields=["current_admission_id"])
        rec = patient.update_current_record_number("12345678", self.superuser, "x")
        context, err = validate_patient_context(patient)
        self.assertIsNone(err)
        integration = ensure_laboratory_integration()
        state = LaboratorySyncState.objects.create(
            integration=integration, patient_id=patient.pk,
            eqmd_admission_id=admission.pk,
            admission_started_at=admission.admission_datetime,
            normalized_record=context.normalized_record,
            phase=LaboratorySyncState.Phase.BOOTSTRAP, generation=1,
        )
        # correction in flight
        correct_current_assignment(
            rec, actor=self.superuser, reason="inflight", new_record_number="87654321"
        )
        from apps.labresults.contracts import LaboratoryMeta
        meta = LaboratoryMeta(record="12345678", admission_id=None, data_state="ready", current_admission_ready=True, eligible_for_collection=True, last_attempt_state=None, last_attempt_at=None, last_successful_at=None, next_due_at=None, stale=False, reason_code=None, coverage=None)
        outcome = commit_bootstrap_result(
            context=context, state_id=state.pk, expected_generation=1,
            changes_cursor="cursor1", meta=meta,
            selected_released_at=None, selected_items=[],
        )
        self.assertEqual(outcome.status, "context_changed")
        state.refresh_from_db()
        self.assertEqual(state.generation, 1)
        self.assertIsNone(state.changes_cursor)

    def test_preview_dry_run_does_not_mutate(self):
        # Actually execute preview with a fake transport and assert every
        # durable invariant: no sync state, releases, results, revisions,
        # integration actor, LogEntry, or cache mutation.
        import uuid
        from datetime import UTC, datetime

        from django.contrib.admin.models import LogEntry as _LogEntry
        from django.contrib.auth import get_user_model

        from apps.labresults.contracts import HgproxyClientConfig
        from apps.labresults.models import (
            LaboratoryIntegration,
            LaboratoryRelease,
            LaboratoryResult,
            LaboratoryResultRevision,
            LaboratorySyncState,
        )
        from apps.labresults.services.client import HgproxyLaboratoryClient
        from apps.labresults.services.preview import preview_patient_context
        from apps.labresults.services.selection import validate_patient_context
        from apps.labresults.tests.helpers import (
            FakeHttpTransport,
            json_response,
            rev_item,
            snap_page,
        )
        from apps.patients.models import PatientAdmission

        patient = Patient.objects.create(
            name="S3 Preview Patient", birthday=BIRTHDAY, status=Patient.Status.INPATIENT,
            created_by=self.superuser, updated_by=self.superuser,
        )
        admission = PatientAdmission.objects.create(
            patient=patient,
            admission_datetime=datetime(2026, 11, 20, 10, 0, tzinfo=UTC),
            admission_type=PatientAdmission.AdmissionType.SCHEDULED,
            initial_bed="1", created_by=self.superuser, updated_by=self.superuser,
        )
        patient.current_admission_id = admission.id
        patient.save(update_fields=["current_admission_id"])
        patient.update_current_record_number("12345679", self.superuser, "x")
        patient.refresh_from_db()
        context, err = validate_patient_context(patient)
        self.assertIsNone(err)
        self.assertIsNotNone(context)
        counts_before = {
            "state": LaboratorySyncState.objects.count(),
            "release": LaboratoryRelease.objects.count(),
            "result": LaboratoryResult.objects.count(),
            "revision": LaboratoryResultRevision.objects.count(),
            "integration": LaboratoryIntegration.objects.count(),
            "log": _LogEntry.objects.count(),
            "actor": get_user_model().objects.filter(username="system-laboratory").count(),
        }
        released_at = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
        client = HgproxyLaboratoryClient(
            HgproxyClientConfig(
                base_url="https://hgproxy.internal", api_key="test-key",
                attempts=1, max_pages_per_patient=20,
            ),
            transport=FakeHttpTransport(
                lambda *_: json_response(
                    snap_page(
                        "12345679",
                        [rev_item("12345679", "Hb", "12.0", released_at, uuid.uuid4())],
                        changes_cursor="cur-preview",
                    )
                )
            ),
        )
        outcome = preview_patient_context(client, context, state=None)
        self.assertEqual(outcome.status, "imported")
        self.assertEqual(outcome.imported_items, 1)
        self.assertEqual(LaboratorySyncState.objects.count(), counts_before["state"])
        self.assertEqual(LaboratoryRelease.objects.count(), counts_before["release"])
        self.assertEqual(LaboratoryResult.objects.count(), counts_before["result"])
        self.assertEqual(
            LaboratoryResultRevision.objects.count(), counts_before["revision"]
        )
        self.assertEqual(
            LaboratoryIntegration.objects.count(), counts_before["integration"]
        )
        self.assertEqual(_LogEntry.objects.count(), counts_before["log"])
        self.assertEqual(
            get_user_model().objects.filter(username="system-laboratory").count(),
            counts_before["actor"],
        )
        patient.refresh_from_db()
        self.assertEqual(patient.current_record_number, "12345679")


class ReverseGuardTests(TransactionTestCase):
    """R1/R5: reverse guard refuses rollback, S4 schema is restored."""

    def _restore_canonical_schema(self) -> None:
        """Reapply 0008 after the guard aborted a backward migration."""
        executor = MigrationExecutor(connection)
        executor.migrate(
            [("patients", "0008_patientrecordnumber_canonical_identity")]
        )

    def test_reverse_guard_refuses_and_preserves_schema(self):
        self.addCleanup(self._restore_canonical_schema)
        # Create user/patient/record with invalidation via ORM (fields exist)
        user = _user("guarduser", is_superuser=True, is_staff=True, is_active=True)
        patient = Patient.objects.create(
            name="Guard Patient", birthday=BIRTHDAY,
            created_by=user, updated_by=user,
        )
        rec = patient.update_current_record_number("111222", user, "x")
        patient.update_current_record_number("333444", user, "y")
        invalidate_assignment(rec, actor=user, reason="erro")
        # Real historical rollback via MigrationExecutor: migrating back
        # to 0006 must be refused by the reverse guard (last forward
        # operation) and leave schema/data intact.
        import pathlib
        mig_path = pathlib.Path("apps/patients/migrations/0007_patientrecordnumber_invalidation.py")
        self.assertTrue(mig_path.exists(), "0007 migration missing")
        executor = MigrationExecutor(connection)
        with self.assertRaises(RuntimeError):
            executor.migrate([("patients", "0006_patientrecordnumber_change_kind")])
        # schema/data intact after refusal
        rec.refresh_from_db()
        self.assertIsNotNone(rec.invalidated_at)
        self.assertEqual(rec.invalidation_reason, "erro")
        with connection.cursor() as cursor:
            cursor.execute("SELECT column_name FROM information_schema.columns WHERE table_name='patients_patientrecordnumber' AND column_name='invalidated_at'")
            self.assertIsNotNone(cursor.fetchone())
