"""Grouping and collapse stage helpers for the browser rehearsal fixture."""

import json
import os
import uuid
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from django.utils import timezone

from apps.labresults.contracts import HgproxyClientConfig, SelectedPatientContext
from apps.labresults.models import LaboratoryRelease, LaboratoryReleaseEvent
from apps.labresults.models.releases import compute_group_key
from apps.labresults.services.client import HgproxyLaboratoryClient
from apps.labresults.services.incremental import sync_patient_context_incremental
from apps.labresults.tests.helpers import (
    RELEASED_AT,
    FakeHttpTransport,
    json_response,
    make_feed_change,
    make_feed_payload,
    make_revision_payload,
    make_snapshot_payload,
)
from apps.patients.models import Patient

BROWSER_TRANSPORT_RECORD = "999"
FAKE_CLIENT_CONFIG = HgproxyClientConfig(
    base_url="https://hgproxy.internal",
    api_key="browser-synthetic-key",
    attempts=1,
    max_pages_per_patient=20,
)
_CLASS_KEYS = ("exam_group", "exam_group_label", "exam_group_order", "exam_item_order")
_LONG_SPEC: tuple[
    tuple[str, str, str | None, str | None, int | None, int | None], ...
] = (
    ("Hemácias", "4,52", "hemograma", "Hemograma", 0, 0),
    ("Hemoglobina", "12,3", "hemograma", "Hemograma", 0, 1),
    ("Leucócitos", "6.400", "hemograma", "Hemograma", 0, 2),
    ("Sódio", "138", "eletrolitos", "Eletrólitos", 2, 1),
    ("Potássio", "4,1", "eletrolitos", "Eletrólitos", 2, 2),
    ("PCR", "3,2", None, None, None, None),
)


def _classification_kwargs(item: Mapping[str, Any]) -> dict[str, Any]:
    return {key: item[key] for key in _CLASS_KEYS if key in item}


def _build_long_items() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for name, value, group, label, group_order, item_order in _LONG_SPEC:
        row: dict[str, Any] = {
            "external_result_id": uuid.uuid4(),
            "name": name,
            "value": value,
        }
        if group is not None:
            row["exam_group"] = group
            row["exam_group_label"] = label
            row["exam_group_order"] = group_order
            row["exam_item_order"] = item_order
        items.append(row)
    return items


def _expected_item(item: Mapping[str, Any], value: str | None = None) -> dict[str, Any]:
    return {
        "external_result_id": str(item["external_result_id"]),
        "name": item["name"],
        "value": item["value"] if value is None else value,
        **{key: item.get(key) for key in _CLASS_KEYS},
    }


def _expected_header_local(moment: datetime) -> str:
    local = timezone.localtime(moment)
    text = local.strftime("%d/%m/%Y %H:%M")
    if local.second or local.microsecond:
        text += local.strftime(":%S")
    if local.microsecond:
        text += f".{local.microsecond:06d}"
    return text


def _long_snapshot_payload(
    long_at: datetime, items: list[dict[str, Any]]
) -> dict[str, Any]:
    return make_snapshot_payload(
        record=BROWSER_TRANSPORT_RECORD,
        results=[
            make_revision_payload(
                record=BROWSER_TRANSPORT_RECORD,
                exam_name=item["name"],
                value_text=item["value"],
                released_at=long_at,
                revision=1,
                result_id=item["external_result_id"],
                **_classification_kwargs(item),
            )
            for item in items
        ],
        changes_cursor="cur-collapse-enrich",
    )


def _long_creation_feed(
    long_at: datetime, items: list[dict[str, Any]]
) -> dict[str, Any]:
    return make_feed_payload(
        record=BROWSER_TRANSPORT_RECORD,
        has_more=False,
        next_cursor="cur-collapse-1",
        changes=[
            make_feed_change(
                record=BROWSER_TRANSPORT_RECORD,
                sequence=20 + idx,
                change_type="created",
                exam_name=item["name"],
                value_text=item["value"],
                released_at=long_at,
                revision=1,
                result_id=item["external_result_id"],
                **_classification_kwargs(item),
            )
            for idx, item in enumerate(items)
        ],
    )


def _sync_long_creation(
    context: SelectedPatientContext,
    long_at: datetime,
    items: list[dict[str, Any]],
) -> None:
    snap = _long_snapshot_payload(long_at, items)
    feed = _long_creation_feed(long_at, items)
    client = HgproxyLaboratoryClient(
        FAKE_CLIENT_CONFIG,
        transport=FakeHttpTransport(
            lambda url, *_: json_response(
                snap if "/laboratory-results" in url else feed
            )
        ),
    )
    outcome = sync_patient_context_incremental(client, context)
    if outcome.status != "updated":
        raise AssertionError(f"Expected long release creation updated, got {outcome}")


def _long_update_feed(
    long_at: datetime,
    target_item: Mapping[str, Any],
    new_value: str,
) -> dict[str, Any]:
    return make_feed_payload(
        record=BROWSER_TRANSPORT_RECORD,
        has_more=False,
        next_cursor="cur-collapse-2",
        changes=[
            make_feed_change(
                record=BROWSER_TRANSPORT_RECORD,
                sequence=30,
                change_type="updated",
                exam_name=str(target_item["name"]),
                value_text=new_value,
                released_at=long_at,
                revision=2,
                result_id=target_item["external_result_id"],
                published_at=long_at + timedelta(minutes=25),
                **_classification_kwargs(target_item),
            )
        ],
    )


def _sync_long_update(
    context: SelectedPatientContext,
    long_at: datetime,
    target_item: Mapping[str, Any],
    new_value: str,
) -> None:
    feed = _long_update_feed(long_at, target_item, new_value)
    client = HgproxyLaboratoryClient(
        FAKE_CLIENT_CONFIG,
        transport=FakeHttpTransport(lambda *_: json_response(feed)),
    )
    outcome = sync_patient_context_incremental(client, context)
    if outcome.status != "updated":
        raise AssertionError(f"Expected long release update, got {outcome}")


def _write_atomic_json(path: str, payload: Mapping[str, Any]) -> None:
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh)
    os.replace(tmp_path, path)


def materialize_long_release(
    context: SelectedPatientContext,
    patient: Patient,
    done_json: str,
) -> None:
    """Materialize a 6-item, 3-group release with a post-creation update."""
    long_at = RELEASED_AT + timedelta(hours=2)
    items = _build_long_items()
    _sync_long_creation(context, long_at, items)
    new_value = "12,9"
    _sync_long_update(context, long_at, items[1], new_value)
    release = LaboratoryRelease.objects.get(
        patient=patient,
        group_key=compute_group_key("laboratory", long_at),
    )
    if release.last_content_update_at is None:
        raise AssertionError("Expected last_content_update_at on updated long release")
    event = LaboratoryReleaseEvent.objects.get(release=release)
    expected_items = [
        _expected_item(item, value=new_value if idx == 1 else None)
        for idx, item in enumerate(items)
    ]
    _write_atomic_json(
        done_json,
        {
            "event_pk": str(event.pk),
            "expected_header_local": _expected_header_local(long_at),
            "expected_items": expected_items,
            "expected_summary": "6 resultados · Hemograma, Eletrólitos, Outros",
            "last_content_update_at": release.last_content_update_at.isoformat(),
            "old_value": "12,3",
            "new_value": new_value,
        },
    )
