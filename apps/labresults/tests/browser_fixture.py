"""StaticLiveServer fixture for the isolated browser rehearsal (verification.md).

Executed explicitly by the Node driver; never collected by the normal suite
because the module name does not start with ``test_``.
"""

import json
import os
import sys
import time
import uuid
from datetime import timedelta
from io import StringIO
from typing import Any
from unittest.mock import patch

from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.core.management import call_command
from django.db import connection
from django.test import override_settings
from django.utils import timezone

from apps.events.models import Event
from apps.labresults.contracts import HgproxyClientConfig
from apps.labresults.models import LaboratoryRelease, LaboratoryReleaseEvent
from apps.labresults.services.bootstrap import bootstrap_patient_context
from apps.labresults.services.client import HgproxyLaboratoryClient
from apps.labresults.services.incremental import sync_patient_context_incremental
from apps.labresults.services.selection import select_inpatient_contexts
from apps.labresults.tests.browser_settings import assert_browser_settings_safe
from apps.labresults.tests.helpers import (
    RELEASED_AT,
    FakeHttpTransport,
    _build_command_browser_responder,
    json_response,
    make_admitted_patient,
    make_feed_change,
    make_feed_payload,
    make_items,
    make_revision_payload,
    make_snapshot_payload,
    make_user,
)

DEV_DATABASE_NAMES = {"eqmd_dev", "postgres", "test_eqmd_dev", "eqmd_prod"}
FAKE_CLIENT_CONFIG = HgproxyClientConfig(
    base_url="https://hgproxy.internal",
    api_key="browser-synthetic-key",
    attempts=1,
    max_pages_per_patient=20,
)
BROWSER_RECORD = "00999"


def expected_browser_database_name(run_id: str) -> str:
    """The exact exclusive database name derived from the run id."""
    return "test_lab_browser_" + "".join(c for c in run_id if c.isalnum())


def assert_owned_test_database(name: str, run_id: str | None = None) -> None:
    """Fail closed unless the database is the exact exclusive browser DB."""
    if name in DEV_DATABASE_NAMES or not name.startswith("test_lab_browser_"):
        raise AssertionError(f"Refusing non-exclusive database: {name}")
    if run_id is not None:
        expected = expected_browser_database_name(run_id)
        if name != expected:
            raise AssertionError(
                f"Database name {name} is not the exact run database {expected}"
            )


def _expected_header_local() -> str:
    """Expected copy header, computed independently of presentation.py."""
    local = timezone.localtime(RELEASED_AT)
    text = local.strftime("%d/%m/%Y %H:%M")
    if local.second or local.microsecond:
        text += local.strftime(":%S")
    if local.microsecond:
        text += f".{local.microsecond:06d}"
    return text


class LaboratoryBrowserFixture(StaticLiveServerTestCase):
    """Serves the real app and runs synthetic initial/correction flows."""

    @classmethod
    def setUpClass(cls):
        assert_browser_settings_safe()
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        run_id = os.environ.get("LAB_BROWSER_RUN_ID", "")
        if not run_id:
            raise AssertionError("LAB_BROWSER_RUN_ID must be supplied")
        assert_owned_test_database(connection.settings_dict["NAME"], run_id)
        password = os.environ.get("LAB_BROWSER_PASSWORD")
        if not password:
            raise AssertionError("LAB_BROWSER_PASSWORD must be supplied in memory")
        doctor = make_user("browser-doctor", password=password)
        self._doctor = doctor
        from allauth.account.models import EmailAddress

        EmailAddress.objects.create(
            user=doctor, email=doctor.email, verified=True, primary=True
        )
        self.patient, _ = make_admitted_patient(
            doctor,
            record_number=BROWSER_RECORD,
            admission_datetime=RELEASED_AT - timedelta(days=1),
        )
        items = make_items(3)
        items[0].update(name='<b>Item</b> & "x"', value="valor <1>")
        items[1]["value"] = "primeira linha\nsegunda linha"
        items[2]["value"] = "z" * 4500
        self._items = items
        self._context = select_inpatient_contexts(patient_id=self.patient.pk).selected[
            0
        ]
        snap = make_snapshot_payload(
            record=BROWSER_RECORD,
            results=[
                make_revision_payload(
                    record=BROWSER_RECORD,
                    exam_name=item["name"],
                    value_text=item["value"],
                    released_at=RELEASED_AT,
                    revision=1,
                    result_id=item["external_result_id"],
                )
                for item in items
            ],
            changes_cursor="cur-browser-0",
        )
        boot_client = HgproxyLaboratoryClient(
            FAKE_CLIENT_CONFIG,
            transport=FakeHttpTransport(lambda *_: json_response(snap)),
        )
        boot = bootstrap_patient_context(boot_client, self._context)
        if boot.status != "imported" or boot.release_id is None:
            raise AssertionError(f"Browser fixture bootstrap failed: {boot}")
        self.release = LaboratoryRelease.objects.get(pk=boot.release_id)
        self._release_event = LaboratoryReleaseEvent.objects.get(release=self.release)
        self.legacy = Event.objects.create(
            patient=self.patient,
            event_datetime=timezone.now(),
            description="Registro legado sintético",
            event_type=Event.EXAM_RESULT_EVENT,
            created_by=doctor,
            updated_by=doctor,
        )
        self._correction_applied = False
        self._command_applied = False
        handshake = {
            "run_id": run_id,
            "database": connection.settings_dict["NAME"],
            "port": self.server_thread.port,
            "live_server_url": self.live_server_url,
            "timeline_url": (
                f"{self.live_server_url}/patients/{self.patient.pk}/timeline/"
            ),
            "username": "browser-doctor",
            "email": doctor.email,
            "event_pk": str(self._release_event.pk),
            "legacy_event_pk": str(self.legacy.pk),
            "expected_header_local": _expected_header_local(),
            "expected_items": [
                {
                    "external_result_id": str(item["external_result_id"]),
                    "name": item["name"],
                    "value": item["value"],
                }
                for item in items
            ],
        }
        sys.stdout.write("LAB_BROWSER_HANDSHAKE " + json.dumps(handshake) + "\n")
        sys.stdout.flush()

    def _apply_browser_correction(self, done_json: str) -> None:
        item0 = self._items[0]
        old_value = str(item0["value"])
        new_value = "valor corrigido <2>"
        added_id = uuid.uuid4()
        added_item: dict[str, Any] = {
            "external_result_id": added_id,
            "name": "Sódio",
            "value": "141",
        }
        pub_at = RELEASED_AT + timedelta(minutes=30)
        changes = [
            make_feed_change(
                record=BROWSER_RECORD,
                sequence=10,
                change_type="updated",
                exam_name=str(item0["name"]),
                value_text=new_value,
                released_at=RELEASED_AT,
                revision=2,
                result_id=item0["external_result_id"],
                published_at=pub_at,
            ),
            make_feed_change(
                record=BROWSER_RECORD,
                sequence=11,
                change_type="created",
                exam_name=added_item["name"],
                value_text=added_item["value"],
                released_at=RELEASED_AT,
                revision=1,
                result_id=added_id,
                published_at=pub_at,
            ),
        ]
        feed1 = make_feed_payload(
            record=BROWSER_RECORD,
            changes=changes,
            next_cursor="cur-browser-1",
            has_more=False,
        )
        client1 = HgproxyLaboratoryClient(
            FAKE_CLIENT_CONFIG,
            transport=FakeHttpTransport(lambda *_: json_response(feed1)),
        )
        first = sync_patient_context_incremental(client1, self._context)
        if first.status != "updated":
            raise AssertionError(f"Expected updated outcome, got {first}")
        self.release.refresh_from_db()
        assert self.release.last_content_update_at is not None
        ts_after_correction = self.release.last_content_update_at.isoformat()
        count_after_correction = LaboratoryReleaseEvent.objects.filter(
            patient=self.patient
        ).count()

        feed_replay = make_feed_payload(
            record=BROWSER_RECORD,
            changes=changes,
            next_cursor="cur-browser-2",
            has_more=False,
        )
        client2 = HgproxyLaboratoryClient(
            FAKE_CLIENT_CONFIG,
            transport=FakeHttpTransport(lambda *_: json_response(feed_replay)),
        )
        replay = sync_patient_context_incremental(client2, self._context)
        self.release.refresh_from_db()
        self._release_event.refresh_from_db()
        assert self.release.last_content_update_at is not None
        updated_items = [
            {
                "external_result_id": str(item0["external_result_id"]),
                "name": item0["name"],
                "value": new_value,
            },
            *[
                {
                    "external_result_id": str(it["external_result_id"]),
                    "name": it["name"],
                    "value": it["value"],
                }
                for it in self._items[1:]
            ],
            {
                "external_result_id": str(added_id),
                "name": added_item["name"],
                "value": added_item["value"],
            },
        ]
        payload = {
            "event_pk": str(self._release_event.pk),
            "release_id": self.release.pk,
            "created_at": self._release_event.created_at.isoformat(),
            "released_at": self.release.released_at.isoformat(),
            "last_content_update_at_after_correction": ts_after_correction,
            "last_content_update_at_after_redelivery": (
                self.release.last_content_update_at.isoformat()
            ),
            "event_count_after_correction": count_after_correction,
            "event_count_after_redelivery": LaboratoryReleaseEvent.objects.filter(
                patient=self.patient
            ).count(),
            "replay_status": replay.status,
            "expected_header_local": _expected_header_local(),
            "expected_items_after_correction": updated_items,
            "old_value": old_value,
            "new_value": new_value,
        }
        tmp_path = done_json + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
        os.replace(tmp_path, done_json)

    def _run_command_steps(self, patient_pk: uuid.UUID, responder: Any) -> list[str]:
        stage_settings = {
            "LAB_RESULTS_SYNC_ENABLED": True,
            "HGPROXY_BASE_URL": "https://hgproxy.internal",
            "HGPROXY_API_KEY": "browser-synthetic-key",
            "HGPROXY_ALLOW_HTTP": False,
            "LAB_RESULTS_HTTP_TIMEOUT_SECONDS": 5.0,
            "LAB_RESULTS_HTTP_ATTEMPTS": 1,
            "LAB_RESULTS_MAX_PAGES_PER_PATIENT": 20,
        }
        stage, transport = responder
        outputs: list[str] = []
        with (
            override_settings(**stage_settings),
            patch(
                "apps.labresults.services.http_transport.UrllibTransport.get",
                side_effect=transport.get,
            ),
        ):
            for step in ("boot", "new_release", "correction"):
                stage["step"] = step
                out = StringIO()
                call_command("sync_lab_results", patient=str(patient_pk), stdout=out)
                outputs.append(out.getvalue().strip())
        return outputs

    def _apply_browser_command(self, done_json: str) -> None:
        cmd_patient, _ = make_admitted_patient(
            self._doctor,
            name="Paciente Comando Browser",
            record_number="00888",
            admission_datetime=RELEASED_AT - timedelta(days=1),
        )
        glicose_id, potassio_id, creatinina_id = (
            uuid.uuid4(),
            uuid.uuid4(),
            uuid.uuid4(),
        )
        stage = {"step": "boot"}
        transport = FakeHttpTransport(
            _build_command_browser_responder(
                "00888", RELEASED_AT, glicose_id, potassio_id, creatinina_id, stage
            )
        )
        outputs = self._run_command_steps(cmd_patient.pk, (stage, transport))
        events = list(
            LaboratoryReleaseEvent.objects.select_related("release")
            .filter(patient=cmd_patient)
            .order_by("event_datetime")
        )
        if len(events) != 2:
            raise AssertionError(f"Expected 2 command events, got {len(events)}")
        payload = {
            "timeline_url": f"{self.live_server_url}/patients/{cmd_patient.pk}/timeline/",
            "r1_event_pk": str(events[0].pk),
            "r2_event_pk": str(events[1].pk),
            "event_count": len(events),
            "r1_header_local": _expected_header_local(),
            "r1_items_after": [
                {
                    "external_result_id": str(glicose_id),
                    "name": "Glicose",
                    "value": "112",
                },
                {
                    "external_result_id": str(potassio_id),
                    "name": "Potássio",
                    "value": "4.1",
                },
            ],
            "old_value": "98",
            "new_value": "112",
            "omitted_value": "18-omitida",
            "command_outputs": outputs,
        }
        tmp_path = done_json + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
        os.replace(tmp_path, done_json)

    def test_browser_fixture_ready(self):
        """Stay alive until the driver signals scenario completion."""
        sentinel = os.environ.get("LAB_BROWSER_SENTINEL", "")
        sentinel_dir = os.path.dirname(sentinel) if sentinel else ""
        apply_flag = (
            os.path.join(sentinel_dir, "apply-correction") if sentinel_dir else ""
        )
        done_json = (
            os.path.join(sentinel_dir, "correction-applied.json")
            if sentinel_dir
            else ""
        )
        cmd_flag = os.path.join(sentinel_dir, "run-command") if sentinel_dir else ""
        cmd_json = (
            os.path.join(sentinel_dir, "command-applied.json") if sentinel_dir else ""
        )
        deadline = time.time() + 300
        while sentinel and time.time() < deadline:
            if (
                apply_flag
                and os.path.exists(apply_flag)
                and not self._correction_applied
            ):
                self._apply_browser_correction(done_json)
                self._correction_applied = True
            if cmd_flag and os.path.exists(cmd_flag) and not self._command_applied:
                self._apply_browser_command(cmd_json)
                self._command_applied = True
            if os.path.exists(sentinel):
                return
            time.sleep(0.5)
        raise AssertionError("browser driver did not signal completion in time")
