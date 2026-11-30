"""Incremental /laboratory-changes catch-up with per-page atomic commits (D5, D6)."""

from dataclasses import dataclass
from typing import cast
from uuid import UUID

from apps.labresults.contracts import (
    DEFAULT_FEED_PAGE_SIZE,
    DEFAULT_SNAPSHOT_PAGE_SIZE,
    IncrementalOutcome,
    LabAuthenticationError,
    LabConcurrencyError,
    LabConfigurationError,
    LabCursorSigningUnavailableError,
    LabSchemaError,
    LabSyncError,
    PageApplyStats,
    SelectedPatientContext,
    SelectionResult,
)
from apps.labresults.models import LaboratoryIntegration, LaboratorySyncState
from apps.labresults.services.checkpoints import (
    commit_incremental_page,
    load_ready_sync_state,
    record_incremental_failure,
)
from apps.labresults.services.client import HgproxyLaboratoryClient
from apps.labresults.services.enrichment import fetch_omitted_group_snapshots
from apps.labresults.services.selection import select_inpatient_contexts

GLOBAL_ERRORS = (
    LabAuthenticationError,
    LabConfigurationError,
    LabCursorSigningUnavailableError,
)


@dataclass
class _RunTotals:
    pages: int = 0
    created_items: int = 0
    updated_items: int = 0
    unchanged_items: int = 0
    created_releases: int = 0
    updated_releases: int = 0

    def add(self, stats: PageApplyStats) -> None:
        self.pages += 1
        self.created_items += stats.created_items
        self.updated_items += stats.updated_items
        self.unchanged_items += stats.unchanged_items
        self.created_releases += stats.created_releases
        self.updated_releases += stats.updated_releases

    def to_outcome(
        self, status: str, patient_id: UUID, reason_code: str | None = None
    ) -> IncrementalOutcome:
        return IncrementalOutcome(
            status=status,
            patient_id=patient_id,
            pages_processed=self.pages,
            created_items=self.created_items,
            updated_items=self.updated_items,
            unchanged_items=self.unchanged_items,
            created_releases=self.created_releases,
            updated_releases=self.updated_releases,
            reason_code=reason_code,
        )


def _process_pages(
    client: HgproxyLaboratoryClient,
    context: SelectedPatientContext,
    state: LaboratorySyncState,
    *,
    page_size: int,
    enrichment_page_size: int,
    totals: _RunTotals,
) -> IncrementalOutcome:
    expected_generation = state.generation
    expected_cursor = state.changes_cursor
    if not expected_cursor:
        raise LabSchemaError("missing_changes_cursor")
    integration = cast(LaboratoryIntegration, state.integration)
    for page in client.iter_laboratory_changes_pages(
        record=context.normalized_record,
        cursor=expected_cursor,
        page_size=page_size,
    ):
        enriched = fetch_omitted_group_snapshots(
            client,
            integration=integration,
            context=context,
            changes=page.changes,
            page_size=enrichment_page_size,
        )
        commit_result = commit_incremental_page(
            context=context,
            state_id=state.pk,
            expected_generation=expected_generation,
            expected_cursor=expected_cursor,
            page=page,
            enriched_groups=enriched,
        )
        if commit_result.status == "context_changed":
            return totals.to_outcome(
                "context_changed", context.patient_id, reason_code="context_changed"
            )
        totals.add(commit_result.stats)
        expected_generation = commit_result.new_generation
        expected_cursor = commit_result.next_cursor
    has_mutations = (
        totals.created_items
        + totals.updated_items
        + totals.created_releases
        + totals.updated_releases
    ) > 0
    return totals.to_outcome("updated" if has_mutations else "noop", context.patient_id)


def sync_patient_context_incremental(
    client: HgproxyLaboratoryClient,
    context: SelectedPatientContext,
    *,
    page_size: int = DEFAULT_FEED_PAGE_SIZE,
    enrichment_page_size: int = DEFAULT_SNAPSHOT_PAGE_SIZE,
) -> IncrementalOutcome:
    """Consume all available incremental pages for one READY inpatient context."""
    state = load_ready_sync_state(context)
    if state is None or state.phase != LaboratorySyncState.Phase.READY:
        return IncrementalOutcome(
            status="not_ready",
            patient_id=context.patient_id,
            reason_code="not_ready",
        )
    totals = _RunTotals()
    try:
        return _process_pages(
            client,
            context,
            state,
            page_size=page_size,
            enrichment_page_size=enrichment_page_size,
            totals=totals,
        )
    except GLOBAL_ERRORS:
        raise
    except LabConcurrencyError as exc:
        return totals.to_outcome(
            "concurrency_conflict", context.patient_id, reason_code=exc.code
        )
    except LabSyncError as exc:
        current_state = load_ready_sync_state(context)
        if current_state is not None:
            record_incremental_failure(
                state_id=current_state.pk,
                expected_generation=current_state.generation,
                error_code=exc.code,
            )
        return totals.to_outcome("failed", context.patient_id, reason_code=exc.code)


def sync_incremental_inpatients(
    client: HgproxyLaboratoryClient,
    *,
    patient_id: UUID | None = None,
    page_size: int = DEFAULT_FEED_PAGE_SIZE,
    enrichment_page_size: int = DEFAULT_SNAPSHOT_PAGE_SIZE,
) -> tuple[SelectionResult, list[IncrementalOutcome]]:
    """Run incremental sync for all READY local inpatient contexts."""
    selection = select_inpatient_contexts(patient_id=patient_id)
    outcomes = [
        sync_patient_context_incremental(
            client,
            context,
            page_size=page_size,
            enrichment_page_size=enrichment_page_size,
        )
        for context in selection.selected
    ]
    return selection, outcomes
