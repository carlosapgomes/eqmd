"""S3 R2/R3/R4: audited admin invalidation and correction (HTTP layer)."""

from datetime import timedelta

from django.contrib.admin.models import LogEntry
from django.test import Client, TestCase
from django.utils import timezone

from apps.accounts.models import EqmdCustomUser
from apps.accounts.tests.helpers import create_navigation_user

from ..models import Patient, PatientRecordNumber

BIRTHDAY = timezone.now().date() - timedelta(days=365 * 30)


def _user(username, **extra):
    defaults = {
        "username": username,
        "email": f"{username}@example.com",
        "password": "testpassword123",
        "profession_type": EqmdCustomUser.MEDICAL_DOCTOR,
    }
    defaults.update(extra)
    return create_navigation_user(**defaults)


class AdminInvalidationTests(TestCase):
    def setUp(self):
        self.superuser = _user(
            "s3super", is_superuser=True, is_staff=True, is_active=True
        )
        self.staff = _user("s3staff", is_staff=True, is_active=True)
        self.inactive_super = _user(
            "s3inactive", is_superuser=True, is_staff=True, is_active=False
        )
        self.patient = Patient.objects.create(
            name="S3 Admin Patient", birthday=BIRTHDAY,
            created_by=self.superuser, updated_by=self.superuser,
        )
        self.old = self.patient.update_current_record_number(
            "111222", self.superuser, "wrong initial"
        )
        self.current = self.patient.update_current_record_number(
            "333444", self.superuser, "second"
        )
        # old is historical, current is current
        self.client = Client()
        self.client.force_login(self.superuser)

    def _invalidate_url(self, record=None):
        record = record or self.old
        return f"/admin/patients/patientrecordnumber/{record.pk}/invalidate/"

    def _correct_url(self, record=None):
        record = record or self.current
        return f"/admin/patients/patientrecordnumber/{record.pk}/correct/"

    def test_invalidate_get_does_not_mutate_and_post_preserves_original(self):
        response = self.client.get(self._invalidate_url())
        self.assertEqual(response.status_code, 200)
        self.old.refresh_from_db()
        self.assertIsNone(self.old.invalidated_at)
        response = self.client.post(
            self._invalidate_url(),
            {"invalidation_reason": "numero de outra pessoa"},
        )
        self.assertIn(response.status_code, (200, 302))
        self.old.refresh_from_db()
        self.assertIsNotNone(self.old.invalidated_at)
        self.assertEqual(self.old.invalidated_by_id, self.superuser.pk)
        self.assertEqual(self.old.invalidation_reason, "numero de outra pessoa")
        # original value/owner/reason preserved
        self.assertEqual(self.old.record_number, "111222")
        self.assertEqual(self.old.patient_id, self.patient.pk)
        self.assertEqual(self.old.change_reason, "wrong initial")
        self.assertFalse(self.old.is_current)
        # current untouched
        self.current.refresh_from_db()
        self.assertTrue(self.current.is_current)
        self.assertIsNone(self.current.invalidated_at)
        # LogEntry exists
        self.assertTrue(
            LogEntry.objects.filter(object_id=str(self.old.pk)).exists()
        )

    def test_missing_and_whitespace_reason_rejected_without_mutation(self):
        for payload in ({}, {"invalidation_reason": ""}, {"invalidation_reason": "  \t "}):
            response = self.client.post(self._invalidate_url(), payload)
            self.assertEqual(response.status_code, 400)
            self.old.refresh_from_db()
            self.assertIsNone(self.old.invalidated_at)

    def test_staff_and_inactive_and_anonymous_denied(self):
        # staff (not superuser) denied on GET and POST
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self._invalidate_url()).status_code, 403)
        self.assertEqual(
            self.client.post(
                self._invalidate_url(), {"invalidation_reason": "x"}
            ).status_code,
            403,
        )
        self.old.refresh_from_db()
        self.assertIsNone(self.old.invalidated_at)
        # inactive superuser cannot even log in via force_login path check:
        # service-level check is covered in transactions tests; here anonymous
        self.client.logout()
        response = self.client.get(self._invalidate_url())
        self.assertIn(response.status_code, (302, 403))
        self.old.refresh_from_db()
        self.assertIsNone(self.old.invalidated_at)

    def test_csrf_required_for_post(self):
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.superuser)
        response = csrf_client.post(
            self._invalidate_url(), {"invalidation_reason": "sem csrf"}
        )
        self.assertEqual(response.status_code, 403)
        self.old.refresh_from_db()
        self.assertIsNone(self.old.invalidated_at)

    def test_invalidated_row_ordinary_admin_edit_forbidden(self):
        self.client.post(
            self._invalidate_url(), {"invalidation_reason": "erro"}
        )
        change_url = f"/admin/patients/patientrecordnumber/{self.old.pk}/change/"
        self.assertEqual(self.client.get(change_url).status_code, 403)
        response = self.client.post(
            change_url,
            {
                "patient": str(self.patient.pk),
                "record_number": "111222",
                "change_reason": "tampered",
                "effective_date": timezone.localtime(self.old.effective_date).strftime("%Y-%m-%dT%H:%M"),
            },
        )
        self.assertEqual(response.status_code, 403)
        self.old.refresh_from_db()
        self.assertEqual(self.old.change_reason, "wrong initial")

    def test_correct_current_to_hospital_number(self):
        response = self.client.post(
            self._correct_url(),
            {
                "invalidation_reason": "prontuario errado",
                "replacement_type": "hospital",
                "new_record_number": "555666",
            },
        )
        self.assertIn(response.status_code, (200, 302))
        self.current.refresh_from_db()
        self.assertIsNotNone(self.current.invalidated_at)
        self.assertFalse(self.current.is_current)
        new = PatientRecordNumber.objects.get(record_number="555666")
        self.assertTrue(new.is_current)
        self.assertEqual(new.change_kind, "error_correction")
        self.assertEqual(new.patient_id, self.patient.pk)
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.current_record_number, "555666")

    def test_correct_current_to_generated_duplicate(self):
        response = self.client.post(
            self._correct_url(),
            {
                "invalidation_reason": "duplicado retido",
                "replacement_type": "duplicate",
                # arbitrary manual DUP input must be ignored
                "new_record_number": "DUP-9999",
            },
        )
        self.assertIn(response.status_code, (200, 302))
        self.current.refresh_from_db()
        self.assertIsNotNone(self.current.invalidated_at)
        new = PatientRecordNumber.objects.get(is_current=True)
        self.assertTrue(new.record_number.upper().startswith("DUP-"))
        self.assertNotEqual(new.record_number, "DUP-9999")
        self.assertEqual(new.change_kind, "error_correction")

    def test_staff_denied_correction_server_side(self):
        self.client.force_login(self.staff)
        response = self.client.post(
            self._correct_url(),
            {
                "invalidation_reason": "x",
                "replacement_type": "hospital",
                "new_record_number": "777888",
            },
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(PatientRecordNumber.objects.filter(record_number="777888").exists())
        self.current.refresh_from_db()
        self.assertIsNone(self.current.invalidated_at)

    def test_repeat_invalidation_preserves_first_decision(self):
        self.client.post(self._invalidate_url(), {"invalidation_reason": "primeiro"})
        first = PatientRecordNumber.objects.get(pk=self.old.pk)
        first_at = first.invalidated_at
        self.client.post(self._invalidate_url(), {"invalidation_reason": "segundo"})
        self.old.refresh_from_db()
        self.assertEqual(self.old.invalidation_reason, "primeiro")
        self.assertEqual(self.old.invalidated_by_id, self.superuser.pk)
        self.assertEqual(self.old.invalidated_at, first_at)

    def test_add_permission_remains_closed(self):
        response = self.client.get("/admin/patients/patientrecordnumber/add/")
        self.assertIn(response.status_code, (302, 403, 404))

    def test_change_page_links_reach_confirmation_views(self):
        import re

        for record, expected in (
            (self.old, "invalidate"),
            (self.current, "correct"),
        ):
            response = self.client.get(
                f"/admin/patients/patientrecordnumber/{record.pk}/change/"
            )
            self.assertEqual(response.status_code, 200)
            hrefs = re.findall(rb'href="([^"]+)"', response.content)
            decoded = [h.decode() for h in hrefs]
            target = f"/admin/patients/patientrecordnumber/{record.pk}/{expected}/"
            self.assertIn(target, decoded)
            self.assertNotIn(
                f"/admin/patients/patientrecordnumber/{record.pk}/change/{expected}/",
                decoded,
            )
            follow = self.client.get(target)
            self.assertEqual(follow.status_code, 200)

    def test_success_redirects_to_scoped_changelist(self):
        expected_url = (
            "/admin/patients/patientrecordnumber/"
            f"?patient__id__exact={self.patient.pk}"
        )
        response = self.client.post(
            self._invalidate_url(), {"invalidation_reason": "erro"}, follow=False
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, expected_url)
        followed = self.client.post(
            self._invalidate_url(), {"invalidation_reason": "erro"}, follow=True
        )
        self.assertEqual(followed.status_code, 200)
        self.assertEqual(followed.redirect_chain, [(expected_url, 302)])
        self.assertEqual(
            {str(r.pk) for r in followed.context["cl"].queryset},
            {str(self.old.pk), str(self.current.pk)},
        )
        messages = [m.message for m in followed.context["messages"]]
        self.assertTrue(any("invalidada" in m for m in messages))
        # correction also lands on the same scoped changelist
        other_patient = Patient.objects.create(
            name="S3 Other Patient", birthday=BIRTHDAY,
            created_by=self.superuser, updated_by=self.superuser,
        )
        other_patient.update_current_record_number("888999", self.superuser, "x")
        response = self.client.post(
            self._correct_url(),
            {
                "invalidation_reason": "corrige",
                "replacement_type": "hospital",
                "new_record_number": "555666",
            },
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.redirect_chain, [(expected_url, 302)])
        self.assertEqual(
            {str(r.pk) for r in response.context["cl"].queryset},
            {
                str(self.old.pk),
                str(self.current.pk),
                str(PatientRecordNumber.objects.get(record_number="555666").pk),
            },
        )
        messages = [m.message for m in response.context["messages"]]
        self.assertTrue(any("Correção" in m for m in messages))

    def test_direct_service_requires_superuser(self):
        from django.core.exceptions import PermissionDenied

        from ..services.record_identity.invalidation import invalidate_assignment

        with self.assertRaises(PermissionDenied):
            invalidate_assignment(self.old, actor=self.staff, reason="x")
        with self.assertRaises(PermissionDenied):
            invalidate_assignment(self.old, actor=self.inactive_super, reason="x")
        self.old.refresh_from_db()
        self.assertIsNone(self.old.invalidated_at)
