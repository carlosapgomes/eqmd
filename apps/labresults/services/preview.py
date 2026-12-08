"""Non-mutating dry-run simulation using shared sync rules (D8, R2)."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from operator import attrgetter
from typing import cast
from uuid import UUID

from apps.labresults.contracts import (
    DEFAULT_FEED_PAGE_SIZE,
    DEFAULT_SNAPSHOT_PAGE_SIZE,
    BootstrapOutcome,
    FeedChange,
    IncrementalOutcome,
    LabSyncError,
    PageApplyStats,
    RemoteRevisionItem,
    SelectedPatientContext,
    SnapshotPage,
)
from apps.labresults.models import (
    LaboratoryIntegration,
    LaboratoryRelease,
    LaboratoryResult,
    LaboratoryResultRevision,
    LaboratorySyncState,
)
from apps.labresults.services.actors import get_laboratory_integration
from apps.labresults.services.bootstrap import (
    GLOBAL_ERRORS,
    coverage_allows_empty_baseline,
    traverse_bootstrap_snapshot,
)
from apps.labresults.services.client import HgproxyLaboratoryClient
from apps.labresults.services.enrichment import fetch_release_snapshot
from apps.labresults.services.incremental import _RunTotals
from apps.labresults.services.releases import (
    bootstrap_mutation_status,
    check_immutable_association,
    decide_existing_revision,
)
from apps.labresults.services.selection import validate_patient_context
from apps.patients.models import Patient


@dataclass
class _EphemeralResult:
    patient_id: UUID
    released_at: datetime
    current_name: str
    current_value: str
    revisions: list[tuple[int, str, str, datetime | None]]


class _EphemeralPatientStore:
    """In-memory state seeded read-only from DB for multi-page dry-run checks."""

    def __init__(
        self,
        *,
        integration: LaboratoryIntegration | None,
        patient_id: UUID,
    ) -> None:
        self._integration = integration
        self._patient_id = patient_id
        self._db_releases: set[datetime] = set()
        if integration is not None:
            self._db_releases = set(
                LaboratoryRelease.objects.filter(
                    integration=integration, patient_id=patient_id
                ).values_list("released_at", flat=True)
            )
        self._ephemeral_releases: set[datetime] = set()
        self._results: dict[UUID, _EphemeralResult] = {}

    @property
    def patient_id(self) -> UUID:
        return self._patient_id

    def has_release(self, released_at: datetime) -> bool:
        return (
            released_at in self._db_releases or released_at in self._ephemeral_releases
        )

    def add_ephemeral_release(self, released_at: datetime) -> None:
        self._ephemeral_releases.add(released_at)

    def get_result(self, external_result_id: UUID) -> _EphemeralResult | None:
        cached = self._results.get(external_result_id)
        if cached is not None or self._integration is None:
            return cached
        existing = (
            LaboratoryResult.objects.select_related("release")
            .filter(
                integration=self._integration,
                external_result_id=external_result_id,
            )
            .first()
        )
        if existing is None:
            return None
        revisions = list(
            LaboratoryResultRevision.objects.filter(result=existing)
            .order_by("revision")
            .values_list("revision", "name", "value", "published_at")
        )
        release = cast(LaboratoryRelease, existing.release)
        loaded = _EphemeralResult(
            patient_id=attrgetter("patient_id")(release),
            released_at=release.released_at,
            current_name=existing.current_name,
            current_value=existing.current_value,
            revisions=revisions,
        )
        self._results[external_result_id] = loaded
        return loaded

    def apply_item(self, item: RemoteRevisionItem) -> str:
        existing = self.get_result(item.id)
        if existing is not None:
            check_immutable_association(
                existing.patient_id,
                existing.released_at,
                self._patient_id,
                item.released_at,
            )
            outcome, record_rev, update_current = decide_existing_revision(
                existing.revisions,
                existing.current_name,
                existing.current_value,
                item,
            )
            if record_rev:
                existing.revisions.append(
                    (item.revision, item.exam_name, item.value_text, item.published_at)
                )
            if update_current:
                existing.current_name = item.exam_name
                existing.current_value = item.value_text
            return outcome
        self._results[item.id] = _EphemeralResult(
            patient_id=self._patient_id,
            released_at=item.released_at,
            current_name=item.exam_name,
            current_value=item.value_text,
            revisions=[
                (item.revision, item.exam_name, item.value_text, item.published_at)
            ],
        )
        return "created"


def _context_is_still_valid(context: SelectedPatientContext) -> bool:
    patient = Patient.all_objects.filter(pk=context.patient_id).first()
    if patient is None:
        return False
    current, _ = validate_patient_context(patient)
    return current == context


def _build_bootstrap_preview_outcome(
    patient_id: UUID, counts: dict[str, int], *, preexisting: bool
) -> BootstrapOutcome:
    mutated = (counts["created"] + counts["updated"]) > 0
    stats = PageApplyStats(
        created_items=counts["created"],
        updated_items=counts["updated"],
        unchanged_items=counts["unchanged"],
        created_releases=0 if preexisting else 1,
        updated_releases=1 if (preexisting and mutated) else 0,
    )
    return BootstrapOutcome(
        status=bootstrap_mutation_status(stats),
        patient_id=patient_id,
        imported_items=stats.created_items,
        created_releases=stats.created_releases,
        updated_releases=stats.updated_releases,
        created_items=stats.created_items,
        updated_items=stats.updated_items,
    )


def _preview_bootstrap_release(
    context: SelectedPatientContext,
    integration: LaboratoryIntegration | None,
    max_released_at: datetime,
    selected_items: Sequence[RemoteRevisionItem],
) -> BootstrapOutcome:
    store = _EphemeralPatientStore(
        integration=integration, patient_id=context.patient_id
    )
    preexisting = store.has_release(max_released_at)
    if not preexisting:
        store.add_ephemeral_release(max_released_at)
    counts = {"created": 0, "updated": 0, "unchanged": 0}
    try:
        for item in selected_items:
            counts[store.apply_item(item)] += 1
    except GLOBAL_ERRORS:
        raise
    except LabSyncError as exc:
        return BootstrapOutcome(
            status="failed", patient_id=context.patient_id, reason_code=exc.code
        )
    return _build_bootstrap_preview_outcome(
        context.patient_id, counts, preexisting=preexisting
    )


def _preview_empty_bootstrap(
    last_page: SnapshotPage, context: SelectedPatientContext
) -> BootstrapOutcome:
    if coverage_allows_empty_baseline(last_page, context.admission_started_at):
        return BootstrapOutcome(status="empty_ready", patient_id=context.patient_id)
    reason = (
        "never_collected"
        if last_page.meta.data_state == "uninitialized"
        else "pending_coverage"
    )
    return BootstrapOutcome(
        status="pending_coverage", patient_id=context.patient_id, reason_code=reason
    )


def _bootstrap_status(status: str, patient_id: UUID, reason: str) -> BootstrapOutcome:
    return BootstrapOutcome(status=status, patient_id=patient_id, reason_code=reason)


def _preview_bootstrap(
    client: HgproxyLaboratoryClient,
    context: SelectedPatientContext,
    *,
    integration: LaboratoryIntegration | None,
    page_size: int = DEFAULT_SNAPSHOT_PAGE_SIZE,
) -> BootstrapOutcome:
    try:
        last_page, max_released_at, items = traverse_bootstrap_snapshot(
            client, context, page_size=page_size
        )
    except GLOBAL_ERRORS:
        raise
    except LabSyncError as exc:
        return _bootstrap_status("failed", context.patient_id, exc.code)
    if not _context_is_still_valid(context):
        return _bootstrap_status(
            "context_changed", context.patient_id, "context_changed"
        )
    if max_released_at is not None:
        return _preview_bootstrap_release(context, integration, max_released_at, items)
    return _preview_empty_bootstrap(last_page, context)


def _apply_preview_change(
    *,
    store: _EphemeralPatientStore,
    admission_started_at: datetime,
    change: FeedChange,
    created_releases: set[datetime],
    mutated_preexisting: set[datetime],
    counts: dict[str, int],
) -> None:
    item = change.result
    existing = store.get_result(item.id)
    if existing is not None:
        check_immutable_association(
            existing.patient_id,
            existing.released_at,
            store.patient_id,
            item.released_at,
        )
    if item.released_at <= admission_started_at:
        return
    if not store.has_release(item.released_at):
        if change.change_type == "updated":
            return
        store.add_ephemeral_release(item.released_at)
        created_releases.add(item.released_at)
    outcome = store.apply_item(item)
    counts[outcome] += 1
    if outcome in ("created", "updated") and item.released_at not in created_releases:
        mutated_preexisting.add(item.released_at)


def _apply_preview_page(
    *,
    store: _EphemeralPatientStore,
    admission_started_at: datetime,
    changes: Sequence[FeedChange],
    enriched_groups: dict[datetime, tuple[RemoteRevisionItem, ...]],
) -> PageApplyStats:
    created_releases: set[datetime] = set()
    mutated_preexisting: set[datetime] = set()
    counts = {"created": 0, "updated": 0, "unchanged": 0}

    for released_at, items in sorted(enriched_groups.items()):
        if released_at <= admission_started_at:
            continue
        if not store.has_release(released_at):
            store.add_ephemeral_release(released_at)
            created_releases.add(released_at)
        for item in items:
            counts[store.apply_item(item)] += 1

    for change in changes:
        _apply_preview_change(
            store=store,
            admission_started_at=admission_started_at,
            change=change,
            created_releases=created_releases,
            mutated_preexisting=mutated_preexisting,
            counts=counts,
        )

    return PageApplyStats(
        created_items=counts["created"],
        updated_items=counts["updated"],
        unchanged_items=counts["unchanged"],
        created_releases=len(created_releases),
        updated_releases=len(mutated_preexisting),
    )


def _enrich_preview_candidates(
    client: HgproxyLaboratoryClient,
    context: SelectedPatientContext,
    store: _EphemeralPatientStore,
    changes: Sequence[FeedChange],
    *,
    page_size: int,
) -> dict[datetime, tuple[RemoteRevisionItem, ...]]:
    candidates = {
        change.result.released_at
        for change in changes
        if change.change_type == "created"
        and change.result.released_at > context.admission_started_at
        and not store.has_release(change.result.released_at)
    }
    return {
        released_at: fetch_release_snapshot(
            client,
            record=context.normalized_record,
            released_at=released_at,
            page_size=page_size,
        )
        for released_at in sorted(candidates)
    }


def _preview_incremental(
    client: HgproxyLaboratoryClient,
    context: SelectedPatientContext,
    state: LaboratorySyncState,
    *,
    integration: LaboratoryIntegration | None,
    page_size: int = DEFAULT_FEED_PAGE_SIZE,
    enrichment_page_size: int = DEFAULT_SNAPSHOT_PAGE_SIZE,
) -> IncrementalOutcome:
    store = _EphemeralPatientStore(
        integration=integration, patient_id=context.patient_id
    )
    totals = _RunTotals()
    try:
        for page in client.iter_laboratory_changes_pages(
            record=context.normalized_record,
            cursor=state.changes_cursor,
            page_size=page_size,
        ):
            enriched = _enrich_preview_candidates(
                client, context, store, page.changes, page_size=enrichment_page_size
            )
            if not _context_is_still_valid(context):
                return totals.to_outcome(
                    "context_changed",
                    context.patient_id,
                    reason_code="context_changed",
                )
            totals.add(
                _apply_preview_page(
                    store=store,
                    admission_started_at=context.admission_started_at,
                    changes=page.changes,
                    enriched_groups=enriched,
                )
            )
    except GLOBAL_ERRORS:
        raise
    except LabSyncError as exc:
        return totals.to_outcome("failed", context.patient_id, reason_code=exc.code)

    has_mutations = (
        totals.created_items
        + totals.updated_items
        + totals.created_releases
        + totals.updated_releases
    ) > 0
    return totals.to_outcome("updated" if has_mutations else "noop", context.patient_id)


def preview_patient_context(
    client: HgproxyLaboratoryClient,
    context: SelectedPatientContext,
    *,
    state: LaboratorySyncState | None,
) -> BootstrapOutcome | IncrementalOutcome:
    """Simulate one patient context without creating actors, rows, or cache changes."""
    integration = get_laboratory_integration()
    if state is None or state.phase == LaboratorySyncState.Phase.BOOTSTRAP:
        return _preview_bootstrap(client, context, integration=integration)
    return _preview_incremental(client, context, state, integration=integration)
