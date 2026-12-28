"""Materialization and incremental revision application for releases (D1, D5, D7)."""

import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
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
    RemoteAnalyte,
    RemoteRevisionItem,
)
from apps.labresults.models import (
    LaboratoryIntegration,
    LaboratoryRelease,
    LaboratoryReleaseEvent,
    LaboratoryResult,
    LaboratoryResultRevision,
)
from apps.labresults.models.releases import compute_group_key
from apps.labresults.services.materialization import (
    bootstrap_mutation_status,
    materialize_release,
    materialize_release_with_stats,
)
from apps.patients.models import Patient

__all__ = [
    "apply_incremental_page_changes",
    "bootstrap_mutation_status",
    "check_immutable_association",
    "decide_existing_revision",
    "materialize_release",
    "materialize_release_with_stats",
]

RevisionTuple = (
    tuple[int, str, str, datetime | None]
    | tuple[int, str, str, datetime | None, str | None]
)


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
    @property
    def identity_mode(self) -> str: ...
    @property
    def category(self) -> str: ...
    @property
    def modality(self) -> str | None: ...
    @property
    def source_key(self) -> str | None: ...
    @property
    def solicitation_id(self) -> str | None: ...
    @property
    def item_seq(self) -> int | None: ...
    @property
    def service_unit(self) -> str | None: ...
    @property
    def material(self) -> str | None: ...
    @property
    def status(self) -> str | None: ...
    @property
    def origin(self) -> str | None: ...
    @property
    def order_date(self) -> date | None: ...
    @property
    def received_at(self) -> datetime | None: ...
    @property
    def released_at_precision(self) -> str: ...
    @property
    def analytes(self) -> Sequence[Any]: ...
    @property
    def report_text(self) -> str: ...
    @property
    def diagnostic_impression(self) -> str | None: ...
    @property
    def notes(self) -> str | None: ...
    @property
    def reported_by(self) -> str | None: ...
    @property
    def content_hash(self) -> str: ...
    @property
    def exam_group(self) -> str | None: ...
    @property
    def exam_group_label(self) -> str | None: ...
    @property
    def exam_group_order(self) -> int | None: ...
    @property
    def exam_item_order(self) -> int | None: ...
    @property
    def exam_short_name(self) -> str | None: ...


def _invalidate_patient_timeline_caches(patient_pk: uuid.UUID) -> None:
    cache.delete_many(
        [
            f"timeline_filters_{patient_pk}",
            f"event_counts_{patient_pk}",
            f"event_creators_{patient_pk}",
            f"event_type_counts_{patient_pk}",
        ]
    )


def serialize_analytes(analytes: Sequence[Any]) -> list[dict[str, Any]]:
    """Convert RemoteAnalyte or mapping entries to JSON-serializable dicts."""
    serialized: list[dict[str, Any]] = []
    for entry in analytes:
        if isinstance(entry, RemoteAnalyte):
            serialized.append(
                {
                    "section": entry.section,
                    "name": entry.name,
                    "short_name": entry.short_name,
                    "value_text": entry.value_text,
                    "unit": entry.unit,
                    "reference_range": entry.reference_range,
                    "group": entry.group,
                    "order": entry.order,
                }
            )
        else:
            serialized.append(dict(entry))
    return serialized


def item_summary_value(item: _RevisionItem) -> str:
    """Return natural-v1 value_text or a defensive summary for pol-v1 rows."""
    if item.value_text:
        return item.value_text
    if item.identity_mode != "pol-v1":
        return ""
    if item.analytes:
        parts: list[str] = []
        for entry in item.analytes:
            if isinstance(entry, RemoteAnalyte):
                label = entry.short_name or entry.name
                val = entry.value_text
                unit = entry.unit
            else:
                label = str(entry.get("short_name") or entry.get("name") or "")
                val = str(entry.get("value_text") or "")
                unit = entry.get("unit")
            parts.append(
                f"{label}: {val} {unit}".strip() if unit else f"{label}: {val}"
            )
        return "; ".join(parts)
    if item.diagnostic_impression:
        return item.diagnostic_impression
    return item.report_text


def build_payload_snapshot(item: _RevisionItem) -> dict[str, Any] | None:
    """Build immutable JSON snapshot for pol-v1 revisions; None for natural-v1."""
    if item.identity_mode != "pol-v1":
        return None
    return {
        "identity_mode": item.identity_mode,
        "source_key": item.source_key,
        "solicitation_id": item.solicitation_id,
        "item_seq": item.item_seq,
        "category": item.category,
        "modality": item.modality,
        "exam_name": item.exam_name,
        "service_unit": item.service_unit,
        "material": item.material,
        "status": item.status,
        "origin": item.origin,
        "order_date": item.order_date.isoformat() if item.order_date else None,
        "received_at": (
            item.received_at.astimezone(UTC).isoformat() if item.received_at else None
        ),
        "released_at": item.released_at.astimezone(UTC).isoformat(),
        "released_at_precision": item.released_at_precision,
        "published_at": (
            item.published_at.astimezone(UTC).isoformat() if item.published_at else None
        ),
        "analytes": serialize_analytes(item.analytes),
        "report_text": item.report_text,
        "diagnostic_impression": item.diagnostic_impression,
        "notes": item.notes,
        "reported_by": item.reported_by,
        "content_hash": item.content_hash,
    }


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


def _ensure_active_event_for_release(
    release: LaboratoryRelease,
    patient: Patient,
    released_at: datetime,
    actor: AbstractBaseUser,
) -> bool:
    """Ensure release has an active event; returns True if newly created/restored."""
    active_event = LaboratoryReleaseEvent.objects.filter(release=release).first()
    if active_event is not None:
        return False
    deleted_event = LaboratoryReleaseEvent.all_objects.filter(release=release).first()
    if deleted_event is not None:
        deleted_event._history_user = actor
        deleted_event.event_datetime = released_at
        deleted_event.updated_by = actor
        deleted_event.restore(restored_by=actor)
        return True
    _create_event_for_release(release, patient, released_at, actor)
    return True


def _create_release_with_event(
    integration: LaboratoryIntegration,
    patient: Patient,
    released_at: datetime,
    actor: AbstractBaseUser,
    *,
    category: str = LaboratoryRelease.Category.LABORATORY,
    released_at_precision: str = LaboratoryRelease.ReleasedAtPrecision.MINUTE,
    group_key: str | None = None,
) -> LaboratoryRelease:
    resolved_key = group_key or compute_group_key(category, released_at)
    release = LaboratoryRelease.objects.create(
        integration=integration,
        patient=patient,
        released_at=released_at,
        category=category,
        released_at_precision=released_at_precision,
        group_key=resolved_key,
    )
    _create_event_for_release(release, patient, released_at, actor)
    return release


def _soft_delete_if_empty(release: LaboratoryRelease, actor: AbstractBaseUser) -> bool:
    """Soft-delete release event when regrouping leaves zero results."""
    if LaboratoryResult.objects.filter(release=release).exists():
        return False
    event = LaboratoryReleaseEvent.objects.filter(release=release).first()
    if event is not None:
        event._history_user = actor
        event.delete(
            deleted_by=actor,
            reason="Resultado reagrupado para nova liberação",
        )
    return True


def check_immutable_association(
    actual_patient_id: uuid.UUID,
    actual_released_at: datetime,
    expected_patient_id: uuid.UUID,
    expected_released_at: datetime,
    *,
    allow_released_at_change: bool = True,
) -> None:
    """Fail if an external_result_id attempts to change patient (or natural-v1 released_at)."""
    if actual_patient_id != expected_patient_id:
        raise LabRevisionConflictError("immutable_association_conflict")
    if not allow_released_at_change and actual_released_at != expected_released_at:
        raise LabRevisionConflictError("immutable_association_conflict")


def _rev_content_hash(rev: RevisionTuple) -> str | None:
    return rev[4] if len(rev) > 4 else None


def decide_existing_revision(
    revisions: Sequence[RevisionTuple],
    current_name: str,
    current_value: str,
    item: _RevisionItem,
) -> tuple[str, bool, bool]:
    """Pure revision decision shared by write persistence and dry-run preview.

    Returns ``(outcome, should_record_revision, should_update_current)``.
    """
    item_hash = item.content_hash or None
    same_rev = next((rev for rev in revisions if rev[0] == item.revision), None)
    if same_rev is not None:
        if item_hash is not None:
            if _rev_content_hash(same_rev) != item_hash:
                raise LabRevisionConflictError("revision_payload_conflict")
            return "unchanged", False, False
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

    if item_hash is not None:
        latest_rev = max(revisions, key=lambda rev: rev[0], default=None)
        latest_hash = _rev_content_hash(latest_rev) if latest_rev is not None else None
        content_changed = latest_hash != item_hash
        return ("updated" if content_changed else "unchanged"), True, content_changed

    content_changed = current_name != item.exam_name or current_value != item.value_text
    return ("updated" if content_changed else "unchanged"), True, content_changed


def _validate_immutable_association(
    existing: LaboratoryResult,
    patient: Patient,
    released_at: datetime,
    *,
    allow_released_at_change: bool,
) -> None:
    existing_release = cast(LaboratoryRelease, existing.release)
    check_immutable_association(
        attrgetter("patient_id")(existing_release),
        existing_release.released_at,
        patient.pk,
        released_at,
        allow_released_at_change=allow_released_at_change,
    )


def _update_result_projection(existing: LaboratoryResult, item: _RevisionItem) -> None:
    existing.current_name = item.exam_name
    existing.current_value = item_summary_value(item)
    existing.identity_mode = item.identity_mode
    existing.category = item.category
    existing.modality = item.modality
    existing.source_key = item.source_key or None
    existing.solicitation_id = item.solicitation_id or None
    existing.item_seq = item.item_seq
    existing.service_unit = item.service_unit or None
    existing.material = item.material
    existing.status = item.status or None
    existing.origin = item.origin
    existing.order_date = item.order_date
    existing.received_at = item.received_at
    existing.released_at_precision = item.released_at_precision
    existing.analytes = serialize_analytes(item.analytes)
    existing.report_text = item.report_text
    existing.diagnostic_impression = item.diagnostic_impression
    existing.notes = item.notes
    existing.reported_by = item.reported_by
    existing.content_hash = item.content_hash or None
    existing.exam_group = item.exam_group
    existing.exam_group_label = item.exam_group_label
    existing.exam_group_order = item.exam_group_order
    existing.exam_item_order = item.exam_item_order
    existing.exam_short_name = item.exam_short_name
    existing.save(
        update_fields=[
            "current_name",
            "current_value",
            "identity_mode",
            "category",
            "modality",
            "source_key",
            "solicitation_id",
            "item_seq",
            "service_unit",
            "material",
            "status",
            "origin",
            "order_date",
            "received_at",
            "released_at_precision",
            "analytes",
            "report_text",
            "diagnostic_impression",
            "notes",
            "reported_by",
            "content_hash",
            "exam_group",
            "exam_group_label",
            "exam_group_order",
            "exam_item_order",
            "exam_short_name",
            "updated_at",
        ]
    )


def _apply_existing_result_revision(
    existing: LaboratoryResult,
    item: _RevisionItem,
    actor: AbstractBaseUser,
) -> tuple[str, bool]:
    revisions = list(
        LaboratoryResultRevision.objects.filter(result=existing)
        .order_by("revision")
        .values_list("revision", "name", "value", "published_at", "content_hash")
    )
    outcome, record_rev, update_current = decide_existing_revision(
        revisions, existing.current_name, existing.current_value, item
    )
    if record_rev:
        LaboratoryResultRevision.objects.create(
            result=existing,
            revision=item.revision,
            name=item.exam_name,
            value=item_summary_value(item),
            published_at=item.published_at,
            content_hash=item.content_hash or None,
            payload_snapshot=build_payload_snapshot(item),
            actor=actor,
        )
    if update_current:
        _update_result_projection(existing, item)
    return outcome, update_current


def _create_result_projection(
    integration: LaboratoryIntegration,
    release: LaboratoryRelease,
    item: _RevisionItem,
) -> LaboratoryResult:
    return LaboratoryResult.objects.create(
        external_result_id=item.id,
        integration=integration,
        release=release,
        current_name=item.exam_name,
        current_value=item_summary_value(item),
        identity_mode=item.identity_mode,
        category=item.category,
        modality=item.modality,
        source_key=item.source_key or None,
        solicitation_id=item.solicitation_id or None,
        item_seq=item.item_seq,
        service_unit=item.service_unit or None,
        material=item.material,
        status=item.status or None,
        origin=item.origin,
        order_date=item.order_date,
        received_at=item.received_at,
        released_at_precision=item.released_at_precision,
        analytes=serialize_analytes(item.analytes),
        report_text=item.report_text,
        diagnostic_impression=item.diagnostic_impression,
        notes=item.notes,
        reported_by=item.reported_by,
        content_hash=item.content_hash or None,
        exam_group=item.exam_group,
        exam_group_label=item.exam_group_label,
        exam_group_order=item.exam_group_order,
        exam_item_order=item.exam_item_order,
        exam_short_name=item.exam_short_name,
    )


def _create_result_with_revision(
    integration: LaboratoryIntegration,
    release: LaboratoryRelease,
    item: _RevisionItem,
    actor: AbstractBaseUser,
) -> str:
    result = _create_result_projection(integration, release, item)
    LaboratoryResultRevision.objects.create(
        result=result,
        revision=item.revision,
        name=item.exam_name,
        value=item_summary_value(item),
        published_at=item.published_at,
        content_hash=item.content_hash or None,
        payload_snapshot=build_payload_snapshot(item),
        actor=actor,
    )
    return "created"


def _apply_item_to_release(
    integration: LaboratoryIntegration,
    patient: Patient,
    release: LaboratoryRelease,
    item: _RevisionItem,
    actor: AbstractBaseUser,
) -> tuple[str, bool]:
    """Apply item to target release; returns ``(outcome, moved_from_other_release)``."""
    existing = (
        LaboratoryResult.objects.select_related("release")
        .filter(integration=integration, external_result_id=item.id)
        .first()
    )
    if existing is None:
        return _create_result_with_revision(integration, release, item, actor), False

    _validate_immutable_association(
        existing,
        patient,
        item.released_at,
        allow_released_at_change=(item.identity_mode == "pol-v1"),
    )
    old_release = cast(LaboratoryRelease, existing.release)
    outcome, update_current = _apply_existing_result_revision(existing, item, actor)
    moved = False
    if update_current and old_release.pk != release.pk:
        existing.release = release
        existing.save(update_fields=["release", "updated_at"])
        _soft_delete_if_empty(old_release, actor)
        moved = True
    return outcome, moved


def _touch_updated_release(
    release: LaboratoryRelease, applied_at: datetime, actor: AbstractBaseUser
) -> None:
    release.last_content_update_at = applied_at
    release.save(update_fields=["last_content_update_at", "updated_at"])
    event = LaboratoryReleaseEvent.objects.get(release=release)
    event.event_datetime = release.released_at
    event.updated_by = actor
    event._history_user = actor
    event.save()


def _sync_created_release_event_datetime(
    release: LaboratoryRelease, actor: AbstractBaseUser
) -> None:
    event = LaboratoryReleaseEvent.objects.get(release=release)
    if event.event_datetime != release.released_at:
        event.event_datetime = release.released_at
        event.updated_by = actor
        event._history_user = actor
        event.save()


def _ensure_release_for_created(
    integration: LaboratoryIntegration,
    patient: Patient,
    released_at: datetime,
    actor: AbstractBaseUser,
    created_releases: set[int],
    *,
    category: str = LaboratoryRelease.Category.LABORATORY,
    released_at_precision: str = LaboratoryRelease.ReleasedAtPrecision.MINUTE,
    group_key: str | None = None,
) -> LaboratoryRelease:
    resolved_key = group_key or compute_group_key(category, released_at)
    existing = LaboratoryRelease.objects.filter(
        integration=integration, patient=patient, group_key=resolved_key
    ).first()
    if existing is not None:
        if _ensure_active_event_for_release(existing, patient, released_at, actor):
            if existing.released_at_precision != released_at_precision:
                existing.released_at_precision = released_at_precision
                existing.save(update_fields=["released_at_precision", "updated_at"])
            created_releases.add(existing.pk)
        elif (
            existing.released_at_precision != released_at_precision
            and released_at_precision == "minute"
        ):
            existing.released_at_precision = "minute"
            existing.save(update_fields=["released_at_precision", "updated_at"])
        return existing
    release = _create_release_with_event(
        integration,
        patient,
        released_at,
        actor,
        category=category,
        released_at_precision=released_at_precision,
        group_key=resolved_key,
    )
    created_releases.add(release.pk)
    return release


def _regroup_existing_pol_v1_item(
    *,
    integration: LaboratoryIntegration,
    patient: Patient,
    existing: LaboratoryResult,
    source_release: LaboratoryRelease,
    item: _RevisionItem,
    actor: AbstractBaseUser,
    created_releases: set[int],
    mutated_preexisting: dict[int, LaboratoryRelease],
) -> None:
    if item.category in ("imaging", "pathology", "other"):
        update_fields: list[str] = []
        if source_release.released_at != item.released_at:
            source_release.released_at = item.released_at
            update_fields.append("released_at")
        if source_release.released_at_precision != item.released_at_precision:
            source_release.released_at_precision = item.released_at_precision
            update_fields.append("released_at_precision")
        if update_fields:
            source_release.save(update_fields=[*update_fields, "updated_at"])
        if source_release.pk in created_releases:
            _sync_created_release_event_datetime(source_release, actor)
        else:
            mutated_preexisting[source_release.pk] = source_release
        return

    target_group_key = compute_group_key("laboratory", item.released_at, item.id)
    if target_group_key == source_release.group_key:
        desired_precision = (
            "minute"
            if LaboratoryResult.objects.filter(
                release=source_release, released_at_precision="minute"
            ).exists()
            else item.released_at_precision
        )
        if source_release.released_at_precision != desired_precision:
            source_release.released_at_precision = desired_precision
            source_release.save(update_fields=["released_at_precision", "updated_at"])
        if source_release.pk not in created_releases:
            mutated_preexisting[source_release.pk] = source_release
        return

    source_item_count = LaboratoryResult.objects.filter(release=source_release).count()
    target_release = LaboratoryRelease.objects.filter(
        integration=integration, patient=patient, group_key=target_group_key
    ).first()
    if source_item_count == 1 and target_release is None:
        source_release.group_key = target_group_key
        source_release.released_at = item.released_at
        source_release.released_at_precision = item.released_at_precision
        source_release.save(
            update_fields=[
                "group_key",
                "released_at",
                "released_at_precision",
                "updated_at",
            ]
        )
        if source_release.pk in created_releases:
            _sync_created_release_event_datetime(source_release, actor)
        else:
            mutated_preexisting[source_release.pk] = source_release
        return

    if target_release is None:
        target_release = _create_release_with_event(
            integration,
            patient,
            item.released_at,
            actor,
            category=item.category,
            released_at_precision=item.released_at_precision,
            group_key=target_group_key,
        )
        created_releases.add(target_release.pk)
    else:
        restored = _ensure_active_event_for_release(
            target_release, patient, item.released_at, actor
        )
        if restored:
            if target_release.released_at_precision != item.released_at_precision:
                target_release.released_at_precision = item.released_at_precision
                target_release.save(
                    update_fields=["released_at_precision", "updated_at"]
                )
            created_releases.add(target_release.pk)
        else:
            if (
                target_release.released_at_precision != item.released_at_precision
                and item.released_at_precision == "minute"
            ):
                target_release.released_at_precision = "minute"
                target_release.save(
                    update_fields=["released_at_precision", "updated_at"]
                )
            if target_release.pk not in created_releases:
                mutated_preexisting[target_release.pk] = target_release

    existing.release = target_release
    existing.save(update_fields=["release", "updated_at"])
    if _soft_delete_if_empty(source_release, actor):
        mutated_preexisting.pop(source_release.pk, None)


def _apply_existing_feed_item(
    *,
    integration: LaboratoryIntegration,
    patient: Patient,
    existing: LaboratoryResult,
    item: _RevisionItem,
    actor: AbstractBaseUser,
    created_releases: set[int],
    mutated_preexisting: dict[int, LaboratoryRelease],
    counts: dict[str, int],
) -> None:
    _validate_immutable_association(
        existing,
        patient,
        item.released_at,
        allow_released_at_change=(item.identity_mode == "pol-v1"),
    )
    source_release = cast(LaboratoryRelease, existing.release)
    outcome, update_current = _apply_existing_result_revision(existing, item, actor)
    counts[outcome] += 1
    if not update_current:
        return
    if item.identity_mode != "pol-v1":
        if source_release.pk not in created_releases:
            mutated_preexisting[source_release.pk] = source_release
        return
    _regroup_existing_pol_v1_item(
        integration=integration,
        patient=patient,
        existing=existing,
        source_release=source_release,
        item=item,
        actor=actor,
        created_releases=created_releases,
        mutated_preexisting=mutated_preexisting,
    )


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
        _apply_existing_feed_item(
            integration=integration,
            patient=patient,
            existing=existing,
            item=item,
            actor=actor,
            created_releases=created_releases,
            mutated_preexisting=mutated_preexisting,
            counts=counts,
        )
        return

    if item.released_at <= admission_started_at:
        return
    group_key = compute_group_key(item.category, item.released_at, item.id)
    release = LaboratoryRelease.objects.filter(
        integration=integration, patient=patient, group_key=group_key
    ).first()
    if release is None:
        if change.change_type == "updated":
            return
        release = _create_release_with_event(
            integration,
            patient,
            item.released_at,
            actor,
            category=item.category,
            released_at_precision=item.released_at_precision,
            group_key=group_key,
        )
        created_releases.add(release.pk)
    else:
        has_active_event = LaboratoryReleaseEvent.objects.filter(
            release=release
        ).exists()
        if not has_active_event:
            if change.change_type == "updated":
                return
            _ensure_active_event_for_release(release, patient, item.released_at, actor)
            if release.released_at_precision != item.released_at_precision:
                release.released_at_precision = item.released_at_precision
                release.save(update_fields=["released_at_precision", "updated_at"])
            created_releases.add(release.pk)
        elif (
            release.released_at_precision != item.released_at_precision
            and item.released_at_precision == "minute"
        ):
            release.released_at_precision = "minute"
            release.save(update_fields=["released_at_precision", "updated_at"])

    _create_result_with_revision(integration, release, item, actor)
    counts["created"] += 1
    if release.pk not in created_releases:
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
        if released_at <= admission_started_at or not items:
            continue
        precision = (
            "minute"
            if any(item.released_at_precision == "minute" for item in items)
            else "date"
        )
        release = _ensure_release_for_created(
            integration,
            patient,
            released_at,
            actor,
            created_releases,
            category=LaboratoryRelease.Category.LABORATORY,
            released_at_precision=precision,
            group_key=compute_group_key("laboratory", released_at),
        )
        for item in items:
            outcome, _ = _apply_item_to_release(
                integration, patient, release, item, actor
            )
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
