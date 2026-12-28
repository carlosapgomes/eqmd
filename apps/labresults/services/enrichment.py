"""Out-of-lock enrichment of omitted lab releases triggered by created items (D5)."""

from collections.abc import Sequence
from datetime import datetime, timedelta
from uuid import UUID

from apps.labresults.contracts import (
    DEFAULT_SNAPSHOT_PAGE_SIZE,
    FeedChange,
    LabSchemaError,
    RemoteRevisionItem,
    SelectedPatientContext,
)
from apps.labresults.models import LaboratoryIntegration, LaboratoryRelease
from apps.labresults.models.releases import compute_group_key
from apps.labresults.services.client import HgproxyLaboratoryClient


def fetch_release_snapshot(
    client: HgproxyLaboratoryClient,
    *,
    record: str,
    released_at: datetime,
    category: str | None = "laboratory",
    page_size: int = DEFAULT_SNAPSHOT_PAGE_SIZE,
) -> tuple[RemoteRevisionItem, ...]:
    """Fetch every item of one exact laboratory release instant from /laboratory-results."""
    items_by_id: dict[UUID, RemoteRevisionItem] = {}
    released_before = released_at + timedelta(microseconds=1)
    for page in client.iter_laboratory_snapshot_pages(
        record=record,
        released_from=released_at,
        released_before=released_before,
        category=category,
        page_size=page_size,
    ):
        for item in page.results:
            if item.released_at != released_at:
                raise LabSchemaError("unexpected_release_instant")
            existing = items_by_id.get(item.id)
            if existing is not None and existing != item:
                raise LabSchemaError("conflicting_duplicate_in_snapshot")
            items_by_id[item.id] = item
    return tuple(items_by_id.values())


def fetch_omitted_group_snapshots(
    client: HgproxyLaboratoryClient,
    *,
    integration: LaboratoryIntegration,
    context: SelectedPatientContext,
    changes: Sequence[FeedChange],
    page_size: int = DEFAULT_SNAPSHOT_PAGE_SIZE,
) -> dict[datetime, tuple[RemoteRevisionItem, ...]]:
    """Fetch complete snapshots for eligible created lab releases absent locally.

    Executed strictly outside database transactions and row locks; never
    adopts the enrichment snapshot's ``changes_cursor`` as the feed checkpoint.
    Non-laboratory exams arrive complete in the feed and never trigger enrichment.
    """
    candidates = {
        compute_group_key(
            "laboratory", change.result.released_at
        ): change.result.released_at
        for change in changes
        if change.change_type == "created"
        and change.result.category == "laboratory"
        and change.result.released_at > context.admission_started_at
    }
    if not candidates:
        return {}
    existing = set(
        LaboratoryRelease.objects.filter(
            integration=integration,
            patient_id=context.patient_id,
            group_key__in=candidates.keys(),
        )
        .exclude(event__is_deleted=True)
        .values_list("group_key", flat=True)
    )
    missing = sorted(
        released_at
        for group_key, released_at in candidates.items()
        if group_key not in existing
    )
    return {
        released_at: fetch_release_snapshot(
            client,
            record=context.normalized_record,
            released_at=released_at,
            category="laboratory",
            page_size=page_size,
        )
        for released_at in missing
    }
