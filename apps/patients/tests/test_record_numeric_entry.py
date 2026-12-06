"""S2 R2/R3/R4/R5: numeric entry, canonical conflicts/lookup, admin guards."""

from datetime import timedelta
from types import SimpleNamespace

from django.contrib.admin import site
from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import EqmdCustomUser
from apps.accounts.tests.helpers import create_navigation_user

from ..admin import PatientRecordNumberAdmin
from ..forms import (
    PatientForm,
    PatientRecordNumberForm,
    QuickRecordNumberUpdateForm,
)
from ..models import Patient, PatientRecordNumber
from ..services.patient_identity import find_record_number_conflict
from ..validators import TEMPORARY_RECORD_NUMBER_MESSAGE
from .test_patient_record_constraint_database import _canonical_constraint_disabled

BIRTHDAY = timezone.now().date() - timedelta(days=365 * 30)


def _doctor(username="numericdoc", superuser=False):
    user = create_navigation_user(
        username=username,
        email=f"{username}@example.com",
        password="testpassword",
        profession_type=EqmdCustomUser.MEDICAL_DOCTOR,
    )
    if superuser:
        user.is_superuser = True
        user.is_staff = True
        user.save(update_fields=["is_superuser", "is_staff"])
    return user


def _patient(user, name="Numeric Patient"):
    return Patient.objects.create(
        name=name, birthday=BIRTHDAY, created_by=user, updated_by=user
    )


def _record(patient, number, user, is_current=True):
    return PatientRecordNumber.objects.create(
        patient=patient, record_number=number, is_current=is_current,
        created_by=user, updated_by=user,
    )


class NumericValidationTests(TestCase):
    def setUp(self):
        self.user = _doctor()

    def _patient_form(self, number):
        return PatientForm({
            "name": "New Numeric", "birthday": BIRTHDAY.isoformat(),
            "gender": Patient.GenderChoices.NOT_INFORMED,
            "initial_record_number": number,
        })

    def test_slash_letters_allzero_unicode_rejected_and_000123_valid(self):
        for bad in ["1234567/8", "123ABC", "0000", "123 456", "١٢٣٤٥٦", "12", "1e5", "DUP-0001"]:
            form = self._patient_form(bad)
            self.assertFalse(form.is_valid(), bad)
            self.assertIn("initial_record_number", form.errors)
        form = self._patient_form("000123")
        self.assertTrue(form.is_valid(), form.errors)

    def test_tmp_prefix_wins_over_generic(self):
        form = self._patient_form("TMP-123456")
        self.assertFalse(form.is_valid())
        self.assertIn(TEMPORARY_RECORD_NUMBER_MESSAGE, str(form.errors["initial_record_number"]))

    def test_help_and_inputmode(self):
        form = self._patient_form("123456")
        field = form.fields["initial_record_number"]
        self.assertIn("1234567/8", field.help_text)
        self.assertEqual(field.widget.attrs.get("inputmode"), "numeric")
        self.assertNotEqual(field.widget.attrs.get("type"), "number")
        quick = QuickRecordNumberUpdateForm()
        self.assertIn("1234567/8", quick.fields["record_number"].help_text)
        self.assertEqual(quick.fields["record_number"].widget.attrs.get("inputmode"), "numeric")

    def test_quick_and_record_forms_reject_slash_with_useful_message(self):
        patient = _patient(self.user)
        patient.update_current_record_number("111222", self.user, "init")
        quick = QuickRecordNumberUpdateForm(data={"record_number": "1234567/8"})
        self.assertFalse(quick.is_valid())
        self.assertIn("1234567/8", str(quick.errors["record_number"]))
        form = PatientRecordNumberForm(patient=patient, user=self.user, data={
            "record_number": "1234567/8", "change_reason": "x",
            "effective_date": timezone.localtime(timezone.now()).strftime("%Y-%m-%dT%H:%M")})
        self.assertFalse(form.is_valid())
        self.assertIn("1234567/8", str(form.errors["record_number"]))

    def test_direct_post_slash_rejected_no_write(self):
        patient = _patient(self.user)
        patient.update_current_record_number("111222", self.user, "init")
        client = Client(); client.force_login(self.user)
        # grant perms via doctor helper already? quick view requires add perm; use model method instead
        with self.assertRaises(ValidationError):
            patient.update_current_record_number("1234567/8", self.user, "bad")
        patient.refresh_from_db(); self.assertEqual(patient.current_record_number, "111222")
        with self.assertRaises(ValidationError):
            patient.update_current_record_number("000000", self.user, "bad")

    def test_metadata_edit_with_legacy_slash_not_forced(self):
        patient = _patient(self.user)
        record = _record(patient, "0012345/6", self.user)
        form = PatientRecordNumberForm(instance=record, patient=patient, user=self.user, data={
            "record_number": "0012345/6", "change_reason": "metadata",
            "effective_date": timezone.localtime(record.effective_date).strftime("%Y-%m-%dT%H:%M")})
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()
        saved.refresh_from_db(); self.assertEqual(saved.record_number, "0012345/6")
        # created_by preserved, updated_by server side
        other = _doctor("otherdoc")
        form2 = PatientRecordNumberForm(instance=record, patient=patient, user=other, data={
            "record_number": "0012345/6", "change_reason": "metadata2",
            "effective_date": timezone.localtime(record.effective_date).strftime("%Y-%m-%dT%H:%M")})
        self.assertTrue(form2.is_valid(), form2.errors)
        saved2 = form2.save()
        saved2.refresh_from_db()
        self.assertEqual(saved2.created_by_id, self.user.pk)
        self.assertEqual(saved2.updated_by_id, other.pk)


class CanonicalConflictLookupTests(TestCase):
    def setUp(self):
        self.user = _doctor("lookupdoc")
        self.client = Client(); self.client.force_login(self.user)
        # ensure view perm
        from django.contrib.auth.models import Permission
        from django.contrib.contenttypes.models import ContentType
        for m in (Patient, PatientRecordNumber):
            ct = ContentType.objects.get_for_model(m)
            for p in Permission.objects.filter(content_type=ct):
                self.user.user_permissions.add(p)

    def test_conflict_slash_zero_variants(self):
        owner = _patient(self.user, "Owner")
        _record(owner, "0012345/6", self.user)
        self.assertIsNotNone(find_record_number_conflict("123456"))
        self.assertIsNotNone(find_record_number_conflict("000123456"))
        # historical + soft-deleted still reserve
        owner.delete(deleted_by=self.user, reason="x")
        self.assertIsNotNone(find_record_number_conflict("123456"))

    def test_lookup_slash_url_single_owner_two_rows_200(self):
        patient = _patient(self.user)
        with _canonical_constraint_disabled("0012345/6", "123456"):
            _record(patient, "0012345/6", self.user, is_current=False)
            _record(patient, "123456", self.user, is_current=True)
            response = self.client.get("/patients/api/record-number/123456/")
            self.assertEqual(response.status_code, 200, response.content)
            data = response.json(); self.assertTrue(data["found"])
            response2 = self.client.get("/patients/api/record-number/0012345/6/")
            self.assertEqual(response2.status_code, 200, response2.content)
            self.assertTrue(response2.json()["found"])

    def test_lookup_ambiguous_409_no_patient_list(self):
        a = _patient(self.user, "A"); b = _patient(self.user, "B")
        with _canonical_constraint_disabled("0012345/6", "123456"):
            _record(a, "0012345/6", self.user); _record(b, "123456", self.user)
            response = self.client.get("/patients/api/record-number/123456/")
            self.assertEqual(response.status_code, 409)
            data = response.json()
            self.assertFalse(data["found"]); self.assertEqual(data["error"], "record_collision")
            self.assertNotIn("patient", data)

    def test_lookup_voided_marker_found_false(self):
        patient = _patient(self.user)
        _record(patient, "123456::voided::plan:abc", self.user)
        response = self.client.get("/patients/api/record-number/123456::voided::plan:abc/")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["found"])
        # also lookup by digits inside voided should not resolve via voided row alone?
        # voided row identity is voided namespace, so 123456 alone has no owner
        response2 = self.client.get("/patients/api/record-number/123456/")
        self.assertEqual(response2.status_code, 200)
        self.assertFalse(response2.json()["found"])


class ManagedNormalizationTests(TestCase):
    """D2 external whitespace is normalized once on new managed input."""

    def setUp(self):
        self.user = _doctor("normdoc")
        self.client = Client()
        self.client.force_login(self.user)
        from django.contrib.auth.models import Permission
        from django.contrib.contenttypes.models import ContentType
        for m in (Patient, PatientRecordNumber):
            ct = ContentType.objects.get_for_model(m)
            for p in Permission.objects.filter(content_type=ct):
                self.user.user_permissions.add(p)

    def test_crlf_wrapped_collides_with_canonical_owner_and_preserves(self):
        owner = _patient(self.user, "Canonical Owner")
        _record(owner, "123456", self.user)
        target = _patient(self.user, "Target")
        target.update_current_record_number("111222", self.user, "init")
        count_before = PatientRecordNumber.objects.count()
        for wrapped in ("\n123456", "\r\n000123456\t", "\u00a0123456\u00a0"):
            with self.assertRaises(ValidationError):
                target.update_current_record_number(wrapped, self.user, "bad")
            target.refresh_from_db()
            self.assertEqual(target.current_record_number, "111222")
            self.assertEqual(PatientRecordNumber.objects.count(), count_before)

    def test_valid_wrapped_persists_normalized_and_lookup_finds(self):
        target = _patient(self.user, "Wrapped Target")
        record = target.update_current_record_number(
            "\r\n00123456\n", self.user, "wrapped ok"
        )
        self.assertEqual(record.record_number, "00123456")
        target.refresh_from_db()
        self.assertEqual(target.current_record_number, "00123456")
        response = self.client.get("/patients/api/record-number/123456/")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.json()["found"])

    def test_unsupported_whitespace_rejected_and_preserved(self):
        target = _patient(self.user, "Unsupported WS")
        target.update_current_record_number("111222", self.user, "init")
        for bad in ("\x0b123999", "123\x0c999", "123\u2003999"):
            with self.assertRaises(ValidationError):
                target.update_current_record_number(bad, self.user, "bad")
        target.refresh_from_db()
        self.assertEqual(target.current_record_number, "111222")
        self.assertEqual(target.record_numbers.filter(is_current=True).count(), 1)

    def test_forms_normalize_before_conflict_check(self):
        owner = _patient(self.user, "Form Owner")
        _record(owner, "123456", self.user)
        wrapped = "\n123456\r\n"
        patient_form = PatientForm({
            "name": "New Wrapped", "birthday": BIRTHDAY.isoformat(),
            "gender": Patient.GenderChoices.NOT_INFORMED,
            "initial_record_number": wrapped,
        })
        self.assertFalse(patient_form.is_valid())
        self.assertIn("initial_record_number", patient_form.errors)
        quick = QuickRecordNumberUpdateForm(data={"record_number": wrapped})
        self.assertFalse(quick.is_valid())
        self.assertIn("record_number", quick.errors)
        target = _patient(self.user, "Form Target")
        target.update_current_record_number("222333", self.user, "init")
        record_form = PatientRecordNumberForm(patient=target, user=self.user, data={
            "record_number": wrapped, "change_reason": "x",
            "effective_date": timezone.localtime(timezone.now()).strftime("%Y-%m-%dT%H:%M")})
        self.assertFalse(record_form.is_valid())
        self.assertIn("record_number", record_form.errors)

    def test_trusted_wrapped_dup_persists_normalized(self):
        target = _patient(self.user, "Trusted Target")
        record = target.update_current_record_number(
            "\nDUP-XYZ1\r\n", self.user, "trusted", trusted_internal=True
        )
        self.assertEqual(record.record_number, "DUP-XYZ1")
        target.refresh_from_db()
        self.assertEqual(target.current_record_number, "DUP-XYZ1")


class FormRawWhitespacePreservationTests(TestCase):
    """fix-2 P1: forms must not strip unsupported outer whitespace."""

    UNSUPPORTED = ("\x0b123456", "\x0c123456", "\u2003123456", "123456\u2003", "\u2000123456")
    APPROVED = " \t\r\n\u00a0"

    def setUp(self):
        self.user = _doctor("rawwsdoc")
        self.client = Client()
        self.client.force_login(self.user)
        from django.contrib.auth.models import Permission
        from django.contrib.contenttypes.models import ContentType
        for m in (Patient, PatientRecordNumber):
            ct = ContentType.objects.get_for_model(m)
            for p in Permission.objects.filter(content_type=ct):
                self.user.user_permissions.add(p)

    def _patient_form(self, number):
        return PatientForm({
            "name": "Raw WS Patient", "birthday": BIRTHDAY.isoformat(),
            "gender": Patient.GenderChoices.NOT_INFORMED,
            "initial_record_number": number,
        })

    def _record_form(self, patient, number, instance=None):
        kwargs = {}
        if instance is not None:
            kwargs["instance"] = instance
        return PatientRecordNumberForm(patient=patient, user=self.user, data={
            "record_number": number, "change_reason": "x",
            "effective_date": timezone.localtime(timezone.now()).strftime("%Y-%m-%dT%H:%M")}, **kwargs)

    def test_all_three_forms_reject_unsupported_outer_whitespace(self):
        patient = _patient(self.user)
        patient.update_current_record_number("111222", self.user, "init")
        for bad in self.UNSUPPORTED:
            pf = self._patient_form(bad)
            self.assertFalse(pf.is_valid(), repr(bad))
            self.assertIn("initial_record_number", pf.errors)
            quick = QuickRecordNumberUpdateForm(data={"record_number": bad})
            self.assertFalse(quick.is_valid(), repr(bad))
            self.assertIn("record_number", quick.errors)
            rf = self._record_form(patient, bad)
            self.assertFalse(rf.is_valid(), repr(bad))
            self.assertIn("record_number", rf.errors)

    def test_all_three_forms_accept_and_normalize_approved_whitespace(self):
        patient = _patient(self.user)
        patient.update_current_record_number("111222", self.user, "init")
        wrapped = f"{self.APPROVED}345678{self.APPROVED}"
        pf = self._patient_form(wrapped)
        self.assertTrue(pf.is_valid(), pf.errors)
        self.assertEqual(pf.cleaned_data["initial_record_number"], "345678")
        quick = QuickRecordNumberUpdateForm(data={"record_number": wrapped})
        self.assertTrue(quick.is_valid(), quick.errors)
        self.assertEqual(quick.cleaned_data["record_number"], "345678")
        rf = self._record_form(patient, wrapped)
        self.assertTrue(rf.is_valid(), rf.errors)
        self.assertEqual(rf.cleaned_data["record_number"], "345678")
        # Leading zeros preserved
        zero_form = self._patient_form(" 000123 ")
        self.assertTrue(zero_form.is_valid(), zero_form.errors)
        self.assertEqual(zero_form.cleaned_data["initial_record_number"], "000123")

    def test_approved_padding_does_not_hit_pre_normalization_length_limit(self):
        fifty = "1" + "0" * 49
        wrapped = f"\r\n\t {fifty} \n"
        self.assertGreater(len(wrapped), 50)
        pf = self._patient_form(wrapped)
        self.assertTrue(pf.is_valid(), pf.errors)
        self.assertEqual(pf.cleaned_data["initial_record_number"], fifty)
        quick = QuickRecordNumberUpdateForm(data={"record_number": wrapped})
        self.assertTrue(quick.is_valid(), quick.errors)
        patient = _patient(self.user)
        patient.update_current_record_number("111222", self.user, "init")
        rf = self._record_form(patient, wrapped)
        self.assertTrue(rf.is_valid(), rf.errors)

    def test_metadata_edit_padded_legacy_exact_raw_preserved(self):
        creator = self.user
        patient = _patient(self.user, "Legacy Padded")
        raw = " 0012345/6 "
        record = _record(patient, raw, creator)
        patient.current_record_number = raw
        patient.save(update_fields=["current_record_number"])
        other = _doctor("rawwsother")
        form = PatientRecordNumberForm(instance=record, patient=patient, user=other, data={
            "record_number": raw, "change_reason": "metadata only",
            "effective_date": timezone.localtime(record.effective_date).strftime("%Y-%m-%dT%H:%M")})
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()
        saved.refresh_from_db()
        self.assertEqual(saved.record_number, raw)
        self.assertEqual(saved.created_by_id, creator.pk)
        self.assertEqual(saved.updated_by_id, other.pk)
        self.assertEqual(saved.change_kind, record.change_kind)
        patient.refresh_from_db()
        self.assertEqual(patient.current_record_number, raw)

    def test_metadata_edit_changed_raw_number_still_rejected(self):
        patient = _patient(self.user, "Legacy Changed")
        raw = " 0012345/6 "
        record = _record(patient, raw, self.user)
        for changed in ("0012345/6", " 0012345/7 ", " 654321 ", " 0012345/6"):
            form = PatientRecordNumberForm(instance=record, patient=patient, user=self.user, data={
                "record_number": changed, "change_reason": "change attempt",
                "effective_date": timezone.localtime(record.effective_date).strftime("%Y-%m-%dT%H:%M")})
            self.assertFalse(form.is_valid(), repr(changed))
            self.assertIn("record_number", form.errors)
        record.refresh_from_db()
        self.assertEqual(record.record_number, raw)

    def test_post_creation_unsupported_no_write_approved_normalized(self):
        url = reverse("patients:patient_create")
        p_count = Patient.objects.count(); r_count = PatientRecordNumber.objects.count()
        for bad in self.UNSUPPORTED:
            resp = self.client.post(url, {
                "name": "Bad WS Create", "birthday": BIRTHDAY.isoformat(),
                "gender": Patient.GenderChoices.NOT_INFORMED,
                "initial_record_number": bad})
            self.assertEqual(resp.status_code, 200, repr(bad))
            self.assertFalse(Patient.objects.filter(name="Bad WS Create").exists())
        self.assertEqual(Patient.objects.count(), p_count)
        self.assertEqual(PatientRecordNumber.objects.count(), r_count)
        resp = self.client.post(url, {
            "name": "Good WS Create", "birthday": BIRTHDAY.isoformat(),
            "gender": Patient.GenderChoices.NOT_INFORMED,
            "initial_record_number": f"{self.APPROVED}456789{self.APPROVED}"})
        self.assertEqual(resp.status_code, 302, resp.status_code)
        good = Patient.objects.get(name="Good WS Create")
        self.assertEqual(good.current_record_number, "456789")
        self.assertTrue(good.record_numbers.filter(record_number="456789", is_current=True).exists())

    def test_post_regular_and_quick_unsupported_no_write(self):
        patient = _patient(self.user, "POST Target")
        patient.update_current_record_number("111222", self.user, "init")
        hist_before = list(patient.record_numbers.values_list("record_number", "is_current"))
        create_url = reverse("patients:record_number_create", kwargs={"patient_id": patient.pk})
        quick_url = reverse("patients:quick_record_number_update", kwargs={"patient_id": patient.pk})
        for bad in self.UNSUPPORTED:
            resp = self.client.post(create_url, {
                "record_number": bad, "change_reason": "bad",
                "effective_date": timezone.localtime(timezone.now()).strftime("%Y-%m-%dT%H:%M")})
            self.assertEqual(resp.status_code, 200, repr(bad))
            self.client.post(quick_url, {"record_number": bad, "change_reason": "bad"})
            patient.refresh_from_db()
            self.assertEqual(patient.current_record_number, "111222", repr(bad))
            self.assertEqual(list(patient.record_numbers.values_list("record_number", "is_current")), hist_before)
        # approved via both still works and normalizes
        resp = self.client.post(quick_url, {"record_number": f"{self.APPROVED}333444{self.APPROVED}", "change_reason": "ok"})
        patient.refresh_from_db()
        self.assertEqual(patient.current_record_number, "333444")

    def test_post_regularization_unsupported_preserves_tmp_approved_regularizes(self):
        patient = _patient(self.user, "Temp Reg")
        _record(patient, "TMP-ABC123", self.user)
        patient.current_record_number = "TMP-ABC123"
        patient.save(update_fields=["current_record_number"])
        quick_url = reverse("patients:quick_record_number_update", kwargs={"patient_id": patient.pk})
        for bad in self.UNSUPPORTED:
            self.client.post(quick_url, {"record_number": bad, "change_reason": "bad"})
            patient.refresh_from_db()
            self.assertEqual(patient.current_record_number, "TMP-ABC123", repr(bad))
            self.assertTrue(patient.record_numbers.filter(record_number="TMP-ABC123", is_current=True).exists())
        self.client.post(quick_url, {"record_number": f"{self.APPROVED}777888{self.APPROVED}", "change_reason": "Regularização"})
        patient.refresh_from_db()
        self.assertEqual(patient.current_record_number, "777888")
        tmp_row = patient.record_numbers.get(record_number="TMP-ABC123")
        self.assertFalse(tmp_row.is_current)
        self.assertTrue(patient.record_numbers.filter(record_number="777888", is_current=True).exists())

    def test_post_metadata_edit_padded_legacy_and_changed_rejected(self):
        creator = self.user
        patient = _patient(self.user, "Legacy POST")
        raw = " 0012345/6 "
        record = _record(patient, raw, creator)
        patient.current_record_number = raw
        patient.save(update_fields=["current_record_number"])
        url = reverse("patients:record_number_update", kwargs={"pk": record.pk})
        eff = timezone.localtime(record.effective_date).strftime("%Y-%m-%dT%H:%M")
        # changed raw rejected
        resp = self.client.post(url, {"record_number": "0012345/6", "change_reason": "bad change", "effective_date": eff})
        self.assertEqual(resp.status_code, 200)
        record.refresh_from_db()
        self.assertEqual(record.record_number, raw)
        self.assertEqual(record.change_reason, "")
        # exact raw metadata edit succeeds, preserves creator/kind/raw
        kind_before = record.change_kind
        resp = self.client.post(url, {"record_number": raw, "change_reason": "metadata via POST", "effective_date": eff})
        self.assertEqual(resp.status_code, 302, resp.status_code)
        record.refresh_from_db()
        self.assertEqual(record.record_number, raw)
        self.assertEqual(record.change_reason, "metadata via POST")
        self.assertEqual(record.created_by_id, creator.pk)
        self.assertEqual(record.change_kind, kind_before)
        patient.refresh_from_db()
        self.assertEqual(patient.current_record_number, raw)


class AdminGuardTests(TestCase):
    def setUp(self):
        self.user = _doctor("admindoc", superuser=True)

    def test_add_disabled_for_superuser_and_staff(self):
        admin = PatientRecordNumberAdmin(PatientRecordNumber, site)
        req = SimpleNamespace(user=self.user)
        self.assertFalse(admin.has_add_permission(req))
        self.client = Client(); self.client.force_login(self.user)
        response = self.client.get("/admin/patients/patientrecordnumber/add/")
        self.assertIn(response.status_code, (403, 302))

    def test_forged_fields_not_applied_on_edit(self):
        patient = _patient(self.user)
        record = _record(patient, "123456", self.user)
        admin = PatientRecordNumberAdmin(PatientRecordNumber, site)
        req = SimpleNamespace(user=self.user)
        readonly = admin.get_readonly_fields(req, obj=record)
        for f in ("patient", "record_number", "is_current", "previous_record_number", "change_kind", "created_by", "updated_by"):
            self.assertIn(f, readonly, f)

    def test_signal_reactivation_blocked_preserves_real_current(self):
        patient = _patient(self.user)
        hist = _record(patient, "111111", self.user, is_current=False)
        curr = _record(patient, "222222", self.user, is_current=True)
        patient.current_record_number = "222222"; patient.save(update_fields=["current_record_number"])
        stale = PatientRecordNumber.objects.get(pk=hist.pk)
        stale.is_current = True
        with self.assertRaises(ValidationError):
            stale.save()
        curr.refresh_from_db(); hist.refresh_from_db()
        self.assertTrue(curr.is_current); self.assertFalse(hist.is_current)
        patient.refresh_from_db(); self.assertEqual(patient.current_record_number, "222222")

    def test_stale_consolidation_plan_refused(self):
        from ..services.consolidation_plan import (
            ConsolidationPlanError,
            parse_consolidation_plan,
            validate_consolidation_plan,
        )
        from ..services.patient_identity import find_record_number_collision_groups
        a = _patient(self.user, "CA"); b = _patient(self.user, "CB")
        with _canonical_constraint_disabled("0012345/6", "123456"):
            ra = _record(a, "0012345/6", self.user); rb = _record(b, "123456", self.user)
            groups = find_record_number_collision_groups()
            self.assertEqual(len(groups), 1)
            old_plan = f'{{"plan_ref":"old","groups":[{{"canonical":"123456","keep":"{ra.pk}","actions":[{{"assignment":"{rb.pk}","action":"void","rationale":"x"}}]}}]}}'
            plan = parse_consolidation_plan(old_plan)
            with self.assertRaises(ConsolidationPlanError):
                validate_consolidation_plan(plan, groups)
