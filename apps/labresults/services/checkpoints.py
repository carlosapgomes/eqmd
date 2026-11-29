"""Atomic sync-state locking, pre-commit D3 revalidation, and bootstrap commits."""

from collections.abc import Sequence
from datetime import datetime
from operator import attrgetter

from django.db import transaction
from django.utils import timezone

from apps.labresults.contracts import (
    BootstrapOutcome,
    LabConcurrencyError,
    LaboratoryMeta,
    RemoteRevisionItem,
    SelectedPatientContext,
)
from apps.labresults.models import (
    LaboratoryIntegration,
    LaboratoryRelease,
    LaboratoryReleaseEvent,
    LaboratorySyncState,
)
from apps.labresults.services.actors import ensure_laboratory_integration
from apps.labresults.services.releases import materialize_release
from apps.labresults.services.selection import validate_patient_context
from apps.patients.models import Patient, PatientAdmission


@transaction.atomic
def ensure_bootstrap_state(
    context: SelectedPatientContext,
) -> tuple[LaboratoryIntegration, LaboratorySyncState]:
    """Fetch or create context state under patient lock, keeping prior episodes."""
    integration = ensure_laboratory_integration()
    Patient.all_objects.select_for_update().get(pk=context.patient_id)
    state, _ = LaboratorySyncState.objects.get_or_create(
        integration=integration,
        patient_id=context.patient_id,
        eqmd_admission_id=context.admission_id,
        admission_started_at=context.admission_started_at,
        normalized_record=context.normalized_record,
        defaults={"phase": LaboratorySyncState.Phase.BOOTSTRAP, "generation": 1},
    )
    return integration, state


def _lock_and_revalidate(
    context: SelectedPatientContext,
    state_id: int,
    expected_generation: int,
) -> tuple[Patient, LaboratorySyncState] | None:
    patient = Patient.all_objects.select_for_update().get(pk=context.patient_id)
    list(
        PatientAdmission.objects.select_for_update().filter(
            patient=patient, is_active=True
        )
    )
    locked_state = LaboratorySyncState.objects.select_for_update().get(pk=state_id)
    if locked_state.generation != expected_generation:
        raise LabConcurrencyError("state_generation_conflict")
    if locked_state.phase != LaboratorySyncState.Phase.BOOTSTRAP:
        raise LabConcurrencyError("state_not_in_bootstrap")
    current, _ = validate_patient_context(patient)
    if current != context:
        return None
    return patient, locked_state


def _apply_attempt_metadata(
    state: LaboratorySyncState,
    *,
    now: datetime,
    status: str,
    error_code: str,
    meta: LaboratoryMeta | None,
) -> None:
    state.last_attempt_at = now
    state.last_attempt_status = status
    state.last_error_code = error_code
    if meta is not None:
        state.last_source_data_state = meta.data_state
        state.last_coverage_before = (
            meta.coverage.covered_before if meta.coverage is not None else None
        )


def _to_release_items(items: Sequence[RemoteRevisionItem]) -> list[dict[str, object]]:
    return [
        {
            "external_result_id": item.id,
            "name": item.exam_name,
            "value": item.value_text,
            "revision": item.revision,
            "published_at": item.published_at,
        }
        for item in items
    ]


def _finalize_ready_state(
    state: LaboratorySyncState,
    *,
    changes_cursor: str,
    status: str,
    meta: LaboratoryMeta,
) -> None:
    now = timezone.now()
    state.phase = LaboratorySyncState.Phase.READY
    state.changes_cursor = changes_cursor
    state.generation += 1
    state.last_success_at = now
    _apply_attempt_metadata(state, now=now, status=status, error_code="", meta=meta)
    state.save()


def _persist_commit(
    patient: Patient,
    state: LaboratorySyncState,
    *,
    changes_cursor: str,
    meta: LaboratoryMeta,
    selected_released_at: datetime | None,
    selected_items: Sequence[RemoteRevisionItem],
) -> BootstrapOutcome:
    release: LaboratoryRelease | None = None
    event_id = None
    if selected_released_at is not None:
        release = materialize_release(
            patient, selected_released_at, _to_release_items(selected_items)
        )
        event_id = LaboratoryReleaseEvent.objects.values_list("pk", flat=True).get(
            release=release
        )
        outcome_status = "imported"
    else:
        outcome_status = "empty_ready"
    _finalize_ready_state(
        state, changes_cursor=changes_cursor, status=outcome_status, meta=meta
    )
    return BootstrapOutcome(
        status=outcome_status,
        patient_id=patient.pk,
        release_id=release.pk if release is not None else None,
        event_id=event_id,
        imported_items=len(selected_items),
    )


@transaction.atomic
def commit_bootstrap_result(
    *,
    context: SelectedPatientContext,
    state_id: int,
    expected_generation: int,
    changes_cursor: str,
    meta: LaboratoryMeta,
    selected_released_at: datetime | None,
    selected_items: Sequence[RemoteRevisionItem],
) -> BootstrapOutcome:
    """Revalidate context under locks and atomically commit release + cursor."""
    locked = _lock_and_revalidate(context, state_id, expected_generation)
    if locked is None:
        return BootstrapOutcome(
            status="context_changed",
            patient_id=context.patient_id,
            reason_code="context_changed",
        )
    patient, state = locked
    integration = ensure_laboratory_integration()
    if integration.pk != attrgetter("integration_id")(state):
        raise LabConcurrencyError("integration_mismatch")
    return _persist_commit(
        patient,
        state,
        changes_cursor=changes_cursor,
        meta=meta,
        selected_released_at=selected_released_at,
        selected_items=selected_items,
    )


@transaction.atomic
def record_bootstrap_pending(
    *,
    context: SelectedPatientContext,
    state_id: int,
    expected_generation: int,
    meta: LaboratoryMeta,
) -> BootstrapOutcome:
    """Keep bootstrap pending (no changes_cursor) when coverage is insufficient."""
    locked = _lock_and_revalidate(context, state_id, expected_generation)
    if locked is None:
        return BootstrapOutcome(
            status="context_changed",
            patient_id=context.patient_id,
            reason_code="context_changed",
        )
    _, state = locked
    _apply_attempt_metadata(
        state,
        now=timezone.now(),
        status="pending_coverage",
        error_code="",
        meta=meta,
    )
    state.save()
    return BootstrapOutcome(
        status="pending_coverage",
        patient_id=context.patient_id,
        reason_code="pending_coverage",
    )


@transaction.atomic
def record_bootstrap_failure(
    *,
    state_id: int,
    expected_generation: int,
    error_code: str,
) -> None:
    """Record sanitized attempt error without advancing phase or changes_cursor."""
    state = LaboratorySyncState.objects.select_for_update().get(pk=state_id)
    if (
        state.generation != expected_generation
        or state.phase != LaboratorySyncState.Phase.BOOTSTRAP
    ):
        return
    _apply_attempt_metadata(
        state,
        now=timezone.now(),
        status="failed",
        error_code=error_code[:64],
        meta=None,
    )
    state.save()
