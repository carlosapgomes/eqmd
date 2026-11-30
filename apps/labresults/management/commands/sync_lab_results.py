"""Periodic hgproxy laboratory synchronization management command (D8)."""

from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.labresults.services.reporting import format_console_lines
from apps.labresults.services.runner import run_laboratory_sync


def _parse_patient_uuid(raw: str | None) -> UUID | None:
    if raw is None:
        return None
    try:
        return UUID(raw)
    except ValueError as exc:
        raise CommandError("Invalid --patient UUID.") from exc


class Command(BaseCommand):
    help = "Synchronize laboratory results from hgproxy for local inpatients."

    def create_parser(
        self, prog_name: str, subcommand: str, **kwargs: Any
    ) -> CommandParser:
        kwargs.setdefault("allow_abbrev", False)
        return super().create_parser(prog_name, subcommand, **kwargs)

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Simulate synchronization without persisting changes or actor.",
        )
        parser.add_argument(
            "--patient",
            type=str,
            default=None,
            help="Restrict execution and console diagnostic to one local patient UUID.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        patient_id = _parse_patient_uuid(options.get("patient"))
        dry_run = bool(options.get("dry_run", False))
        report = run_laboratory_sync(dry_run=dry_run, patient_id=patient_id)
        for line in format_console_lines(
            report, include_patient_diagnostics=patient_id is not None
        ):
            self.stdout.write(line)
        if not report.exit_ok:
            raise CommandError(
                f"sync_lab_results finished with status={report.status} "
                f"failed={report.failed}"
            )
