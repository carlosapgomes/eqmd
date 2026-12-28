from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.events.models import AdmissionEvent, DischargeEvent, StatusChangeEvent

from ..models import Patient, PatientAdmission, Ward

User = get_user_model()


class StatusChangeViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        # Navigation-ready fixture: users must have accepted terms and not be
        # forced through the password-change flow or every request is
        # redirected by the lifecycle middleware.
        cls.user = User.objects.create_user(
            username="testuser",
            email="test@example.com",
            password="testpassword",
            profession_type=0,  # MEDICAL_DOCTOR
            terms_accepted=True,
            password_change_required=False,
        )
        cls.ward = Ward.objects.create(
            name="Test Ward",
            abbreviation="TW",
            created_by=cls.user,
            updated_by=cls.user,
        )
        cls.destination_ward = Ward.objects.create(
            name="Destination Ward",
            abbreviation="DST",
            created_by=cls.user,
            updated_by=cls.user,
        )

    def setUp(self):
        self.client = Client()
        self.client.login(username="testuser", password="testpassword")
        # Fresh patient per test so status-change scenarios are self-contained
        # and do not depend on the order tests run in.
        self.patient = Patient.objects.create(
            name="Test Patient",
            birthday="1980-01-01",
            status=Patient.Status.OUTPATIENT,
            created_by=self.user,
            updated_by=self.user,
        )

    def test_admit_patient_view_success(self):
        """Test admitting a patient changes status to inpatient"""
        url = reverse("apps.patients:admit_patient", kwargs={"pk": self.patient.pk})
        response = self.client.post(
            url,
            {
                "admission_datetime": timezone.localtime(timezone.now()).strftime(
                    "%Y-%m-%dT%H:%M"
                ),
                "admission_type": PatientAdmission.AdmissionType.SCHEDULED,
                "ward": self.ward.pk,
                "bed": "A101",
                "reason": "Patient needs inpatient care",
            },
        )

        self.assertEqual(response.status_code, 302)  # Redirect after success

        # Check patient status changed
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.status, Patient.Status.INPATIENT)
        self.assertEqual(self.patient.ward, self.ward)
        self.assertEqual(self.patient.bed, "A101")

        # The admission view flow records the status change through the
        # admission timeline event (see patient signals), not a status event
        self.assertTrue(AdmissionEvent.objects.filter(patient=self.patient).exists())
        self.assertFalse(
            StatusChangeEvent.objects.filter(patient=self.patient).exists()
        )

    def test_discharge_patient_view_success(self):
        """Test discharging a patient changes status to outpatient"""
        # Admit the patient with an active admission record first
        self.patient.status = Patient.Status.INPATIENT
        self.patient.ward = self.ward
        self.patient.bed = "A101"
        self.patient.save()
        PatientAdmission.objects.create(
            patient=self.patient,
            admission_datetime=timezone.now() - timedelta(days=1),
            admission_type=PatientAdmission.AdmissionType.SCHEDULED,
            initial_bed="A101",
            ward=self.ward,
            admission_diagnosis="Test diagnosis",
            created_by=self.user,
            updated_by=self.user,
        )

        url = reverse("apps.patients:discharge_patient", kwargs={"pk": self.patient.pk})
        response = self.client.post(
            url,
            {
                "discharge_datetime": timezone.localtime(timezone.now()).strftime(
                    "%Y-%m-%dT%H:%M"
                ),
                "discharge_type": PatientAdmission.DischargeType.MEDICAL,
                "discharge_reason": "Patient recovered fully",
                "reason": "Medical discharge",
            },
        )

        self.assertEqual(response.status_code, 302)  # Redirect after success

        # Check patient status changed
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.status, Patient.Status.OUTPATIENT)
        self.assertEqual(self.patient.bed, "")  # Bed should be cleared
        self.assertIsNone(self.patient.ward)  # Ward should be cleared

        # Check discharge timeline event was created (the discharge view
        # flow records the status change through DischargeEvent, not a
        # StatusChangeEvent; see patient signals)
        self.assertTrue(DischargeEvent.objects.filter(patient=self.patient).exists())
        self.assertFalse(
            StatusChangeEvent.objects.filter(
                patient=self.patient,
                previous_status=Patient.Status.INPATIENT,
                new_status=Patient.Status.OUTPATIENT,
            ).exists()
        )

    def test_emergency_admission_view_success(self):
        """Test emergency admission changes status to emergency"""
        url = reverse(
            "apps.patients:emergency_admission", kwargs={"pk": self.patient.pk}
        )
        response = self.client.post(
            url, {"ward": self.ward.pk, "bed": "ER-01", "reason": "Emergency situation"}
        )

        self.assertEqual(response.status_code, 302)  # Redirect after success

        # Check patient status changed
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.status, Patient.Status.EMERGENCY)
        self.assertEqual(self.patient.ward, self.ward)
        self.assertEqual(self.patient.bed, "ER-01")

    def test_transfer_patient_view_success(self):
        """Test internal transfer updates location without changing status"""
        # Internal transfers are available for inpatients and keep the status
        self.patient.status = Patient.Status.INPATIENT
        self.patient.ward = self.ward
        self.patient.bed = "A101"
        self.patient.save()
        admission = PatientAdmission.objects.create(
            patient=self.patient,
            admission_datetime=timezone.now() - timedelta(hours=1),
            admission_type=PatientAdmission.AdmissionType.EMERGENCY,
            initial_bed="A101",
            ward=self.ward,
            admission_diagnosis="Test diagnosis",
            created_by=self.user,
            updated_by=self.user,
        )

        # A transfer is not a status change, so no new status event is created
        status_events_before = StatusChangeEvent.objects.filter(
            patient=self.patient
        ).count()

        url = reverse("apps.patients:transfer_patient", kwargs={"pk": self.patient.pk})
        response = self.client.post(
            url,
            {
                "ward": self.destination_ward.pk,
                "bed": "B202",
                "transfer_reason": "Specialized care required",
                "reason": "Specialized care required",
            },
        )

        self.assertEqual(response.status_code, 302)  # Redirect after success

        # Location is updated but the status is preserved (internal transfer)
        self.patient.refresh_from_db()
        admission.refresh_from_db()
        self.assertEqual(self.patient.status, Patient.Status.INPATIENT)
        self.assertEqual(self.patient.ward, self.destination_ward)
        self.assertEqual(self.patient.bed, "B202")
        self.assertEqual(admission.ward, self.destination_ward)
        self.assertEqual(admission.final_bed, "B202")

        # A transfer is not a status change, so no new status event is created
        self.assertEqual(
            StatusChangeEvent.objects.filter(patient=self.patient).count(),
            status_events_before,
        )

    def test_declare_death_view_success(self):
        """Test declaring death changes status to deceased and clears location"""
        self.patient.status = Patient.Status.EMERGENCY
        self.patient.ward = self.ward
        self.patient.bed = "ER-01"
        self.patient.save()

        url = reverse("apps.patients:declare_death", kwargs={"pk": self.patient.pk})
        death_time = timezone.localtime(timezone.now())
        response = self.client.post(
            url,
            {
                "death_time": death_time.strftime("%Y-%m-%dT%H:%M"),
                "reason": "Heart failure",
            },
        )

        self.assertEqual(response.status_code, 302)  # Redirect after success

        # Check patient status changed and location/admission cleared
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.status, Patient.Status.DECEASED)
        self.assertEqual(self.patient.bed, "")  # Bed should be cleared
        self.assertIsNone(self.patient.ward)
        self.assertIsNone(self.patient.current_admission_id)
        self.assertEqual(self.patient.updated_by, self.user)

    def test_declare_death_view_closes_active_admission(self):
        """Test declaring death with active admission discharges and closes it"""
        admission = self.patient.admit_patient(
            admission_datetime=timezone.now() - timedelta(days=1),
            admission_type=PatientAdmission.AdmissionType.EMERGENCY,
            user=self.user,
            initial_bed="A101",
            ward=self.ward,
        )

        url = reverse("apps.patients:declare_death", kwargs={"pk": self.patient.pk})
        death_time = timezone.localtime(timezone.now())
        response = self.client.post(
            url,
            {
                "death_time": death_time.strftime("%Y-%m-%dT%H:%M"),
                "reason": "Heart failure",
            },
        )

        self.assertEqual(response.status_code, 302)

        self.patient.refresh_from_db()
        admission.refresh_from_db()
        self.assertFalse(admission.is_active)
        self.assertEqual(admission.discharge_type, PatientAdmission.DischargeType.DEATH)
        self.assertEqual(admission.discharged_by, self.user)
        self.assertEqual(admission.discharge_diagnosis, "Heart failure")
        self.assertEqual(admission.final_bed, "A101")
        self.assertIsNotNone(admission.discharge_datetime)
        self.assertEqual(self.patient.status, Patient.Status.DECEASED)
        self.assertEqual(self.patient.bed, "")
        self.assertIsNone(self.patient.ward)
        self.assertIsNone(self.patient.current_admission_id)
        self.assertTrue(DischargeEvent.objects.filter(admission=admission).exists())

    def test_set_outpatient_view_success(self):
        """Test setting patient to outpatient status clears location without active admission"""
        self.patient.status = Patient.Status.EMERGENCY
        self.patient.ward = self.ward
        self.patient.bed = "ER-01"
        self.patient.save()

        url = reverse("apps.patients:set_outpatient", kwargs={"pk": self.patient.pk})
        response = self.client.post(
            url,
            {
                "follow_up_date": "2023-02-01",
                "follow_up_notes": "Return in 2 weeks",
                "reason": "Stable for outpatient care",
            },
        )

        self.assertEqual(response.status_code, 302)  # Redirect after success

        # Check patient status changed and location/admission cleared
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.status, Patient.Status.OUTPATIENT)
        self.assertEqual(self.patient.bed, "")  # Bed should be cleared
        self.assertIsNone(self.patient.ward)
        self.assertIsNone(self.patient.current_admission_id)
        self.assertEqual(self.patient.updated_by, self.user)

    def test_set_outpatient_view_closes_active_admission(self):
        """Test setting outpatient with active admission discharges and closes it"""
        admission = self.patient.admit_patient(
            admission_datetime=timezone.now() - timedelta(days=1),
            admission_type=PatientAdmission.AdmissionType.SCHEDULED,
            user=self.user,
            initial_bed="B202",
            ward=self.ward,
        )

        url = reverse("apps.patients:set_outpatient", kwargs={"pk": self.patient.pk})
        response = self.client.post(
            url,
            {
                "follow_up_date": "2023-02-01",
                "follow_up_notes": "Return in 2 weeks",
                "reason": "Stable for outpatient care",
            },
        )

        self.assertEqual(response.status_code, 302)

        self.patient.refresh_from_db()
        admission.refresh_from_db()
        self.assertFalse(admission.is_active)
        self.assertEqual(
            admission.discharge_type, PatientAdmission.DischargeType.ADMINISTRATIVE
        )
        self.assertEqual(admission.discharged_by, self.user)
        self.assertEqual(admission.discharge_diagnosis, "Stable for outpatient care")
        self.assertEqual(admission.final_bed, "B202")
        self.assertIsNotNone(admission.discharge_datetime)
        self.assertEqual(self.patient.status, Patient.Status.OUTPATIENT)
        self.assertEqual(self.patient.bed, "")
        self.assertIsNone(self.patient.ward)
        self.assertIsNone(self.patient.current_admission_id)
        self.assertTrue(DischargeEvent.objects.filter(admission=admission).exists())

    def test_status_change_requires_login(self):
        """Test that status change views require authentication"""
        self.client.logout()

        url = reverse("apps.patients:admit_patient", kwargs={"pk": self.patient.pk})
        response = self.client.post(
            url,
            {
                "ward": self.ward.pk,
                "bed": "A101",
                "reason": "Patient needs inpatient care",
            },
        )

        # Should redirect to login
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response.url)

    def test_status_change_invalid_data(self):
        """Test status change with invalid form data"""
        url = reverse("apps.patients:admit_patient", kwargs={"pk": self.patient.pk})
        response = self.client.post(
            url,
            {
                # Missing required ward field
                "bed": "A101",
                "reason": "Patient needs inpatient care",
            },
        )

        self.assertEqual(
            response.status_code, 302
        )  # Still redirects but shows error message

        # Patient status should not change
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.status, Patient.Status.OUTPATIENT)

    def test_discharge_patient_view_credits_discharge_author_on_timeline(self):
        """Discharge by User B after admission by User A credits User B on timeline card."""
        admitting_doctor = User.objects.create_user(
            username="admitting_doc",
            email="admitting@example.com",
            password="testpassword",
            first_name="Joao",
            last_name="Admissor",
            profession_type=0,
            terms_accepted=True,
            password_change_required=False,
        )
        discharging_doctor = User.objects.create_user(
            username="discharging_doc_view",
            email="discharging_view@example.com",
            password="testpassword",
            first_name="Maria",
            last_name="Alta",
            profession_type=0,
            terms_accepted=True,
            password_change_required=False,
        )

        self.patient.status = Patient.Status.INPATIENT
        self.patient.ward = self.ward
        self.patient.bed = "A101"
        self.patient.save()
        admission = PatientAdmission.objects.create(
            patient=self.patient,
            admission_datetime=timezone.now() - timedelta(days=1),
            admission_type=PatientAdmission.AdmissionType.SCHEDULED,
            initial_bed="A101",
            ward=self.ward,
            admission_diagnosis="Test diagnosis",
            created_by=admitting_doctor,
            updated_by=admitting_doctor,
        )

        self.client.login(username="discharging_doc_view", password="testpassword")
        url = reverse("apps.patients:discharge_patient", kwargs={"pk": self.patient.pk})
        response = self.client.post(
            url,
            {
                "discharge_datetime": timezone.localtime(timezone.now()).strftime(
                    "%Y-%m-%dT%H:%M"
                ),
                "discharge_type": PatientAdmission.DischargeType.MEDICAL,
                "discharge_reason": "Patient recovered fully",
                "reason": "Medical discharge",
            },
        )
        self.assertEqual(response.status_code, 302)

        admission.refresh_from_db()
        discharge_event = DischargeEvent.objects.get(admission=admission)
        self.assertEqual(admission.created_by, admitting_doctor)
        self.assertEqual(admission.discharged_by, discharging_doctor)
        self.assertEqual(discharge_event.created_by, discharging_doctor)

        timeline_url = reverse(
            "apps.patients:patient_events_timeline",
            kwargs={"patient_id": self.patient.pk},
        )
        timeline_response = self.client.get(timeline_url)
        self.assertEqual(timeline_response.status_code, 200)
        html = timeline_response.content.decode()

        event_marker = f'id="event-{discharge_event.pk}-title"'
        event_marker_idx = html.find(event_marker)
        self.assertNotEqual(event_marker_idx, -1)
        card_start = html.rfind("<article", 0, event_marker_idx)
        card_end = html.find("</article>", event_marker_idx)
        self.assertNotEqual(card_start, -1)
        self.assertNotEqual(card_end, -1)
        discharge_card_html = html[card_start:card_end]

        self.assertIn("Alta Hospitalar", discharge_card_html)
        self.assertIn("Criado por", discharge_card_html)
        self.assertIn("Maria Alta", discharge_card_html)
        self.assertNotIn("Joao Admissor", discharge_card_html)

    def test_edit_discharge_data_preserves_discharged_by_and_event_creator(self):
        """Editing discharge data via edit_discharge_data preserves original discharge author."""
        admitting_doctor = User.objects.create_user(
            username="admitting_edit_doc",
            email="admitting_edit@example.com",
            password="testpassword",
            profession_type=0,
            terms_accepted=True,
            password_change_required=False,
        )
        discharging_doctor = User.objects.create_user(
            username="discharging_edit_doc",
            email="discharging_edit@example.com",
            password="testpassword",
            profession_type=0,
            terms_accepted=True,
            password_change_required=False,
        )
        editor_doctor = User.objects.create_user(
            username="editor_edit_doc",
            email="editor_edit@example.com",
            password="testpassword",
            profession_type=0,
            terms_accepted=True,
            password_change_required=False,
        )

        admission = self.patient.admit_patient(
            admission_datetime=timezone.now() - timedelta(days=2),
            admission_type=PatientAdmission.AdmissionType.EMERGENCY,
            user=admitting_doctor,
            initial_bed="A101",
            ward=self.ward,
        )
        self.patient.discharge_patient(
            discharge_datetime=timezone.now() - timedelta(hours=2),
            discharge_type=PatientAdmission.DischargeType.MEDICAL,
            user=discharging_doctor,
        )

        admission.refresh_from_db()
        self.client.login(username="editor_edit_doc", password="testpassword")
        edit_url = reverse(
            "apps.patients:edit_discharge_data",
            kwargs={"patient_id": self.patient.pk, "admission_id": admission.pk},
        )
        local_discharge_dt = timezone.localtime(admission.discharge_datetime).strftime(
            "%Y-%m-%dT%H:%M"
        )
        response = self.client.post(
            edit_url,
            {
                "discharge_datetime": local_discharge_dt,
                "discharge_type": PatientAdmission.DischargeType.MEDICAL,
                "final_bed": "A102",
                "discharge_diagnosis": "Diagnóstico atualizado na revisão",
            },
        )
        self.assertEqual(response.status_code, 302)

        admission.refresh_from_db()
        discharge_event = DischargeEvent.objects.get(admission=admission)
        self.assertEqual(admission.created_by, admitting_doctor)
        self.assertEqual(admission.discharged_by, discharging_doctor)
        self.assertEqual(admission.updated_by, editor_doctor)
        self.assertEqual(discharge_event.created_by, discharging_doctor)
        self.assertEqual(discharge_event.updated_by, editor_doctor)

    def test_declare_death_before_admission_returns_error_without_500(self):
        """DeclareDeathView rejects death_time < admission_datetime cleanly via ValidationError."""
        admission_dt = timezone.now() - timedelta(hours=2)
        admission = self.patient.admit_patient(
            admission_datetime=admission_dt,
            admission_type=PatientAdmission.AdmissionType.EMERGENCY,
            user=self.user,
            ward=self.ward,
            initial_bed="A101",
        )

        from django.contrib.messages import get_messages

        url = reverse("apps.patients:declare_death", kwargs={"pk": self.patient.pk})
        death_time = timezone.localtime(admission_dt - timedelta(hours=1))
        response = self.client.post(
            url,
            {
                "death_time": death_time.strftime("%Y-%m-%dT%H:%M"),
                "reason": "Timestamp earlier than admission",
            },
        )

        self.assertEqual(response.status_code, 302)
        messages = [str(m) for m in get_messages(response.wsgi_request)]
        self.assertTrue(
            any("anterior" in msg.lower() or "erro" in msg.lower() for msg in messages)
        )
        self.patient.refresh_from_db()
        admission.refresh_from_db()
        self.assertTrue(admission.is_active)
        self.assertEqual(self.patient.status, Patient.Status.INPATIENT)


class StatusChangeEventTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            username="testuser",
            email="test@example.com",
            password="testpassword",
            password_change_required=False,
            terms_accepted=True,
        )
        cls.patient = Patient.objects.create(
            name="Test Patient",
            birthday="1980-01-01",
            status=Patient.Status.OUTPATIENT,
            created_by=cls.user,
            updated_by=cls.user,
        )

    def test_status_change_creates_event(self):
        """Test that changing patient status creates a timeline event"""
        # Change patient status
        self.patient.status = Patient.Status.INPATIENT
        self.patient.updated_by = self.user
        self.patient.save()

        # Check that event was created
        event = StatusChangeEvent.objects.filter(patient=self.patient).first()
        self.assertIsNotNone(event)
        self.assertEqual(event.previous_status, Patient.Status.OUTPATIENT)
        self.assertEqual(event.new_status, Patient.Status.INPATIENT)
        self.assertEqual(event.created_by, self.user)

    def test_no_event_for_unchanged_status(self):
        """Test that no event is created if status doesn't change"""
        original_count = StatusChangeEvent.objects.count()

        # Save patient without changing status
        self.patient.name = "Updated Name"
        self.patient.save()

        # No new event should be created
        self.assertEqual(StatusChangeEvent.objects.count(), original_count)

    def test_status_change_event_string_representation(self):
        """Test string representation of status change event"""
        event = StatusChangeEvent.objects.create(
            patient=self.patient,
            event_datetime=timezone.now(),
            description="Status change test",
            created_by=self.user,
            updated_by=self.user,
            previous_status=Patient.Status.OUTPATIENT,
            new_status=Patient.Status.INPATIENT,
            reason="Test status change",
        )

        expected = "Status: Ambulatorial → Internado"
        self.assertEqual(str(event), expected)
