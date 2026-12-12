from datetime import timedelta

from django.contrib.admin.sites import AdminSite
from django.contrib.auth import get_user_model
from django.test import Client, RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.tests.helpers import create_navigation_user

from ..admin import PatientAdmissionAdmin
from ..models import Patient, PatientAdmission, PatientRecordNumber

User = get_user_model()


class PatientAPITests(TestCase):
    def setUp(self):
        from django.contrib.auth.models import Permission
        from django.contrib.contenttypes.models import ContentType

        self.user = create_navigation_user(
            username="testuser",
            email="test@example.com",
            password="testpass123",
            profession_type=User.MEDICAL_DOCTOR,
        )

        # Grant necessary permissions by creating them if they don't exist
        models = [Patient, PatientRecordNumber, PatientAdmission]

        for model in models:
            content_type = ContentType.objects.get_for_model(model)
            for action in ["view"]:
                perm, _created = Permission.objects.get_or_create(
                    codename=f"{action}_{model._meta.model_name}",
                    name=f"Can {action} {model._meta.verbose_name}",
                    content_type=content_type,
                )
                self.user.user_permissions.add(perm)

        self.client = Client()
        self.client.force_login(self.user)

        self.patient = Patient.objects.create(
            name="Test Patient",
            birthday=timezone.now().date() - timedelta(days=365 * 30),
            gender=Patient.GenderChoices.MALE,
            created_by=self.user,
            updated_by=self.user,
        )

    def test_patient_record_numbers_api(self):
        """Test patient record numbers API endpoint"""
        # Create record numbers
        PatientRecordNumber.objects.create(
            patient=self.patient,
            record_number="REC001",
            is_current=False,
            created_by=self.user,
            updated_by=self.user,
        )
        PatientRecordNumber.objects.create(
            patient=self.patient,
            record_number="REC002",
            is_current=True,
            previous_record_number="REC001",
            created_by=self.user,
            updated_by=self.user,
        )

        url = reverse(
            "patients:api_patient_record_numbers",
            kwargs={"patient_id": self.patient.pk},
        )
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        data = response.json()

        self.assertEqual(data["patient_id"], str(self.patient.pk))
        self.assertEqual(data["current_record_number"], "REC002")
        self.assertEqual(data["gender"], Patient.GenderChoices.MALE)
        self.assertEqual(data["gender_display"], "Masculino")
        self.assertEqual(len(data["records"]), 2)

        # Check current record is first
        self.assertTrue(data["records"][0]["is_current"])
        self.assertEqual(data["records"][0]["record_number"], "REC002")

    def test_record_number_lookup_api(self):
        """Test record number lookup API"""
        PatientRecordNumber.objects.create(
            patient=self.patient,
            record_number="LOOKUP123",
            is_current=True,
            created_by=self.user,
            updated_by=self.user,
        )

        url = reverse(
            "patients:api_record_number_lookup", kwargs={"record_number": "LOOKUP123"}
        )
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        data = response.json()

        self.assertTrue(data["found"])
        self.assertEqual(data["patient"]["id"], str(self.patient.pk))
        self.assertEqual(data["patient"]["name"], self.patient.name)
        self.assertEqual(data["patient"]["gender"], Patient.GenderChoices.MALE)
        self.assertEqual(data["patient"]["gender_display"], "Masculino")

    def test_patient_admissions_api(self):
        """Test patient admissions API endpoint"""
        PatientAdmission.objects.create(
            patient=self.patient,
            admission_datetime=timezone.now() - timedelta(days=2),
            admission_type="emergency",
            initial_bed="A101",
            created_by=self.user,
            updated_by=self.user,
        )

        url = reverse(
            "patients:api_patient_admissions", kwargs={"patient_id": self.patient.pk}
        )
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        data = response.json()

        self.assertEqual(data["patient_id"], str(self.patient.pk))
        self.assertEqual(data["gender"], Patient.GenderChoices.MALE)
        self.assertEqual(data["gender_display"], "Masculino")
        self.assertTrue(data["is_currently_admitted"])
        self.assertEqual(len(data["admissions"]), 1)

        admission_data = data["admissions"][0]
        self.assertEqual(admission_data["admission_type"], "emergency")
        self.assertEqual(admission_data["initial_bed"], "A101")
        self.assertTrue(admission_data["is_active"])

    def test_patient_search_api(self):
        """Test enhanced patient search API"""
        # Create record number for search
        PatientRecordNumber.objects.create(
            patient=self.patient,
            record_number="SEARCH456",
            is_current=True,
            created_by=self.user,
            updated_by=self.user,
        )

        url = reverse("patients:api_patient_search")

        # Search by name
        response = self.client.get(url, {"q": "Test Patient"})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data["results"]), 1)

        # Search by record number
        response = self.client.get(url, {"q": "SEARCH456"})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data["results"]), 1)
        self.assertEqual(data["results"][0]["current_record_number"], "SEARCH456")
        self.assertEqual(data["results"][0]["gender"], Patient.GenderChoices.MALE)
        self.assertEqual(data["results"][0]["gender_display"], "Masculino")

    def test_record_number_lookup_historical(self):
        """Test lookup for historical record numbers"""
        # Create historical record
        PatientRecordNumber.objects.create(
            patient=self.patient,
            record_number="HIST001",
            is_current=False,
            created_by=self.user,
            updated_by=self.user,
        )

        url = reverse(
            "patients:api_record_number_lookup", kwargs={"record_number": "HIST001"}
        )
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        data = response.json()

        self.assertTrue(data["found"])
        self.assertTrue(data["is_historical"])
        self.assertEqual(data["patient"]["historical_record_number"], "HIST001")
        self.assertEqual(data["patient"]["gender"], Patient.GenderChoices.MALE)
        self.assertEqual(data["patient"]["gender_display"], "Masculino")

    def test_record_number_lookup_not_found(self):
        """Test lookup for non-existent record number"""
        url = reverse(
            "patients:api_record_number_lookup", kwargs={"record_number": "NONEXISTENT"}
        )
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertFalse(data["found"])

    def test_admission_detail_api(self):
        """Test admission detail API"""
        admission = PatientAdmission.objects.create(
            patient=self.patient,
            admission_datetime=timezone.now() - timedelta(days=1),
            admission_type="scheduled",
            initial_bed="B201",
            admission_diagnosis="Test diagnosis",
            created_by=self.user,
            updated_by=self.user,
        )

        url = reverse(
            "patients:api_admission_detail", kwargs={"admission_id": admission.pk}
        )
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        data = response.json()

        self.assertEqual(data["id"], str(admission.pk))
        self.assertEqual(data["patient"]["id"], str(self.patient.pk))
        self.assertEqual(data["admission_type"], "scheduled")
        self.assertEqual(data["initial_bed"], "B201")
        self.assertFalse("discharge_datetime" in data)

    def test_admission_detail_discharged(self):
        """Test admission detail API for discharged patient"""
        admission = PatientAdmission.objects.create(
            patient=self.patient,
            admission_datetime=timezone.now() - timedelta(days=5),
            admission_type="emergency",
            initial_bed="A101",
            discharge_datetime=timezone.now() - timedelta(days=1),
            discharge_type="medical",
            final_bed="A101",
            discharge_diagnosis="Recovered",
            created_by=self.user,
            updated_by=self.user,
        )

        url = reverse(
            "patients:api_admission_detail", kwargs={"admission_id": admission.pk}
        )
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        data = response.json()

        self.assertEqual(data["discharge_type"], "medical")
        self.assertEqual(data["stay_duration_days"], 4)
        self.assertIn("discharged_by", data)
        self.assertIsNone(data["discharged_by"])

    def test_admission_detail_discharged_with_author(self):
        """Test admission detail API formats discharged_by full name and username fallback."""
        doctor_named = create_navigation_user(
            username="dr_named",
            email="dr_named@example.com",
            password="testpass123",
            first_name="Maria",
            last_name="Silva",
            profession_type=User.MEDICAL_DOCTOR,
        )
        doctor_username_only = create_navigation_user(
            username="dr_username",
            email="dr_username@example.com",
            password="testpass123",
            first_name="",
            last_name="",
            profession_type=User.MEDICAL_DOCTOR,
        )
        admission_named = PatientAdmission.objects.create(
            patient=self.patient,
            admission_datetime=timezone.now() - timedelta(days=5),
            admission_type="emergency",
            initial_bed="A101",
            discharge_datetime=timezone.now() - timedelta(days=2),
            discharge_type="medical",
            final_bed="A101",
            created_by=self.user,
            updated_by=self.user,
            discharged_by=doctor_named,
        )
        admission_username = PatientAdmission.objects.create(
            patient=self.patient,
            admission_datetime=timezone.now() - timedelta(days=10),
            admission_type="emergency",
            initial_bed="A102",
            discharge_datetime=timezone.now() - timedelta(days=7),
            discharge_type="medical",
            final_bed="A102",
            created_by=self.user,
            updated_by=self.user,
            discharged_by=doctor_username_only,
        )

        resp_named = self.client.get(
            reverse(
                "patients:api_admission_detail",
                kwargs={"admission_id": admission_named.pk},
            )
        )
        self.assertEqual(resp_named.status_code, 200)
        self.assertEqual(resp_named.json()["discharged_by"], "Maria Silva")

        resp_username = self.client.get(
            reverse(
                "patients:api_admission_detail",
                kwargs={"admission_id": admission_username.pk},
            )
        )
        self.assertEqual(resp_username.status_code, 200)
        self.assertEqual(resp_username.json()["discharged_by"], "dr_username")

    def test_patient_admissions_api_discharged_author_and_legacy_none(self):
        """Test patient admissions API includes discharged_by with None tolerance."""
        doctor = create_navigation_user(
            username="dr_alta",
            email="dr_alta@example.com",
            password="testpass123",
            first_name="Carlos",
            last_name="Souza",
            profession_type=User.MEDICAL_DOCTOR,
        )
        PatientAdmission.objects.create(
            patient=self.patient,
            admission_datetime=timezone.now() - timedelta(days=3),
            admission_type="emergency",
            initial_bed="A101",
            discharge_datetime=timezone.now() - timedelta(days=1),
            discharge_type="medical",
            final_bed="A101",
            created_by=self.user,
            updated_by=self.user,
            discharged_by=doctor,
        )
        PatientAdmission.objects.create(
            patient=self.patient,
            admission_datetime=timezone.now() - timedelta(days=10),
            admission_type="scheduled",
            initial_bed="B102",
            discharge_datetime=timezone.now() - timedelta(days=8),
            discharge_type="medical",
            final_bed="B102",
            created_by=self.user,
            updated_by=self.user,
            discharged_by=None,
        )

        url = reverse(
            "patients:api_patient_admissions", kwargs={"patient_id": self.patient.pk}
        )
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        admissions = response.json()["admissions"]
        self.assertEqual(len(admissions), 2)
        self.assertEqual(admissions[0]["discharged_by"], "Carlos Souza")
        self.assertIn("discharged_by", admissions[1])
        self.assertIsNone(admissions[1]["discharged_by"])

    def test_patient_search_pagination(self):
        """Test patient search API pagination"""
        # Create multiple patients
        for i in range(25):
            Patient.objects.create(
                name=f"Test Patient {i}",
                birthday=timezone.now().date() - timedelta(days=365 * 30),
                gender=Patient.GenderChoices.FEMALE,
                created_by=self.user,
                updated_by=self.user,
            )

        url = reverse("patients:api_patient_search")
        response = self.client.get(url, {"q": "Test", "per_page": 10, "page": 1})

        self.assertEqual(response.status_code, 200)
        data = response.json()

        self.assertEqual(len(data["results"]), 10)
        self.assertEqual(data["total"], 26)  # 25 created + 1 from setUp
        self.assertEqual(data["total_pages"], 3)
        self.assertTrue(data["has_next"])
        self.assertFalse(data["has_previous"])

    def test_permission_denied(self):
        """Test permission checks on API endpoints"""
        # Create user without permissions
        no_perm_user = create_navigation_user(
            username="noperm",
            email="noperm@example.com",
            password="testpass123",
            profession_type=User.STUDENT,
        )
        self.client.force_login(no_perm_user)

        # User doesn't have view_patient permission by default

        url = reverse(
            "patients:api_patient_record_numbers",
            kwargs={"patient_id": self.patient.pk},
        )
        response = self.client.get(url)

        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["error"], "Permission denied")

    def test_empty_search(self):
        """Test empty search query"""
        url = reverse("patients:api_patient_search")
        response = self.client.get(url, {"q": ""})

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["results"], [])
        self.assertEqual(data["total"], 0)


class PatientAdmissionAdminTests(TestCase):
    def setUp(self):
        self.admin_user = create_navigation_user(
            username="admin_user",
            email="admin@example.com",
            password="testpass123",
            profession_type=User.MEDICAL_DOCTOR,
        )
        self.other_doctor = create_navigation_user(
            username="other_doc",
            email="other@example.com",
            password="testpass123",
            profession_type=User.MEDICAL_DOCTOR,
        )
        self.patient = Patient.objects.create(
            name="Admin Test Patient",
            birthday=timezone.now().date() - timedelta(days=365 * 40),
            gender=Patient.GenderChoices.FEMALE,
            created_by=self.admin_user,
            updated_by=self.admin_user,
        )
        self.model_admin = PatientAdmissionAdmin(PatientAdmission, AdminSite())
        self.factory = RequestFactory()

    def _make_request(self, user):
        request = self.factory.post("/admin/patients/patientadmission/")
        request.user = user
        return request

    def test_fieldsets_expose_discharged_by(self):
        fieldset_fields = {
            field
            for _title, options in self.model_admin.fieldsets
            for field in options["fields"]
        }
        self.assertIn("discharged_by", fieldset_fields)

    def test_save_model_assigns_request_user_on_discharge_transition(self):
        admission = PatientAdmission.objects.create(
            patient=self.patient,
            admission_datetime=timezone.now() - timedelta(days=2),
            admission_type="emergency",
            initial_bed="A101",
            created_by=self.other_doctor,
            updated_by=self.other_doctor,
        )
        admission.discharge_datetime = timezone.now()
        admission.discharge_type = "medical"
        admission.final_bed = "A101"

        self.model_admin.save_model(
            self._make_request(self.admin_user), admission, form=None, change=True
        )
        admission.refresh_from_db()

        self.assertEqual(admission.discharged_by, self.admin_user)
        self.assertEqual(admission.updated_by, self.admin_user)

    def test_save_model_preserves_explicit_discharged_by_on_discharge_transition(self):
        admission = PatientAdmission.objects.create(
            patient=self.patient,
            admission_datetime=timezone.now() - timedelta(days=2),
            admission_type="emergency",
            initial_bed="A101",
            created_by=self.admin_user,
            updated_by=self.admin_user,
        )
        admission.discharge_datetime = timezone.now()
        admission.discharge_type = "medical"
        admission.final_bed = "A101"
        admission.discharged_by = self.other_doctor

        self.model_admin.save_model(
            self._make_request(self.admin_user), admission, form=None, change=True
        )
        admission.refresh_from_db()

        self.assertEqual(admission.discharged_by, self.other_doctor)

    def test_save_model_clears_discharged_by_when_discharge_datetime_removed(self):
        admission = PatientAdmission.objects.create(
            patient=self.patient,
            admission_datetime=timezone.now() - timedelta(days=3),
            admission_type="emergency",
            initial_bed="A101",
            discharge_datetime=timezone.now() - timedelta(days=1),
            discharge_type="medical",
            final_bed="A101",
            created_by=self.other_doctor,
            updated_by=self.other_doctor,
            discharged_by=self.other_doctor,
        )
        admission.discharge_datetime = None
        admission.discharge_type = ""
        admission.final_bed = ""

        self.model_admin.save_model(
            self._make_request(self.admin_user), admission, form=None, change=True
        )
        admission.refresh_from_db()

        self.assertIsNone(admission.discharged_by)

    def test_save_model_does_not_overwrite_legacy_none_on_later_edit(self):
        admission = PatientAdmission.objects.create(
            patient=self.patient,
            admission_datetime=timezone.now() - timedelta(days=3),
            admission_type="emergency",
            initial_bed="A101",
            discharge_datetime=timezone.now() - timedelta(days=1),
            discharge_type="medical",
            final_bed="A101",
            created_by=self.other_doctor,
            updated_by=self.other_doctor,
            discharged_by=None,
        )
        admission.discharge_diagnosis = "Updated diagnosis"

        self.model_admin.save_model(
            self._make_request(self.admin_user), admission, form=None, change=True
        )
        admission.refresh_from_db()

        self.assertIsNone(admission.discharged_by)

    def test_save_model_on_create_with_discharge_sets_request_user(self):
        admission = PatientAdmission(
            patient=self.patient,
            admission_datetime=timezone.now() - timedelta(days=2),
            admission_type="emergency",
            initial_bed="A101",
            discharge_datetime=timezone.now() - timedelta(days=1),
            discharge_type="medical",
            final_bed="A101",
        )

        self.model_admin.save_model(
            self._make_request(self.admin_user), admission, form=None, change=False
        )
        admission.refresh_from_db()

        self.assertEqual(admission.created_by, self.admin_user)
        self.assertEqual(admission.discharged_by, self.admin_user)
