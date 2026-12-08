"""R5 tests: privacy, selection boundaries, CLI flags, and bounded retries/pages."""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from io import StringIO
from typing import Any
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings

from apps.accounts.models import EqmdCustomUser
from apps.labresults.contracts import LabTransientError
from apps.labresults.models import LaboratoryRelease
from apps.labresults.tests.helpers import (
    FakeHttpTransport,
    json_response,
    make_admitted_patient,
    make_revision_payload,
    make_snapshot_payload,
    make_user,
)
from apps.patients.models import Patient

B0 = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)


def _sync_settings(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "LAB_RESULTS_SYNC_ENABLED": True,
        "HGPROXY_BASE_URL": "https://hgproxy-secret-host.internal",
        "HGPROXY_API_KEY": "super-secret-api-key-999",
        "HGPROXY_ALLOW_HTTP": False,
        "LAB_RESULTS_HTTP_TIMEOUT_SECONDS": 5.0,
        "LAB_RESULTS_HTTP_ATTEMPTS": 2,
        "LAB_RESULTS_MAX_PAGES_PER_PATIENT": 2,
    }
    base.update(overrides)
    return base


class _ListLogHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(self.format(record))


class CommandPrivacyAndBoundsTests(TestCase):
    doctor: EqmdCustomUser

    def setUp(self) -> None:
        super().setUp()
        self.doctor = make_user("privacy-doctor")

    def test_logs_and_summary_never_leak_phi_secrets_urls_or_cursors(self) -> None:
        patient, _ = make_admitted_patient(
            self.doctor,
            name="Maria Sigilosa Teste",
            record_number="00987654",
            admission_datetime=B0,
        )
        r_at = B0 + timedelta(hours=2)
        snap = make_snapshot_payload(
            record="987654",
            results=[
                make_revision_payload(
                    record="987654",
                    exam_name="ExameConfidencialXYZ",
                    value_text="Reagente 99.9",
                    released_at=r_at,
                )
            ],
            changes_cursor="opaque-signed-cursor-token-xyz",
        )
        handler = _ListLogHandler()
        sync_logger = logging.getLogger("apps.labresults")
        old_level = sync_logger.level
        sync_logger.setLevel(logging.INFO)
        sync_logger.addHandler(handler)
        out = StringIO()
        err = StringIO()
        try:
            with (
                override_settings(**_sync_settings()),
                patch(
                    "apps.labresults.services.http_transport.UrllibTransport.get",
                    return_value=json_response(snap),
                ),
            ):
                call_command("sync_lab_results", stdout=out, stderr=err)
        finally:
            sync_logger.removeHandler(handler)
            sync_logger.setLevel(old_level)

        combined_logs = "\n".join(handler.messages)
        combined_all = out.getvalue() + "\n" + err.getvalue() + "\n" + combined_logs
        for forbidden in (
            "Maria Sigilosa",
            "00987654",
            "987654",
            "ExameConfidencialXYZ",
            "Reagente 99.9",
            "super-secret-api-key-999",
            "hgproxy-secret-host.internal",
            "opaque-signed-cursor-token-xyz",
            "/laboratory-results",
        ):
            self.assertNotIn(forbidden, combined_all)
        self.assertNotIn(str(patient.pk), combined_logs)
        self.assertNotIn(str(patient.pk), out.getvalue())

    def test_patient_option_rejects_non_inpatient_and_limits_uuid_to_console(
        self,
    ) -> None:
        outpatient, _ = make_admitted_patient(
            self.doctor,
            name="Paciente Ambulatorial",
            record_number="008811",
            admission_datetime=B0,
            status=Patient.Status.OUTPATIENT,
        )
        handler = _ListLogHandler()
        sync_logger = logging.getLogger("apps.labresults")
        old_level = sync_logger.level
        sync_logger.setLevel(logging.INFO)
        sync_logger.addHandler(handler)
        out = StringIO()
        try:
            with (
                override_settings(**_sync_settings()),
                patch(
                    "apps.labresults.services.http_transport.UrllibTransport.get",
                    side_effect=AssertionError("must not query non-inpatient"),
                ),
            ):
                call_command(
                    "sync_lab_results",
                    "--patient",
                    str(outpatient.pk),
                    stdout=out,
                )
        finally:
            sync_logger.removeHandler(handler)
            sync_logger.setLevel(old_level)

        self.assertEqual(LaboratoryRelease.objects.count(), 0)
        self.assertIn(str(outpatient.pk), out.getvalue())
        self.assertIn("not_inpatient", out.getvalue())
        self.assertNotIn(str(outpatient.pk), "\n".join(handler.messages))

    def test_patient_option_rejects_invalid_uuid(self) -> None:
        with (
            override_settings(**_sync_settings()),
            self.assertRaises(CommandError),
        ):
            call_command("sync_lab_results", "--patient", "not-a-uuid")

    def test_forbidden_cli_flags_do_not_exist(self) -> None:
        for flag in ("--user", "--force", "--reset-cursor"):
            with self.assertRaises(CommandError):
                call_command("sync_lab_results", flag)

    def test_retries_and_page_budget_are_bounded_without_leaking_url(self) -> None:
        make_admitted_patient(
            self.doctor, record_number="008822", admission_datetime=B0
        )
        calls = {"n": 0}

        def timeout_responder(*_: Any, **__: Any) -> Any:
            calls["n"] += 1
            raise LabTransientError("timeout")

        out = StringIO()
        err = StringIO()
        with (
            override_settings(**_sync_settings(LAB_RESULTS_HTTP_ATTEMPTS=2)),
            patch(
                "apps.labresults.services.http_transport.UrllibTransport.get",
                side_effect=timeout_responder,
            ),
            patch("apps.labresults.services.client.time.sleep"),
            self.assertRaises(CommandError),
        ):
            call_command("sync_lab_results", stdout=out, stderr=err)

        self.assertEqual(calls["n"], 2)
        self.assertNotIn("hgproxy-secret-host", out.getvalue() + err.getvalue())

        make_admitted_patient(
            self.doctor, record_number="008823", admission_datetime=B0
        )
        page_transport = FakeHttpTransport(
            lambda *_: json_response(
                make_snapshot_payload(
                    record="8823",
                    results=[],
                    next_cursor=f"next-{uuid.uuid4()}",
                    changes_cursor=None,
                )
            )
        )
        with (
            override_settings(**_sync_settings(LAB_RESULTS_MAX_PAGES_PER_PATIENT=2)),
            patch(
                "apps.labresults.services.http_transport.UrllibTransport.get",
                side_effect=page_transport.get,
            ),
            self.assertRaises(CommandError),
        ):
            call_command(
                "sync_lab_results",
                "--patient",
                str(Patient.objects.get(current_record_number="008823").pk),
                stdout=StringIO(),
            )
        self.assertEqual(len(page_transport.calls), 2)

    def test_disabled_returns_zero_without_http_or_writes(self) -> None:
        make_admitted_patient(
            self.doctor, record_number="008824", admission_datetime=B0
        )
        out = StringIO()
        with (
            override_settings(LAB_RESULTS_SYNC_ENABLED=False),
            patch(
                "apps.labresults.services.http_transport.UrllibTransport.get",
                side_effect=AssertionError("must not issue HTTP requests"),
            ),
        ):
            call_command("sync_lab_results", stdout=out)
        self.assertIn("disabled", out.getvalue())
        self.assertFalse(
            get_user_model().objects.filter(username="system-laboratory").exists()
        )

    def test_unexpected_error_logs_exception_type_only_and_stops_batch(self) -> None:
        make_admitted_patient(
            self.doctor, record_number="008825", admission_datetime=B0
        )
        make_admitted_patient(
            self.doctor, record_number="008826", admission_datetime=B0
        )
        handler = _ListLogHandler()
        sync_logger = logging.getLogger("apps.labresults")
        old_level = sync_logger.level
        sync_logger.setLevel(logging.INFO)
        sync_logger.addHandler(handler)
        out = StringIO()
        err = StringIO()
        transport = FakeHttpTransport(
            lambda *_: json_response(
                make_snapshot_payload(
                    record="8826", results=[], changes_cursor="c-ok"
                )
            )
        )

        def boom(*_: Any, **__: Any) -> Any:
            raise ValueError("secret-phi-message")

        try:
            with (
                override_settings(**_sync_settings()),
                patch(
                    "apps.labresults.services.http_transport.UrllibTransport.get",
                    side_effect=transport.get,
                ),
                patch(
                    "apps.labresults.services.runner.bootstrap_patient_context",
                    side_effect=boom,
                ),
                self.assertRaises(CommandError),
            ):
                call_command("sync_lab_results", stdout=out, stderr=err)
        finally:
            sync_logger.removeHandler(handler)
            sync_logger.setLevel(old_level)

        combined_logs = "\n".join(handler.messages)
        self.assertIn("status=aborted", out.getvalue())
        self.assertIn("abort_reason=unexpected_error", out.getvalue())
        self.assertIn("unexpected_error type=ValueError", combined_logs)
        self.assertNotIn(
            "secret-phi-message", combined_logs + out.getvalue() + err.getvalue()
        )
        self.assertEqual(len(transport.calls), 0)
