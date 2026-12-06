"""PostgreSQL expressions mirroring normalization.py under D2.

The trimmed value uses BTRIM with the exact five D2 characters (never a
bare TRIM), hospital candidates use TRANSLATE with only the sync-accepted
separators, and prefix/void recognition is case-insensitive via LOWER.
Never extract digits from internal or voided values. Prefixes use the
immutable ``||`` text operator because PostgreSQL marks ``concat`` as
stable and refuses stable functions in index expressions.
"""

from django.db.models import BooleanField, Case, CharField, Func, Value, When
from django.db.models.expressions import Expression

from apps.patients.services.record_identity.normalization import (
    DUPLICATE_PREFIX,
    HOSPITAL_SEPARATORS,
    KIND_DUPLICATE,
    KIND_HOSPITAL,
    KIND_LEGACY,
    KIND_TEMPORARY,
    KIND_VOIDED,
    TEMPORARY_PREFIX,
    TRIM_CHARS,
    VOID_MARKER,
)

HOSPITAL_PATTERN = r"^[0-9]{1,50}$"
FIELD = "record_number"


def _trimmed() -> Func:
    """BTRIM the raw field with exactly the D2 whitespace set."""
    return Func(FIELD, Value(TRIM_CHARS), function="BTRIM", output_field=CharField())


def _lowered_trimmed() -> Func:
    """LOWER of the D2-trimmed field."""
    return Func(_trimmed(), function="LOWER", output_field=CharField())


def _hospital_candidate() -> Func:
    """Raw value with only the sync-accepted separators removed."""
    return Func(
        FIELD,
        Value(HOSPITAL_SEPARATORS),
        Value(""),
        function="TRANSLATE",
        output_field=CharField(),
    )


def _hospital_digits_without_zeros() -> Func:
    """Hospital candidate with leading zeros removed (may be empty)."""
    return Func(
        _hospital_candidate(),
        Value("^0+"),
        Value(""),
        function="REGEXP_REPLACE",
        output_field=CharField(),
    )


def _is_hospital() -> Func:
    """True when the candidate is 1..50 ASCII digits."""
    return Func(
        _hospital_candidate(),
        Value(HOSPITAL_PATTERN),
        function="REGEXP_LIKE",
        output_field=BooleanField(),
    )


def _contains_void_marker() -> Func:
    """True when the lowered trimmed value contains the void marker."""
    return Func(
        _lowered_trimmed(),
        Value(VOID_MARKER),
        function="REGEXP_LIKE",
        output_field=BooleanField(),
    )


def _starts_with(prefix: str) -> Func:
    """True when the lowered trimmed value starts with ``prefix``."""
    return Func(
        _lowered_trimmed(),
        Value(prefix),
        function="STARTS_WITH",
        output_field=BooleanField(),
    )


def record_kind_expression() -> Expression:
    """SQL namespace kind: voided, temporary, duplicate, hospital, legacy."""
    return Case(
        When(_contains_void_marker(), then=Value(KIND_VOIDED)),
        When(_starts_with(TEMPORARY_PREFIX.lower()), then=Value(KIND_TEMPORARY)),
        When(_starts_with(DUPLICATE_PREFIX.lower()), then=Value(KIND_DUPLICATE)),
        When(_is_hospital(), then=Value(KIND_HOSPITAL)),
        default=Value(KIND_LEGACY),
        output_field=CharField(),
    )


def record_remote_record_expression() -> Expression:
    """Hospital digits with zeros preserved; NULL for other kinds."""
    return Case(
        When(_is_hospital(), then=_hospital_candidate()),
        default=Value(None),
        output_field=CharField(),
    )


def _hospital_identity_digits() -> Func:
    """Stripped hospital digits, with the all-zero fallback ``0``."""
    return Func(
        Func(_hospital_digits_without_zeros(), Value(""), function="NULLIF"),
        Value("0"),
        function="COALESCE",
        output_field=CharField(),
    )


def _text_prefix(prefix: str, expression: Expression) -> Func:
    """Concatenate ``prefix`` with ``expression`` using immutable ``||``."""
    return Func(
        Value(prefix),
        expression,
        function="",
        template="(%(expressions)s)",
        arg_joiner=" || ",
        output_field=CharField(),
    )


def record_identity_key_expression() -> Expression:
    """SQL identity key, mirroring parse_record_number exactly."""
    lowered = _lowered_trimmed()
    return Case(
        When(
            _contains_void_marker(),
            then=_text_prefix("voided:", lowered),
        ),
        When(
            _starts_with(TEMPORARY_PREFIX.lower()),
            then=_text_prefix("temporary:", lowered),
        ),
        When(
            _starts_with(DUPLICATE_PREFIX.lower()),
            then=_text_prefix("duplicate:", lowered),
        ),
        When(
            _is_hospital(),
            then=_text_prefix("hospital:", _hospital_identity_digits()),
        ),
        default=_text_prefix("legacy:", lowered),
        output_field=CharField(),
    )
