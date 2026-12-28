from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from apps.accounts.tests.helpers import create_navigation_user
from apps.events.models import (
    AdmissionEvent,
    DischargeEvent,
    Event,
    RecordNumberChangeEvent,
)

from ..models import Patient, PatientAdmission, PatientRecordNumber

User = get_user_model()


class SignalTests(TestCase):
    def setUp(self):
        self.user = create_navigation_user(
            username="testuser",
            email="test@example.com",
            password="testpassword",
            profession_type=User.MEDICAL_DOCTOR,
        )
        self.patient = Patient.objects.create(
            name="Test Patient",
            birthday=timezone.now().date() - timedelta(days=365 * 30),
            created_by=self.user,
            updated_by=self.user,
        )

    def test_record_number_creates_event(self):
        """Test that creating record number creates timeline event"""
        record = PatientRecordNumber.objects.create(
            patient=self.patient,
            record_number="REC001",
            change_reason="Initial setup",
            created_by=self.user,
            updated_by=self.user,
        )

        # Check that event was created
        event = RecordNumberChangeEvent.objects.filter(record_change=record).first()
        self.assertIsNotNone(event)
        self.assertEqual(event.patient, self.patient)
        self.assertEqual(event.new_record_number, "REC001")
        self.assertEqual(event.change_reason, "Initial setup")

    def test_admission_creates_events(self):
        """Test that admission creates timeline events"""
        admission_time = timezone.now() - timedelta(days=2)
        discharge_time = timezone.now()

        # Create admission
        admission = PatientAdmission.objects.create(
            patient=self.patient,
            admission_datetime=admission_time,
            admission_type=PatientAdmission.AdmissionType.EMERGENCY,
            created_by=self.user,
            updated_by=self.user,
        )

        # Check admission event was created
        admission_event = AdmissionEvent.objects.filter(admission=admission).first()
        self.assertIsNotNone(admission_event)
        self.assertEqual(admission_event.patient, self.patient)
        self.assertEqual(admission_event.event_datetime, admission_time)

        # Now discharge patient
        admission.discharge_datetime = discharge_time
        admission.discharge_type = PatientAdmission.DischargeType.MEDICAL
        admission.save()

        # Check discharge event was created
        discharge_event = DischargeEvent.objects.filter(admission=admission).first()
        self.assertIsNotNone(discharge_event)
        self.assertEqual(discharge_event.patient, self.patient)
        self.assertEqual(discharge_event.event_datetime, discharge_time)

    def test_patient_denormalization_updates(self):
        """Test that patient denormalized fields are updated via signals"""
        # Create record number
        PatientRecordNumber.objects.create(
            patient=self.patient,
            record_number="REC001",
            created_by=self.user,
            updated_by=self.user,
        )

        # Check patient was updated
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.current_record_number, "REC001")

        # Create admission
        admission = PatientAdmission.objects.create(
            patient=self.patient,
            admission_datetime=timezone.now(),
            admission_type=PatientAdmission.AdmissionType.EMERGENCY,
            initial_bed="A101",
            created_by=self.user,
            updated_by=self.user,
        )

        # Check patient status was updated
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.status, Patient.Status.INPATIENT)
        self.assertEqual(self.patient.current_admission_id, admission.id)
        self.assertEqual(self.patient.bed, "A101")
        self.assertEqual(self.patient.total_admissions_count, 1)

    def test_record_deletion_cleanup(self):
        """Test cleanup when record number is deleted"""
        # Create record and event
        record = PatientRecordNumber.objects.create(
            patient=self.patient,
            record_number="REC001",
            is_current=False,  # Make it deletable
            created_by=self.user,
            updated_by=self.user,
        )

        # Verify event exists
        event = RecordNumberChangeEvent.objects.filter(record_change=record).first()
        self.assertIsNotNone(event)

        # Delete record
        record.delete()

        # Verify event was also deleted
        event_exists = RecordNumberChangeEvent.objects.filter(pk=event.pk).exists()
        self.assertFalse(event_exists)

    def test_admission_deletion_cleanup(self):
        """Test cleanup when admission is deleted"""
        # Create admission
        admission = PatientAdmission.objects.create(
            patient=self.patient,
            admission_datetime=timezone.now() - timedelta(days=1),
            admission_type=PatientAdmission.AdmissionType.EMERGENCY,
            created_by=self.user,
            updated_by=self.user,
        )

        # Update patient to reflect admission
        self.patient.refresh_from_db()

        # Verify events exist
        admission_event = AdmissionEvent.objects.filter(admission=admission).first()
        self.assertIsNotNone(admission_event)

        # Delete admission
        admission.delete()

        # Verify events were deleted
        admission_event_exists = AdmissionEvent.objects.filter(
            pk=admission_event.pk
        ).exists()
        self.assertFalse(admission_event_exists)

        # Verify patient was updated
        self.patient.refresh_from_db()
        self.assertIsNone(self.patient.current_admission_id)

    def test_record_number_update_deactivates_previous(self):
        """Test that creating new current record deactivates previous one"""
        # Create first record
        record1 = PatientRecordNumber.objects.create(
            patient=self.patient,
            record_number="REC001",
            is_current=True,
            created_by=self.user,
            updated_by=self.user,
        )

        # Create second record
        record2 = PatientRecordNumber.objects.create(
            patient=self.patient,
            record_number="REC002",
            is_current=True,
            created_by=self.user,
            updated_by=self.user,
        )

        # Check that first record is no longer current
        record1.refresh_from_db()
        self.assertFalse(record1.is_current)

        # Check that second record is current
        self.assertTrue(record2.is_current)

        # Check patient denormalized field
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.current_record_number, "REC002")

    def test_discharge_updates_patient_status(self):
        """Test that discharge updates patient status via signals"""
        # Admit patient
        admission = PatientAdmission.objects.create(
            patient=self.patient,
            admission_datetime=timezone.now(),
            admission_type=PatientAdmission.AdmissionType.EMERGENCY,
            created_by=self.user,
            updated_by=self.user,
        )

        # Check patient is admitted
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.status, Patient.Status.INPATIENT)

        # Discharge patient
        admission.discharge_datetime = timezone.now()
        admission.discharge_type = PatientAdmission.DischargeType.MEDICAL
        admission.save()

        # Check patient is discharged
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.status, Patient.Status.OUTPATIENT)
        self.assertIsNone(self.patient.current_admission_id)
        self.assertEqual(self.patient.bed, "")
        self.assertIsNone(self.patient.ward)

    def test_death_discharge_updates_patient_status_to_deceased(self):
        """Test that discharge with DEATH type updates patient status to DECEASED via signal"""
        admission = PatientAdmission.objects.create(
            patient=self.patient,
            admission_datetime=timezone.now() - timedelta(hours=2),
            admission_type=PatientAdmission.AdmissionType.EMERGENCY,
            initial_bed="A101",
            created_by=self.user,
            updated_by=self.user,
        )

        self.patient.refresh_from_db()
        self.assertEqual(self.patient.status, Patient.Status.INPATIENT)

        admission.discharge_datetime = timezone.now()
        admission.discharge_type = PatientAdmission.DischargeType.DEATH
        admission.save()

        self.patient.refresh_from_db()
        self.assertEqual(self.patient.status, Patient.Status.DECEASED)
        self.assertIsNone(self.patient.current_admission_id)
        self.assertEqual(self.patient.bed, "")
        self.assertIsNone(self.patient.ward)

    def test_admission_denormalized_fields_calculation(self):
        """Test that admission denormalized fields are calculated correctly"""
        # Create multiple admissions
        PatientAdmission.objects.create(
            patient=self.patient,
            admission_datetime=timezone.now() - timedelta(days=10),
            discharge_datetime=timezone.now() - timedelta(days=5),
            discharge_type=PatientAdmission.DischargeType.MEDICAL,
            created_by=self.user,
            updated_by=self.user,
        )

        PatientAdmission.objects.create(
            patient=self.patient,
            admission_datetime=timezone.now() - timedelta(days=3),
            discharge_datetime=timezone.now() - timedelta(days=1),
            discharge_type=PatientAdmission.DischargeType.MEDICAL,
            created_by=self.user,
            updated_by=self.user,
        )

        # Check denormalized fields
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.total_admissions_count, 2)
        self.assertEqual(self.patient.total_inpatient_days, 7)  # 5 + 2 days

    def test_multiple_events_creation(self):
        """Test that multiple events are created correctly"""
        # Create record number
        PatientRecordNumber.objects.create(
            patient=self.patient,
            record_number="REC001",
            change_reason="Initial setup",
            created_by=self.user,
            updated_by=self.user,
        )

        # Admit patient
        admission = PatientAdmission.objects.create(
            patient=self.patient,
            admission_datetime=timezone.now() - timedelta(days=2),
            admission_type=PatientAdmission.AdmissionType.EMERGENCY,
            created_by=self.user,
            updated_by=self.user,
        )

        # Discharge patient
        admission.discharge_datetime = timezone.now()
        admission.discharge_type = PatientAdmission.DischargeType.MEDICAL
        admission.save()

        # Update record number
        PatientRecordNumber.objects.create(
            patient=self.patient,
            record_number="REC002",
            change_reason="Updated",
            created_by=self.user,
            updated_by=self.user,
        )

        # Check all events were created
        record_events = RecordNumberChangeEvent.objects.filter(patient=self.patient)
        self.assertEqual(record_events.count(), 2)

        admission_events = AdmissionEvent.objects.filter(patient=self.patient)
        self.assertEqual(admission_events.count(), 1)

        discharge_events = DischargeEvent.objects.filter(patient=self.patient)
        self.assertEqual(discharge_events.count(), 1)

        # Check event ordering
        all_events = Event.objects.filter(patient=self.patient).order_by(
            "event_datetime"
        )
        self.assertEqual(all_events.count(), 4)

    def test_signal_error_handling(self):
        """Soft-deleted timeline event is restored in place on source update"""
        # Create record number
        record = PatientRecordNumber.objects.create(
            patient=self.patient,
            record_number="REC001",
            created_by=self.user,
            updated_by=self.user,
        )

        # Retain the original event primary key
        event = RecordNumberChangeEvent.objects.get(record_change=record)
        original_pk = event.pk

        # Soft-delete the event through the supported queryset behavior
        RecordNumberChangeEvent.objects.filter(record_change=record).delete()

        # No active event remains; exactly one all-states row exists
        self.assertIsNone(
            RecordNumberChangeEvent.objects.filter(record_change=record).first()
        )
        all_states = RecordNumberChangeEvent.objects.all_with_deleted()
        self.assertEqual(all_states.filter(record_change=record).count(), 1)

        # Update record - should not fail
        record.record_number = "REC001_UPDATED"
        record.save()

        # One active event with the original primary key is restored
        event = RecordNumberChangeEvent.objects.get(record_change=record)
        self.assertEqual(event.pk, original_pk)
        self.assertFalse(event.is_deleted)
        self.assertIsNone(event.deleted_at)
        self.assertIsNone(event.deleted_by)
        self.assertEqual(event.deletion_reason, "")

        # Exactly one all-states row with synchronized record-number data
        self.assertEqual(all_states.filter(record_change=record).count(), 1)
        self.assertEqual(event.new_record_number, "REC001_UPDATED")
        self.assertEqual(event.patient, self.patient)

        # Patient denormalization updated
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.current_record_number, "REC001_UPDATED")

    def test_discharge_event_attributed_to_discharge_author(self):
        """DischargeEvent.created_by credits the user who discharged the patient."""
        discharging_doctor = create_navigation_user(
            username="discharging_doc",
            email="discharging@example.com",
            password="testpassword",
            profession_type=User.MEDICAL_DOCTOR,
        )
        admission = self.patient.admit_patient(
            admission_datetime=timezone.now() - timedelta(days=2),
            admission_type=PatientAdmission.AdmissionType.EMERGENCY,
            user=self.user,
            initial_bed="A101",
        )

        self.patient.discharge_patient(
            discharge_datetime=timezone.now(),
            discharge_type=PatientAdmission.DischargeType.MEDICAL,
            user=discharging_doctor,
        )

        admission.refresh_from_db()
        admission_event = AdmissionEvent.objects.get(admission=admission)
        discharge_event = DischargeEvent.objects.get(admission=admission)

        self.assertEqual(admission.created_by, self.user)
        self.assertEqual(admission.discharged_by, discharging_doctor)
        self.assertEqual(admission_event.created_by, self.user)
        self.assertEqual(discharge_event.created_by, discharging_doctor)
        self.assertEqual(discharge_event.updated_by, discharging_doctor)

    def test_discharge_event_fallback_to_updated_by_when_discharged_by_is_none(self):
        """Direct discharge saves without discharged_by fall back to updated_by."""
        discharging_doctor = create_navigation_user(
            username="fallback_doc",
            email="fallback@example.com",
            password="testpassword",
            profession_type=User.MEDICAL_DOCTOR,
        )
        admission = PatientAdmission.objects.create(
            patient=self.patient,
            admission_datetime=timezone.now() - timedelta(days=2),
            admission_type=PatientAdmission.AdmissionType.EMERGENCY,
            created_by=self.user,
            updated_by=self.user,
        )

        admission.discharge_datetime = timezone.now()
        admission.discharge_type = PatientAdmission.DischargeType.MEDICAL
        admission.updated_by = discharging_doctor
        admission.save()

        discharge_event = DischargeEvent.objects.get(admission=admission)
        self.assertIsNone(admission.discharged_by)
        self.assertEqual(discharge_event.created_by, discharging_doctor)

    def test_discharge_event_preserves_created_by_on_subsequent_edit(self):
        """Editing discharge data updates updated_by while preserving created_by."""
        discharging_doctor = create_navigation_user(
            username="orig_discharger",
            email="orig_discharger@example.com",
            password="testpassword",
            profession_type=User.MEDICAL_DOCTOR,
        )
        editor_doctor = create_navigation_user(
            username="editor_doc",
            email="editor@example.com",
            password="testpassword",
            profession_type=User.MEDICAL_DOCTOR,
        )
        admission = self.patient.admit_patient(
            admission_datetime=timezone.now() - timedelta(days=2),
            admission_type=PatientAdmission.AdmissionType.EMERGENCY,
            user=self.user,
        )
        self.patient.discharge_patient(
            discharge_datetime=timezone.now() - timedelta(hours=2),
            discharge_type=PatientAdmission.DischargeType.MEDICAL,
            user=discharging_doctor,
        )

        admission.refresh_from_db()
        admission.discharge_diagnosis = "Diagnóstico revisado"
        admission.updated_by = editor_doctor
        admission.save()

        admission.refresh_from_db()
        discharge_event = DischargeEvent.objects.get(admission=admission)
        self.assertEqual(admission.discharged_by, discharging_doctor)
        self.assertEqual(discharge_event.created_by, discharging_doctor)
        self.assertEqual(discharge_event.updated_by, editor_doctor)

    def test_discharge_cancel_and_redischarge_attributes_new_author(self):
        """Re-discharging after cancellation credits the new discharging user."""
        first_discharger = create_navigation_user(
            username="first_discharger",
            email="first_discharger@example.com",
            password="testpassword",
            profession_type=User.MEDICAL_DOCTOR,
        )
        second_discharger = create_navigation_user(
            username="second_discharger",
            email="second_discharger@example.com",
            password="testpassword",
            profession_type=User.MEDICAL_DOCTOR,
        )
        admission = self.patient.admit_patient(
            admission_datetime=timezone.now() - timedelta(days=2),
            admission_type=PatientAdmission.AdmissionType.EMERGENCY,
            user=self.user,
            initial_bed="A101",
        )
        self.patient.discharge_patient(
            discharge_datetime=timezone.now() - timedelta(hours=4),
            discharge_type=PatientAdmission.DischargeType.MEDICAL,
            user=first_discharger,
        )

        admission.refresh_from_db()
        admission.cancel_discharge(self.user)
        admission.refresh_from_db()
        self.assertIsNone(admission.discharged_by)
        self.assertFalse(DischargeEvent.objects.filter(admission=admission).exists())

        self.patient.discharge_patient(
            discharge_datetime=timezone.now(),
            discharge_type=PatientAdmission.DischargeType.MEDICAL,
            user=second_discharger,
        )

        admission.refresh_from_db()
        discharge_event = DischargeEvent.objects.get(admission=admission)
        self.assertEqual(admission.discharged_by, second_discharger)
        self.assertEqual(discharge_event.created_by, second_discharger)
        self.assertEqual(discharge_event.updated_by, second_discharger)

    def test_legacy_discharge_event_not_retroactively_altered(self):
        """Existing DischargeEvent keeps its created_by when admission has no discharged_by."""
        editor_doctor = create_navigation_user(
            username="legacy_editor",
            email="legacy_editor@example.com",
            password="testpassword",
            profession_type=User.MEDICAL_DOCTOR,
        )
        admission = PatientAdmission.objects.create(
            patient=self.patient,
            admission_datetime=timezone.now() - timedelta(days=5),
            discharge_datetime=timezone.now() - timedelta(days=1),
            admission_type=PatientAdmission.AdmissionType.EMERGENCY,
            discharge_type=PatientAdmission.DischargeType.MEDICAL,
            created_by=self.user,
            updated_by=self.user,
        )
        discharge_event = DischargeEvent.objects.get(admission=admission)
        self.assertIsNone(admission.discharged_by)
        self.assertEqual(discharge_event.created_by, self.user)

        admission.discharge_diagnosis = "Nota adicional"
        admission.updated_by = editor_doctor
        admission.save()

        admission.refresh_from_db()
        discharge_event.refresh_from_db()
        self.assertIsNone(admission.discharged_by)
        self.assertEqual(discharge_event.created_by, self.user)
        self.assertEqual(discharge_event.updated_by, editor_doctor)
