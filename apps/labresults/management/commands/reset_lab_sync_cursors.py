"""Explicit one-shot cursor reset command for pol-v1 cutover (D6, R6)."""

from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from apps.labresults.models import LaboratorySyncState
from apps.labresults.services.locking import IntegrationAdvisoryLock


def _parse_patient_uuid(raw: str | None) -> UUID | None:
    if raw is None:
        return None
    try:
        return UUID(raw)
    except ValueError as exc:
        raise CommandError("Invalid --patient UUID.") from exc


@transaction.atomic
def _reset_sync_states(*, patient_id: UUID | None) -> int:
    queryset = LaboratorySyncState.objects.select_for_update()
    if patient_id is not None:
        queryset = queryset.filter(patient_id=patient_id)
    return queryset.update(
        phase=LaboratorySyncState.Phase.BOOTSTRAP,
        changes_cursor=None,
        generation=F("generation") + 1,
        last_attempt_at=timezone.now(),
        last_attempt_status="cutover_reset",
        last_error_code="",
    )


class Command(BaseCommand):
    help = (
        "Reset durable laboratory sync cursors to bootstrap phase for pol-v1 cutover "
        "without deleting clinical rows."
    )

    def create_parser(
        self, prog_name: str, subcommand: str, **kwargs: Any
    ) -> CommandParser:
        kwargs.setdefault("allow_abbrev", False)
        return super().create_parser(prog_name, subcommand, **kwargs)

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--confirm",
            action="store_true",
            help="Explicit confirmation required to mutate LaboratorySyncState rows.",
        )
        parser.add_argument(
            "--patient",
            type=str,
            default=None,
            help="Restrict cursor reset to one local patient UUID.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        if not bool(options.get("confirm", False)):
            raise CommandError(
                "Confirmation required: pass --confirm to reset laboratory sync cursors."
            )
        patient_id = _parse_patient_uuid(options.get("patient"))
        if patient_id is None:
            with IntegrationAdvisoryLock() as lock:
                if not lock.acquired:
                    raise CommandError(
                        "Cannot reset global cursors while another laboratory sync is running."
                    )
                updated = _reset_sync_states(patient_id=None)
        else:
            updated = _reset_sync_states(patient_id=patient_id)
        self.stdout.write(f"reset_lab_sync_cursors status=ok updated={updated}")
