"""D2 record-number parsing shared by Python callers and the audit.

Prefix and void-marker recognition happens on the D2-trimmed value,
case-insensitively, before any digit extraction. Hospital candidates are
derived from the raw value by removing only the separators the sync
already accepts, so CR/LF are never numeric separators.
"""

from dataclasses import dataclass

# D2 item 1: exactly space, tab, CR, LF, NBSP -- never an unrestricted strip.
TRIM_CHARS = " \t\r\n\u00a0"
# D2 item 2: separators already accepted by the sync (selection.py).
HOSPITAL_SEPARATORS = " .-/\t\u00a0"
TEMPORARY_PREFIX = "TMP-"
DUPLICATE_PREFIX = "DUP-"
VOID_MARKER = "::voided::"
MAX_HOSPITAL_DIGITS = 50

KIND_HOSPITAL = "hospital"
KIND_TEMPORARY = "temporary"
KIND_DUPLICATE = "duplicate"
KIND_VOIDED = "voided"
KIND_LEGACY = "legacy"


@dataclass(frozen=True)
class ParsedRecordNumber:
    """One raw record number classified under D2 (raw value is preserved)."""

    kind: str
    identity_key: str
    remote_record: str | None
    trimmed: str
    is_all_zero: bool = False
    has_separator: bool = False
    transport_record: str | None = None

    @property
    def has_slash(self) -> bool:
        """True when the raw value carries a legacy slash."""
        return "/" in self.trimmed


def trim_record_identity_whitespace(value: str) -> str:
    """Remove only the five D2 external whitespace characters."""
    return value.strip(TRIM_CHARS)


def _hospital_candidate(raw: str) -> str:
    """Remove only the sync-accepted separators from the raw value."""
    return "".join(char for char in raw if char not in HOSPITAL_SEPARATORS)


def _is_hospital_candidate(candidate: str) -> bool:
    """True for 1..50 ASCII digits (CR/LF therefore stay legacy)."""
    return (
        1 <= len(candidate) <= MAX_HOSPITAL_DIGITS
        and candidate.isascii()
        and candidate.isdigit()
    )


def parse_record_number(raw: str) -> ParsedRecordNumber:
    """Classify ``raw`` and derive its identity key and remote record."""
    trimmed = trim_record_identity_whitespace(raw)
    lowered = trimmed.lower()
    if VOID_MARKER in lowered:
        return ParsedRecordNumber(KIND_VOIDED, f"voided:{lowered}", None, trimmed)
    if lowered.startswith(TEMPORARY_PREFIX.lower()):
        return ParsedRecordNumber(
            KIND_TEMPORARY, f"temporary:{lowered}", None, trimmed
        )
    if lowered.startswith(DUPLICATE_PREFIX.lower()):
        return ParsedRecordNumber(
            KIND_DUPLICATE, f"duplicate:{lowered}", None, trimmed
        )
    candidate = _hospital_candidate(raw)
    if _is_hospital_candidate(candidate):
        stripped = candidate.lstrip("0")
        return ParsedRecordNumber(
            kind=KIND_HOSPITAL,
            identity_key=f"hospital:{stripped or '0'}",
            remote_record=candidate,
            trimmed=trimmed,
            is_all_zero=not stripped,
            has_separator=any(char in raw for char in HOSPITAL_SEPARATORS),
            transport_record=stripped or None,
        )
    return ParsedRecordNumber(KIND_LEGACY, f"legacy:{lowered}", None, trimmed)


def record_identity_key(raw: str) -> str:
    """Canonical reservation key for ``raw`` under D2."""
    return parse_record_number(raw).identity_key


def record_remote_record(raw: str) -> str | None:
    """Digits to send remotely (zeros preserved); None for non-hospital."""
    return parse_record_number(raw).remote_record


def record_number_kind(raw: str) -> str:
    """Namespace kind for ``raw`` under D2."""
    return parse_record_number(raw).kind
