"""Typed contracts, DTOs, schema parsers, and sanitized errors (D1-D8)."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from uuid import UUID

DEFAULT_SNAPSHOT_PAGE_SIZE = 50
MAX_SNAPSHOT_PAGE_SIZE = 200
DEFAULT_FEED_PAGE_SIZE = 100
MAX_FEED_PAGE_SIZE = 500
ALLOWED_DATA_STATES = frozenset({"available", "uninitialized"})
ALLOWED_CHANGE_TYPES = frozenset({"created", "updated"})
ALLOWED_CATEGORIES = frozenset({"laboratory", "imaging", "pathology", "other"})
ALLOWED_MODALITIES = frozenset({"usg", "ct", "xray", "mri", "echo"})
ALLOWED_RELEASED_AT_PRECISIONS = frozenset({"minute", "date"})
ALLOWED_ANALYTE_GROUPS = frozenset(
    {
        "hemograma",
        "leucograma",
        "coagulograma",
        "eletrolitos",
        "funcao_renal",
        "perfil_hepatico",
        "gasometria",
        "bioquimica_outros",
        "outros",
    }
)
ALLOWED_IDENTITY_MODES = frozenset({"pol-v1", "natural-v1"})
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
class RemoteAnalyte:
    """One structured analyte item inside a pol-v1 revision."""

    section: str | None
    name: str
    short_name: str
    value_text: str
    unit: str | None
    reference_range: str | None
    group: str
    order: int


@dataclass(frozen=True)
class RemoteRevisionItem:
    """Validated immutable result revision payload from hgproxy."""

    id: UUID
    revision: int
    record: str
    admission_id: UUID
    identity_mode: str
    source_key: str
    solicitation_id: str
    item_seq: int
    category: str
    modality: str | None
    exam_name: str
    service_unit: str
    material: str | None
    status: str
    origin: str | None
    order_date: date
    received_at: datetime | None
    released_at: datetime
    released_at_precision: str
    first_observed_at: datetime | None
    observed_at: datetime | None
    published_at: datetime | None
    analytes: tuple[RemoteAnalyte, ...]
    report_text: str
    diagnostic_impression: str | None
    notes: str | None
    reported_by: str | None
    content_hash: str
    # Legacy natural-v1 compatibility fields (retained for pre-S2 callers).
    value_text: str = ""
    unit: str | None = None
    reference_range: str | None = None
    source_result_id: str | None = None
    exam_group: str | None = field(compare=False, default=None)
    exam_group_label: str | None = field(compare=False, default=None)
    exam_group_order: int | None = field(compare=False, default=None)
    exam_item_order: int | None = field(compare=False, default=None)
    exam_short_name: str | None = field(compare=False, default=None)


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


def parse_snapshot_page(payload: JsonDict, expected_record: str) -> SnapshotPage:
    """Validate and decode one snapshot response payload."""
    from apps.labresults.services.schema import (
        parse_snapshot_page as _parse_snapshot_page,
    )

    return _parse_snapshot_page(payload, expected_record)


def parse_feed_page(payload: JsonDict, expected_record: str) -> FeedPage:
    """Validate and decode one change-feed response payload."""
    from apps.labresults.services.schema import parse_feed_page as _parse_feed_page

    return _parse_feed_page(payload, expected_record)
