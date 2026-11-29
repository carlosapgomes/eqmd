"""StaticLiveServer fixture for the isolated browser rehearsal (verification.md).

Executed explicitly by the Node driver; never collected by the normal suite
because the module name does not start with ``test_``.
"""

import json
import os
import sys

from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connection
from django.utils import timezone

from apps.labresults.services.releases import materialize_release
from apps.labresults.tests.browser_settings import assert_browser_settings_safe
from apps.labresults.tests.helpers import (
    RELEASED_AT,
    make_items,
    make_patient,
    make_user,
)

DEV_DATABASE_NAMES = {"eqmd_dev", "postgres", "test_eqmd_dev", "eqmd_prod"}


def expected_browser_database_name(run_id: str) -> str:
    """The exact exclusive database name derived from the run id."""
    return "test_lab_browser_" + "".join(c for c in run_id if c.isalnum())


def assert_owned_test_database(name: str, run_id: str | None = None) -> None:
    """Fail closed unless the database is the exact exclusive browser DB.

    With ``run_id`` the connection name must equal the exact name derived
    from that run (verification.md preflight 6); a mere prefix match is
    not ownership. Without a run id only the dev-name/prefix guard applies.
    """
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
    """Serves the real app and materializes the synthetic initial release."""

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
        # allauth ACCOUNT_LOGIN_METHODS={"email"} requires a verified,
        # primary EmailAddress for the synthetic account to log in for real.
        from allauth.account.models import EmailAddress

        EmailAddress.objects.create(
            user=doctor, email=doctor.email, verified=True, primary=True
        )
        self.patient = make_patient(doctor)
        items = make_items(3)
        items[0].update(name='<b>Item</b> & "x"', value="valor <1>")
        # Multiline value: the browser scenario proves the visual line
        # break is preserved in the DOM (design D7), not collapsed.
        items[1]["value"] = "primeira linha\nsegunda linha"
        items[2]["value"] = "z" * 4500
        self.release = materialize_release(self.patient, RELEASED_AT, items)
        # Synthetic legacy raw type-4 event on the same timeline: the
        # scenario proves the neutral fallback next to the structured card.
        from apps.events.models import Event

        self.legacy = Event.objects.create(
            patient=self.patient,
            event_datetime=timezone.now(),
            description="Registro legado sintético",
            event_type=Event.EXAM_RESULT_EVENT,
            created_by=doctor,
            updated_by=doctor,
        )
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
            "event_pk": str(self.release.event.pk),
            "legacy_event_pk": str(self.legacy.pk),
            # Independent copy expectation inputs: the scenario builds the
            # expected clipboard text itself from these items/header and
            # compares it to the real clipboard, never to data-content.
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

    def test_browser_fixture_ready(self):
        """Stay alive until the driver signals scenario completion."""
        import time

        sentinel = os.environ.get("LAB_BROWSER_SENTINEL", "")
        deadline = time.time() + 300
        while sentinel and time.time() < deadline:
            if os.path.exists(sentinel):
                return
            time.sleep(0.5)
        raise AssertionError("browser driver did not signal completion in time")
