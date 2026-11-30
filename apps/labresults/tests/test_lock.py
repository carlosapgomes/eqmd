"""R3 tests: real PostgreSQL session advisory lock across two connections."""

from datetime import UTC, datetime
from io import StringIO
from typing import Any
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.db import connections
from django.test import TransactionTestCase, override_settings

from apps.accounts.models import EqmdCustomUser
from apps.labresults.contracts import HttpResponse
from apps.labresults.models import LaboratoryRelease
from apps.labresults.services.locking import (
    LAB_RESULTS_ADVISORY_LOCK_KEY,
    IntegrationAdvisoryLock,
    LabLockLostError,
)
from apps.labresults.tests.helpers import make_admitted_patient, make_user

B0 = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)


def _sync_settings() -> dict[str, Any]:
    return {
        "LAB_RESULTS_SYNC_ENABLED": True,
        "HGPROXY_BASE_URL": "https://hgproxy.internal",
        "HGPROXY_API_KEY": "secret-lock-key",
        "HGPROXY_ALLOW_HTTP": False,
        "LAB_RESULTS_HTTP_TIMEOUT_SECONDS": 5.0,
        "LAB_RESULTS_HTTP_ATTEMPTS": 1,
        "LAB_RESULTS_MAX_PAGES_PER_PATIENT": 10,
    }


class AdvisoryLockTests(TransactionTestCase):
    doctor: EqmdCustomUser

    def setUp(self) -> None:
        super().setUp()
        self.doctor = make_user("lock-doctor")

    def test_concurrent_command_returns_already_running_without_io(self) -> None:
        make_admitted_patient(self.doctor, record_number="00501", admission_datetime=B0)
        holder = IntegrationAdvisoryLock(lock_key=LAB_RESULTS_ADVISORY_LOCK_KEY)
        self.assertTrue(holder.acquire())
        try:
            out = StringIO()
            with (
                override_settings(**_sync_settings()),
                patch(
                    "apps.labresults.services.http_transport.UrllibTransport.get",
                    side_effect=AssertionError("must not call hgproxy while locked"),
                ),
            ):
                call_command("sync_lab_results", stdout=out)
            self.assertIn("already_running", out.getvalue())
            self.assertEqual(LaboratoryRelease.objects.count(), 0)
        finally:
            holder.release()

        second = IntegrationAdvisoryLock(lock_key=LAB_RESULTS_ADVISORY_LOCK_KEY)
        self.assertTrue(second.acquire())
        second.release()

    def test_lock_is_released_on_exception_finally(self) -> None:
        holder = IntegrationAdvisoryLock(lock_key=LAB_RESULTS_ADVISORY_LOCK_KEY)
        with self.assertRaises(RuntimeError), holder:
            raise RuntimeError("boom inside lock")
        next_holder = IntegrationAdvisoryLock(lock_key=LAB_RESULTS_ADVISORY_LOCK_KEY)
        try:
            self.assertTrue(next_holder.acquire())
        finally:
            next_holder.release()

    def test_two_real_pg_connections_exclude_each_other(self) -> None:
        conn_a = connections.create_connection("default")
        conn_b = connections.create_connection("default")
        try:
            conn_a.set_autocommit(True)
            conn_b.set_autocommit(True)
            with conn_a.cursor() as cur_a, conn_b.cursor() as cur_b:
                cur_a.execute(
                    "SELECT pg_try_advisory_lock(%s)", [LAB_RESULTS_ADVISORY_LOCK_KEY]
                )
                self.assertTrue(cur_a.fetchone()[0])

                cur_b.execute(
                    "SELECT pg_try_advisory_lock(%s)", [LAB_RESULTS_ADVISORY_LOCK_KEY]
                )
                self.assertFalse(cur_b.fetchone()[0])

                cur_a.execute(
                    "SELECT pg_advisory_unlock(%s)", [LAB_RESULTS_ADVISORY_LOCK_KEY]
                )
                self.assertTrue(cur_a.fetchone()[0])

                cur_b.execute(
                    "SELECT pg_try_advisory_lock(%s)", [LAB_RESULTS_ADVISORY_LOCK_KEY]
                )
                self.assertTrue(cur_b.fetchone()[0])
                cur_b.execute(
                    "SELECT pg_advisory_unlock(%s)", [LAB_RESULTS_ADVISORY_LOCK_KEY]
                )
        finally:
            conn_a.close()
            conn_b.close()

    def test_lost_lock_connection_aborts_without_continuing_unlocked(self) -> None:
        p1, _ = make_admitted_patient(
            self.doctor, record_number="00502", admission_datetime=B0
        )
        p2, _ = make_admitted_patient(
            self.doctor, record_number="00503", admission_datetime=B0
        )
        holder = IntegrationAdvisoryLock(lock_key=LAB_RESULTS_ADVISORY_LOCK_KEY)
        self.assertTrue(holder.acquire())
        try:
            pid = holder.backend_pid
            self.assertIsNotNone(pid)
            admin_conn = connections.create_connection("default")
            try:
                admin_conn.set_autocommit(True)
                with admin_conn.cursor() as cur:
                    cur.execute("SELECT pg_terminate_backend(%s)", [pid])
            finally:
                admin_conn.close()

            with self.assertRaises(LabLockLostError):
                holder.assert_held()
        finally:
            holder.release()

        # Verify command aborts globally when lock is lost mid-run after patient 1.
        make_admitted_patient(self.doctor, record_number="00504", admission_datetime=B0)
        call_count = {"n": 0}
        real_lock = IntegrationAdvisoryLock(lock_key=LAB_RESULTS_ADVISORY_LOCK_KEY)

        def failing_assert_held() -> None:
            if call_count["n"] >= 1:
                raise LabLockLostError("lock_connection_lost")

        def fake_get(*_args: Any, **_kwargs: Any) -> HttpResponse:
            from apps.labresults.tests.helpers import json_response, snap_page

            call_count["n"] += 1
            return json_response(snap_page("00502", [], changes_cursor="c-lock"))

        with (
            override_settings(**_sync_settings()),
            patch.object(real_lock, "assert_held", side_effect=failing_assert_held),
            patch(
                "apps.labresults.services.runner.IntegrationAdvisoryLock",
                return_value=real_lock,
            ),
            patch(
                "apps.labresults.services.http_transport.UrllibTransport.get",
                side_effect=fake_get,
            ),
            self.assertRaises(CommandError),
        ):
            call_command("sync_lab_results", stdout=StringIO())

        self.assertEqual(call_count["n"], 1)
        self.assertIsNotNone(p1.pk)
        self.assertIsNotNone(p2.pk)
