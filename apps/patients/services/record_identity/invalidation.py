"""Audited admin invalidation and current correction (D5, S3).

Only an authenticated, active superuser may confirm either operation.
Every mutation and its admin ``LogEntry`` commit in one transaction, so
an audit failure rolls the whole decision back. Repeating a decision
preserves the first actor/time/reason.
"""

from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.patients.models import Patient, PatientRecordNumber
from apps.patients.services.record_identity.normalization import (
    trim_record_identity_whitespace,
)
from apps.patients.services.record_identity.transitions import ERROR_CORRECTION
from apps.patients.validators import (
    normalize_new_record_number,
    validate_new_hospital_record_number,
)


def _require_superuser(actor: object) -> None:
    """Only authenticated active superusers may confirm corrections."""
    if not (
        getattr(actor, "is_authenticated", False)
        and getattr(actor, "is_active", False)
        and getattr(actor, "is_superuser", False)
    ):
        raise PermissionDenied("Apenas superusuário ativo pode corrigir atribuições.")


def _clean_reason(reason: str) -> str:
    """Trim with the exact D2 set; whitespace-only reasons are rejected."""
    cleaned = trim_record_identity_whitespace(reason or "")
    if not cleaned:
        raise ValidationError("Motivo da invalidação é obrigatório.")
    return cleaned


def _lock_assignment(assignment: PatientRecordNumber) -> PatientRecordNumber:
    """Lock patient then assignment in stable order and return fresh row."""
    Patient.all_objects.select_for_update().get(pk=assignment.patient_id)
    return (
        PatientRecordNumber.objects.select_for_update()
        .select_related("patient")
        .get(pk=assignment.pk)
    )


def _write_log(actor: object, assignment: PatientRecordNumber, message: str, flag: int = CHANGE) -> None:
    """Write the admin audit entry inside the caller's transaction."""
    LogEntry.objects.create(
        user=actor,  # type: ignore[arg-type]
        action_flag=flag,
        change_message=message,
        content_type=ContentType.objects.get_for_model(PatientRecordNumber),
        object_id=str(assignment.pk),
        object_repr=str(assignment)[:200],
    )


def _apply_invalidation(
    locked: PatientRecordNumber, actor: object, reason: str, message: str
) -> PatientRecordNumber:
    """Set invalidation metadata on an already-locked row (no log here)."""
    locked.invalidated_at = timezone.now()
    locked.invalidated_by = actor  # type: ignore[assignment]
    locked.invalidation_reason = reason
    locked.updated_by = actor  # type: ignore[assignment]
    locked.save(
        update_fields=[
            "invalidated_at", "invalidated_by", "invalidation_reason",
            "updated_by", "updated_at",
        ]
    )
    _write_log(actor, locked, message)
    return locked


@transaction.atomic
def invalidate_assignment(
    assignment: PatientRecordNumber, *, actor: object, reason: str
) -> PatientRecordNumber:
    """Invalidate a historical assignment without creating a replacement.

    Idempotent: an already-invalidated row keeps its first decision.
    """
    _require_superuser(actor)
    cleaned = _clean_reason(reason)
    locked = _lock_assignment(assignment)
    if locked.invalidated_at is not None:
        return locked
    if locked.is_current:
        raise ValidationError(
            "A atribuição atual só pode ser invalidada com correção e substituição."
        )
    return _apply_invalidation(
        locked, actor, cleaned,
        f"Invalidated record assignment {locked.record_number}: {cleaned}",
    )


def _generate_duplicate_destination() -> str:
    """Server-generated next free DUP- destination (owner choice only)."""
    from apps.patients.services.patient_identity import find_record_number_conflict

    counter = 1
    while True:
        candidate = f"DUP-{counter:04d}"
        counter += 1
        if find_record_number_conflict(candidate) is None:
            return candidate


def _resolve_replacement(
    *, new_record_number: str | None, use_duplicate_destination: bool
) -> str:
    """Resolve the replacement number; never accept manual DUP input."""
    if use_duplicate_destination:
        return _generate_duplicate_destination()
    if not new_record_number:
        raise ValidationError("Informe o novo número de prontuário.")
    from apps.patients.services.patient_identity import (
        RECORD_NUMBER_CONFLICT_MESSAGE,
        find_record_number_conflict,
    )

    normalized = normalize_new_record_number(new_record_number)
    validate_new_hospital_record_number(normalized)
    if find_record_number_conflict(normalized) is not None:
        raise ValidationError(RECORD_NUMBER_CONFLICT_MESSAGE)
    return normalized


@transaction.atomic
def correct_current_assignment(
    assignment: PatientRecordNumber,
    *,
    actor: object,
    reason: str,
    new_record_number: str | None = None,
    use_duplicate_destination: bool = False,
) -> PatientRecordNumber:
    """Atomically replace the current assignment and invalidate the old.

    The replacement is prepared first, then the old row is invalidated
    in the same transaction with its audit log. Returns the new current
    assignment, or the already-invalidated old row on repetition.
    """
    _require_superuser(actor)
    cleaned = _clean_reason(reason)
    replacement = _resolve_replacement(
        new_record_number=new_record_number,
        use_duplicate_destination=use_duplicate_destination,
    )
    locked = _lock_assignment(assignment)
    if locked.invalidated_at is not None:
        return locked
    if not locked.is_current:
        raise ValidationError(
            "Apenas a atribuição atual pode ser corrigida com substituição."
        )
    # Revalidate replacement against the locked state (stale/conflict).
    if not use_duplicate_destination:
        from apps.patients.services.patient_identity import (
            RECORD_NUMBER_CONFLICT_MESSAGE,
            find_record_number_conflict,
        )

        if find_record_number_conflict(replacement) is not None:
            raise ValidationError(RECORD_NUMBER_CONFLICT_MESSAGE)
    patient = Patient.all_objects.select_for_update().get(pk=locked.patient_id)
    previous_number = locked.record_number
    # Prepare replacement: create the new current row first.
    new_record = PatientRecordNumber.objects.create(
        patient=patient,
        record_number=replacement,
        previous_record_number=previous_number,
        change_reason=cleaned,
        change_kind=ERROR_CORRECTION,
        effective_date=timezone.now(),
        is_current=True,
        created_by=actor,  # type: ignore[arg-type]
        updated_by=actor,  # type: ignore[arg-type]
    )
    # Deactivate + invalidate the old row (signals see is_current=False,
    # so the historical event is never recreated/reactivated).
    locked.is_current = False
    locked.updated_by = actor  # type: ignore[assignment]
    locked.save(update_fields=["is_current", "updated_by", "updated_at"])
    _apply_invalidation(
        locked, actor, cleaned,
        f"Corrected current record assignment {previous_number} to "
        f"{replacement}: {cleaned}",
    )
    # Cache via all_objects so soft-deleted owners are updated too.
    Patient.all_objects.filter(pk=patient.pk).update(
        current_record_number=replacement
    )
    patient.current_record_number = replacement
    return new_record
