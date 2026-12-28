"""Audit and remediate active admissions for non-inpatient patients (D4)."""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.events.models import StatusChangeEvent
from apps.patients.models import Patient, PatientAdmission

ORPHAN_STATUSES = (Patient.Status.OUTPATIENT, Patient.Status.DECEASED)
ORPHAN_DISCHARGE_DIAGNOSIS = "Encerramento administrativo de internação órfã legada"


def _resolve_actor(actor_username: str | None):
    """Validate and return the operator user required for --apply."""
    username = (actor_username or "").strip()
    if not username:
        raise CommandError("--actor <username> is required when --apply is set.")

    User = get_user_model()
    actor = User.objects.filter(username=username).first()
    if actor is None:
        raise CommandError(f"Actor user '{username}' does not exist.")
    return actor


def _resolve_discharge_type(patient_status: int) -> str:
    """Map orphan patient status to the matching discharge type."""
    if patient_status == Patient.Status.DECEASED:
        return PatientAdmission.DischargeType.DEATH
    return PatientAdmission.DischargeType.ADMINISTRATIVE


def _resolve_discharge_datetime(patient: Patient, admission: PatientAdmission):
    """Resolve a discharge timestamp guaranteed >= admission_datetime."""
    latest_event = (
        StatusChangeEvent.objects.filter(
            patient=patient,
            new_status=patient.status,
            event_datetime__gte=admission.admission_datetime,
        )
        .order_by("-event_datetime", "-created_at")
        .first()
    )
    if latest_event is not None:
        return latest_event.event_datetime
    if patient.updated_at is not None:
        return max(patient.updated_at, admission.admission_datetime)
    return admission.admission_datetime


def _orphan_admissions_queryset():
    return (
        PatientAdmission.objects.filter(
            is_active=True,
            patient__is_deleted=False,
            patient__status__in=ORPHAN_STATUSES,
        )
        .select_related("patient", "ward")
        .order_by("patient__status", "admission_datetime", "pk")
    )


def _close_orphan_admission(admission: PatientAdmission, actor) -> bool:
    """Lock patient then admission and discharge if still an eligible orphan."""
    with transaction.atomic():
        patient = Patient.all_objects.select_for_update().get(pk=admission.patient_id)
        locked_admission = PatientAdmission.objects.select_for_update().get(
            pk=admission.pk
        )
        if (
            not locked_admission.is_active
            or patient.is_deleted
            or patient.status not in ORPHAN_STATUSES
        ):
            return False

        discharge_type = _resolve_discharge_type(patient.status)
        discharge_datetime = _resolve_discharge_datetime(patient, locked_admission)
        # Ensure get_current_admission() resolves this active row even if
        # patient.current_admission_id was cleared or points to an older row.
        patient.current_admission_id = locked_admission.id
        patient.discharge_patient(
            discharge_datetime=discharge_datetime,
            discharge_type=discharge_type,
            user=actor,
            final_bed=(
                patient.bed
                or locked_admission.final_bed
                or locked_admission.initial_bed
            ),
            discharge_diagnosis=ORPHAN_DISCHARGE_DIAGNOSIS,
        )
        return True


class Command(BaseCommand):
    help = (
        "Audit and optionally close active admissions belonging to OUTPATIENT "
        "or DECEASED patients (dry-run by default; --apply requires --actor)."
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Persist discharge remediation for orphan admissions",
        )
        parser.add_argument(
            "--actor",
            type=str,
            default=None,
            help="Operator username recorded on discharged_by and updated_by",
        )

    def _report_orphans(self, orphans: list[PatientAdmission]) -> None:
        """Write summary counts and planned discharge actions to stdout."""
        outpatient_count = sum(
            1 for adm in orphans if adm.patient.status == Patient.Status.OUTPATIENT
        )
        deceased_count = sum(
            1 for adm in orphans if adm.patient.status == Patient.Status.DECEASED
        )

        self.stdout.write(
            f"Orphan active admissions found: {len(orphans)} "
            f"(OUTPATIENT: {outpatient_count}, DECEASED: {deceased_count})"
        )

        for admission in orphans:
            patient = admission.patient
            status_label = (
                "DECEASED"
                if patient.status == Patient.Status.DECEASED
                else "OUTPATIENT"
            )
            discharge_type = _resolve_discharge_type(patient.status)
            discharge_datetime = _resolve_discharge_datetime(patient, admission)
            self.stdout.write(
                f"  - admission={admission.pk} patient={patient.pk} "
                f"status={status_label} admitted={admission.admission_datetime.isoformat()} "
                f"planned_type={discharge_type} "
                f"planned_discharge={discharge_datetime.isoformat()}"
            )

    def handle(self, *args, **options) -> None:
        apply_changes = bool(options["apply"])
        actor = _resolve_actor(options.get("actor")) if apply_changes else None

        orphans = list(_orphan_admissions_queryset())
        self._report_orphans(orphans)

        if actor is None:
            self.stdout.write(
                self.style.WARNING(
                    "DRY RUN: no changes were saved. Re-run with --apply --actor <username>."
                )
            )
            return

        closed_count = sum(
            1 for admission in orphans if _close_orphan_admission(admission, actor)
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"APPLY: closed {closed_count} orphan admission(s) as '{actor.username}'."
            )
        )
