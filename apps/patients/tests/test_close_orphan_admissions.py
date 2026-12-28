from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.tests.helpers import create_navigation_user
from apps.events.models import DischargeEvent, StatusChangeEvent
from apps.patients.management.commands import (
    close_orphan_admissions as close_orphan_cmd,
)

from ..models import Patient, PatientAdmission, Ward

User = get_user_model()


class CloseOrphanAdmissionsCommandTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.doctor = create_navigation_user(
            username="doctor_setup",
            email="doctor_setup@example.com",
            password="testpassword123",
            profession_type=User.MEDICAL_DOCTOR,
        )
        cls.actor = create_navigation_user(
            username="remediation_actor",
            email="actor@example.com",
            password="testpassword123",
            profession_type=User.MEDICAL_DOCTOR,
        )
        cls.ward = Ward.objects.create(
            name="Enfermaria Geral",
            abbreviation="EG",
            created_by=cls.doctor,
            updated_by=cls.doctor,
        )

    def _create_patient_with_active_admission(
        self,
        *,
        name: str,
        target_status: int,
        admission_datetime=None,
        initial_bed: str = "L01",
        final_bed: str = "",
        keep_location_on_patient: bool = True,
        clear_current_admission_id: bool = False,
    ) -> tuple[Patient, PatientAdmission]:
        now = timezone.now()
        admission_dt = admission_datetime or (now - timedelta(days=3))
        patient = Patient.objects.create(
            name=name,
            birthday=(now - timedelta(days=365 * 40)).date(),
            status=Patient.Status.OUTPATIENT,
            created_by=self.doctor,
            updated_by=self.doctor,
        )
        admission = PatientAdmission.objects.create(
            patient=patient,
            admission_datetime=admission_dt,
            admission_type=PatientAdmission.AdmissionType.EMERGENCY,
            initial_bed=initial_bed,
            final_bed=final_bed,
            ward=self.ward,
            created_by=self.doctor,
            updated_by=self.doctor,
        )
        updates = {"status": target_status}
        if not keep_location_on_patient:
            updates["bed"] = ""
            updates["ward"] = None
        if clear_current_admission_id:
            updates["current_admission_id"] = None
        Patient.objects.filter(pk=patient.pk).update(**updates)
        patient.refresh_from_db()
        admission.refresh_from_db()
        return patient, admission

    def test_dry_run_default_reports_counts_without_mutating_database(self):
        outpatient, out_adm = self._create_patient_with_active_admission(
            name="Orphan Outpatient",
            target_status=Patient.Status.OUTPATIENT,
        )
        deceased, dec_adm = self._create_patient_with_active_admission(
            name="Orphan Deceased",
            target_status=Patient.Status.DECEASED,
        )
        inpatient, inp_adm = self._create_patient_with_active_admission(
            name="Active Inpatient",
            target_status=Patient.Status.INPATIENT,
        )
        soft_deleted, deleted_adm = self._create_patient_with_active_admission(
            name="Soft Deleted Orphan",
            target_status=Patient.Status.OUTPATIENT,
        )
        Patient.all_objects.filter(pk=soft_deleted.pk).update(
            is_deleted=True,
            deleted_at=timezone.now(),
            deleted_by=self.doctor,
        )

        out = StringIO()
        call_command("close_orphan_admissions", stdout=out)
        output = out.getvalue()

        self.assertIn("OUTPATIENT: 1", output)
        self.assertIn("DECEASED: 1", output)
        self.assertIn(str(out_adm.pk), output)
        self.assertIn(str(dec_adm.pk), output)
        self.assertNotIn(str(inp_adm.pk), output)
        self.assertNotIn(str(deleted_adm.pk), output)

        out_adm.refresh_from_db()
        dec_adm.refresh_from_db()
        inp_adm.refresh_from_db()
        deleted_adm.refresh_from_db()
        self.assertTrue(out_adm.is_active)
        self.assertTrue(dec_adm.is_active)
        self.assertTrue(inp_adm.is_active)
        self.assertTrue(deleted_adm.is_active)
        self.assertIsNone(out_adm.discharge_datetime)
        self.assertIsNone(dec_adm.discharge_datetime)
        self.assertIsNone(out_adm.discharged_by)
        self.assertIsNone(dec_adm.discharged_by)
        self.assertEqual(DischargeEvent.objects.count(), 0)
        self.assertEqual(StatusChangeEvent.objects.count(), 0)

        outpatient.refresh_from_db()
        deceased.refresh_from_db()
        inpatient.refresh_from_db()
        self.assertEqual(outpatient.status, Patient.Status.OUTPATIENT)
        self.assertEqual(deceased.status, Patient.Status.DECEASED)
        self.assertEqual(inpatient.status, Patient.Status.INPATIENT)

    def test_apply_without_actor_raises_command_error_without_writes(self):
        _, adm = self._create_patient_with_active_admission(
            name="Orphan Missing Actor",
            target_status=Patient.Status.OUTPATIENT,
        )

        with self.assertRaises(CommandError):
            call_command("close_orphan_admissions", "--apply")

        adm.refresh_from_db()
        self.assertTrue(adm.is_active)
        self.assertEqual(DischargeEvent.objects.count(), 0)

    def test_apply_with_blank_actor_raises_command_error_without_writes(self):
        _, adm = self._create_patient_with_active_admission(
            name="Orphan Blank Actor",
            target_status=Patient.Status.DECEASED,
        )

        with self.assertRaises(CommandError):
            call_command("close_orphan_admissions", "--apply", "--actor", "   ")

        adm.refresh_from_db()
        self.assertTrue(adm.is_active)
        self.assertEqual(DischargeEvent.objects.count(), 0)

    def test_apply_with_nonexistent_actor_raises_command_error_without_writes(self):
        _, adm = self._create_patient_with_active_admission(
            name="Orphan Unknown Actor",
            target_status=Patient.Status.DECEASED,
        )

        with self.assertRaises(CommandError):
            call_command(
                "close_orphan_admissions", "--apply", "--actor", "no_such_user"
            )

        adm.refresh_from_db()
        self.assertTrue(adm.is_active)
        self.assertEqual(DischargeEvent.objects.count(), 0)

    def test_apply_closes_deceased_and_outpatient_using_latest_status_change_event(
        self,
    ):
        now = timezone.now()
        dec_adm_dt = now - timedelta(days=5)
        dec_event_dt = now - timedelta(days=2)
        deceased, dec_adm = self._create_patient_with_active_admission(
            name="Deceased With Event",
            target_status=Patient.Status.DECEASED,
            admission_datetime=dec_adm_dt,
            initial_bed="UTI-1",
            final_bed="UTI-2",
            keep_location_on_patient=True,
        )
        StatusChangeEvent.objects.create(
            patient=deceased,
            event_datetime=dec_event_dt,
            description="Status: Internado -> Óbito",
            created_by=self.doctor,
            updated_by=self.doctor,
            previous_status=Patient.Status.INPATIENT,
            new_status=Patient.Status.DECEASED,
        )

        out_adm_dt = now - timedelta(days=6)
        out_older_event_dt = now - timedelta(days=3)
        out_latest_event_dt = now - timedelta(days=1)
        outpatient, out_adm = self._create_patient_with_active_admission(
            name="Outpatient With Events",
            target_status=Patient.Status.OUTPATIENT,
            admission_datetime=out_adm_dt,
            initial_bed="ENF-4",
            keep_location_on_patient=False,
            clear_current_admission_id=True,
        )
        StatusChangeEvent.objects.create(
            patient=outpatient,
            event_datetime=out_older_event_dt,
            description="Earlier outpatient event",
            created_by=self.doctor,
            updated_by=self.doctor,
            previous_status=Patient.Status.INPATIENT,
            new_status=Patient.Status.OUTPATIENT,
        )
        StatusChangeEvent.objects.create(
            patient=outpatient,
            event_datetime=out_latest_event_dt,
            description="Latest outpatient event",
            created_by=self.doctor,
            updated_by=self.doctor,
            previous_status=Patient.Status.INPATIENT,
            new_status=Patient.Status.OUTPATIENT,
        )

        out = StringIO()
        call_command(
            "close_orphan_admissions",
            "--apply",
            "--actor",
            self.actor.username,
            stdout=out,
        )

        dec_adm.refresh_from_db()
        deceased.refresh_from_db()
        self.assertFalse(dec_adm.is_active)
        self.assertEqual(dec_adm.discharge_type, PatientAdmission.DischargeType.DEATH)
        self.assertEqual(dec_adm.discharge_datetime, dec_event_dt)
        self.assertGreaterEqual(dec_adm.discharge_datetime, dec_adm.admission_datetime)
        self.assertEqual(dec_adm.discharged_by, self.actor)
        self.assertEqual(dec_adm.final_bed, "UTI-2")
        self.assertEqual(deceased.status, Patient.Status.DECEASED)
        self.assertEqual(deceased.bed, "")
        self.assertIsNone(deceased.ward)
        self.assertIsNone(deceased.current_admission_id)

        out_adm.refresh_from_db()
        outpatient.refresh_from_db()
        self.assertFalse(out_adm.is_active)
        self.assertEqual(
            out_adm.discharge_type, PatientAdmission.DischargeType.ADMINISTRATIVE
        )
        self.assertEqual(out_adm.discharge_datetime, out_latest_event_dt)
        self.assertGreaterEqual(out_adm.discharge_datetime, out_adm.admission_datetime)
        self.assertEqual(out_adm.discharged_by, self.actor)
        self.assertEqual(out_adm.final_bed, "ENF-4")
        self.assertEqual(outpatient.status, Patient.Status.OUTPATIENT)
        self.assertEqual(outpatient.bed, "")
        self.assertIsNone(outpatient.ward)
        self.assertIsNone(outpatient.current_admission_id)

        dec_discharge_event = DischargeEvent.objects.get(admission=dec_adm)
        self.assertEqual(dec_discharge_event.created_by, self.actor)
        self.assertEqual(dec_discharge_event.event_datetime, dec_event_dt)
        out_discharge_event = DischargeEvent.objects.get(admission=out_adm)
        self.assertEqual(out_discharge_event.created_by, self.actor)
        self.assertEqual(out_discharge_event.event_datetime, out_latest_event_dt)

    def test_apply_ignores_pre_admission_event_and_falls_back_to_max_updated_or_admission(
        self,
    ):
        now = timezone.now()
        # Case 1: pre-admission StatusChangeEvent exists, patient.updated_at > admission_datetime
        adm_dt_1 = now - timedelta(days=4)
        updated_at_1 = now - timedelta(days=1)
        p1, adm1 = self._create_patient_with_active_admission(
            name="Pre-Admission Event Only",
            target_status=Patient.Status.OUTPATIENT,
            admission_datetime=adm_dt_1,
        )
        StatusChangeEvent.objects.create(
            patient=p1,
            event_datetime=adm_dt_1 - timedelta(days=2),
            description="Old pre-admission status change",
            created_by=self.doctor,
            updated_by=self.doctor,
            previous_status=Patient.Status.INPATIENT,
            new_status=Patient.Status.OUTPATIENT,
        )
        Patient.objects.filter(pk=p1.pk).update(updated_at=updated_at_1)

        # Case 2: no matching StatusChangeEvent and patient.updated_at < admission_datetime
        adm_dt_2 = now - timedelta(days=2)
        updated_at_2 = now - timedelta(days=5)
        p2, adm2 = self._create_patient_with_active_admission(
            name="Older UpdatedAt Fallback",
            target_status=Patient.Status.DECEASED,
            admission_datetime=adm_dt_2,
        )
        Patient.objects.filter(pk=p2.pk).update(updated_at=updated_at_2)

        call_command(
            "close_orphan_admissions",
            "--apply",
            "--actor",
            self.actor.username,
            stdout=StringIO(),
        )

        adm1.refresh_from_db()
        p1.refresh_from_db()
        self.assertFalse(adm1.is_active)
        self.assertEqual(adm1.discharge_datetime, updated_at_1)
        self.assertGreaterEqual(adm1.discharge_datetime, adm1.admission_datetime)
        self.assertEqual(p1.status, Patient.Status.OUTPATIENT)

        adm2.refresh_from_db()
        p2.refresh_from_db()
        self.assertFalse(adm2.is_active)
        self.assertEqual(adm2.discharge_datetime, adm_dt_2)
        self.assertGreaterEqual(adm2.discharge_datetime, adm2.admission_datetime)
        self.assertEqual(p2.status, Patient.Status.DECEASED)

    def test_apply_handles_stale_current_admission_id_and_preserves_inpatient_emergency_and_is_idempotent(
        self,
    ):
        now = timezone.now()
        # Patient with a closed historical admission whose ID is left in current_admission_id
        deceased, old_adm = self._create_patient_with_active_admission(
            name="Stale Current Admission ID",
            target_status=Patient.Status.DECEASED,
            admission_datetime=now - timedelta(days=10),
        )
        old_adm.discharge_datetime = now - timedelta(days=8)
        old_adm.discharge_type = PatientAdmission.DischargeType.MEDICAL
        old_adm.discharged_by = self.doctor
        old_adm.updated_by = self.doctor
        old_adm.save()

        active_orphan = PatientAdmission.objects.create(
            patient=deceased,
            admission_datetime=now - timedelta(days=3),
            admission_type=PatientAdmission.AdmissionType.EMERGENCY,
            initial_bed="E1",
            ward=self.ward,
            created_by=self.doctor,
            updated_by=self.doctor,
        )
        Patient.objects.filter(pk=deceased.pk).update(
            status=Patient.Status.DECEASED,
            current_admission_id=old_adm.pk,
        )

        inpatient, inp_adm = self._create_patient_with_active_admission(
            name="Inpatient Protected",
            target_status=Patient.Status.INPATIENT,
            initial_bed="INP-1",
        )
        emergency, emg_adm = self._create_patient_with_active_admission(
            name="Emergency Protected",
            target_status=Patient.Status.EMERGENCY,
            initial_bed="EMG-1",
        )
        soft_deleted, deleted_adm = self._create_patient_with_active_admission(
            name="Soft Deleted Protected",
            target_status=Patient.Status.OUTPATIENT,
            initial_bed="DEL-1",
        )
        Patient.all_objects.filter(pk=soft_deleted.pk).update(
            is_deleted=True,
            deleted_at=now,
            deleted_by=self.doctor,
        )

        call_command(
            "close_orphan_admissions",
            "--apply",
            "--actor",
            self.actor.username,
            stdout=StringIO(),
        )

        active_orphan.refresh_from_db()
        deceased.refresh_from_db()
        self.assertFalse(active_orphan.is_active)
        self.assertEqual(deceased.status, Patient.Status.DECEASED)
        self.assertIsNone(deceased.current_admission_id)

        deleted_adm.refresh_from_db()
        self.assertTrue(deleted_adm.is_active)

        inp_adm.refresh_from_db()
        inpatient.refresh_from_db()
        self.assertTrue(inp_adm.is_active)
        self.assertEqual(inpatient.status, Patient.Status.INPATIENT)
        self.assertEqual(inpatient.bed, "INP-1")
        self.assertEqual(inpatient.ward, self.ward)
        self.assertEqual(inpatient.current_admission_id, inp_adm.pk)

        emg_adm.refresh_from_db()
        emergency.refresh_from_db()
        self.assertTrue(emg_adm.is_active)
        self.assertEqual(emergency.status, Patient.Status.EMERGENCY)
        self.assertEqual(emergency.bed, "EMG-1")
        self.assertEqual(emergency.ward, self.ward)
        self.assertEqual(emergency.current_admission_id, emg_adm.pk)

        discharge_count_after_first = DischargeEvent.objects.count()
        closed_at_first = active_orphan.discharge_datetime

        # Second dry-run and second apply should find 0 orphans and perform no writes
        dry_out = StringIO()
        call_command("close_orphan_admissions", stdout=dry_out)
        self.assertIn("0", dry_out.getvalue())

        apply_out = StringIO()
        call_command(
            "close_orphan_admissions",
            "--apply",
            "--actor",
            self.actor.username,
            stdout=apply_out,
        )
        self.assertIn("0", apply_out.getvalue())
        self.assertEqual(DischargeEvent.objects.count(), discharge_count_after_first)
        active_orphan.refresh_from_db()
        self.assertEqual(active_orphan.discharge_datetime, closed_at_first)

    def test_apply_skips_patient_soft_deleted_after_scan_without_aborting_run(self):
        now = timezone.now()
        deleted_mid_run, deleted_adm = self._create_patient_with_active_admission(
            name="Soft Deleted Mid Run",
            target_status=Patient.Status.OUTPATIENT,
            admission_datetime=now - timedelta(days=4),
        )
        _, remaining_adm = self._create_patient_with_active_admission(
            name="Remaining Orphan",
            target_status=Patient.Status.OUTPATIENT,
            admission_datetime=now - timedelta(days=2),
        )

        original_queryset_fn = close_orphan_cmd._orphan_admissions_queryset

        def scan_then_soft_delete():
            rows = list(original_queryset_fn())
            Patient.all_objects.filter(pk=deleted_mid_run.pk).update(
                is_deleted=True,
                deleted_at=timezone.now(),
                deleted_by=self.doctor,
            )
            return rows

        out = StringIO()
        with patch.object(
            close_orphan_cmd,
            "_orphan_admissions_queryset",
            side_effect=scan_then_soft_delete,
        ):
            call_command(
                "close_orphan_admissions",
                "--apply",
                "--actor",
                self.actor.username,
                stdout=out,
            )

        deleted_adm.refresh_from_db()
        remaining_adm.refresh_from_db()
        self.assertTrue(deleted_adm.is_active)
        self.assertFalse(DischargeEvent.objects.filter(admission=deleted_adm).exists())
        self.assertFalse(remaining_adm.is_active)
        self.assertEqual(remaining_adm.discharged_by, self.actor)
        self.assertTrue(DischargeEvent.objects.filter(admission=remaining_adm).exists())
        self.assertIn("closed 1 orphan admission(s)", out.getvalue())

    def test_apply_locks_patient_before_admission(self):
        self._create_patient_with_active_admission(
            name="Lock Order Orphan",
            target_status=Patient.Status.OUTPATIENT,
        )

        with CaptureQueriesContext(connection) as queries:
            call_command(
                "close_orphan_admissions",
                "--apply",
                "--actor",
                self.actor.username,
                stdout=StringIO(),
            )

        for_update_sqls = [q["sql"] for q in queries if "FOR UPDATE" in q["sql"]]
        patient_lock_idx = next(
            i
            for i, sql in enumerate(for_update_sqls)
            if 'FROM "patients_patient"' in sql
        )
        admission_lock_idx = next(
            i
            for i, sql in enumerate(for_update_sqls)
            if 'FROM "patients_patientadmission"' in sql
        )
        self.assertLess(patient_lock_idx, admission_lock_idx)
