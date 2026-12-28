"""JSON schema decoders for hgproxy laboratory payloads (emenda E1, pol-v1)."""

import re
from datetime import UTC, date, datetime
from uuid import UUID

from apps.labresults.contracts import (
    ALLOWED_ANALYTE_GROUPS,
    ALLOWED_CATEGORIES,
    ALLOWED_CHANGE_TYPES,
    ALLOWED_DATA_STATES,
    ALLOWED_IDENTITY_MODES,
    ALLOWED_MODALITIES,
    ALLOWED_RELEASED_AT_PRECISIONS,
    CoverageWindow,
    FeedChange,
    FeedPage,
    JsonDict,
    LaboratoryMeta,
    LabSchemaError,
    RemoteAnalyte,
    RemoteRevisionItem,
    SnapshotPage,
)

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\Z")
CONTENT_HASH_RE = re.compile(r"^[0-9a-f]{64}\Z")


def _req_str(mapping: JsonDict, key: str, *, allow_empty: bool = False) -> str:
    val = mapping.get(key)
    if not isinstance(val, str) or (not allow_empty and not val.strip()):
        raise LabSchemaError("invalid_schema")
    return val


def _opt_str(mapping: JsonDict, key: str) -> str | None:
    val = mapping.get(key)
    if val is not None and not isinstance(val, str):
        raise LabSchemaError("invalid_schema")
    return val


def _req_bool(mapping: JsonDict, key: str) -> bool:
    val = mapping.get(key)
    if not isinstance(val, bool):
        raise LabSchemaError("invalid_schema")
    return val


def _req_int(mapping: JsonDict, key: str, *, minimum: int = 0) -> int:
    val = mapping.get(key)
    if not isinstance(val, int) or isinstance(val, bool) or val < minimum:
        raise LabSchemaError("invalid_schema")
    return val


def _opt_int(mapping: JsonDict, key: str, *, minimum: int = 0) -> int | None:
    val = mapping.get(key)
    if val is None:
        return None
    if not isinstance(val, int) or isinstance(val, bool) or val < minimum:
        raise LabSchemaError("invalid_schema")
    return val


def _req_uuid(mapping: JsonDict, key: str) -> UUID:
    try:
        return UUID(_req_str(mapping, key))
    except ValueError as exc:
        raise LabSchemaError("invalid_uuid") from exc


def _parse_dt(raw: object, *, required: bool) -> datetime | None:
    if raw is None:
        if required:
            raise LabSchemaError("missing_timestamp")
        return None
    if not isinstance(raw, str):
        raise LabSchemaError("invalid_timestamp")
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise LabSchemaError("invalid_timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise LabSchemaError("naive_timestamp")
    return parsed.astimezone(UTC)


def _parse_iso_date(raw: object) -> date:
    if not isinstance(raw, str) or not ISO_DATE_RE.fullmatch(raw):
        raise LabSchemaError("invalid_order_date")
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise LabSchemaError("invalid_order_date") from exc


def _parse_content_hash(raw: object) -> str:
    if not isinstance(raw, str) or not CONTENT_HASH_RE.fullmatch(raw):
        raise LabSchemaError("invalid_content_hash")
    return raw


def _as_dict(raw: object) -> JsonDict:
    if not isinstance(raw, dict):
        raise LabSchemaError("invalid_schema")
    return raw


def _parse_meta(raw: object, expected_record: str) -> LaboratoryMeta:
    meta = _as_dict(raw)
    record = _req_str(meta, "record")
    if record != expected_record:
        raise LabSchemaError("record_mismatch")
    lab = _as_dict(meta.get("laboratory"))
    data_state = _req_str(lab, "data_state")
    if data_state not in ALLOWED_DATA_STATES:
        raise LabSchemaError("invalid_data_state")
    raw_cov = lab.get("coverage")
    cov = None
    if raw_cov is not None:
        cov_dict = _as_dict(raw_cov)
        cov = CoverageWindow(
            covered_from=_parse_dt(cov_dict.get("from"), required=False),
            covered_before=_parse_dt(cov_dict.get("before"), required=False),
        )
    return LaboratoryMeta(
        record=record,
        admission_id=_opt_str(lab, "admission_id"),
        data_state=data_state,
        current_admission_ready=_req_bool(lab, "current_admission_ready"),
        eligible_for_collection=_req_bool(lab, "eligible_for_collection"),
        last_attempt_state=_opt_str(lab, "last_attempt_state"),
        last_attempt_at=_parse_dt(lab.get("last_attempt_at"), required=False),
        last_successful_at=_parse_dt(lab.get("last_successful_at"), required=False),
        next_due_at=_parse_dt(lab.get("next_due_at"), required=False),
        stale=_req_bool(lab, "stale"),
        reason_code=_opt_str(lab, "reason_code"),
        coverage=cov,
    )


def _parse_analyte(raw: object) -> RemoteAnalyte:
    analyte = _as_dict(raw)
    group = _req_str(analyte, "group")
    if group not in ALLOWED_ANALYTE_GROUPS:
        raise LabSchemaError("invalid_analyte_group")
    return RemoteAnalyte(
        section=_opt_str(analyte, "section"),
        name=_req_str(analyte, "name"),
        short_name=_req_str(analyte, "short_name"),
        value_text=_req_str(analyte, "value_text", allow_empty=True),
        unit=_opt_str(analyte, "unit"),
        reference_range=_opt_str(analyte, "reference_range"),
        group=group,
        order=_req_int(analyte, "order", minimum=0),
    )


def _parse_analytes(raw: object) -> tuple[RemoteAnalyte, ...]:
    if not isinstance(raw, list):
        raise LabSchemaError("invalid_analytes")
    return tuple(_parse_analyte(entry) for entry in raw)


def _parse_precision(item: JsonDict) -> str:
    precision = _req_str(item, "released_at_precision")
    if precision not in ALLOWED_RELEASED_AT_PRECISIONS:
        raise LabSchemaError("invalid_released_at_precision")
    return precision


def _parse_pol_v1_item(
    item: JsonDict, record: str, released_at: datetime
) -> RemoteRevisionItem:
    category = _req_str(item, "category")
    if category not in ALLOWED_CATEGORIES:
        raise LabSchemaError("invalid_category")
    modality = _opt_str(item, "modality")
    if modality is not None and (
        modality not in ALLOWED_MODALITIES or category != "imaging"
    ):
        raise LabSchemaError("invalid_modality")
    return RemoteRevisionItem(
        id=_req_uuid(item, "id"),
        revision=_req_int(item, "revision", minimum=1),
        record=record,
        admission_id=_req_uuid(item, "admission_id"),
        identity_mode="pol-v1",
        source_key=_req_str(item, "source_key"),
        solicitation_id=_req_str(item, "solicitation_id"),
        item_seq=_req_int(item, "item_seq", minimum=0),
        category=category,
        modality=modality,
        exam_name=_req_str(item, "exam_name"),
        service_unit=_req_str(item, "service_unit", allow_empty=True),
        material=_opt_str(item, "material"),
        status=_req_str(item, "status", allow_empty=True),
        origin=_opt_str(item, "origin"),
        order_date=_parse_iso_date(item.get("order_date")),
        received_at=_parse_dt(item.get("received_at"), required=False),
        released_at=released_at,
        released_at_precision=_parse_precision(item),
        first_observed_at=_parse_dt(item.get("first_observed_at"), required=False),
        observed_at=_parse_dt(item.get("observed_at"), required=False),
        published_at=_parse_dt(item.get("published_at"), required=False),
        analytes=_parse_analytes(item.get("analytes")),
        report_text=_req_str(item, "report_text", allow_empty=True),
        diagnostic_impression=_opt_str(item, "diagnostic_impression"),
        notes=_opt_str(item, "notes"),
        reported_by=_opt_str(item, "reported_by"),
        content_hash=_parse_content_hash(item.get("content_hash")),
    )


def _parse_natural_v1_item(
    item: JsonDict, record: str, released_at: datetime
) -> RemoteRevisionItem:
    return RemoteRevisionItem(
        id=_req_uuid(item, "id"),
        revision=_req_int(item, "revision", minimum=1),
        record=record,
        admission_id=_req_uuid(item, "admission_id"),
        identity_mode="natural-v1",
        source_key="",
        solicitation_id="",
        item_seq=0,
        category="laboratory",
        modality=None,
        exam_name=_req_str(item, "exam_name"),
        service_unit="",
        material=_opt_str(item, "material"),
        status="",
        origin=None,
        order_date=released_at.date(),
        received_at=None,
        released_at=released_at,
        released_at_precision=_parse_precision(item),
        first_observed_at=_parse_dt(item.get("first_observed_at"), required=False),
        observed_at=_parse_dt(item.get("observed_at"), required=False),
        published_at=_parse_dt(item.get("published_at"), required=False),
        analytes=(),
        report_text="",
        diagnostic_impression=None,
        notes=None,
        reported_by=None,
        content_hash="",
        value_text=_req_str(item, "value_text", allow_empty=True),
        unit=_opt_str(item, "unit"),
        reference_range=_opt_str(item, "reference_range"),
        source_result_id=_opt_str(item, "source_result_id"),
        exam_group=_opt_str(item, "exam_group"),
        exam_group_label=_opt_str(item, "exam_group_label"),
        exam_group_order=_opt_int(item, "exam_group_order", minimum=0),
        exam_item_order=_opt_int(item, "exam_item_order", minimum=0),
        exam_short_name=_opt_str(item, "exam_short_name"),
    )


def _parse_item(raw: object, expected_record: str) -> RemoteRevisionItem:
    item = _as_dict(raw)
    record = _req_str(item, "record")
    if record != expected_record:
        raise LabSchemaError("record_mismatch")
    released_at = _parse_dt(item.get("released_at"), required=True)
    assert released_at is not None
    identity_mode = _req_str(item, "identity_mode")
    if identity_mode not in ALLOWED_IDENTITY_MODES:
        raise LabSchemaError("invalid_identity_mode")
    if identity_mode == "pol-v1":
        return _parse_pol_v1_item(item, record, released_at)
    return _parse_natural_v1_item(item, record, released_at)


def parse_snapshot_page(payload: JsonDict, expected_record: str) -> SnapshotPage:
    """Validate and decode one snapshot response payload."""
    raw_results = payload.get("results")
    if not isinstance(raw_results, list):
        raise LabSchemaError("invalid_schema")
    return SnapshotPage(
        count=_req_int(payload, "count", minimum=0),
        results=tuple(_parse_item(item, expected_record) for item in raw_results),
        next_cursor=_opt_str(payload, "next_cursor"),
        changes_cursor=_opt_str(payload, "changes_cursor"),
        meta=_parse_meta(payload.get("meta"), expected_record),
    )


def parse_feed_page(payload: JsonDict, expected_record: str) -> FeedPage:
    """Validate and decode one change-feed response payload."""
    raw_changes = payload.get("changes")
    if not isinstance(raw_changes, list):
        raise LabSchemaError("invalid_schema")
    has_more = _req_bool(payload, "has_more")
    next_cursor = _opt_str(payload, "next_cursor")
    if has_more and not next_cursor:
        raise LabSchemaError("missing_next_cursor")
    changes = tuple(_parse_feed_change(item, expected_record) for item in raw_changes)
    return FeedPage(
        changes=changes,
        next_cursor=next_cursor,
        has_more=has_more,
        meta=_parse_meta(payload.get("meta"), expected_record),
    )


def _parse_feed_change(raw: object, expected_record: str) -> FeedChange:
    entry = _as_dict(raw)
    change_type = _req_str(entry, "change_type")
    if change_type not in ALLOWED_CHANGE_TYPES:
        raise LabSchemaError("invalid_change_type")
    published_at = _parse_dt(entry.get("published_at"), required=True)
    assert published_at is not None
    result_id = _req_uuid(entry, "result_id")
    revision = _req_int(entry, "revision", minimum=1)
    result = _parse_item(entry.get("result"), expected_record)
    if result.id != result_id or result.revision != revision:
        raise LabSchemaError("change_identity_mismatch")
    return FeedChange(
        id=_req_uuid(entry, "id"),
        sequence=_req_int(entry, "sequence", minimum=1),
        change_type=change_type,
        result_id=result_id,
        revision=revision,
        published_at=published_at,
        result=result,
    )
