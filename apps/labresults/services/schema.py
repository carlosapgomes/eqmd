"""JSON schema decoders for hgproxy laboratory payloads (emenda E1)."""

from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID

from apps.labresults.contracts import (
    ALLOWED_CHANGE_TYPES,
    ALLOWED_DATA_STATES,
    CoverageWindow,
    FeedChange,
    FeedPage,
    JsonDict,
    LaboratoryMeta,
    LabSchemaError,
    RemoteRevisionItem,
    SnapshotPage,
)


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


def _classification_fields(
    item: JsonDict,
) -> tuple[str | None, str | None, int | None, int | None, str | None]:
    return (
        _opt_str(item, "exam_group"),
        _opt_str(item, "exam_group_label"),
        _opt_int(item, "exam_group_order", minimum=0),
        _opt_int(item, "exam_item_order", minimum=0),
        _opt_str(item, "exam_short_name"),
    )


def _build_core_remote_item(
    item: JsonDict, record: str, released_at: datetime
) -> RemoteRevisionItem:
    return RemoteRevisionItem(
        id=_req_uuid(item, "id"),
        revision=_req_int(item, "revision", minimum=1),
        record=record,
        admission_id=_req_uuid(item, "admission_id"),
        exam_name=_req_str(item, "exam_name"),
        value_text=_req_str(item, "value_text", allow_empty=True),
        released_at=released_at,
        released_at_precision=_req_str(item, "released_at_precision"),
        unit=_opt_str(item, "unit"),
        reference_range=_opt_str(item, "reference_range"),
        material=_opt_str(item, "material"),
        source_result_id=_opt_str(item, "source_result_id"),
        identity_mode=_req_str(item, "identity_mode"),
        first_observed_at=_parse_dt(item.get("first_observed_at"), required=False),
        observed_at=_parse_dt(item.get("observed_at"), required=False),
        published_at=_parse_dt(item.get("published_at"), required=False),
    )


def _build_remote_item(
    item: JsonDict, record: str, released_at: datetime
) -> RemoteRevisionItem:
    base = _build_core_remote_item(item, record, released_at)
    exam_group, exam_group_label, exam_group_order, exam_item_order, short_name = (
        _classification_fields(item)
    )
    return replace(
        base,
        exam_group=exam_group,
        exam_group_label=exam_group_label,
        exam_group_order=exam_group_order,
        exam_item_order=exam_item_order,
        exam_short_name=short_name,
    )


def _parse_item(raw: object, expected_record: str) -> RemoteRevisionItem:
    item = _as_dict(raw)
    record = _req_str(item, "record")
    if record != expected_record:
        raise LabSchemaError("record_mismatch")
    released_at = _parse_dt(item.get("released_at"), required=True)
    assert released_at is not None
    return _build_remote_item(item, record, released_at)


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
