"""Typed contracts, DTOs, schema parsers, and sanitized errors (D1-D8)."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

DEFAULT_SNAPSHOT_PAGE_SIZE = 50
MAX_SNAPSHOT_PAGE_SIZE = 200
DEFAULT_FEED_PAGE_SIZE = 100
MAX_FEED_PAGE_SIZE = 500
ALLOWED_DATA_STATES = frozenset({"available", "uninitialized"})
ALLOWED_CHANGE_TYPES = frozenset({"created", "updated"})
JsonDict = dict[str, object]


class LabSyncError(Exception):
    """Base error carrying only a sanitized structured reason code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class LabConfigurationError(LabSyncError):
    """Invalid or missing hgproxy configuration; aborts globally."""


class LabAuthenticationError(LabSyncError):
    """API key rejected (HTTP 401); aborts globally without retries."""


class LabCursorSigningUnavailableError(LabSyncError):
    """Remote cursor signing unavailable (HTTP 503); aborts globally."""


class LabCursorInvalidError(LabSyncError):
    """Remote HTTP 400 invalid_cursor mapped to local cursor_invalid."""

    def __init__(self, code: str = "cursor_invalid") -> None:
        super().__init__(code)


class LabRequestContractError(LabSyncError):
    """Non-retryable client/contract failure distinct from invalid_cursor."""


class LabPatientNotFoundError(LabSyncError):
    """Remote 404 patient_not_found; bootstrap remains pending."""


class LabTransientError(LabSyncError):
    """Retryable transport/timeout or transient 5xx failure."""


class LabSchemaError(LabSyncError):
    """Malformed JSON, missing required field, or identity/timestamp mismatch."""


class LabPaginationError(LabSyncError):
    """Continuation cursor loop or page budget exceeded."""


class LabContextChangedError(LabSyncError):
    """Local patient/admission/record context changed before commit."""


class LabConcurrencyError(LabSyncError):
    """Optimistic generation mismatch on sync state during commit."""


class LabRevisionConflictError(LabSyncError):
    """Conflicting revision payload or immutable patient/release change."""


@dataclass(frozen=True)
class HgproxyClientConfig:
    """Validated hgproxy client settings; repr never discloses api_key."""

    base_url: str
    api_key: str = field(repr=False)
    allow_http: bool = False
    timeout_seconds: float = 10.0
    attempts: int = 3
    max_pages_per_patient: int = 1000


@dataclass(frozen=True)
class HttpResponse:
    """Raw HTTP response returned by an injectable HttpTransport."""

    status_code: int
    body: bytes
    headers: Mapping[str, str]


@dataclass(frozen=True)
class CoverageWindow:
    """Remote laboratory collection coverage window."""

    covered_from: datetime | None
    covered_before: datetime | None


@dataclass(frozen=True)
class LaboratoryMeta:
    """Remote laboratory metadata returned with snapshot and feed pages."""

    record: str
    admission_id: str | None
    data_state: str
    current_admission_ready: bool
    eligible_for_collection: bool
    last_attempt_state: str | None
    last_attempt_at: datetime | None
    last_successful_at: datetime | None
    next_due_at: datetime | None
    stale: bool
    reason_code: str | None
    coverage: CoverageWindow | None


@dataclass(frozen=True)
class RemoteRevisionItem:
    """Validated immutable result revision payload from hgproxy."""

    id: UUID
    revision: int
    record: str
    admission_id: UUID
    exam_name: str
    value_text: str
    released_at: datetime
    released_at_precision: str
    unit: str | None
    reference_range: str | None
    material: str | None
    source_result_id: str | None
    identity_mode: str
    first_observed_at: datetime | None
    observed_at: datetime | None
    published_at: datetime | None
    exam_group: str | None = field(compare=False, default=None)
    exam_group_label: str | None = field(compare=False, default=None)
    exam_group_order: int | None = field(compare=False, default=None)
    exam_item_order: int | None = field(compare=False, default=None)


@dataclass(frozen=True)
class SnapshotPage:
    """One validated page of GET /api/v1/patients/{record}/laboratory-results."""

    count: int
    results: tuple[RemoteRevisionItem, ...]
    next_cursor: str | None
    changes_cursor: str | None
    meta: LaboratoryMeta


@dataclass(frozen=True)
class FeedChange:
    """One validated change event from GET /laboratory-changes."""

    id: UUID
    sequence: int
    change_type: str
    result_id: UUID
    revision: int
    published_at: datetime
    result: RemoteRevisionItem


@dataclass(frozen=True)
class FeedPage:
    """One validated page of GET /api/v1/patients/{record}/laboratory-changes."""

    changes: tuple[FeedChange, ...]
    next_cursor: str | None
    has_more: bool
    meta: LaboratoryMeta


@dataclass(frozen=True)
class SelectedPatientContext:
    """Authoritative local inpatient synchronization context."""

    patient_id: UUID
    admission_id: UUID
    admission_started_at: datetime
    normalized_record: str


@dataclass(frozen=True)
class PatientSelectionIssue:
    """Structured local prerequisite error without sensitive clinical data."""

    patient_id: UUID
    reason_code: str


@dataclass(frozen=True)
class SelectionResult:
    """Local inpatient selection output: valid contexts and prerequisite issues."""

    selected: tuple[SelectedPatientContext, ...]
    issues: tuple[PatientSelectionIssue, ...]


@dataclass(frozen=True)
class BootstrapOutcome:
    """Sanitized result of bootstrapping one inpatient context."""

    status: str
    patient_id: UUID
    release_id: int | None = None
    event_id: UUID | None = None
    imported_items: int = 0
    created_releases: int = 0
    updated_releases: int = 0
    created_items: int = 0
    updated_items: int = 0
    reason_code: str | None = None


@dataclass(frozen=True)
class PageApplyStats:
    """Counts of clinical mutations applied in one incremental feed page."""

    created_items: int = 0
    updated_items: int = 0
    unchanged_items: int = 0
    created_releases: int = 0
    updated_releases: int = 0


@dataclass(frozen=True)
class IncrementalOutcome:
    """Sanitized result of incremental feed sync for one inpatient context."""

    status: str
    patient_id: UUID
    pages_processed: int = 0
    created_items: int = 0
    updated_items: int = 0
    unchanged_items: int = 0
    created_releases: int = 0
    updated_releases: int = 0
    reason_code: str | None = None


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


def _build_remote_item(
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
        exam_group=_opt_str(item, "exam_group"),
        exam_group_label=_opt_str(item, "exam_group_label"),
        exam_group_order=_opt_int(item, "exam_group_order", minimum=0),
        exam_item_order=_opt_int(item, "exam_item_order", minimum=0),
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
