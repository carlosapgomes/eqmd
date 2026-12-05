"""S2 R1: transition classification for new assignments; legacy unknown."""

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import EqmdCustomUser
from apps.accounts.tests.helpers import create_navigation_user

from ..forms import PatientForm
from ..models import Patient, PatientRecordNumber

BIRTHDAY = timezone.now().date() - timedelta(days=365 * 30)


def _doctor(username="classdoc"):
    return create_navigation_user(
        username=username,
        email=f"{username}@example.com",
        password="testpassword",
        profession_type=EqmdCustomUser.MEDICAL_DOCTOR,
    )


def _patient(user, name="Class Patient"):
    return Patient.objects.create(
        name=name, birthday=BIRTHDAY, created_by=user, updated_by=user
    )


class ClassificationTests(TestCase):
    def setUp(self):
        self.user = _doctor()

    def _creation_form(self, number=None, temporary=False):
        data = {
            "name": "New Class Patient",
            "birthday": BIRTHDAY.isoformat(),
            "gender": Patient.GenderChoices.NOT_INFORMED,
        }
        if temporary:
            data["use_temporary_record"] = "on"
            data["temporary_record_reason"] = "sem definitivo"
        else:
            data["initial_record_number"] = number
        form = PatientForm(data)
        form.instance.created_by = self.user
        form.instance.updated_by = self.user
        form.current_user = self.user
        return form

    def test_initial_definitive_classification(self):
        form = self._creation_form("123456")
        self.assertTrue(form.is_valid(), form.errors)
        patient = form.save()
        record = patient.record_numbers.get()
        self.assertEqual(record.change_kind, "initial")

    def test_initial_temporary_classification(self):
        form = self._creation_form(temporary=True)
        self.assertTrue(form.is_valid(), form.errors)
        patient = form.save()
        record = patient.record_numbers.get()
        self.assertEqual(record.change_kind, "initial")
        self.assertTrue(record.record_number.startswith("TMP-"))

    def test_temporary_regularization_classification(self):
        patient = _patient(self.user)
        patient.update_current_record_number("TMP-ABC12345", self.user, "tmp", _allow_tmp=True) if False else None
        # create TMP via direct trusted creation (server generator path)
        from ..services.temporary_record import generate_temporary_record_number
        tmp = generate_temporary_record_number()
        PatientRecordNumber.objects.create(patient=patient, record_number=tmp, is_current=True, created_by=self.user, updated_by=self.user)
        patient.current_record_number = tmp
        patient.save(update_fields=["current_record_number"])
        new = patient.update_current_record_number("654321", self.user, "regulariza")
        self.assertEqual(new.change_kind, "temporary_regularization")
        old = PatientRecordNumber.objects.get(record_number=tmp)
        self.assertFalse(old.is_current)

    def test_hospital_update_classification_and_legacy_unknown(self):
        legacy = PatientRecordNumber.objects.create(
            patient=_patient(self.user, "Legacy Owner"),
            record_number="0012345/6",
            is_current=False,
            created_by=self.user,
            updated_by=self.user,
        )
        self.assertEqual(legacy.change_kind, "legacy_unknown")
        patient = _patient(self.user)
        first = patient.update_current_record_number("111222", self.user, "inicial")
        self.assertEqual(first.change_kind, "initial")
        second = patient.update_current_record_number("333444", self.user, "troca")
        self.assertEqual(second.change_kind, "hospital_update")
        first.refresh_from_db()
        self.assertFalse(first.is_current)

    def test_change_kind_not_editable_via_metadata_form(self):
        patient = _patient(self.user)
        record = patient.update_current_record_number("111222", self.user, "inicial")
        from ..forms import PatientRecordNumberForm
        data = {
            "record_number": "111222",
            "change_reason": "edited",
            "effective_date": timezone.localtime(record.effective_date).strftime("%Y-%m-%dT%H:%M"),
            "change_kind": "error_correction",
        }
        form = PatientRecordNumberForm(instance=record, data=data, patient=patient, user=self.user)
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()
        saved.refresh_from_db()
        self.assertEqual(saved.change_kind, "initial")
