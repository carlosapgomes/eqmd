"""Initial release materialization and batch normalization (D1, D7)."""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, cast

from django.contrib.auth.base_user import AbstractBaseUser
from django.db import transaction
from django.utils import timezone

from apps.labresults.contracts import (
    ALLOWED_CATEGORIES,
    ALLOWED_IDENTITY_MODES,
    ALLOWED_RELEASED_AT_PRECISIONS,
    PageApplyStats,
    RemoteAnalyte,
    RemoteRevisionItem,
)
from apps.labresults.models import LaboratoryRelease
from apps.labresults.models.releases import compute_group_key
from apps.labresults.services.actors import ensure_laboratory_integration
from apps.patients.models import Patient


@dataclass(frozen=True)
class _MaterializedItem:
    id: uuid.UUID
    revision: int
    exam_name: str
    value_text: str
    released_at: datetime
    published_at: datetime | None
    identity_mode: str = "natural-v1"
    category: str = "laboratory"
    modality: str | None = None
    source_key: str | None = None
    solicitation_id: str | None = None
    item_seq: int | None = None
    service_unit: str | None = None
    material: str | None = None
    status: str | None = None
    origin: str | None = None
    order_date: date | None = None
    received_at: datetime | None = None
    released_at_precision: str = "minute"
    analytes: list[dict[str, Any]] = field(default_factory=list)
    report_text: str = ""
    diagnostic_impression: str | None = None
    notes: str | None = None
    reported_by: str | None = None
    content_hash: str = ""
    exam_group: str | None = None
    exam_group_label: str | None = None
    exam_group_order: int | None = None
    exam_item_order: int | None = None
    exam_short_name: str | None = None


def _opt_text(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError("Clinical fields must be strings")
    return value


def _opt_order(value: object) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("Clinical order must be a non-negative integer")
    return value


def _opt_aware_dt(value: object, field_name: str) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, datetime) or timezone.is_naive(value):
        raise ValueError(f"{field_name} must be timezone-aware")
    return value


def _opt_date(value: object) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value)
    raise ValueError("order_date must be a date or ISO date string")


def _normalize_analytes(raw: object) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, Sequence) or isinstance(raw, str | bytes):
        raise TypeError("analytes must be a sequence")
    normalized: list[dict[str, Any]] = []
    for entry in raw:
        if isinstance(entry, RemoteAnalyte):
            normalized.append(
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
        elif isinstance(entry, Mapping):
            normalized.append(dict(entry))
        else:
            raise TypeError("analyte entries must be mappings or RemoteAnalyte")
    return normalized


def _validated_item_identity(
    item: Mapping[str, object], seen: set[uuid.UUID]
) -> tuple[uuid.UUID, int, datetime | None]:
    external_id = uuid.UUID(str(item["external_result_id"]))
    if external_id in seen:
        raise ValueError("Duplicate external_result_id in release batch")
    seen.add(external_id)
    revision = int(cast(int, item["revision"]))
    if revision < 1:
        raise ValueError("Source revision must be at least 1")
    published_at = _opt_aware_dt(item.get("published_at"), "published_at")
    return external_id, revision, published_at


def _normalize_remote_item(
    item: RemoteRevisionItem, seen: set[uuid.UUID]
) -> _MaterializedItem:
    if item.id in seen:
        raise ValueError("Duplicate external_result_id in release batch")
    seen.add(item.id)
    return _MaterializedItem(
        id=item.id,
        revision=item.revision,
        exam_name=item.exam_name,
        value_text=item.value_text,
        released_at=item.released_at,
        published_at=item.published_at,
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
        analytes=_normalize_analytes(item.analytes),
        report_text=item.report_text,
        diagnostic_impression=item.diagnostic_impression,
        notes=item.notes,
        reported_by=item.reported_by,
        content_hash=item.content_hash,
        exam_group=item.exam_group,
        exam_group_label=item.exam_group_label,
        exam_group_order=item.exam_group_order,
        exam_item_order=item.exam_item_order,
        exam_short_name=item.exam_short_name,
    )


def _normalize_single_item(
    item: object, released_at: datetime, seen: set[uuid.UUID]
) -> _MaterializedItem:
    if isinstance(item, RemoteRevisionItem):
        return _normalize_remote_item(item, seen)
    if not isinstance(item, Mapping):
        raise TypeError("Laboratory items must be mappings")
    external_id, revision, published_at = _validated_item_identity(item, seen)
    identity_mode = str(item.get("identity_mode") or "natural-v1")
    if identity_mode not in ALLOWED_IDENTITY_MODES:
        raise ValueError(f"Unsupported identity_mode: {identity_mode}")
    category = str(item.get("category") or "laboratory")
    if category not in ALLOWED_CATEGORIES:
        raise ValueError(f"Unsupported category: {category}")
    precision = str(item.get("released_at_precision") or "minute")
    if precision not in ALLOWED_RELEASED_AT_PRECISIONS:
        raise ValueError(f"Unsupported released_at_precision: {precision}")
    item_released_at = _opt_aware_dt(item.get("released_at"), "released_at")
    return _MaterializedItem(
        id=external_id,
        revision=revision,
        exam_name=str(item["name"]),
        value_text=str(item.get("value", "")),
        released_at=item_released_at or released_at,
        published_at=published_at,
        identity_mode=identity_mode,
        category=category,
        modality=_opt_text(item.get("modality")),
        source_key=_opt_text(item.get("source_key")),
        solicitation_id=_opt_text(item.get("solicitation_id")),
        item_seq=_opt_order(item.get("item_seq")),
        service_unit=_opt_text(item.get("service_unit")),
        material=_opt_text(item.get("material")),
        status=_opt_text(item.get("status")),
        origin=_opt_text(item.get("origin")),
        order_date=_opt_date(item.get("order_date")),
        received_at=_opt_aware_dt(item.get("received_at"), "received_at"),
        released_at_precision=precision,
        analytes=_normalize_analytes(item.get("analytes")),
        report_text=str(item.get("report_text") or ""),
        diagnostic_impression=_opt_text(item.get("diagnostic_impression")),
        notes=_opt_text(item.get("notes")),
        reported_by=_opt_text(item.get("reported_by")),
        content_hash=str(item.get("content_hash") or ""),
        exam_group=_opt_text(item.get("exam_group")),
        exam_group_label=_opt_text(item.get("exam_group_label")),
        exam_group_order=_opt_order(item.get("exam_group_order")),
        exam_item_order=_opt_order(item.get("exam_item_order")),
        exam_short_name=_opt_text(item.get("exam_short_name")),
    )


def _normalize_items(
    items: Sequence[Mapping[str, Any] | RemoteRevisionItem], released_at: datetime
) -> list[_MaterializedItem]:
    if not items:
        raise ValueError("A laboratory release requires at least one item")
    seen: set[uuid.UUID] = set()
    normalized = [_normalize_single_item(item, released_at, seen) for item in items]
    categories = {entry.category for entry in normalized}
    if len(categories) != 1:
        raise ValueError("All items in one materialized release must share category")
    category = next(iter(categories))
    if category != "laboratory" and len(normalized) != 1:
        raise ValueError(
            f"Non-laboratory release ({category}) accepts exactly one item"
        )
    return normalized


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
    *,
    extra_changed: bool = False,
) -> PageApplyStats:
    from apps.labresults.services.releases import (
        _invalidate_patient_timeline_caches,
        _touch_updated_release,
    )

    mutated = (counts["created"] + counts["updated"]) > 0 or extra_changed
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
    items: Sequence[Mapping[str, Any] | RemoteRevisionItem],
    *,
    now: datetime | None = None,
) -> tuple[LaboratoryRelease, PageApplyStats]:
    """Create or reconcile one release group atomically and return mutation counts."""
    from apps.labresults.services.releases import (
        _apply_item_to_release,
        _ensure_active_event_for_release,
    )

    if released_at is None or timezone.is_naive(released_at):
        raise ValueError("released_at must be timezone-aware")
    normalized = _normalize_items(items, released_at)
    category = normalized[0].category
    precision = (
        "minute"
        if any(item.released_at_precision == "minute" for item in normalized)
        else "date"
    )
    group_key = compute_group_key(category, released_at, normalized[0].id)
    integration = ensure_laboratory_integration()
    actor = cast(AbstractBaseUser, integration.technical_user)
    release, created = LaboratoryRelease.objects.get_or_create(
        integration=integration,
        patient=patient,
        group_key=group_key,
        defaults={
            "released_at": released_at,
            "category": category,
            "released_at_precision": precision,
        },
    )
    event_activated = _ensure_active_event_for_release(
        release, patient, released_at, actor
    )
    counts = {"created": 0, "updated": 0, "unchanged": 0}
    moved_any = False
    for item in normalized:
        outcome, moved = _apply_item_to_release(
            integration, patient, release, item, actor
        )
        counts[outcome] += 1
        moved_any = moved_any or moved

    if not created and counts["updated"] > 0:
        update_fields: list[str] = []
        if release.released_at != released_at:
            release.released_at = released_at
            update_fields.append("released_at")
        if release.released_at_precision != precision:
            release.released_at_precision = precision
            update_fields.append("released_at_precision")
        if update_fields:
            release.save(update_fields=[*update_fields, "updated_at"])

    stats = _finish_materialized_release(
        release,
        patient.pk,
        created or event_activated,
        counts,
        now or timezone.now(),
        actor,
        extra_changed=moved_any,
    )
    return release, stats


@transaction.atomic
def materialize_release(
    patient: Patient,
    released_at: datetime,
    items: Sequence[Mapping[str, Any] | RemoteRevisionItem],
) -> LaboratoryRelease:
    """Create or reconcile one release group atomically."""
    release, _ = materialize_release_with_stats(patient, released_at, items)
    return release
