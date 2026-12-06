"""S4: canonical partial unique reservation, preflight, and safe locks.

Replaces the S3 textual reservation (``Lower(Trim(record_number))``) with
the shared D2 identity key (legacy separators and leading zeros ignored,
internal namespaces distinct). The preflight is read-only, aborts with
aggregate counts only, and runs in the same atomic migration transaction
as the index swap. Both tables are locked ``ACCESS EXCLUSIVE`` in the
fixed order patient then patientrecordnumber before any preflight query,
so writers cannot intervene and no ``SHARE`` lock is promoted during DDL.
A finite ``lock_timeout`` makes contention abort the whole migration
without partial schema changes.

The identity expression is serialized here on purpose: historical
migrations must keep their original semantics even if runtime parsing
changes later.
"""

from typing import ClassVar

from django.db import migrations, models
from django.db.models import (
    BooleanField,
    Case,
    CharField,
    Count,
    Func,
    Q,
    Sum,
    Value,
    When,
)

CONSTRAINT_NAME = "unique_patient_record_number_lifetime"
LOCK_TIMEOUT = "5s"
LOCK_STATEMENT = (
    'LOCK TABLE "patients_patient", "patients_patientrecordnumber" '
    "IN ACCESS EXCLUSIVE MODE"
)

TRIM_CHARS = " \t\r\n\u00a0"
HOSPITAL_SEPARATORS = " .-/\t\u00a0"
TEMPORARY_PREFIX = "TMP-"
DUPLICATE_PREFIX = "DUP-"
VOID_MARKER = "::voided::"
HOSPITAL_PATTERN = r"^[0-9]{1,50}$"


def _trimmed(field: str) -> Func:
    """BTRIM the field with exactly the five D2 whitespace characters."""
    return Func(field, Value(TRIM_CHARS), function="BTRIM", output_field=CharField())


def _lowered_trimmed(field: str) -> Func:
    """LOWER of the D2-trimmed field."""
    return Func(_trimmed(field), function="LOWER", output_field=CharField())


def _hospital_candidate(field: str) -> Func:
    """Raw value with only the sync-accepted separators removed."""
    return Func(
        field,
        Value(HOSPITAL_SEPARATORS),
        Value(""),
        function="TRANSLATE",
        output_field=CharField(),
    )


def _hospital_identity_digits(field: str) -> Func:
    """Stripped hospital digits, with the all-zero fallback ``0``."""
    without_zeros = Func(
        _hospital_candidate(field),
        Value("^0+"),
        Value(""),
        function="REGEXP_REPLACE",
        output_field=CharField(),
    )
    return Func(
        Func(without_zeros, Value(""), function="NULLIF"),
        Value("0"),
        function="COALESCE",
        output_field=CharField(),
    )


def _is_hospital(field: str) -> Func:
    """True when the candidate is 1..50 ASCII digits."""
    return Func(
        _hospital_candidate(field),
        Value(HOSPITAL_PATTERN),
        function="REGEXP_LIKE",
        output_field=BooleanField(),
    )


def _contains_void_marker(field: str) -> Func:
    """True when the lowered trimmed value contains the void marker."""
    return Func(
        _lowered_trimmed(field),
        Value(VOID_MARKER),
        function="REGEXP_LIKE",
        output_field=BooleanField(),
    )


def _starts_with(field: str, prefix: str) -> Func:
    """True when the lowered trimmed value starts with ``prefix``."""
    return Func(
        _lowered_trimmed(field),
        Value(prefix),
        function="STARTS_WITH",
        output_field=BooleanField(),
    )


def _text_prefix(prefix: str, expression: Func) -> Func:
    """Concatenate with the immutable ``||`` text operator (not concat)."""
    return Func(
        Value(prefix),
        expression,
        function="",
        template="(%(expressions)s)",
        arg_joiner=" || ",
        output_field=CharField(),
    )


def identity_key_expression(field: str = "record_number"):
    """Serialized S4 identity key for ``field`` (mirrors normalization.py)."""
    lowered = _lowered_trimmed(field)
    return Case(
        When(_contains_void_marker(field), then=_text_prefix("voided:", lowered)),
        When(
            _starts_with(field, TEMPORARY_PREFIX.lower()),
            then=_text_prefix("temporary:", lowered),
        ),
        When(
            _starts_with(field, DUPLICATE_PREFIX.lower()),
            then=_text_prefix("duplicate:", lowered),
        ),
        When(
            _is_hospital(field),
            then=_text_prefix("hospital:", _hospital_identity_digits(field)),
        ),
        default=_text_prefix("legacy:", lowered),
        output_field=CharField(),
    )


def acquire_activation_locks(schema_editor) -> None:
    """Lock both tables ``ACCESS EXCLUSIVE`` before any preflight query."""
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
        cursor.execute(LOCK_STATEMENT)


def _current_identities(record_model) -> dict[object, list[str]]:
    """Map patient id to the identities of its valid current assignments."""
    rows = (
        record_model.objects.filter(is_current=True, invalidated_at__isnull=True)
        .annotate(identity=identity_key_expression())
        .values("patient_id", "identity")
    )
    identities: dict[object, list[str]] = {}
    for row in rows:
        identities.setdefault(row["patient_id"], []).append(row["identity"])
    return identities


def _cache_inconsistency_counts(apps) -> dict[str, int]:
    """Count non-empty caches with missing, divergent, or multiple rows."""
    patient_model = apps.get_model("patients", "Patient")
    record_model = apps.get_model("patients", "PatientRecordNumber")
    identities = _current_identities(record_model)
    counts = {"missing": 0, "divergent": 0, "multiple": 0}
    caches = (
        patient_model._base_manager.exclude(current_record_number="")
        .annotate(cached_identity=identity_key_expression("current_record_number"))
        .values("pk", "cached_identity")
    )
    for cache in caches:
        current = identities.get(cache["pk"], [])
        if len(current) > 1:
            counts["multiple"] += 1
        elif not current:
            counts["missing"] += 1
        elif current[0] != cache["cached_identity"]:
            counts["divergent"] += 1
    return counts


def preflight_canonical_activation(apps) -> None:
    """Read-only, aggregate abort on collisions or inconsistent caches."""
    record_model = apps.get_model("patients", "PatientRecordNumber")
    collisions = (
        record_model.objects.filter(invalidated_at__isnull=True)
        .annotate(identity=identity_key_expression())
        .values("identity")
        .annotate(row_count=Count("pk"))
        .filter(row_count__gt=1)
    )
    group_count = collisions.count()
    row_total = collisions.aggregate(total=Sum("row_count"))["total"] or 0
    cache_counts = _cache_inconsistency_counts(apps)
    cache_total = sum(cache_counts.values())
    if not group_count and not cache_total:
        return
    raise RuntimeError(
        "Canonical record-number activation refused: "
        f"{group_count} canonical record-number collision group(s) "
        f"involving {row_total} row(s); "
        f"{cache_total} current cache inconsistency(ies) "
        f"({cache_counts['missing']} missing, "
        f"{cache_counts['divergent']} divergent, "
        f"{cache_counts['multiple']} multiple current)."
    )


def activate_canonical_identity_constraint(apps, schema_editor) -> None:
    """Acquire the D7 locks, then run the read-only preflight."""
    acquire_activation_locks(schema_editor)
    preflight_canonical_activation(apps)


class Migration(migrations.Migration):
    """Atomic lock + preflight + index swap; reverse restores the S3 rule."""

    dependencies: ClassVar[list[tuple[str, str]]] = [
        ("patients", "0007_patientrecordnumber_invalidation")
    ]

    operations: ClassVar[list] = [
        migrations.RunPython(
            activate_canonical_identity_constraint,
            migrations.RunPython.noop,
        ),
        migrations.RemoveConstraint(
            model_name="patientrecordnumber",
            name=CONSTRAINT_NAME,
        ),
        migrations.AddConstraint(
            model_name="patientrecordnumber",
            constraint=models.UniqueConstraint(
                identity_key_expression(),
                name=CONSTRAINT_NAME,
                condition=Q(invalidated_at__isnull=True),
            ),
        ),
    ]
