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
from apps.labresults.models.releases import compute_group_key
from apps.labresults.services.actors import get_laboratory_integration
from apps.labresults.services.bootstrap import (
    GLOBAL_ERRORS,
    BootstrapGroup,
    coverage_allows_empty_baseline,
    traverse_bootstrap_snapshot,
)
from apps.labresults.services.client import HgproxyLaboratoryClient
from apps.labresults.services.enrichment import fetch_release_snapshot
from apps.labresults.services.incremental import _RunTotals
from apps.labresults.services.releases import (
    RevisionTuple,
    bootstrap_mutation_status,
    check_immutable_association,
    decide_existing_revision,
    item_summary_value,
)
from apps.labresults.services.selection import validate_patient_context
from apps.patients.models import Patient


@dataclass
class _EphemeralResult:
    patient_id: UUID
    category: str
    group_key: str
    released_at: datetime
    released_at_precision: str
    current_name: str
    current_value: str
    revisions: list[RevisionTuple]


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
        self._active_releases: dict[str, str] = {}
        self._preexisting_releases: set[str] = set()
        self._soft_deleted_releases: set[str] = set()
        self._release_items: dict[str, set[UUID]] = {}
        if integration is not None:
            for group_key, precision, is_deleted in LaboratoryRelease.objects.filter(
                integration=integration, patient_id=patient_id
            ).values_list("group_key", "released_at_precision", "event__is_deleted"):
                if is_deleted is False:
                    self._active_releases[group_key] = precision
                    self._preexisting_releases.add(group_key)
                else:
                    self._soft_deleted_releases.add(group_key)
            for ext_id, group_key in LaboratoryResult.objects.filter(
                integration=integration, release__patient_id=patient_id
            ).values_list("external_result_id", "release__group_key"):
                self._release_items.setdefault(group_key, set()).add(ext_id)
        self._results: dict[UUID, _EphemeralResult] = {}

    @property
    def patient_id(self) -> UUID:
        return self._patient_id

    def has_release(self, group_key: str) -> bool:
        return group_key in self._active_releases

    def add_ephemeral_release(self, group_key: str, precision: str = "minute") -> None:
        self._active_releases[group_key] = precision
        self._soft_deleted_releases.discard(group_key)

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
        revisions: list[RevisionTuple] = list(
            LaboratoryResultRevision.objects.filter(result=existing)
            .order_by("revision")
            .values_list("revision", "name", "value", "published_at", "content_hash")
        )
        release = cast(LaboratoryRelease, existing.release)
        loaded = _EphemeralResult(
            patient_id=attrgetter("patient_id")(release),
            category=release.category,
            group_key=release.group_key,
            released_at=release.released_at,
            released_at_precision=release.released_at_precision,
            current_name=existing.current_name,
            current_value=existing.current_value,
            revisions=revisions,
        )
        self._results[external_result_id] = loaded
        return loaded

    def apply_item(
        self,
        item: RemoteRevisionItem,
        *,
        created_releases: set[str] | None = None,
        mutated_preexisting: set[str] | None = None,
    ) -> str:
        existing = self.get_result(item.id)
        summary_value = item_summary_value(item)
        if existing is None:
            group_key = compute_group_key(item.category, item.released_at, item.id)
            self._results[item.id] = _EphemeralResult(
                patient_id=self._patient_id,
                category=item.category,
                group_key=group_key,
                released_at=item.released_at,
                released_at_precision=item.released_at_precision,
                current_name=item.exam_name,
                current_value=summary_value,
                revisions=[
                    (
                        item.revision,
                        item.exam_name,
                        summary_value,
                        item.published_at,
                        item.content_hash or None,
                    )
                ],
            )
            self._release_items.setdefault(group_key, set()).add(item.id)
            self._mark_updated_release(
                group_key,
                created_releases=created_releases,
                mutated_preexisting=mutated_preexisting,
            )
            return "created"

        check_immutable_association(
            existing.patient_id,
            existing.released_at,
            self._patient_id,
            item.released_at,
            allow_released_at_change=(item.identity_mode == "pol-v1"),
        )
        outcome, record_rev, update_current = decide_existing_revision(
            existing.revisions,
            existing.current_name,
            existing.current_value,
            item,
        )
        if record_rev:
            existing.revisions.append(
                (
                    item.revision,
                    item.exam_name,
                    summary_value,
                    item.published_at,
                    item.content_hash or None,
                )
            )
        if not update_current:
            return outcome

        existing.current_name = item.exam_name
        existing.current_value = summary_value
        if item.identity_mode != "pol-v1":
            self._mark_updated_release(
                existing.group_key,
                created_releases=created_releases,
                mutated_preexisting=mutated_preexisting,
            )
            return outcome

        self._apply_pol_v1_regroup(
            existing,
            item,
            created_releases=created_releases,
            mutated_preexisting=mutated_preexisting,
        )
        return outcome

    def _mark_updated_release(
        self,
        group_key: str,
        *,
        created_releases: set[str] | None,
        mutated_preexisting: set[str] | None,
    ) -> None:
        if created_releases is not None and group_key in created_releases:
            return
        if mutated_preexisting is not None:
            mutated_preexisting.add(group_key)

    def _apply_pol_v1_regroup(
        self,
        existing: _EphemeralResult,
        item: RemoteRevisionItem,
        *,
        created_releases: set[str] | None,
        mutated_preexisting: set[str] | None,
    ) -> None:
        source_group_key = existing.group_key
        if item.category in ("imaging", "pathology", "other"):
            existing.released_at = item.released_at
            existing.released_at_precision = item.released_at_precision
            self._active_releases[source_group_key] = item.released_at_precision
            self._mark_updated_release(
                source_group_key,
                created_releases=created_releases,
                mutated_preexisting=mutated_preexisting,
            )
            return

        target_group_key = compute_group_key("laboratory", item.released_at, item.id)
        if target_group_key == source_group_key:
            existing.released_at_precision = item.released_at_precision
            self._active_releases[source_group_key] = item.released_at_precision
            self._mark_updated_release(
                source_group_key,
                created_releases=created_releases,
                mutated_preexisting=mutated_preexisting,
            )
            return

        source_items = self._release_items.get(source_group_key, set())
        target_exists = self.has_release(target_group_key)
        target_in_store = (
            target_exists or target_group_key in self._soft_deleted_releases
        )
        if len(source_items) == 1 and not target_in_store:
            self._active_releases.pop(source_group_key, None)
            self._active_releases[target_group_key] = item.released_at_precision
            self._release_items[target_group_key] = self._release_items.pop(
                source_group_key, {item.id}
            )
            existing.group_key = target_group_key
            existing.released_at = item.released_at
            existing.released_at_precision = item.released_at_precision
            if created_releases is not None and source_group_key in created_releases:
                created_releases.remove(source_group_key)
                created_releases.add(target_group_key)
            else:
                if source_group_key in self._preexisting_releases:
                    self._preexisting_releases.add(target_group_key)
                if mutated_preexisting is not None:
                    mutated_preexisting.discard(source_group_key)
                    mutated_preexisting.add(target_group_key)
            return

        if not target_exists:
            self.add_ephemeral_release(target_group_key, item.released_at_precision)
            if created_releases is not None:
                created_releases.add(target_group_key)
        else:
            self._mark_updated_release(
                target_group_key,
                created_releases=created_releases,
                mutated_preexisting=mutated_preexisting,
            )
        source_items.discard(item.id)
        self._release_items.setdefault(target_group_key, set()).add(item.id)
        existing.group_key = target_group_key
        existing.released_at = item.released_at
        existing.released_at_precision = item.released_at_precision
        if not source_items:
            self._active_releases.pop(source_group_key, None)
            self._soft_deleted_releases.add(source_group_key)
            if mutated_preexisting is not None:
                mutated_preexisting.discard(source_group_key)


def _context_is_still_valid(context: SelectedPatientContext) -> bool:
    patient = Patient.all_objects.filter(pk=context.patient_id).first()
    if patient is None:
        return False
    current, _ = validate_patient_context(patient)
    return current == context


def _preview_bootstrap_releases(
    context: SelectedPatientContext,
    integration: LaboratoryIntegration | None,
    selected_groups: Sequence[BootstrapGroup],
) -> BootstrapOutcome:
    store = _EphemeralPatientStore(
        integration=integration, patient_id=context.patient_id
    )
    created_releases: set[str] = set()
    mutated_preexisting: set[str] = set()
    counts = {"created": 0, "updated": 0, "unchanged": 0}
    try:
        for _, items in selected_groups:
            if not items:
                continue
            first = items[0]
            group_key = compute_group_key(first.category, first.released_at, first.id)
            if not store.has_release(group_key):
                precision = (
                    "minute"
                    if any(i.released_at_precision == "minute" for i in items)
                    else "date"
                )
                store.add_ephemeral_release(group_key, precision)
                created_releases.add(group_key)
            for item in items:
                counts[
                    store.apply_item(
                        item,
                        created_releases=created_releases,
                        mutated_preexisting=mutated_preexisting,
                    )
                ] += 1
    except GLOBAL_ERRORS:
        raise
    except LabSyncError as exc:
        return BootstrapOutcome(
            status="failed", patient_id=context.patient_id, reason_code=exc.code
        )
    stats = PageApplyStats(
        created_items=counts["created"],
        updated_items=counts["updated"],
        unchanged_items=counts["unchanged"],
        created_releases=len(created_releases),
        updated_releases=len(mutated_preexisting),
    )
    return BootstrapOutcome(
        status=bootstrap_mutation_status(stats),
        patient_id=context.patient_id,
        imported_items=stats.created_items,
        created_releases=stats.created_releases,
        updated_releases=stats.updated_releases,
        created_items=stats.created_items,
        updated_items=stats.updated_items,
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
        last_page, selected_groups = traverse_bootstrap_snapshot(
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
    if selected_groups:
        return _preview_bootstrap_releases(context, integration, selected_groups)
    return _preview_empty_bootstrap(last_page, context)


def _apply_preview_change(
    *,
    store: _EphemeralPatientStore,
    admission_started_at: datetime,
    change: FeedChange,
    created_releases: set[str],
    mutated_preexisting: set[str],
    counts: dict[str, int],
) -> None:
    item = change.result
    existing = store.get_result(item.id)
    if existing is not None:
        outcome = store.apply_item(
            item,
            created_releases=created_releases,
            mutated_preexisting=mutated_preexisting,
        )
        counts[outcome] += 1
        return
    if item.released_at <= admission_started_at:
        return
    group_key = compute_group_key(item.category, item.released_at, item.id)
    if not store.has_release(group_key):
        if change.change_type == "updated":
            return
        store.add_ephemeral_release(group_key, item.released_at_precision)
        created_releases.add(group_key)
    outcome = store.apply_item(
        item,
        created_releases=created_releases,
        mutated_preexisting=mutated_preexisting,
    )
    counts[outcome] += 1


def _apply_preview_page(
    *,
    store: _EphemeralPatientStore,
    admission_started_at: datetime,
    changes: Sequence[FeedChange],
    enriched_groups: dict[datetime, tuple[RemoteRevisionItem, ...]],
) -> PageApplyStats:
    created_releases: set[str] = set()
    mutated_preexisting: set[str] = set()
    counts = {"created": 0, "updated": 0, "unchanged": 0}

    for released_at, items in sorted(enriched_groups.items()):
        if released_at <= admission_started_at or not items:
            continue
        group_key = compute_group_key("laboratory", released_at)
        if not store.has_release(group_key):
            precision = (
                "minute"
                if any(i.released_at_precision == "minute" for i in items)
                else "date"
            )
            store.add_ephemeral_release(group_key, precision)
            created_releases.add(group_key)
        for item in items:
            counts[
                store.apply_item(
                    item,
                    created_releases=created_releases,
                    mutated_preexisting=mutated_preexisting,
                )
            ] += 1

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
        compute_group_key(
            "laboratory", change.result.released_at
        ): change.result.released_at
        for change in changes
        if change.change_type == "created"
        and change.result.category == "laboratory"
        and change.result.released_at > context.admission_started_at
        and not store.has_release(
            compute_group_key("laboratory", change.result.released_at)
        )
    }
    return {
        released_at: fetch_release_snapshot(
            client,
            record=context.normalized_record,
            released_at=released_at,
            category="laboratory",
            page_size=page_size,
        )
        for released_at in sorted(candidates.values())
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
