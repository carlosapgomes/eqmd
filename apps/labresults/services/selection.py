"""Local inpatient selection, record normalization, and boundary B validation (D3)."""

import re
from collections import defaultdict
from uuid import UUID

from django.utils import timezone

from apps.labresults.contracts import (
    PatientSelectionIssue,
    SelectedPatientContext,
    SelectionResult,
)
from apps.patients.models import Patient, PatientAdmission, PatientRecordNumber
from apps.patients.services.record_identity.normalization import parse_record_number
from apps.patients.services.temporary_record import is_temporary_record_number

DISPLAY_SEPARATORS = frozenset(" .-/\t\u00a0")
NORMALIZED_RECORD_RE = re.compile(r"^[0-9]{1,50}\Z")


def normalize_medical_record(raw: str | None) -> tuple[str | None, str | None]:
    """Normalize presentation separators while keeping leading zeros.

    Never rewrites local records. Rejects temporary numbers, letters, and
    lengths outside 1..50 ASCII digits.
    """
    if raw is None or not raw.strip():
        return None, "missing_record"
    if is_temporary_record_number(raw):
        return None, "temporary_record"
    candidate = "".join(char for char in raw if char not in DISPLAY_SEPARATORS)
    if not candidate or not NORMALIZED_RECORD_RE.fullmatch(candidate):
        return None, "invalid_record"
    return candidate, None


def find_colliding_normalized_records(
    *, candidate_records: set[str] | None = None
) -> set[str]:
    """Find normalized records owned by >1 patient under D2 identity.

    Only non-invalidated assignments reserve identity (leading-zero /
    separator equivalence via ``parse_record_number``); the returned
    values preserve each owner's transport zeros. Every nonempty cache
    owner is retained conservatively — including orphan or divergent
    caches — even when an invalidated historical claim of the same
    patient shares the identity; no cache owner is silently dropped
    or repaired here.
    """
    candidate_identities: set[str] | None = None
    if candidate_records is not None:
        candidate_identities = {
            parse_record_number(value).identity_key for value in candidate_records
        }
    owners: dict[str, set[UUID]] = defaultdict(set)
    normalized_by_identity: dict[str, set[str]] = defaultdict(set)
    for patient_id, raw_record in PatientRecordNumber.objects.filter(
        invalidated_at__isnull=True
    ).values_list("patient_id", "record_number"):
        normalized, _ = normalize_medical_record(raw_record)
        if normalized is None:
            continue
        identity = parse_record_number(raw_record).identity_key
        if candidate_identities is not None and identity not in candidate_identities:
            continue
        owners[identity].add(patient_id)
        normalized_by_identity[identity].add(normalized)
    for patient_id, raw_record in Patient.all_objects.exclude(
        current_record_number=""
    ).values_list("id", "current_record_number"):
        normalized, _ = normalize_medical_record(raw_record)
        if normalized is None:
            continue
        identity = parse_record_number(raw_record).identity_key
        if candidate_identities is not None and identity not in candidate_identities:
            continue
        owners[identity].add(patient_id)
        normalized_by_identity[identity].add(normalized)
    colliding: set[str] = set()
    for identity, patient_ids in owners.items():
        if len(patient_ids) > 1:
            colliding.update(normalized_by_identity[identity])
    return colliding


def _resolve_active_admission(
    patient: Patient,
) -> tuple[PatientAdmission | None, str | None]:
    active_admissions = list(
        patient.admissions.filter(is_active=True).order_by("-admission_datetime", "id")
    )
    if not active_admissions:
        return None, "missing_admission"
    if len(active_admissions) > 1:
        return None, "ambiguous_admission"
    admission = active_admissions[0]
    if (
        patient.current_admission_id is not None
        and patient.current_admission_id != admission.pk
    ):
        return None, "ambiguous_admission"
    started_at = admission.admission_datetime
    if started_at is None or timezone.is_naive(started_at):
        return None, "invalid_admission_datetime"
    return admission, None


def validate_patient_context(
    patient: Patient,
    *,
    collided_records: set[str] | None = None,
) -> tuple[SelectedPatientContext | None, str | None]:
    """Validate that a local patient is an eligible inpatient with record & B."""
    if patient.is_deleted or patient.status != Patient.Status.INPATIENT:
        return None, "not_inpatient"
    # Resolve an actual valid/coherent current assignment; never fall
    # back to the denormalized cache or an alias when it is missing,
    # invalidated, or divergent (D8).
    current_assignment = (
        PatientRecordNumber.objects.filter(
            patient_id=patient.pk, is_current=True, invalidated_at__isnull=True
        )
        .order_by("-effective_date", "-created_at")
        .first()
    )
    if current_assignment is None:
        return None, "missing_record"
    cache_value = (
        Patient.all_objects.filter(pk=patient.pk)
        .values_list("current_record_number", flat=True)
        .first()
        or ""
    )
    if cache_value and parse_record_number(cache_value).identity_key != parse_record_number(
        current_assignment.record_number
    ).identity_key:
        return None, "invalid_record"
    raw_record = current_assignment.record_number
    normalized, record_err = normalize_medical_record(raw_record)
    if record_err is not None or normalized is None:
        return None, record_err or "invalid_record"
    collisions = (
        collided_records
        if collided_records is not None
        else find_colliding_normalized_records(candidate_records={normalized})
    )
    if normalized in collisions:
        return None, "record_collision"
    admission, admission_err = _resolve_active_admission(patient)
    if admission_err is not None or admission is None:
        return None, admission_err or "missing_admission"
    return (
        SelectedPatientContext(
            patient_id=patient.pk,
            admission_id=admission.pk,
            admission_started_at=admission.admission_datetime,
            normalized_record=normalized,
        ),
        None,
    )


def select_inpatient_contexts(*, patient_id: UUID | None = None) -> SelectionResult:
    """Select active non-deleted inpatients locally, ignoring remote census."""
    queryset = Patient.objects.filter(
        is_deleted=False, status=Patient.Status.INPATIENT
    ).order_by("created_at", "id")
    if patient_id is not None:
        queryset = queryset.filter(pk=patient_id)
    patients = list(queryset)
    collided = find_colliding_normalized_records()
    selected: list[SelectedPatientContext] = []
    issues: list[PatientSelectionIssue] = []
    for patient in patients:
        context, reason = validate_patient_context(patient, collided_records=collided)
        if context is not None:
            selected.append(context)
        elif reason is not None:
            issues.append(
                PatientSelectionIssue(patient_id=patient.pk, reason_code=reason)
            )
    return SelectionResult(selected=tuple(selected), issues=tuple(issues))
