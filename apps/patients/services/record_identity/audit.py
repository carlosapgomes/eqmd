"""Read-only retrospective audit of record-number identity (D6).

Compares retained assignments and non-empty current caches against the
shared D2 identity. It only reads: no writes, HTTP, users, events, or
file output happen here. S1 has no invalidation columns, so the
invalidated count is always zero until a later slice adds them.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from uuid import UUID

from apps.patients.models import Patient, PatientRecordNumber
from apps.patients.services.record_identity.expressions import (
    record_identity_key_expression,
    record_kind_expression,
)
from apps.patients.services.record_identity.legacy_integration import (
    is_imported_firebase_reference,
)
from apps.patients.services.record_identity.normalization import (
    KIND_DUPLICATE,
    KIND_HOSPITAL,
    KIND_LEGACY,
    KIND_TEMPORARY,
    KIND_VOIDED,
    parse_record_number,
)


@dataclass(frozen=True)
class CollisionGroup:
    """One identity key claimed by more than one retained row."""

    identity_key: str
    kind: str
    assignment_ids: tuple[UUID, ...]
    patient_ids: tuple[UUID, ...]

    @property
    def distinct_patient_count(self) -> int:
        """Number of different owners in this group."""
        return len(self.patient_ids)

    @property
    def is_same_patient(self) -> bool:
        """True when every row belongs to a single patient."""
        return len(self.patient_ids) == 1


@dataclass(frozen=True)
class FindingRow:
    """One row involved in a detailed finding (ids and raw value)."""

    assignment_id: UUID
    patient_id: UUID
    record_number: str
    kind: str
    identity_key: str


@dataclass(frozen=True)
class CacheInconsistency:
    """One patient whose non-empty cache disagrees with current rows."""

    patient_id: UUID
    reason: str
    patient_name: str = ""


@dataclass
class AuditReport:
    """Aggregate audit result; detail fields stay empty in aggregate mode."""

    total_assignments: int = 0
    collision_groups: list[CollisionGroup] = field(default_factory=list)
    all_zero_rows: list[FindingRow] = field(default_factory=list)
    unexpected_rows: list[FindingRow] = field(default_factory=list)
    cache_inconsistencies: list[CacheInconsistency] = field(default_factory=list)
    temporary_count: int = 0
    duplicate_count: int = 0
    voided_count: int = 0
    invalidated_count: int = 0
    hospital_count: int = 0
    legacy_count: int = 0
    legacy_integration_count: int = 0
    legacy_separator_count: int = 0

    @property
    def has_actionable_findings(self) -> bool:
        """True when collisions, unexpected formats, or cache drift exist."""
        return bool(
            self.collision_groups
            or self.all_zero_rows
            or self.unexpected_rows
            or self.cache_inconsistencies
        )

    @property
    def different_owner_group_count(self) -> int:
        """Collision groups with more than one distinct patient owner."""
        return sum(1 for group in self.collision_groups if not group.is_same_patient)

    @property
    def same_patient_group_count(self) -> int:
        """Collision groups where all rows share one patient."""
        return sum(1 for group in self.collision_groups if group.is_same_patient)

    @property
    def involved_rows(self) -> int:
        """Rows participating in any collision group."""
        return sum(len(group.assignment_ids) for group in self.collision_groups)

    @property
    def orphan_cache_count(self) -> int:
        """Non-empty caches with no current assignment at all."""
        return sum(
            1 for item in self.cache_inconsistencies if item.reason == "missing_current"
        )

    @property
    def divergent_cache_count(self) -> int:
        """Non-empty caches whose current assignment has another identity."""
        return sum(
            1 for item in self.cache_inconsistencies if item.reason == "divergent_cache"
        )

    @property
    def multiple_current_count(self) -> int:
        """Patients with more than one current assignment."""
        return sum(
            1 for item in self.cache_inconsistencies if item.reason == "multiple_current"
        )

    @property
    def all_zero_count(self) -> int:
        """Non-invalidated hospital rows consisting only of zeros."""
        return len(self.all_zero_rows)

    @property
    def unexpected_format_count(self) -> int:
        """Non-voided legacy rows that are not hospital numbers."""
        return len(self.unexpected_rows)

    @property
    def cache_inconsistency_count(self) -> int:
        """Total non-empty caches inconsistent with current assignments."""
        return len(self.cache_inconsistencies)


def _assignment_rows() -> list[dict]:
    """All retained rows annotated with the shared SQL identity and kind."""
    return list(
        PatientRecordNumber.objects.annotate(
            audit_identity=record_identity_key_expression(),
            audit_kind=record_kind_expression(),
        )
        .order_by("id")
        .values(
            "id",
            "patient_id",
            "record_number",
            "is_current",
            "change_reason",
            "invalidated_at",
            "audit_identity",
            "audit_kind",
        )
    )


def _collision_groups(rows: list[dict]) -> list[CollisionGroup]:
    """Group non-voided rows by SQL identity where at least two rows share it."""
    by_identity: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        if row["audit_kind"] != KIND_VOIDED and row["invalidated_at"] is None:
            by_identity[row["audit_identity"]].append(row)
    groups = []
    for identity, members in sorted(by_identity.items()):
        if len(members) > 1:
            groups.append(
                CollisionGroup(
                    identity_key=identity,
                    kind=members[0]["audit_kind"],
                    assignment_ids=tuple(member["id"] for member in members),
                    patient_ids=tuple(
                        sorted({member["patient_id"] for member in members})
                    ),
                )
            )
    return groups


def _cache_inconsistencies(
    rows: list[dict], *, include_names: bool
) -> list[CacheInconsistency]:
    """Check every non-empty current cache against its current assignments."""
    current_by_patient: dict[UUID, list[dict]] = defaultdict(list)
    for row in rows:
        if row["is_current"] and row["invalidated_at"] is None:
            current_by_patient[row["patient_id"]].append(row)
    findings = []
    patients = (
        Patient.all_objects.exclude(current_record_number="")
        .order_by("id")
        .values("id", "name", "current_record_number")
    )
    for patient in patients:
        currents = current_by_patient.get(patient["id"], [])
        name = patient["name"] if include_names else ""
        if len(currents) > 1:
            findings.append(
                CacheInconsistency(patient["id"], "multiple_current", name)
            )
        elif not currents:
            findings.append(
                CacheInconsistency(patient["id"], "missing_current", name)
            )
        elif currents[0]["audit_identity"] != parse_record_number(
            patient["current_record_number"]
        ).identity_key:
            findings.append(
                CacheInconsistency(patient["id"], "divergent_cache", name)
            )
    return findings


def build_audit_report(*, include_names: bool = False) -> AuditReport:
    """Audit retained assignments and caches; reads only, never writes."""
    rows = _assignment_rows()
    report = AuditReport(total_assignments=len(rows))
    report.collision_groups = _collision_groups(rows)
    report.cache_inconsistencies = _cache_inconsistencies(
        rows, include_names=include_names
    )
    for row in rows:
        parsed = parse_record_number(row["record_number"])
        finding = FindingRow(
            assignment_id=row["id"],
            patient_id=row["patient_id"],
            record_number=row["record_number"],
            kind=row["audit_kind"],
            identity_key=row["audit_identity"],
        )
        if row["invalidated_at"] is not None:
            report.invalidated_count += 1
            continue
        if row["audit_kind"] == KIND_TEMPORARY:
            report.temporary_count += 1
        elif row["audit_kind"] == KIND_DUPLICATE:
            report.duplicate_count += 1
        elif row["audit_kind"] == KIND_VOIDED:
            report.voided_count += 1
        elif row["audit_kind"] == KIND_HOSPITAL:
            report.hospital_count += 1
            if parsed.is_all_zero:
                report.all_zero_rows.append(finding)
            if parsed.has_separator:
                report.legacy_separator_count += 1
        elif row["audit_kind"] == KIND_LEGACY:
            report.legacy_count += 1
            if is_imported_firebase_reference(
                row["record_number"], is_current=row["is_current"],
                change_reason=row["change_reason"],
            ):
                report.legacy_integration_count += 1
            else:
                report.unexpected_rows.append(finding)
    return report


def format_audit_report(
    report: AuditReport, *, show_records: bool = False, show_patients: bool = False
) -> str:
    """Render the report; aggregates by default, detail only on request."""
    lines = [
        "Patient record-number audit (read-only)",
        f"assignments audited: {report.total_assignments}",
        (
            "collision groups: "
            f"{len(report.collision_groups)} "
            f"({report.different_owner_group_count} different owners, "
            f"{report.same_patient_group_count} same patient, "
            f"{report.involved_rows} row(s))"
        ),
        f"all-zero legacy numbers: {len(report.all_zero_rows)}",
        f"unexpected legacy formats: {len(report.unexpected_rows)}",
        (
            f"current cache inconsistencies: {report.cache_inconsistency_count} "
            f"({report.orphan_cache_count} missing current, "
            f"{report.divergent_cache_count} divergent, "
            f"{report.multiple_current_count} multiple current)"
        ),
        f"legacy separator rows (informational): {report.legacy_separator_count}",
        f"legacy integration references (informational): {report.legacy_integration_count}",
        (
            f"counts: temporary={report.temporary_count} "
            f"duplicate={report.duplicate_count} voided={report.voided_count} "
            f"invalidated={report.invalidated_count} "
            f"hospital={report.hospital_count} legacy={report.legacy_count}"
        ),
        "actionable findings: "
        + ("yes" if report.has_actionable_findings else "none"),
    ]
    if show_records or show_patients:
        lines.extend(_detail_lines(report, show_patients=show_patients))
    return "\n".join(lines)


def _detail_lines(report: AuditReport, *, show_patients: bool) -> list[str]:
    """Private detail lines: records/ids, plus names only when requested."""
    lines = []
    for group in report.collision_groups:
        assignments = ", ".join(str(value) for value in group.assignment_ids)
        patients = ", ".join(str(value) for value in group.patient_ids)
        line = (
            f"collision {group.identity_key} kind={group.kind} "
            f"assignments=[{assignments}] patients=[{patients}]"
        )
        if show_patients:
            names = Patient.all_objects.filter(pk__in=group.patient_ids).order_by("pk")
            line = "{} nomes=[{}]".format(
                line, ", ".join(repr(name) for name in names.values_list("name", flat=True))
            )
        lines.append(line)
    for finding in (*report.all_zero_rows, *report.unexpected_rows):
        line = (
            f"finding {finding.kind} {finding.record_number!r} "
            f"assignment={finding.assignment_id} patient={finding.patient_id}"
        )
        if show_patients:
            name = (
                Patient.all_objects.filter(pk=finding.patient_id)
                .values_list("name", flat=True)
                .first()
            )
            line = f"{line} nome={name!r}"
        lines.append(line)
    for item in report.cache_inconsistencies:
        line = f"cache {item.reason} patient={item.patient_id}"
        if show_patients and item.patient_name:
            line = f"{line} nome={item.patient_name!r}"
        lines.append(line)
    return lines
