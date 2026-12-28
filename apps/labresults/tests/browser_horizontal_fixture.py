"""Horizontal-layout stage helpers for the browser rehearsal fixture."""

import json
import os
import uuid
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import TypedDict
from uuid import UUID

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
SHORT_AT = RELEASED_AT + timedelta(hours=4)
LONG_AT = RELEASED_AT + timedelta(hours=6)
# name, value, short, group, label, group_order, item_order
_Row = tuple[str, str, str, str | None, str | None, int | None, int | None]
_SHORT_SPEC: tuple[_Row, ...] = (
    ("HEMÁCIAS", "3,35", "HEMÁCIAS", "hemograma", "Hemograma", 0, 0),
    ("Hemoglobina", "9,8", "Hb", "hemograma", "Hemograma", 0, 1),
    ("Hematócrito", "30,1", "Ht", "hemograma", "Hemograma", 0, 2),
    ("VCM", "90", "VCM", "hemograma", "Hemograma", 0, 3),
    ("HCM", "29,2", "HCM", "hemograma", "Hemograma", 0, 4),
    ("CHCM", "32,5", "CHCM", "hemograma", "Hemograma", 0, 5),
    ("RDW", "12,1", "RDW", "hemograma", "Hemograma", 0, 6),
    ("Sódio", "136", "Na", "eletrolitos", "Eletrólitos", 2, 1),
    ("Ureia", "43", "Ur", "bioquimica", "Bioquímica", 3, 1),
    ("PCR", "12", "PCR", None, None, None, None),
)
_LONG_SPEC: tuple[_Row, ...] = (
    ("HEMÁCIAS", "3,35", "HEMÁCIAS", "hemograma", "Hemograma", 0, 0),
    ("Hemoglobina", "9,8", "Hb", "hemograma", "Hemograma", 0, 1),
    ("Hematócrito", "30,1", "Ht", "hemograma", "Hemograma", 0, 2),
    ("VCM", "90", "VCM", "hemograma", "Hemograma", 0, 3),
    ("HCM", "29,2", "HCM", "hemograma", "Hemograma", 0, 4),
    ("CHCM", "32,5", "CHCM", "hemograma", "Hemograma", 0, 5),
    ("RDW", "12,1", "RDW", "hemograma", "Hemograma", 0, 6),
    ("Plaquetas", "230", "Plq", "hemograma", "Hemograma", 0, 7),
    ("Leucócitos", "7.940", "Leuco", "hemograma", "Hemograma", 0, 8),
    ("Sódio", "136", "Na", "eletrolitos", "Eletrólitos", 2, 1),
    ("Potássio", "4,4", "K", "eletrolitos", "Eletrólitos", 2, 2),
    ("Cálcio", "8,7", "Ca", "eletrolitos", "Eletrólitos", 2, 3),
    ("Magnésio", "2,1", "Mg", "eletrolitos", "Eletrólitos", 2, 4),
    ("Ureia", "43", "Ur", "bioquimica", "Bioquímica", 3, 1),
    ("Creatinina", "1,3", "Cr", "bioquimica", "Bioquímica", 3, 2),
    ("PCR", "12", "PCR", None, None, None, None),
    ("RNI", "1,1", "RNI", None, None, None, None),
)


class _Item(TypedDict, total=False):
    external_result_id: UUID
    name: str
    value: str
    exam_short_name: str
    exam_group: str
    exam_group_label: str
    exam_group_order: int
    exam_item_order: int


class _ExpectedItem(TypedDict):
    external_result_id: str
    name: str
    value: str
    exam_short_name: str
    exam_group: str | None
    exam_group_label: str | None
    exam_group_order: int | None
    exam_item_order: int | None


class _Classification(TypedDict, total=False):
    exam_group: str
    exam_group_label: str
    exam_group_order: int
    exam_item_order: int
    exam_short_name: str


def _build_items(spec: tuple[_Row, ...]) -> list[_Item]:
    items: list[_Item] = []
    for name, value, short, group, label, group_order, item_order in spec:
        row: _Item = {
            "external_result_id": uuid.uuid4(),
            "name": name,
            "value": value,
            "exam_short_name": short,
        }
        if group is not None and label is not None:
            row["exam_group"] = group
            row["exam_group_label"] = label
            if group_order is not None:
                row["exam_group_order"] = group_order
            if item_order is not None:
                row["exam_item_order"] = item_order
        items.append(row)
    return items


def _classification_kwargs(item: _Item) -> _Classification:
    kwargs: _Classification = {"exam_short_name": item["exam_short_name"]}
    if "exam_group" in item:
        kwargs["exam_group"] = item["exam_group"]
    if "exam_group_label" in item:
        kwargs["exam_group_label"] = item["exam_group_label"]
    if "exam_group_order" in item:
        kwargs["exam_group_order"] = item["exam_group_order"]
    if "exam_item_order" in item:
        kwargs["exam_item_order"] = item["exam_item_order"]
    return kwargs


def _expected_item(item: _Item) -> _ExpectedItem:
    return {
        "external_result_id": str(item["external_result_id"]),
        "name": item["name"],
        "value": item["value"],
        "exam_short_name": item["exam_short_name"],
        "exam_group": item.get("exam_group"),
        "exam_group_label": item.get("exam_group_label"),
        "exam_group_order": item.get("exam_group_order"),
        "exam_item_order": item.get("exam_item_order"),
    }


def _sort_key(item: _ExpectedItem) -> tuple[int, int, str, str]:
    label = item["exam_group_label"]
    classified = isinstance(label, str) and bool(label.strip())
    group_order = item["exam_group_order"] if classified else None
    return (
        group_order if group_order is not None else 999,
        item["exam_item_order"] if item["exam_item_order"] is not None else 999,
        item["name"],
        item["external_result_id"],
    )


def _horizontal_line(expected_items: list[_ExpectedItem]) -> str:
    parts = []
    for item in sorted(expected_items, key=_sort_key):
        short = item["exam_short_name"]
        label = short if short.strip() else item["name"]
        parts.append(f"{label}: {item['value']}")
    return "; ".join(parts) + ";" if parts else ""


def _header_local(moment: datetime) -> str:
    local = timezone.localtime(moment)
    text = local.strftime("%d/%m/%Y %H:%M")
    if local.second or local.microsecond:
        text += local.strftime(":%S")
    if local.microsecond:
        text += f".{local.microsecond:06d}"
    return text


def _snapshot_payload(
    moment: datetime, items: list[_Item], cursor: str
) -> dict[str, object]:
    return make_snapshot_payload(
        record=BROWSER_TRANSPORT_RECORD,
        results=[
            make_revision_payload(
                record=BROWSER_TRANSPORT_RECORD,
                exam_name=item["name"],
                value_text=item["value"],
                released_at=moment,
                revision=1,
                result_id=item["external_result_id"],
                **_classification_kwargs(item),
            )
            for item in items
        ],
        changes_cursor=cursor,
    )


def _creation_feed(
    moment: datetime,
    items: list[_Item],
    sequence_start: int,
    cursor: str,
) -> dict[str, object]:
    return make_feed_payload(
        record=BROWSER_TRANSPORT_RECORD,
        has_more=False,
        next_cursor=cursor,
        changes=[
            make_feed_change(
                record=BROWSER_TRANSPORT_RECORD,
                sequence=sequence_start + idx,
                change_type="created",
                exam_name=item["name"],
                value_text=item["value"],
                released_at=moment,
                revision=1,
                result_id=item["external_result_id"],
                **_classification_kwargs(item),
            )
            for idx, item in enumerate(items)
        ],
    )


def _sync_release(
    context: SelectedPatientContext,
    moment: datetime,
    items: list[_Item],
    sequence_start: int,
    tag: str,
) -> None:
    snap = _snapshot_payload(moment, items, f"cur-horizontal-{tag}-enrich")
    feed = _creation_feed(moment, items, sequence_start, f"cur-horizontal-{tag}-1")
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
        raise AssertionError(
            f"Expected horizontal {tag} creation updated, got {outcome}"
        )


def _release_entry(
    patient: Patient, moment: datetime, items: list[_Item]
) -> dict[str, object]:
    release = LaboratoryRelease.objects.get(
        patient=patient,
        group_key=compute_group_key("laboratory", moment),
    )
    event = LaboratoryReleaseEvent.objects.get(release=release)
    expected_items = [_expected_item(item) for item in items]
    line = _horizontal_line(expected_items)
    return {
        "event_pk": str(event.pk),
        "expected_header_local": _header_local(moment),
        "expected_items": expected_items,
        "expected_summary": f"{len(items)} resultados",
        "line_chars": len(line),
    }


def _write_atomic_json(path: str, payload: Mapping[str, object]) -> None:
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh)
    os.replace(tmp_path, path)


def materialize_horizontal_releases(
    context: SelectedPatientContext,
    patient: Patient,
    done_json: str,
) -> None:
    """Materialize short (<=110 chars) and long (owner reference) releases."""
    short_items = _build_items(_SHORT_SPEC)
    _sync_release(context, SHORT_AT, short_items, 100, "short")
    long_items = _build_items(_LONG_SPEC)
    _sync_release(context, LONG_AT, long_items, 200, "long")
    _write_atomic_json(
        done_json,
        {
            "short": _release_entry(patient, SHORT_AT, short_items),
            "long": _release_entry(patient, LONG_AT, long_items),
        },
    )
