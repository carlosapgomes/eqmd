"""R1: local inpatient selection, admission boundary B, and record normalization."""

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import EqmdCustomUser
from apps.labresults.services.selection import (
    find_colliding_normalized_records,
    normalize_medical_record,
    select_inpatient_contexts,
)
from apps.labresults.tests.helpers import (
    make_admitted_patient,
    make_patient,
    make_user,
)
from apps.patients.models import Patient, PatientAdmission, PatientRecordNumber
from apps.patients.tests.test_patient_record_constraint_database import (
    _canonical_constraint_disabled,
)


class RecordNormalizationTests(TestCase):
    def test_normalizes_separators_and_preserves_leading_zeros(self) -> None:
        normalized, err = normalize_medical_record(" 00.12-34/5\t6\u00a0")
        self.assertIsNone(err)
        self.assertEqual(normalized, "00123456")

    def test_rejects_temporary_letters_and_length_bounds(self) -> None:
        self.assertEqual(
            normalize_medical_record("TMP-1234ABCD"), (None, "temporary_record")
        )
        self.assertEqual(normalize_medical_record("ABC123"), (None, "invalid_record"))
        self.assertEqual(normalize_medical_record(""), (None, "missing_record"))
        self.assertEqual(normalize_medical_record("---"), (None, "invalid_record"))
        self.assertEqual(normalize_medical_record("1" * 51), (None, "invalid_record"))
        self.assertEqual(normalize_medical_record("0" * 50), ("0" * 50, None))


class InpatientSelectionTests(TestCase):
    doctor: EqmdCustomUser

    @classmethod
    def setUpTestData(cls) -> None:
        cls.doctor = make_user("sel-doctor")

    def test_selects_only_active_inpatients_and_preserves_leading_zeros(self) -> None:
        admission_time = timezone.now().replace(microsecond=0) - timedelta(days=3)
        inpatient, admission = make_admitted_patient(
            self.doctor,
            name="Internado Válido",
            record_number="00-45.67",
            admission_datetime=admission_time,
            status=Patient.Status.INPATIENT,
        )
        for idx, st in enumerate(
            (
                Patient.Status.EMERGENCY,
                Patient.Status.OUTPATIENT,
                Patient.Status.DISCHARGED,
            ),
            start=1,
        ):
            make_admitted_patient(self.doctor, record_number=f"9900{idx}", status=st)
        deleted_inpatient, _ = make_admitted_patient(
            self.doctor, record_number="99004", status=Patient.Status.INPATIENT
        )
        deleted_inpatient.delete(deleted_by=self.doctor, reason="teste")

        result = select_inpatient_contexts()
        self.assertEqual(result.issues, ())
        self.assertEqual(len(result.selected), 1)
        ctx = result.selected[0]
        self.assertEqual(ctx.patient_id, inpatient.pk)
        self.assertEqual(ctx.admission_id, admission.pk)
        self.assertEqual(ctx.admission_started_at, admission_time)
        self.assertEqual(ctx.normalized_record, "004567")
        inpatient.refresh_from_db()
        self.assertEqual(inpatient.current_record_number, "00-45.67")

    def test_invalid_prerequisites_reported_without_blocking_others(self) -> None:
        valid, _ = make_admitted_patient(
            self.doctor, name="Válido", record_number="111222"
        )
        tmp_patient, _ = make_admitted_patient(
            self.doctor, name="Temporário", record_number="TMP-ABCDEF12"
        )
        no_adm_patient = make_patient(self.doctor, status=Patient.Status.INPATIENT)
        PatientRecordNumber.objects.create(
            patient=no_adm_patient,
            record_number="333444",
            is_current=True,
            created_by=self.doctor,
            updated_by=self.doctor,
        )
        no_adm_patient.current_record_number = "333444"
        no_adm_patient.save(update_fields=["current_record_number", "updated_at"])

        result = select_inpatient_contexts()
        self.assertEqual([ctx.patient_id for ctx in result.selected], [valid.pk])
        issues_by_id = {issue.patient_id: issue.reason_code for issue in result.issues}
        self.assertEqual(issues_by_id[tmp_patient.pk], "temporary_record")
        self.assertEqual(issues_by_id[no_adm_patient.pk], "missing_admission")

    def test_normalization_collision_across_retained_patients_rejected(self) -> None:
        # S4 canonical uniqueness rejects a second retained owner for
        # hospital:1234. This fixture intentionally needs two retained claims
        # so the selection collision branch is exercised; the index is dropped
        # and restored to its actual canonical partial form inside this test
        # transaction only, as the S4 audit fixtures already do.
        with _canonical_constraint_disabled("12-34", "1234"):
            p1, _ = make_admitted_patient(
                self.doctor, name="Primeiro", record_number="12-34"
            )
            p2, _ = make_admitted_patient(
                self.doctor,
                name="Segundo Retido",
                record_number="1234",
                status=Patient.Status.DISCHARGED,
            )
            p3, _ = make_admitted_patient(
                self.doctor, name="Terceiro Sem Colisão", record_number="5678"
            )
            result = select_inpatient_contexts()
            self.assertEqual([ctx.patient_id for ctx in result.selected], [p3.pk])
            issues_by_id = {
                issue.patient_id: issue.reason_code for issue in result.issues
            }
            self.assertEqual(issues_by_id[p1.pk], "record_collision")
            self.assertNotIn(p2.pk, issues_by_id)
            p1.refresh_from_db()
            p2.refresh_from_db()
            self.assertEqual(p1.current_record_number, "12-34")
            self.assertEqual(p2.current_record_number, "1234")

    def _invalidated_row(self, patient, record_number):
        return PatientRecordNumber.objects.create(
            patient=patient,
            record_number=record_number,
            is_current=False,
            invalidated_at=timezone.now(),
            invalidated_by=self.doctor,
            invalidation_reason="erro historico",
            created_by=self.doctor,
            updated_by=self.doctor,
        )

    def test_orphan_cache_reserves_identity_despite_invalidated_history(self) -> None:
        orphan = make_patient(self.doctor, status=Patient.Status.INPATIENT)
        self._invalidated_row(orphan, "123400")
        Patient.all_objects.filter(pk=orphan.pk).update(current_record_number="123400")
        other, _ = make_admitted_patient(
            self.doctor, name="Outro Valido", record_number="123400"
        )
        self.assertIn("123400", find_colliding_normalized_records())
        result = select_inpatient_contexts()
        issues = {i.patient_id: i.reason_code for i in result.issues}
        self.assertEqual(issues[other.pk], "record_collision")

    def test_divergent_cache_reserves_identity_despite_invalidated_history(self) -> None:
        divergent, _ = make_admitted_patient(
            self.doctor, name="Divergente", record_number="999111"
        )
        self._invalidated_row(divergent, "123401")
        Patient.all_objects.filter(pk=divergent.pk).update(
            current_record_number="123401"
        )
        other, _ = make_admitted_patient(
            self.doctor, name="Outro Valido 2", record_number="123401"
        )
        self.assertIn("123401", find_colliding_normalized_records())
        result = select_inpatient_contexts()
        issues = {i.patient_id: i.reason_code for i in result.issues}
        self.assertEqual(issues[other.pk], "record_collision")
        self.assertEqual(issues[divergent.pk], "invalid_record")

    def test_ambiguous_admission_mismatch_rejected(self) -> None:
        patient, admission = make_admitted_patient(
            self.doctor, name="Inconsistente", record_number="777888"
        )
        # Force a second completed admission and point current_admission_id at it,
        # while keeping the patient INPATIENT with its active admission intact.
        other = PatientAdmission.objects.create(
            patient=patient,
            admission_datetime=admission.admission_datetime - timedelta(days=5),
            discharge_datetime=admission.admission_datetime - timedelta(days=4),
            discharge_type=PatientAdmission.DischargeType.MEDICAL,
            initial_bed="100",
            final_bed="100",
            created_by=self.doctor,
            updated_by=self.doctor,
        )
        Patient.objects.filter(pk=patient.pk).update(
            status=Patient.Status.INPATIENT,
            current_admission_id=other.pk,
        )
        result = select_inpatient_contexts()
        self.assertEqual(result.selected, ())
        self.assertEqual(len(result.issues), 1)
        self.assertEqual(result.issues[0].reason_code, "ambiguous_admission")
