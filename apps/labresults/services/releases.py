"""Initial materialization of a synthetic laboratory release (S1, design D1).

Only first materialization and identical redelivery are supported here;
applying a different revision payload belongs to S3 and is rejected.
"""

import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from apps.labresults.models import (
    LaboratoryRelease,
    LaboratoryReleaseEvent,
    LaboratoryResult,
    LaboratoryResultRevision,
)
from apps.labresults.services.actors import ensure_laboratory_integration
from apps.patients.models import Patient


def _normalize_items(items: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    if not items:
        raise ValueError("A laboratory release requires at least one item")
    normalized = []
    seen: set[uuid.UUID] = set()
    for item in items:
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
        normalized.append(
            {
                "external_result_id": external_id,
                "name": str(item["name"]),
                "value": str(item["value"]),
                "revision": revision,
                "published_at": published_at,
            }
        )
    return normalized


def _existing_payload(release: LaboratoryRelease) -> set[tuple]:
    payload = set()
    results = LaboratoryResult.objects.filter(release=release).prefetch_related(
        "revisions"
    )
    for result in results:
        revisions = LaboratoryResultRevision.objects.filter(result=result)
        for revision in revisions:
            payload.add(
                (
                    result.external_result_id,
                    revision.name,
                    revision.value,
                    revision.revision,
                    revision.published_at,
                )
            )
    return payload


def _incoming_payload(items: list[dict[str, Any]]) -> set[tuple]:
    return {
        (
            item["external_result_id"],
            item["name"],
            item["value"],
            item["revision"],
            item["published_at"],
        )
        for item in items
    }


@transaction.atomic
def materialize_release(
    patient: Patient,
    released_at: datetime,
    items: Sequence[Mapping[str, Any]],
) -> LaboratoryRelease:
    """Create (or identically re-deliver) one release group atomically."""
    if released_at is None or timezone.is_naive(released_at):
        raise ValueError("released_at must be timezone-aware")
    normalized = _normalize_items(items)
    integration = ensure_laboratory_integration()
    actor = integration.technical_user

    release, created = LaboratoryRelease.objects.get_or_create(
        integration=integration, patient=patient, released_at=released_at
    )
    if not created:
        if _existing_payload(release) != _incoming_payload(normalized):
            raise ValueError(
                "Conflicting payload for an existing release; revision "
                "application is not part of S1"
            )
        return release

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

    for item in normalized:
        result = LaboratoryResult.objects.create(
            external_result_id=item["external_result_id"],
            integration=integration,
            release=release,
            current_name=item["name"],
            current_value=item["value"],
        )
        LaboratoryResultRevision.objects.create(
            result=result,
            revision=item["revision"],
            name=item["name"],
            value=item["value"],
            published_at=item["published_at"],
            actor=actor,
        )
    # Design D7: invalidate only this patient's timeline caches, and only
    # after a real creation commits (never on replay, no-op or rollback).
    patient_pk = patient.pk
    transaction.on_commit(
        lambda: cache.delete_many(
            [
                f"timeline_filters_{patient_pk}",
                f"event_counts_{patient_pk}",
                f"event_creators_{patient_pk}",
                f"event_type_counts_{patient_pk}",
            ]
        )
    )
    return release
