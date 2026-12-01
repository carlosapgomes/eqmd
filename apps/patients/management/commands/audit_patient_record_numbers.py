"""Read-only retrospective audit command (D6).

Prints aggregate counts by default. Record detail requires
--show-records; patient names require --show-patients. It never
writes, calls HTTP, creates files, or repairs findings. Exit status
is 1 when actionable findings exist and 0 when the audit is clean.
"""

from django.core.management.base import BaseCommand
from django.db import connection, transaction

from apps.patients.services.record_identity.audit import (
    build_audit_report,
    format_audit_report,
)


class Command(BaseCommand):
    help = (
        "Read-only audit of patient record-number identity: canonical "
        "collisions, unexpected legacy formats, and inconsistent current "
        "caches. Aggregate output by default; exit 1 on actionable findings."
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--show-records",
            action="store_true",
            help="Print private detail: record values and identifiers",
        )
        parser.add_argument(
            "--show-patients",
            action="store_true",
            help="Private option implying detail: also print patient names",
        )

    def handle(self, *args, **options) -> None:
        show_records = bool(options["show_records"])
        show_patients = bool(options["show_patients"])
        with transaction.atomic():
            # One consistent read-only snapshot for every read below,
            # including the private detail/name queries in formatting.
            # SET TRANSACTION must run before the first query in the
            # transaction, so it precedes build_audit_report().
            if connection.vendor == "postgresql":
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
                    )
            report = build_audit_report(include_names=show_patients)
            self.stdout.write(
                format_audit_report(
                    report,
                    show_records=show_records,
                    show_patients=show_patients,
                )
            )
        if report.has_actionable_findings:
            raise SystemExit(1)
