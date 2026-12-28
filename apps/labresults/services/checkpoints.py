"""Atomic sync-state locking, pre-commit D3 revalidation, and commits."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from operator import attrgetter
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from apps.labresults.contracts import (
    BootstrapOutcome,
    FeedPage,
    LabConcurrencyError,
    LaboratoryMeta,
    PageApplyStats,
    RemoteRevisionItem,
    SelectedPatientContext,
)
from apps.labresults.models import (
    LaboratoryIntegration,
    LaboratoryReleaseEvent,
    LaboratorySyncState,
)
from apps.labresults.services.actors import (
    INTEGRATION_KEY,
    ensure_laboratory_integration,
)
from apps.labresults.services.releases import (
    apply_incremental_page_changes,
    bootstrap_mutation_status,
    materialize_release_with_stats,
)
from apps.labresults.services.selection import validate_patient_context
from apps.patients.models import Patient, PatientAdmission


@dataclass(frozen=True)
class IncrementalPageCommit:
    """Result of committing one incremental feed page + checkpoint."""

    status: str
    next_cursor: str
    new_generation: int
    stats: PageApplyStats


def load_sync_state(
    context: SelectedPatientContext,
) -> LaboratorySyncState | None:
    """Read the durable sync state for a context without creating one."""
    return (
        LaboratorySyncState.objects.select_related("integration")
        .filter(
            integration__key=INTEGRATION_KEY,
            patient_id=context.patient_id,
            eqmd_admission_id=context.admission_id,
            admission_started_at=context.admission_started_at,
            normalized_record=context.normalized_record,
        )
        .first()
    )


def load_ready_sync_state(
    context: SelectedPatientContext,
) -> LaboratorySyncState | None:
    """Alias for read-only sync state lookup used by incremental sync."""
    return load_sync_state(context)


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
    *,
    expected_phase: str = LaboratorySyncState.Phase.BOOTSTRAP,
    expected_cursor: str | None = None,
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
    if locked_state.phase != expected_phase:
        code = (
            "state_not_in_bootstrap"
            if expected_phase == LaboratorySyncState.Phase.BOOTSTRAP
            else "state_not_ready"
        )
        raise LabConcurrencyError(code)
    if expected_cursor is not None and locked_state.changes_cursor != expected_cursor:
        raise LabConcurrencyError("state_cursor_conflict")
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


def _persist_release_groups(
    patient: Patient,
    selected_groups: Sequence[tuple[datetime, Sequence[RemoteRevisionItem]]],
) -> tuple[int | None, UUID | None, PageApplyStats, str]:
    if not selected_groups:
        return None, None, PageApplyStats(), "empty_ready"
    first_release_id: int | None = None
    first_event_id: UUID | None = None
    created_items = 0
    updated_items = 0
    unchanged_items = 0
    created_releases = 0
    updated_releases = 0
    for group_released_at, group_items in selected_groups:
        release, stats = materialize_release_with_stats(
            patient, group_released_at, group_items
        )
        if first_release_id is None:
            first_release_id = release.pk
            first_event_id = LaboratoryReleaseEvent.objects.values_list(
                "pk", flat=True
            ).get(release=release)
        created_items += stats.created_items
        updated_items += stats.updated_items
        unchanged_items += stats.unchanged_items
        created_releases += stats.created_releases
        updated_releases += stats.updated_releases
    total_stats = PageApplyStats(
        created_items=created_items,
        updated_items=updated_items,
        unchanged_items=unchanged_items,
        created_releases=created_releases,
        updated_releases=updated_releases,
    )
    return (
        first_release_id,
        first_event_id,
        total_stats,
        bootstrap_mutation_status(total_stats),
    )


def _persist_commit(
    patient: Patient,
    state: LaboratorySyncState,
    *,
    changes_cursor: str,
    meta: LaboratoryMeta,
    selected_groups: Sequence[tuple[datetime, Sequence[RemoteRevisionItem]]],
) -> BootstrapOutcome:
    release_id, event_id, stats, outcome_status = _persist_release_groups(
        patient, selected_groups
    )
    _finalize_ready_state(
        state, changes_cursor=changes_cursor, status=outcome_status, meta=meta
    )
    return _bootstrap_commit_outcome(
        outcome_status, patient.pk, release_id, event_id, stats
    )


def _bootstrap_commit_outcome(
    status: str,
    patient_id: UUID,
    release_id: int | None,
    event_id: UUID | None,
    stats: PageApplyStats,
) -> BootstrapOutcome:
    return BootstrapOutcome(
        status=status,
        patient_id=patient_id,
        release_id=release_id,
        event_id=event_id,
        imported_items=stats.created_items,
        created_releases=stats.created_releases,
        updated_releases=stats.updated_releases,
        created_items=stats.created_items,
        updated_items=stats.updated_items,
    )


@transaction.atomic
def commit_bootstrap_result(
    *,
    context: SelectedPatientContext,
    state_id: int,
    expected_generation: int,
    changes_cursor: str,
    meta: LaboratoryMeta,
    selected_groups: Sequence[tuple[datetime, Sequence[RemoteRevisionItem]]]
    | None = None,
    selected_released_at: datetime | None = None,
    selected_items: Sequence[RemoteRevisionItem] = (),
) -> BootstrapOutcome:
    """Revalidate context under locks and atomically commit releases + cursor."""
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
    resolved_groups: Sequence[tuple[datetime, Sequence[RemoteRevisionItem]]]
    if selected_groups is not None:
        resolved_groups = selected_groups
    elif selected_released_at is not None:
        resolved_groups = ((selected_released_at, selected_items),)
    else:
        resolved_groups = ()
    return _persist_commit(
        patient,
        state,
        changes_cursor=changes_cursor,
        meta=meta,
        selected_groups=resolved_groups,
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


def _record_phase_failure(
    *,
    state_id: int,
    expected_generation: int,
    expected_phase: str,
    error_code: str,
) -> None:
    state = LaboratorySyncState.objects.select_for_update().get(pk=state_id)
    if state.generation != expected_generation or state.phase != expected_phase:
        return
    _apply_attempt_metadata(
        state,
        now=timezone.now(),
        status="failed",
        error_code=error_code[:64],
        meta=None,
    )
    state.save()


@transaction.atomic
def record_bootstrap_failure(
    *,
    state_id: int,
    expected_generation: int,
    error_code: str,
) -> None:
    """Record sanitized attempt error without advancing phase or changes_cursor."""
    _record_phase_failure(
        state_id=state_id,
        expected_generation=expected_generation,
        expected_phase=LaboratorySyncState.Phase.BOOTSTRAP,
        error_code=error_code,
    )


@transaction.atomic
def record_incremental_failure(
    *,
    state_id: int,
    expected_generation: int,
    error_code: str,
) -> None:
    """Record sanitized incremental error while preserving durable checkpoint."""
    _record_phase_failure(
        state_id=state_id,
        expected_generation=expected_generation,
        expected_phase=LaboratorySyncState.Phase.READY,
        error_code=error_code,
    )


@transaction.atomic
def commit_incremental_page(
    *,
    context: SelectedPatientContext,
    state_id: int,
    expected_generation: int,
    expected_cursor: str,
    page: FeedPage,
    enriched_groups: Mapping[datetime, Sequence[RemoteRevisionItem]],
    now: datetime | None = None,
) -> IncrementalPageCommit:
    """Atomically apply one incremental page and advance the durable cursor."""
    locked = _lock_and_revalidate(
        context,
        state_id,
        expected_generation,
        expected_phase=LaboratorySyncState.Phase.READY,
        expected_cursor=expected_cursor,
    )
    if locked is None:
        return IncrementalPageCommit(
            status="context_changed",
            next_cursor=expected_cursor,
            new_generation=expected_generation,
            stats=PageApplyStats(),
        )
    patient, state = locked
    integration = ensure_laboratory_integration()
    if integration.pk != attrgetter("integration_id")(state):
        raise LabConcurrencyError("integration_mismatch")
    applied_at = now or timezone.now()
    stats = apply_incremental_page_changes(
        integration=integration,
        patient=patient,
        admission_started_at=context.admission_started_at,
        changes=page.changes,
        enriched_groups=enriched_groups,
        now=applied_at,
    )
    has_mutation = (
        stats.created_items
        + stats.updated_items
        + stats.created_releases
        + stats.updated_releases
    ) > 0
    next_cursor = page.next_cursor if page.next_cursor is not None else expected_cursor
    status = "updated" if has_mutation else "noop"
    state.changes_cursor = next_cursor
    state.generation += 1
    state.last_success_at = applied_at
    _apply_attempt_metadata(
        state, now=applied_at, status=status, error_code="", meta=page.meta
    )
    state.save()
    return IncrementalPageCommit(
        status=status,
        next_cursor=next_cursor,
        new_generation=state.generation,
        stats=stats,
    )
