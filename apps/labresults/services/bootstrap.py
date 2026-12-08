"""Initial snapshot bootstrap selecting only the latest release > B (D3, D4, D6)."""

from datetime import datetime
from uuid import UUID

from apps.labresults.contracts import (
    DEFAULT_SNAPSHOT_PAGE_SIZE,
    BootstrapOutcome,
    LabAuthenticationError,
    LabConcurrencyError,
    LabConfigurationError,
    LabCursorSigningUnavailableError,
    LabSchemaError,
    LabSyncError,
    RemoteRevisionItem,
    SelectedPatientContext,
    SelectionResult,
    SnapshotPage,
)
from apps.labresults.models import LaboratorySyncState
from apps.labresults.services.checkpoints import (
    commit_bootstrap_result,
    ensure_bootstrap_state,
    record_bootstrap_failure,
    record_bootstrap_pending,
)
from apps.labresults.services.client import HgproxyLaboratoryClient
from apps.labresults.services.selection import select_inpatient_contexts

GLOBAL_ERRORS = (
    LabAuthenticationError,
    LabConfigurationError,
    LabCursorSigningUnavailableError,
)


class _MaxGroupAccumulator:
    """Keep only the single newest eligible release group in memory during paging."""

    def __init__(self, admission_started_at: datetime) -> None:
        self._boundary = admission_started_at
        self.max_released_at: datetime | None = None
        self.items: dict[UUID, RemoteRevisionItem] = {}
        self.last_page: SnapshotPage | None = None

    def consume_page(self, page: SnapshotPage) -> None:
        self.last_page = page
        for item in page.results:
            if item.released_at <= self._boundary:
                continue
            if self.max_released_at is None or item.released_at > self.max_released_at:
                self.max_released_at = item.released_at
                self.items = {item.id: item}
                continue
            if item.released_at == self.max_released_at:
                existing = self.items.get(item.id)
                if existing is not None and existing != item:
                    raise LabSchemaError("conflicting_duplicate_in_snapshot")
                self.items[item.id] = item


def _coverage_allows_empty_baseline(
    page: SnapshotPage, admission_started_at: datetime
) -> bool:
    meta = page.meta
    if meta.data_state != "available" or meta.coverage is None:
        return False
    covered_before = meta.coverage.covered_before
    return covered_before is not None and covered_before > admission_started_at


def _traverse_snapshot(
    client: HgproxyLaboratoryClient,
    context: SelectedPatientContext,
    page_size: int,
) -> tuple[SnapshotPage, datetime | None, tuple[RemoteRevisionItem, ...]]:
    accumulator = _MaxGroupAccumulator(context.admission_started_at)
    for page in client.iter_laboratory_snapshot_pages(
        record=context.normalized_record,
        released_from=context.admission_started_at,
        page_size=page_size,
    ):
        accumulator.consume_page(page)
    last_page = accumulator.last_page
    if last_page is None or not last_page.changes_cursor:
        raise LabSchemaError("missing_changes_cursor")
    return last_page, accumulator.max_released_at, tuple(accumulator.items.values())


def coverage_allows_empty_baseline(
    page: SnapshotPage, admission_started_at: datetime
) -> bool:
    """Return True when snapshot coverage proves no results exist after B."""
    return _coverage_allows_empty_baseline(page, admission_started_at)


def traverse_bootstrap_snapshot(
    client: HgproxyLaboratoryClient,
    context: SelectedPatientContext,
    *,
    page_size: int = DEFAULT_SNAPSHOT_PAGE_SIZE,
) -> tuple[SnapshotPage, datetime | None, tuple[RemoteRevisionItem, ...]]:
    """Pure snapshot traversal selecting only the newest release > B."""
    return _traverse_snapshot(client, context, page_size)


def _apply_bootstrap_decision(
    *,
    context: SelectedPatientContext,
    state_id: int,
    expected_generation: int,
    last_page: SnapshotPage,
    max_released_at: datetime | None,
    selected_items: tuple[RemoteRevisionItem, ...],
) -> BootstrapOutcome:
    assert last_page.changes_cursor is not None
    if max_released_at is not None:
        return commit_bootstrap_result(
            context=context,
            state_id=state_id,
            expected_generation=expected_generation,
            changes_cursor=last_page.changes_cursor,
            meta=last_page.meta,
            selected_released_at=max_released_at,
            selected_items=selected_items,
        )
    if _coverage_allows_empty_baseline(last_page, context.admission_started_at):
        return commit_bootstrap_result(
            context=context,
            state_id=state_id,
            expected_generation=expected_generation,
            changes_cursor=last_page.changes_cursor,
            meta=last_page.meta,
            selected_released_at=None,
            selected_items=(),
        )
    return record_bootstrap_pending(
        context=context,
        state_id=state_id,
        expected_generation=expected_generation,
        meta=last_page.meta,
    )


def _execute_bootstrap(
    client: HgproxyLaboratoryClient,
    context: SelectedPatientContext,
    state_id: int,
    expected_generation: int,
    page_size: int,
) -> BootstrapOutcome:
    last_page, max_released_at, selected_items = _traverse_snapshot(
        client, context, page_size
    )
    return _apply_bootstrap_decision(
        context=context,
        state_id=state_id,
        expected_generation=expected_generation,
        last_page=last_page,
        max_released_at=max_released_at,
        selected_items=selected_items,
    )


def _fail_bootstrap(
    state_id: int, expected_generation: int, patient_id: UUID, error_code: str
) -> BootstrapOutcome:
    record_bootstrap_failure(
        state_id=state_id,
        expected_generation=expected_generation,
        error_code=error_code,
    )
    return BootstrapOutcome(
        status="failed", patient_id=patient_id, reason_code=error_code
    )


def _run_bootstrap_guarded(
    client: HgproxyLaboratoryClient,
    context: SelectedPatientContext,
    state: LaboratorySyncState,
    page_size: int,
) -> BootstrapOutcome:
    expected_generation = state.generation
    try:
        return _execute_bootstrap(
            client, context, state.pk, expected_generation, page_size
        )
    except GLOBAL_ERRORS:
        raise
    except LabConcurrencyError as exc:
        return BootstrapOutcome(
            status="concurrency_conflict",
            patient_id=context.patient_id,
            reason_code=exc.code,
        )
    except LabSyncError as exc:
        return _fail_bootstrap(
            state.pk, expected_generation, context.patient_id, exc.code
        )


def bootstrap_patient_context(
    client: HgproxyLaboratoryClient,
    context: SelectedPatientContext,
    *,
    page_size: int = DEFAULT_SNAPSHOT_PAGE_SIZE,
) -> BootstrapOutcome:
    """Execute initial snapshot bootstrap for one validated inpatient context."""
    _, state = ensure_bootstrap_state(context)
    if state.phase == LaboratorySyncState.Phase.READY:
        return BootstrapOutcome(
            status="already_ready",
            patient_id=context.patient_id,
            reason_code="already_ready",
        )
    return _run_bootstrap_guarded(client, context, state, page_size)


def bootstrap_selected_inpatients(
    client: HgproxyLaboratoryClient,
    *,
    patient_id: UUID | None = None,
    page_size: int = DEFAULT_SNAPSHOT_PAGE_SIZE,
) -> tuple[SelectionResult, list[BootstrapOutcome]]:
    """Select local inpatients and run initial bootstrap; global errors abort batch."""
    selection = select_inpatient_contexts(patient_id=patient_id)
    outcomes: list[BootstrapOutcome] = []
    for context in selection.selected:
        outcomes.append(bootstrap_patient_context(client, context, page_size=page_size))
    return selection, outcomes
