"""Initial snapshot bootstrap selecting lean per-category baseline > B (D3, D4, D6)."""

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
NON_LAB_CATEGORIES = ("imaging", "pathology", "other")

BootstrapGroup = tuple[datetime, tuple[RemoteRevisionItem, ...]]


class _PerCategoryAccumulator:
    """Keep newest lab release group plus newest exam per non-lab category > B."""

    def __init__(self, admission_started_at: datetime) -> None:
        self._boundary = admission_started_at
        self.lab_max_released_at: datetime | None = None
        self.lab_items: dict[UUID, RemoteRevisionItem] = {}
        self.non_lab_items: dict[str, RemoteRevisionItem] = {}
        self.last_page: SnapshotPage | None = None

    @staticmethod
    def _non_lab_sort_key(item: RemoteRevisionItem) -> tuple[datetime, str, str]:
        return (item.released_at, item.source_key, str(item.id))

    def _consume_lab_item(self, item: RemoteRevisionItem) -> None:
        if (
            self.lab_max_released_at is None
            or item.released_at > self.lab_max_released_at
        ):
            self.lab_max_released_at = item.released_at
            self.lab_items = {item.id: item}
            return
        if item.released_at == self.lab_max_released_at:
            existing = self.lab_items.get(item.id)
            if existing is not None and existing != item:
                raise LabSchemaError("conflicting_duplicate_in_snapshot")
            self.lab_items[item.id] = item

    def _consume_non_lab_item(self, item: RemoteRevisionItem) -> None:
        current = self.non_lab_items.get(item.category)
        if current is None:
            self.non_lab_items[item.category] = item
            return
        if current.id == item.id:
            if current != item:
                raise LabSchemaError("conflicting_duplicate_in_snapshot")
            return
        if self._non_lab_sort_key(item) > self._non_lab_sort_key(current):
            self.non_lab_items[item.category] = item

    def consume_page(self, page: SnapshotPage) -> None:
        self.last_page = page
        for item in page.results:
            if item.released_at <= self._boundary:
                continue
            if item.category == "laboratory":
                self._consume_lab_item(item)
            else:
                self._consume_non_lab_item(item)

    def selected_groups(self) -> tuple[BootstrapGroup, ...]:
        groups: list[BootstrapGroup] = []
        if self.lab_max_released_at is not None and self.lab_items:
            groups.append((self.lab_max_released_at, tuple(self.lab_items.values())))
        for category in NON_LAB_CATEGORIES:
            item = self.non_lab_items.get(category)
            if item is not None:
                groups.append((item.released_at, (item,)))
        return tuple(groups)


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
) -> tuple[SnapshotPage, tuple[BootstrapGroup, ...]]:
    accumulator = _PerCategoryAccumulator(context.admission_started_at)
    for page in client.iter_laboratory_snapshot_pages(
        record=context.normalized_record,
        released_from=context.admission_started_at,
        page_size=page_size,
    ):
        accumulator.consume_page(page)
    last_page = accumulator.last_page
    if last_page is None or not last_page.changes_cursor:
        raise LabSchemaError("missing_changes_cursor")
    return last_page, accumulator.selected_groups()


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
) -> tuple[SnapshotPage, tuple[BootstrapGroup, ...]]:
    """Pure snapshot traversal selecting the lean per-category baseline > B."""
    return _traverse_snapshot(client, context, page_size)


def _apply_bootstrap_decision(
    *,
    context: SelectedPatientContext,
    state_id: int,
    expected_generation: int,
    last_page: SnapshotPage,
    selected_groups: tuple[BootstrapGroup, ...],
) -> BootstrapOutcome:
    assert last_page.changes_cursor is not None
    if selected_groups:
        return commit_bootstrap_result(
            context=context,
            state_id=state_id,
            expected_generation=expected_generation,
            changes_cursor=last_page.changes_cursor,
            meta=last_page.meta,
            selected_groups=selected_groups,
        )
    if _coverage_allows_empty_baseline(last_page, context.admission_started_at):
        return commit_bootstrap_result(
            context=context,
            state_id=state_id,
            expected_generation=expected_generation,
            changes_cursor=last_page.changes_cursor,
            meta=last_page.meta,
            selected_groups=(),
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
    last_page, selected_groups = _traverse_snapshot(client, context, page_size)
    return _apply_bootstrap_decision(
        context=context,
        state_id=state_id,
        expected_generation=expected_generation,
        last_page=last_page,
        selected_groups=selected_groups,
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
