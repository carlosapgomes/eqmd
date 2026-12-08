"""Materialization and incremental revision application for releases (D1, D5, D7)."""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from operator import attrgetter
from typing import Any, Protocol, cast

from django.contrib.auth.base_user import AbstractBaseUser
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from apps.labresults.contracts import (
    FeedChange,
    LabRevisionConflictError,
    PageApplyStats,
    RemoteRevisionItem,
)
from apps.labresults.models import (
    LaboratoryIntegration,
    LaboratoryRelease,
    LaboratoryReleaseEvent,
    LaboratoryResult,
    LaboratoryResultRevision,
)
from apps.labresults.services.actors import ensure_laboratory_integration
from apps.patients.models import Patient


class _RevisionItem(Protocol):
    @property
    def id(self) -> uuid.UUID: ...
    @property
    def revision(self) -> int: ...
    @property
    def exam_name(self) -> str: ...
    @property
    def value_text(self) -> str: ...
    @property
    def released_at(self) -> datetime: ...
    @property
    def published_at(self) -> datetime | None: ...


@dataclass(frozen=True)
class _MaterializedItem:
    id: uuid.UUID
    revision: int
    exam_name: str
    value_text: str
    released_at: datetime
    published_at: datetime | None


def _invalidate_patient_timeline_caches(patient_pk: uuid.UUID) -> None:
    cache.delete_many(
        [
            f"timeline_filters_{patient_pk}",
            f"event_counts_{patient_pk}",
            f"event_creators_{patient_pk}",
            f"event_type_counts_{patient_pk}",
        ]
    )


def _create_event_for_release(
    release: LaboratoryRelease,
    patient: Patient,
    released_at: datetime,
    actor: AbstractBaseUser,
) -> LaboratoryReleaseEvent:
    event = LaboratoryReleaseEvent(
        release=release,
        patient=patient,
        event_datetime=released_at,
        description="Resultados laboratoriais importados automaticamente",
        created_by=actor,
        updated_by=actor,
        is_draft=False,
    )
    event._history_user = actor
    event.save()
    return event


def _create_release_with_event(
    integration: LaboratoryIntegration,
    patient: Patient,
    released_at: datetime,
    actor: AbstractBaseUser,
) -> LaboratoryRelease:
    release = LaboratoryRelease.objects.create(
        integration=integration, patient=patient, released_at=released_at
    )
    _create_event_for_release(release, patient, released_at, actor)
    return release


def check_immutable_association(
    actual_patient_id: uuid.UUID,
    actual_released_at: datetime,
    expected_patient_id: uuid.UUID,
    expected_released_at: datetime,
) -> None:
    """Fail if an external_result_id attempts to change patient or released_at."""
    if (
        actual_patient_id != expected_patient_id
        or actual_released_at != expected_released_at
    ):
        raise LabRevisionConflictError("immutable_association_conflict")


def decide_existing_revision(
    revisions: Sequence[tuple[int, str, str, datetime | None]],
    current_name: str,
    current_value: str,
    item: _RevisionItem,
) -> tuple[str, bool, bool]:
    """Pure revision decision shared by write persistence and dry-run preview.

    Returns ``(outcome, should_record_revision, should_update_current)``.
    """
    same_rev = next((rev for rev in revisions if rev[0] == item.revision), None)
    if same_rev is not None:
        if (same_rev[1], same_rev[2], same_rev[3]) != (
            item.exam_name,
            item.value_text,
            item.published_at,
        ):
            raise LabRevisionConflictError("revision_payload_conflict")
        return "unchanged", False, False
    max_revision = max((rev[0] for rev in revisions), default=0)
    if item.revision < max_revision:
        return "unchanged", True, False
    content_changed = current_name != item.exam_name or current_value != item.value_text
    return ("updated" if content_changed else "unchanged"), True, content_changed


def _validate_immutable_association(
    existing: LaboratoryResult, patient: Patient, released_at: datetime
) -> None:
    existing_release = cast(LaboratoryRelease, existing.release)
    check_immutable_association(
        attrgetter("patient_id")(existing_release),
        existing_release.released_at,
        patient.pk,
        released_at,
    )


def _apply_existing_result_revision(
    existing: LaboratoryResult,
    item: _RevisionItem,
    actor: AbstractBaseUser,
) -> str:
    revisions = list(
        LaboratoryResultRevision.objects.filter(result=existing)
        .order_by("revision")
        .values_list("revision", "name", "value", "published_at")
    )
    outcome, record_rev, update_current = decide_existing_revision(
        revisions, existing.current_name, existing.current_value, item
    )
    if record_rev:
        LaboratoryResultRevision.objects.create(
            result=existing,
            revision=item.revision,
            name=item.exam_name,
            value=item.value_text,
            published_at=item.published_at,
            actor=actor,
        )
    if update_current:
        existing.current_name = item.exam_name
        existing.current_value = item.value_text
        existing.save(update_fields=["current_name", "current_value", "updated_at"])
    return outcome


def _apply_item_to_release(
    integration: LaboratoryIntegration,
    patient: Patient,
    release: LaboratoryRelease,
    item: _RevisionItem,
    actor: AbstractBaseUser,
) -> str:
    existing = (
        LaboratoryResult.objects.select_related("release")
        .filter(integration=integration, external_result_id=item.id)
        .first()
    )
    if existing is not None:
        _validate_immutable_association(existing, patient, item.released_at)
        return _apply_existing_result_revision(existing, item, actor)
    result = LaboratoryResult.objects.create(
        external_result_id=item.id,
        integration=integration,
        release=release,
        current_name=item.exam_name,
        current_value=item.value_text,
    )
    LaboratoryResultRevision.objects.create(
        result=result,
        revision=item.revision,
        name=item.exam_name,
        value=item.value_text,
        published_at=item.published_at,
        actor=actor,
    )
    return "created"


def _touch_updated_release(
    release: LaboratoryRelease, applied_at: datetime, actor: AbstractBaseUser
) -> None:
    release.last_content_update_at = applied_at
    release.save(update_fields=["last_content_update_at", "updated_at"])
    event = LaboratoryReleaseEvent.objects.get(release=release)
    event.updated_by = actor
    event._history_user = actor
    event.save()


def _ensure_release_for_created(
    integration: LaboratoryIntegration,
    patient: Patient,
    released_at: datetime,
    actor: AbstractBaseUser,
    created_releases: set[int],
) -> LaboratoryRelease:
    existing = LaboratoryRelease.objects.filter(
        integration=integration, patient=patient, released_at=released_at
    ).first()
    if existing is not None:
        return existing
    release = _create_release_with_event(integration, patient, released_at, actor)
    created_releases.add(release.pk)
    return release


def _apply_single_feed_change(
    *,
    integration: LaboratoryIntegration,
    patient: Patient,
    admission_started_at: datetime,
    change: FeedChange,
    actor: AbstractBaseUser,
    created_releases: set[int],
    mutated_preexisting: dict[int, LaboratoryRelease],
    counts: dict[str, int],
) -> None:
    item = change.result
    existing = (
        LaboratoryResult.objects.select_related("release")
        .filter(integration=integration, external_result_id=item.id)
        .first()
    )
    if existing is not None:
        _validate_immutable_association(existing, patient, item.released_at)
    if item.released_at <= admission_started_at:
        return
    release = LaboratoryRelease.objects.filter(
        integration=integration, patient=patient, released_at=item.released_at
    ).first()
    if release is None:
        if change.change_type == "updated":
            return
        release = _create_release_with_event(
            integration, patient, item.released_at, actor
        )
        created_releases.add(release.pk)
    outcome = _apply_item_to_release(integration, patient, release, item, actor)
    counts[outcome] += 1
    if outcome in ("created", "updated") and release.pk not in created_releases:
        mutated_preexisting[release.pk] = release


def apply_incremental_page_changes(
    *,
    integration: LaboratoryIntegration,
    patient: Patient,
    admission_started_at: datetime,
    changes: Sequence[FeedChange],
    enriched_groups: Mapping[datetime, Sequence[RemoteRevisionItem]] | None = None,
    now: datetime | None = None,
) -> PageApplyStats:
    """Apply enriched groups and incremental feed changes within one transaction."""
    actor = cast(AbstractBaseUser, integration.technical_user)
    applied_at = now or timezone.now()
    created_releases: set[int] = set()
    mutated_preexisting: dict[int, LaboratoryRelease] = {}
    counts = {"created": 0, "updated": 0, "unchanged": 0}

    for released_at, items in sorted((enriched_groups or {}).items()):
        if released_at <= admission_started_at:
            continue
        release = _ensure_release_for_created(
            integration, patient, released_at, actor, created_releases
        )
        for item in items:
            outcome = _apply_item_to_release(integration, patient, release, item, actor)
            counts[outcome] += 1

    for change in changes:
        _apply_single_feed_change(
            integration=integration,
            patient=patient,
            admission_started_at=admission_started_at,
            change=change,
            actor=actor,
            created_releases=created_releases,
            mutated_preexisting=mutated_preexisting,
            counts=counts,
        )

    for release in mutated_preexisting.values():
        _touch_updated_release(release, applied_at, actor)

    if created_releases or mutated_preexisting:
        patient_pk = patient.pk
        transaction.on_commit(lambda: _invalidate_patient_timeline_caches(patient_pk))

    return PageApplyStats(
        created_items=counts["created"],
        updated_items=counts["updated"],
        unchanged_items=counts["unchanged"],
        created_releases=len(created_releases),
        updated_releases=len(mutated_preexisting),
    )


def _normalize_single_item(
    item: object, released_at: datetime, seen: set[uuid.UUID]
) -> _MaterializedItem:
    if not isinstance(item, Mapping):
        raise TypeError("Laboratory items must be mappings")
    external_id = uuid.UUID(str(item["external_result_id"]))
    if external_id in seen:
        raise ValueError("Duplicate external_result_id in release batch")
    seen.add(external_id)
    revision = int(item["revision"])
    if revision < 1:
        raise ValueError("Source revision must be at least 1")
    published_at = item.get("published_at")
    if published_at is not None and (
        not isinstance(published_at, datetime) or timezone.is_naive(published_at)
    ):
        raise ValueError("published_at must be timezone-aware")
    return _MaterializedItem(
        id=external_id,
        revision=revision,
        exam_name=str(item["name"]),
        value_text=str(item["value"]),
        released_at=released_at,
        published_at=published_at,
    )


def _normalize_items(
    items: Sequence[Mapping[str, Any]], released_at: datetime
) -> list[_MaterializedItem]:
    if not items:
        raise ValueError("A laboratory release requires at least one item")
    seen: set[uuid.UUID] = set()
    return [_normalize_single_item(item, released_at, seen) for item in items]


def bootstrap_mutation_status(stats: PageApplyStats) -> str:
    """Map bootstrap release apply counts to BootstrapOutcome.status."""
    if stats.created_releases > 0:
        return "imported"
    if (stats.created_items + stats.updated_items) > 0:
        return "updated"
    return "noop"


def _finish_materialized_release(
    release: LaboratoryRelease,
    patient_pk: uuid.UUID,
    created: bool,
    counts: dict[str, int],
    applied_at: datetime,
    actor: AbstractBaseUser,
) -> PageApplyStats:
    mutated = (counts["created"] + counts["updated"]) > 0
    if not created and mutated:
        _touch_updated_release(release, applied_at, actor)
    if created or mutated:
        # Design D7: invalidate only this patient's timeline caches after commit.
        transaction.on_commit(lambda: _invalidate_patient_timeline_caches(patient_pk))
    return PageApplyStats(
        created_items=counts["created"],
        updated_items=counts["updated"],
        unchanged_items=counts["unchanged"],
        created_releases=1 if created else 0,
        updated_releases=1 if (not created and mutated) else 0,
    )


@transaction.atomic
def materialize_release_with_stats(
    patient: Patient,
    released_at: datetime,
    items: Sequence[Mapping[str, Any]],
    *,
    now: datetime | None = None,
) -> tuple[LaboratoryRelease, PageApplyStats]:
    """Create or reconcile one release group atomically and return mutation counts."""
    if released_at is None or timezone.is_naive(released_at):
        raise ValueError("released_at must be timezone-aware")
    normalized = _normalize_items(items, released_at)
    integration = ensure_laboratory_integration()
    actor = cast(AbstractBaseUser, integration.technical_user)
    release, created = LaboratoryRelease.objects.get_or_create(
        integration=integration, patient=patient, released_at=released_at
    )
    if created:
        _create_event_for_release(release, patient, released_at, actor)
    counts = {"created": 0, "updated": 0, "unchanged": 0}
    for item in normalized:
        counts[_apply_item_to_release(integration, patient, release, item, actor)] += 1
    stats = _finish_materialized_release(
        release, patient.pk, created, counts, now or timezone.now(), actor
    )
    return release, stats


@transaction.atomic
def materialize_release(
    patient: Patient,
    released_at: datetime,
    items: Sequence[Mapping[str, Any]],
) -> LaboratoryRelease:
    """Create or reconcile one release group atomically."""
    release, _ = materialize_release_with_stats(patient, released_at, items)
    return release
