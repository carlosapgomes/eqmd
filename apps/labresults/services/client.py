"""Validated read-only hgproxy HTTP client (design D4, D6, D8)."""

import json
import re
import time
from collections.abc import Callable, Iterator, Mapping
from datetime import datetime
from urllib.parse import quote, urlencode, urlparse

from django.conf import settings

from apps.labresults.contracts import (
    ALLOWED_CATEGORIES,
    ALLOWED_MODALITIES,
    DEFAULT_FEED_PAGE_SIZE,
    DEFAULT_SNAPSHOT_PAGE_SIZE,
    MAX_FEED_PAGE_SIZE,
    MAX_SNAPSHOT_PAGE_SIZE,
    FeedPage,
    HgproxyClientConfig,
    HttpResponse,
    JsonDict,
    LabAuthenticationError,
    LabConfigurationError,
    LabCursorInvalidError,
    LabCursorSigningUnavailableError,
    LabPaginationError,
    LabPatientNotFoundError,
    LabRequestContractError,
    LabSchemaError,
    LabTransientError,
    SnapshotPage,
    parse_feed_page,
    parse_snapshot_page,
)
from apps.labresults.services.http_transport import HttpTransport, UrllibTransport
from apps.patients.services.record_identity.normalization import parse_record_number

RECORD_RE = re.compile(r"^[0-9]{1,50}\Z")
RETRY_BACKOFF_BASE_SECONDS = 0.5


def _is_positive_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and value > 0


def _is_positive_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def validate_client_config(config: HgproxyClientConfig) -> HgproxyClientConfig:
    """Validate base URL, credentials, TLS policy, and positive operational limits."""
    parsed = urlparse(config.base_url.strip())
    if parsed.scheme not in ("https", "http") or not parsed.netloc:
        raise LabConfigurationError("invalid_base_url")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise LabConfigurationError("invalid_base_url")
    if parsed.scheme == "http" and not config.allow_http:
        raise LabConfigurationError("insecure_http_disallowed")
    if not isinstance(config.api_key, str) or not config.api_key.strip():
        raise LabConfigurationError("missing_api_key")
    if not _is_positive_number(config.timeout_seconds):
        raise LabConfigurationError("invalid_timeout")
    if not _is_positive_int(config.attempts):
        raise LabConfigurationError("invalid_attempts")
    if not _is_positive_int(config.max_pages_per_patient):
        raise LabConfigurationError("invalid_max_pages")
    return HgproxyClientConfig(
        base_url=config.base_url.strip().rstrip("/"),
        api_key=config.api_key,
        allow_http=config.allow_http,
        timeout_seconds=float(config.timeout_seconds),
        attempts=config.attempts,
        max_pages_per_patient=config.max_pages_per_patient,
    )


def build_client_config_from_settings() -> HgproxyClientConfig:
    """Build and validate HgproxyClientConfig from Django settings."""
    return validate_client_config(
        HgproxyClientConfig(
            base_url=str(getattr(settings, "HGPROXY_BASE_URL", "")),
            api_key=str(getattr(settings, "HGPROXY_API_KEY", "")),
            allow_http=bool(getattr(settings, "HGPROXY_ALLOW_HTTP", False)),
            timeout_seconds=getattr(settings, "LAB_RESULTS_HTTP_TIMEOUT_SECONDS", 10),
            attempts=getattr(settings, "LAB_RESULTS_HTTP_ATTEMPTS", 3),
            max_pages_per_patient=getattr(
                settings, "LAB_RESULTS_MAX_PAGES_PER_PATIENT", 1000
            ),
        )
    )


def _require_record(record: str) -> str:
    if not isinstance(record, str) or not RECORD_RE.fullmatch(record):
        raise LabRequestContractError("invalid_record")
    transport_record = parse_record_number(record).transport_record
    if transport_record is None:
        raise LabRequestContractError("invalid_record")
    return transport_record


def _validate_snapshot_filters(category: str | None, modality: str | None) -> None:
    if category is not None and (
        not isinstance(category, str) or category not in ALLOWED_CATEGORIES
    ):
        raise LabRequestContractError("invalid_category")
    if modality is not None:
        if not isinstance(modality, str) or modality not in ALLOWED_MODALITIES:
            raise LabRequestContractError("invalid_modality")
        if category is not None and category != "imaging":
            raise LabRequestContractError("invalid_modality")


def _extract_error_code(body: bytes) -> str | None:
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("error"), dict):
        return None
    code = data["error"].get("code")
    return code if isinstance(code, str) and code.strip() else None


def _raise_for_http_status(response: HttpResponse) -> None:
    status = response.status_code
    remote_code = _extract_error_code(response.body)
    if 300 <= status < 400:
        raise LabRequestContractError("redirect_not_allowed")
    if status == 400:
        if remote_code == "invalid_cursor":
            raise LabCursorInvalidError("cursor_invalid")
        if remote_code in ("invalid_parameter", "unknown_parameter"):
            raise LabRequestContractError(remote_code)
        raise LabRequestContractError("bad_request")
    if status == 401:
        raise LabAuthenticationError("unauthorized")
    if status == 404:
        raise LabPatientNotFoundError("patient_not_found")
    if 400 <= status < 500:
        raise LabRequestContractError(f"http_{status}")
    if status == 503 and remote_code == "cursor_signing_unavailable":
        raise LabCursorSigningUnavailableError("cursor_signing_unavailable")
    if status >= 500:
        raise LabTransientError(f"http_{status}")
    raise LabRequestContractError(f"http_{status}")


class HgproxyLaboratoryClient:
    """Read-only hgproxy client for laboratory snapshots and change feeds."""

    def __init__(
        self,
        config: HgproxyClientConfig,
        *,
        transport: HttpTransport | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._config = validate_client_config(config)
        self._transport: HttpTransport = transport or UrllibTransport()
        self._sleep = sleep_fn

    def _request_json(self, path: str, query: Mapping[str, str]) -> JsonDict:
        encoded = urlencode(query)
        url = (
            f"{self._config.base_url}{path}?{encoded}"
            if encoded
            else f"{self._config.base_url}{path}"
        )
        headers = {"X-API-Key": self._config.api_key, "Accept": "application/json"}
        for attempt in range(1, self._config.attempts + 1):
            try:
                response = self._transport.get(
                    url, headers=headers, timeout_seconds=self._config.timeout_seconds
                )
                if response.status_code == 200:
                    return self._decode_json_object(response.body)
                _raise_for_http_status(response)
            except LabTransientError:
                if attempt >= self._config.attempts:
                    raise
                self._sleep(RETRY_BACKOFF_BASE_SECONDS * attempt)
        raise LabTransientError("transport_error")

    def _decode_json_object(self, body: bytes) -> JsonDict:
        try:
            data = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise LabSchemaError("invalid_json") from exc
        if not isinstance(data, dict):
            raise LabSchemaError("invalid_schema")
        return data

    def fetch_laboratory_snapshot_page(
        self,
        *,
        record: str,
        released_from: datetime,
        released_before: datetime | None = None,
        category: str | None = None,
        modality: str | None = None,
        page_size: int = DEFAULT_SNAPSHOT_PAGE_SIZE,
        cursor: str | None = None,
    ) -> SnapshotPage:
        """Fetch one validated snapshot page (never sends admission_id)."""
        safe_record = _require_record(record)
        _validate_snapshot_filters(category, modality)
        if released_from.tzinfo is None or released_from.utcoffset() is None:
            raise LabRequestContractError("naive_released_from")
        if released_before is not None:
            if released_before.tzinfo is None or released_before.utcoffset() is None:
                raise LabRequestContractError("naive_released_before")
            if released_from >= released_before:
                raise LabRequestContractError("invalid_released_window")
        if not 1 <= page_size <= MAX_SNAPSHOT_PAGE_SIZE:
            raise LabRequestContractError("invalid_page_size")
        query: dict[str, str] = {
            "released_from": released_from.isoformat(),
            "page_size": str(page_size),
        }
        if released_before is not None:
            query["released_before"] = released_before.isoformat()
        if category is not None:
            query["category"] = category
        if modality is not None:
            query["modality"] = modality
        if cursor is not None:
            query["cursor"] = cursor
        path = f"/api/v1/patients/{quote(safe_record, safe='')}/laboratory-results"
        return parse_snapshot_page(self._request_json(path, query), safe_record)

    def iter_laboratory_snapshot_pages(
        self,
        *,
        record: str,
        released_from: datetime,
        released_before: datetime | None = None,
        category: str | None = None,
        modality: str | None = None,
        page_size: int = DEFAULT_SNAPSHOT_PAGE_SIZE,
    ) -> Iterator[SnapshotPage]:
        """Yield every snapshot page, failing on continuation loops or budget overflow."""
        _validate_snapshot_filters(category, modality)
        visited: set[str] = set()
        cursor: str | None = None
        pages_seen = 0
        while True:
            page = self.fetch_laboratory_snapshot_page(
                record=record,
                released_from=released_from,
                released_before=released_before,
                category=category,
                modality=modality,
                page_size=page_size,
                cursor=cursor,
            )
            pages_seen += 1
            yield page
            if page.next_cursor is None:
                return
            if page.next_cursor in visited:
                raise LabPaginationError("cursor_loop")
            if pages_seen >= self._config.max_pages_per_patient:
                raise LabPaginationError("page_budget_exceeded")
            visited.add(page.next_cursor)
            cursor = page.next_cursor

    def fetch_laboratory_changes_page(
        self,
        *,
        record: str,
        cursor: str | None = None,
        page_size: int = DEFAULT_FEED_PAGE_SIZE,
    ) -> FeedPage:
        """Fetch one validated incremental feed page."""
        safe_record = _require_record(record)
        if not 1 <= page_size <= MAX_FEED_PAGE_SIZE:
            raise LabRequestContractError("invalid_page_size")
        query: dict[str, str] = {"page_size": str(page_size)}
        if cursor is not None:
            query["cursor"] = cursor
        path = f"/api/v1/patients/{quote(safe_record, safe='')}/laboratory-changes"
        return parse_feed_page(self._request_json(path, query), safe_record)

    def iter_laboratory_changes_pages(
        self,
        *,
        record: str,
        cursor: str | None = None,
        page_size: int = DEFAULT_FEED_PAGE_SIZE,
    ) -> Iterator[FeedPage]:
        """Yield feed pages until has_more=false; terminal empty repeat is valid."""
        visited: set[str] = {cursor} if cursor is not None else set()
        current_cursor = cursor
        pages_seen = 0
        while True:
            page = self.fetch_laboratory_changes_page(
                record=record, cursor=current_cursor, page_size=page_size
            )
            pages_seen += 1
            yield page
            if not page.has_more:
                return
            if page.next_cursor is None:
                raise LabSchemaError("missing_next_cursor")
            if page.next_cursor in visited:
                raise LabPaginationError("cursor_loop")
            if pages_seen >= self._config.max_pages_per_patient:
                raise LabPaginationError("page_budget_exceeded")
            visited.add(page.next_cursor)
            current_cursor = page.next_cursor
