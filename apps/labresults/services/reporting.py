"""Sanitized reporting and structured logging for laboratory sync (D8, R5)."""

import logging
from collections import Counter
from dataclasses import dataclass, field
from uuid import UUID

logger = logging.getLogger("apps.labresults")


@dataclass(frozen=True)
class PatientDiagnostic:
    """Per-patient status using only local UUID and structured reason code."""

    patient_id: UUID
    status: str
    reason_code: str


@dataclass
class SyncRunReport:
    """Aggregate counts and sanitized reasons; contains zero PHI or secrets."""

    status: str
    dry_run: bool
    selected: int = 0
    queried: int = 0
    created_releases: int = 0
    updated_releases: int = 0
    created_items: int = 0
    updated_items: int = 0
    skipped: int = 0
    failed: int = 0
    abort_reason: str | None = None
    reasons: Counter[str] = field(default_factory=Counter)
    patient_diagnostics: list[PatientDiagnostic] = field(default_factory=list)

    @property
    def exit_ok(self) -> bool:
        return self.status in ("completed", "disabled", "already_running")


def format_reasons(reasons: Counter[str]) -> str:
    """Format sorted reason counts without sensitive payloads."""
    if not reasons:
        return "none"
    return ",".join(f"{code}:{reasons[code]}" for code in sorted(reasons))


def format_summary_line(report: SyncRunReport) -> str:
    """Build single-line sanitized summary suitable for console and logs."""
    parts = [
        f"status={report.status}",
        f"dry_run={report.dry_run}",
        f"selected={report.selected}",
        f"queried={report.queried}",
        f"created_releases={report.created_releases}",
        f"updated_releases={report.updated_releases}",
        f"created_items={report.created_items}",
        f"updated_items={report.updated_items}",
        f"skipped={report.skipped}",
        f"failed={report.failed}",
        f"reasons={format_reasons(report.reasons)}",
    ]
    if report.abort_reason:
        parts.append(f"abort_reason={report.abort_reason}")
    return " ".join(parts)


def format_console_lines(
    report: SyncRunReport, *, include_patient_diagnostics: bool
) -> list[str]:
    """Build sanitized console output lines; UUIDs only when --patient was passed."""
    lines = [format_summary_line(report)]
    if include_patient_diagnostics:
        for diag in report.patient_diagnostics:
            lines.append(
                f"patient={diag.patient_id} status={diag.status} "
                f"reason={diag.reason_code}"
            )
    return lines


def log_sync_report(report: SyncRunReport) -> None:
    """Emit aggregate sanitized report to logger (never includes patient UUIDs)."""
    message = f"sync_lab_results {format_summary_line(report)}"
    if report.exit_ok:
        logger.info(message)
    else:
        logger.warning(message)
