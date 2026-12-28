"""R1, R2, R4, R7 tests for sync_lab_results management command and dry-run."""

import uuid
from datetime import UTC, datetime, timedelta
from io import StringIO
from typing import Any
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings

from apps.accounts.models import EqmdCustomUser
from apps.events.models import Event
from apps.labresults.contracts import HttpResponse
from apps.labresults.models import (
    LaboratoryIntegration,
    LaboratoryRelease,
    LaboratoryReleaseEvent,
    LaboratoryResult,
    LaboratoryResultRevision,
    LaboratorySyncState,
)
from apps.labresults.tests.helpers import (
    FakeHttpTransport,
    err_response,
    fc,
    json_response,
    make_admitted_patient,
    make_feed_payload,
    make_meta_payload,
    make_snapshot_payload,
    make_user,
)
from apps.labresults.tests.helpers import rev_item as _rev
from apps.labresults.tests.helpers import snap_page as _snap

User = get_user_model()
B0 = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)


def _sync_settings(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "LAB_RESULTS_SYNC_ENABLED": True,
        "HGPROXY_BASE_URL": "https://hgproxy.internal",
        "HGPROXY_API_KEY": "secret-test-key",
        "HGPROXY_ALLOW_HTTP": False,
        "LAB_RESULTS_HTTP_TIMEOUT_SECONDS": 5.0,
        "LAB_RESULTS_HTTP_ATTEMPTS": 2,
        "LAB_RESULTS_MAX_PAGES_PER_PATIENT": 50,
    }
    base.update(overrides)
    return base


def _db_snapshot() -> dict[str, list[dict[str, Any]]]:
    sources: list[tuple[str, Any, str]] = [
        ("users", User.objects, "id"),
        ("integrations", LaboratoryIntegration.objects, "id"),
        ("states", LaboratorySyncState.objects, "id"),
        ("releases", LaboratoryRelease.objects, "id"),
        ("events", Event.objects, "id"),
        ("release_events", LaboratoryReleaseEvent.objects, "id"),
        ("results", LaboratoryResult.objects, "id"),
        ("revisions", LaboratoryResultRevision.objects, "id"),
        ("history", Event.history, "history_id"),
    ]
    return {name: list(mgr.order_by(order).values()) for name, mgr, order in sources}


def _run_cmd(side_effect: Any, *args: str, **overrides: Any) -> StringIO:
    out = StringIO()
    with (
        override_settings(**_sync_settings(**overrides)),
        patch(
            "apps.labresults.services.http_transport.UrllibTransport.get",
            side_effect=side_effect,
        ),
    ):
        call_command("sync_lab_results", *args, stdout=out)
    return out


def _bootstrap_empty(patient_pk: uuid.UUID, record: str, cursor: str) -> None:
    snap = _snap(
        record,
        [],
        changes_cursor=cursor,
        meta=make_meta_payload(
            record=record,
            data_state="available",
            covered_from=B0 - timedelta(hours=1),
            covered_before=B0 + timedelta(minutes=5),
        ),
    )
    _run_cmd(lambda *_, **__: json_response(snap), "--patient", str(patient_pk))


class SyncLabResultsCommandTests(TestCase):
    doctor: EqmdCustomUser

    def setUp(self) -> None:
        super().setUp()
        cache.clear()
        self.doctor = make_user("cmd-doctor")

    def test_bootstrap_and_two_incremental_runs_via_command(self) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00401", admission_datetime=B0
        )
        r_old = B0 + timedelta(hours=1)
        r_boot = B0 + timedelta(hours=3)
        r_new = B0 + timedelta(hours=5)
        id_hb, id_k = uuid.uuid4(), uuid.uuid4()
        id_na, id_cr = uuid.uuid4(), uuid.uuid4()
        boot_snap = _snap(
            "401",
            [
                _rev("401", "Ureia", "22", r_old),
                _rev("401", "Hb", "11.5", r_boot, id_hb),
                _rev("401", "Potássio", "4.0", r_boot, id_k),
            ],
            changes_cursor="cur-cmd-0",
        )
        inc1_enrich = _snap(
            "401",
            [_rev("401", "Creatinina", "1.2", r_new, id_cr)],
            changes_cursor="cur-e1",
        )
        inc1_feed = make_feed_payload(
            record="401",
            has_more=False,
            next_cursor="cur-cmd-1",
            changes=[fc("401", 1, "created", "Creatinina", "1.2", r_new, rid=id_cr)],
        )
        pub2 = r_boot + timedelta(minutes=20)
        inc2_feed = make_feed_payload(
            record="401",
            has_more=False,
            next_cursor="cur-cmd-2",
            changes=[
                fc(
                    "401",
                    2,
                    "updated",
                    "Hb",
                    "12.8",
                    r_boot,
                    rev=2,
                    rid=id_hb,
                    pub=pub2,
                ),
                fc("401", 3, "created", "Sódio", "140", r_boot, rid=id_na, pub=pub2),
            ],
        )
        run_mode = {"step": "boot"}

        def responder(url: str, *_: Any, **__: Any) -> HttpResponse:
            if run_mode["step"] == "boot":
                self.assertIn("/laboratory-results", url)
                return json_response(boot_snap)
            if run_mode["step"] == "inc1":
                if "/laboratory-results" in url:
                    return json_response(inc1_enrich)
                self.assertIn("cursor=cur-cmd-0", url)
                return json_response(inc1_feed)
            self.assertIn("cursor=cur-cmd-1", url)
            return json_response(inc2_feed)

        transport = FakeHttpTransport(responder)
        with (
            override_settings(**_sync_settings()),
            patch(
                "apps.labresults.services.http_transport.UrllibTransport.get",
                side_effect=transport.get,
            ),
        ):
            out1, out2, out3 = StringIO(), StringIO(), StringIO()
            call_command("sync_lab_results", stdout=out1)
            self.assertEqual(
                LaboratoryReleaseEvent.objects.filter(patient=patient).count(), 1
            )
            self.assertEqual(
                LaboratoryReleaseEvent.objects.get(patient=patient).created_by.username,
                "system-laboratory",
            )
            run_mode["step"] = "inc1"
            call_command("sync_lab_results", stdout=out2)
            self.assertEqual(
                LaboratoryReleaseEvent.objects.filter(patient=patient).count(), 2
            )
            run_mode["step"] = "inc2"
            call_command("sync_lab_results", stdout=out3)

        self.assertEqual(
            LaboratoryReleaseEvent.objects.filter(patient=patient).count(), 2
        )
        boot_rel = LaboratoryRelease.objects.get(patient=patient, released_at=r_boot)
        self.assertIsNotNone(boot_rel.last_content_update_at)
        self.assertEqual(
            LaboratoryResult.objects.get(external_result_id=id_hb).current_value, "12.8"
        )
        self.assertEqual(
            LaboratoryResultRevision.objects.filter(
                result__external_result_id=id_hb
            ).count(),
            2,
        )
        state = LaboratorySyncState.objects.get(patient=patient)
        self.assertEqual(state.phase, LaboratorySyncState.Phase.READY)
        self.assertEqual(state.changes_cursor, "cur-cmd-2")
        self.assertIn("created_releases=1", out1.getvalue())
        self.assertIn("created_releases=1", out2.getvalue())
        self.assertIn("updated_releases=1", out3.getvalue())

    def test_dry_run_before_bootstrap_and_without_actor_preserves_db_and_cache(
        self,
    ) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00402", admission_datetime=B0
        )
        cache_key = f"timeline_filters_{patient.pk}"
        cache.set(cache_key, {"cached": True}, 300)
        self.assertFalse(User.objects.filter(username="system-laboratory").exists())
        before = _db_snapshot()

        pages = [
            make_snapshot_payload(
                record="402",
                results=[_rev("402", "Hb", "10.0", B0 + timedelta(hours=1))],
                next_cursor="p2",
                changes_cursor=None,
            ),
            make_snapshot_payload(
                record="402",
                results=[_rev("402", "Leucócitos", "8000", B0 + timedelta(hours=2))],
                next_cursor=None,
                changes_cursor="cur-dry",
            ),
        ]
        idx = {"n": 0}

        def responder(*_: Any, **__: Any) -> HttpResponse:
            payload = pages[idx["n"]]
            idx["n"] += 1
            return json_response(payload)

        transport = FakeHttpTransport(responder)
        out = _run_cmd(transport.get, "--dry-run")

        self.assertEqual(len(transport.calls), 2)
        self.assertEqual(_db_snapshot(), before)
        self.assertEqual(cache.get(cache_key), {"cached": True})
        self.assertFalse(User.objects.filter(username="system-laboratory").exists())
        self.assertIn("dry_run=True", out.getvalue())
        self.assertIn("created_releases=1", out.getvalue())
        self.assertIn("created_items=1", out.getvalue())

    def test_dry_run_multipage_incremental_uses_ephemeral_state_without_writes(
        self,
    ) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00403", admission_datetime=B0
        )
        _bootstrap_empty(patient.pk, "403", "cur-ready-0")
        r1, res_id = B0 + timedelta(hours=3), uuid.uuid4()
        cache_keys = [
            f"timeline_filters_{patient.pk}",
            f"event_counts_{patient.pk}",
            f"event_creators_{patient.pk}",
            f"event_type_counts_{patient.pk}",
        ]
        for key in cache_keys:
            cache.set(key, {"marker": key}, 300)
        before = _db_snapshot()

        enrich = _snap(
            "403", [_rev("403", "Hb", "11.0", r1, res_id)], changes_cursor="e"
        )
        p1 = make_feed_payload(
            record="403",
            has_more=True,
            next_cursor="cur-ready-1",
            changes=[fc("403", 1, "created", "Hb", "11.0", r1, rid=res_id)],
        )
        p2 = make_feed_payload(
            record="403",
            has_more=False,
            next_cursor="cur-ready-2",
            changes=[
                fc(
                    "403",
                    2,
                    "updated",
                    "Hb",
                    "12.4",
                    r1,
                    rev=2,
                    rid=res_id,
                    pub=r1 + timedelta(minutes=15),
                )
            ],
        )

        def responder(url: str, *_: Any, **__: Any) -> HttpResponse:
            if "/laboratory-results" in url:
                return json_response(enrich)
            return json_response(p1 if "cursor=cur-ready-0" in url else p2)

        out = _run_cmd(FakeHttpTransport(responder).get, "--dry-run")

        self.assertEqual(_db_snapshot(), before)
        for key in cache_keys:
            self.assertEqual(cache.get(key), {"marker": key})
        self.assertIn("created_releases=1", out.getvalue())
        self.assertIn("updated_items=1", out.getvalue())

    def test_patient_failure_preserves_checkpoint_and_allows_others(self) -> None:
        p1, _ = make_admitted_patient(
            self.doctor, record_number="00404", admission_datetime=B0
        )
        p2, _ = make_admitted_patient(
            self.doctor, record_number="00405", admission_datetime=B0
        )
        _bootstrap_empty(p1.pk, "404", "p1-cur-0")
        _bootstrap_empty(p2.pk, "405", "p2-cur-0")
        r_ok = B0 + timedelta(hours=2)

        def responder(url: str, *_: Any, **__: Any) -> HttpResponse:
            if "/patients/404/" in url:
                return err_response("invalid_cursor", status_code=400)
            if "/laboratory-results" in url:
                return json_response(
                    _snap("405", [_rev("405", "Plaquetas", "250000", r_ok)])
                )
            return json_response(
                make_feed_payload(
                    record="405",
                    has_more=False,
                    next_cursor="p2-cur-1",
                    changes=[fc("405", 1, "created", "Plaquetas", "250000", r_ok)],
                )
            )

        out = StringIO()
        with (
            override_settings(**_sync_settings()),
            patch(
                "apps.labresults.services.http_transport.UrllibTransport.get",
                side_effect=FakeHttpTransport(responder).get,
            ),
            self.assertRaises(CommandError),
        ):
            call_command("sync_lab_results", stdout=out)

        s1 = LaboratorySyncState.objects.get(patient=p1)
        self.assertEqual(s1.changes_cursor, "p1-cur-0")
        self.assertEqual(s1.last_error_code, "cursor_invalid")
        self.assertEqual(s1.phase, LaboratorySyncState.Phase.READY)
        s2 = LaboratorySyncState.objects.get(patient=p2)
        self.assertEqual(s2.changes_cursor, "p2-cur-1")
        self.assertEqual(LaboratoryRelease.objects.filter(patient=p2).count(), 1)
        self.assertIn("cursor_invalid", out.getvalue())

    def test_global_503_cursor_signing_unavailable_aborts_after_one_call(self) -> None:
        make_admitted_patient(self.doctor, record_number="00406", admission_datetime=B0)
        make_admitted_patient(self.doctor, record_number="00407", admission_datetime=B0)
        transport = FakeHttpTransport(
            lambda *_: err_response("cursor_signing_unavailable", status_code=503)
        )
        out = StringIO()
        with (
            override_settings(**_sync_settings(LAB_RESULTS_HTTP_ATTEMPTS=3)),
            patch(
                "apps.labresults.services.http_transport.UrllibTransport.get",
                side_effect=transport.get,
            ),
            self.assertRaises(CommandError),
        ):
            call_command("sync_lab_results", stdout=out)
        self.assertEqual(len(transport.calls), 1)
        self.assertIn("cursor_signing_unavailable", out.getvalue())

    def test_global_401_aborts_after_one_call(self) -> None:
        make_admitted_patient(self.doctor, record_number="00408", admission_datetime=B0)
        make_admitted_patient(self.doctor, record_number="00409", admission_datetime=B0)
        transport = FakeHttpTransport(
            lambda *_: err_response("unauthorized", status_code=401)
        )
        with self.assertRaises(CommandError):
            _run_cmd(transport.get, LAB_RESULTS_HTTP_ATTEMPTS=3)
        self.assertEqual(len(transport.calls), 1)

    def test_invalid_config_aborts_globally(self) -> None:
        make_admitted_patient(self.doctor, record_number="00410", admission_datetime=B0)
        with self.assertRaises(CommandError):
            _run_cmd(lambda *_, **__: None, HGPROXY_BASE_URL="http://hgproxy.local")

    def test_terminal_empty_feed_with_repeated_cursor_returns_zero_noop(self) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00411", admission_datetime=B0
        )
        _bootstrap_empty(patient.pk, "411", "cur-same")
        feed = make_feed_payload(
            record="411", changes=[], next_cursor="cur-same", has_more=False
        )
        out = _run_cmd(lambda *_, **__: json_response(feed))
        self.assertEqual(LaboratoryRelease.objects.filter(patient=patient).count(), 0)
        self.assertIn("noop", out.getvalue())

    def test_bad_request_invalid_parameter_is_not_cursor_invalid(self) -> None:
        patient, _ = make_admitted_patient(
            self.doctor, record_number="00412", admission_datetime=B0
        )
        with self.assertRaises(CommandError):
            _run_cmd(
                lambda *_, **__: err_response("invalid_parameter", status_code=400)
            )
        self.assertEqual(
            LaboratorySyncState.objects.get(patient=patient).last_error_code,
            "invalid_parameter",
        )

    def _assert_dry_run_matches_real(
        self,
        patient_pk: uuid.UUID,
        snap: dict[str, Any],
        expected_tokens: tuple[str, ...],
    ) -> None:
        before = _db_snapshot()
        dry_out = _run_cmd(
            lambda *_, **__: json_response(snap),
            "--dry-run",
            "--patient",
            str(patient_pk),
        ).getvalue()
        self.assertEqual(_db_snapshot(), before)
        real_out = _run_cmd(
            lambda *_, **__: json_response(snap), "--patient", str(patient_pk)
        ).getvalue()
        for token in expected_tokens:
            self.assertIn(token, dry_out)
            self.assertIn(token, real_out)

    def test_bootstrap_reconciliation_counts_and_dry_run_parity(self) -> None:
        patient, adm = make_admitted_patient(
            self.doctor, record_number="00413", admission_datetime=B0
        )
        r_rel = B0 + timedelta(hours=3)
        id1, id2 = uuid.uuid4(), uuid.uuid4()
        snap_new = _snap(
            "413", [_rev("413", "Hb", "11.0", r_rel, id1)], changes_cursor="c1"
        )
        self._assert_dry_run_matches_real(
            patient.pk,
            snap_new,
            (
                "created_releases=1",
                "updated_releases=0",
                "created_items=1",
                "updated_items=0",
                "reasons=imported:1",
            ),
        )

        adm.admission_datetime = B0 + timedelta(minutes=15)
        adm.save(update_fields=["admission_datetime", "updated_at"])
        snap_upd = _snap(
            "413",
            [
                _rev("413", "Hb", "11.0", r_rel, id1),
                _rev("413", "Na", "140", r_rel, id2),
            ],
            changes_cursor="c2",
        )
        self._assert_dry_run_matches_real(
            patient.pk,
            snap_upd,
            (
                "created_releases=0",
                "updated_releases=1",
                "created_items=1",
                "updated_items=0",
                "reasons=updated:1",
            ),
        )

        adm.admission_datetime = B0 + timedelta(minutes=30)
        adm.save(update_fields=["admission_datetime", "updated_at"])
        self._assert_dry_run_matches_real(
            patient.pk,
            snap_upd,
            (
                "created_releases=0",
                "updated_releases=0",
                "created_items=0",
                "updated_items=0",
                "skipped=1",
                "reasons=noop:1",
            ),
        )

        adm.admission_datetime = B0 + timedelta(minutes=45)
        adm.save(update_fields=["admission_datetime", "updated_at"])
        snap_conflict = _snap(
            "413", [_rev("413", "Hb", "99.0", r_rel, id1)], changes_cursor="c3"
        )
        before_conflict = _db_snapshot()
        dry_err_out = StringIO()
        with (
            override_settings(**_sync_settings()),
            patch(
                "apps.labresults.services.http_transport.UrllibTransport.get",
                return_value=json_response(snap_conflict),
            ),
            self.assertRaises(CommandError),
        ):
            call_command(
                "sync_lab_results",
                "--dry-run",
                "--patient",
                str(patient.pk),
                stdout=dry_err_out,
            )
        self.assertEqual(_db_snapshot(), before_conflict)
        self.assertIn("failed=1", dry_err_out.getvalue())
        self.assertIn("reasons=revision_payload_conflict:1", dry_err_out.getvalue())

    def test_bootstrap_revision_conflict_fails_patient_and_allows_others(self) -> None:
        p1, adm1 = make_admitted_patient(
            self.doctor, record_number="00414", admission_datetime=B0
        )
        p2, _ = make_admitted_patient(
            self.doctor, record_number="00415", admission_datetime=B0
        )
        r_rel = B0 + timedelta(hours=3)
        id_hb = uuid.uuid4()
        _run_cmd(
            lambda *_, **__: json_response(
                _snap(
                    "414",
                    [_rev("414", "Hb", "11.0", r_rel, id_hb)],
                    changes_cursor="c1",
                )
            ),
            "--patient",
            str(p1.pk),
        )
        adm1.admission_datetime = B0 + timedelta(minutes=20)
        adm1.save(update_fields=["admission_datetime", "updated_at"])

        def responder(url: str, *_: Any, **__: Any) -> HttpResponse:
            if "/patients/414/" in url:
                return json_response(
                    _snap(
                        "414",
                        [_rev("414", "Hb", "99.9", r_rel, id_hb)],
                        changes_cursor="c2",
                    )
                )
            return json_response(
                _snap("415", [_rev("415", "K", "4.2", r_rel)], changes_cursor="c3")
            )

        out = StringIO()
        with (
            override_settings(**_sync_settings()),
            patch(
                "apps.labresults.services.http_transport.UrllibTransport.get",
                side_effect=responder,
            ),
            self.assertRaises(CommandError),
        ):
            call_command("sync_lab_results", stdout=out)

        summary = out.getvalue()
        self.assertIn("status=completed_with_errors", summary)
        self.assertIn("created_releases=1", summary)
        self.assertIn("failed=1", summary)
        self.assertIn("revision_payload_conflict:1", summary)
        p1_new_state = (
            LaboratorySyncState.objects.filter(patient=p1).order_by("-id").first()
        )
        assert p1_new_state is not None
        self.assertEqual(p1_new_state.phase, LaboratorySyncState.Phase.BOOTSTRAP)
        self.assertEqual(p1_new_state.last_error_code, "revision_payload_conflict")
        self.assertEqual(LaboratoryRelease.objects.filter(patient=p2).count(), 1)

    def test_dry_run_pol_v1_bootstrap_and_regrouping_parity(self) -> None:
        from apps.labresults.tests.helpers import (
            make_pol_feed_change,
            make_pol_revision_payload,
        )

        patient, _ = make_admitted_patient(
            self.doctor, record_number="00420", admission_datetime=B0
        )
        t_date = datetime(2026, 11, 21, 0, 0, tzinfo=UTC)
        t_min = datetime(2026, 11, 21, 13, 15, tzinfo=UTC)
        lab_id, img_id = uuid.uuid4(), uuid.uuid4()
        boot_snap = _snap(
            "420",
            [
                make_pol_revision_payload(
                    record="420",
                    category="laboratory",
                    exam_name="HB",
                    released_at=t_date,
                    released_at_precision="date",
                    result_id=lab_id,
                    content_hash="1" * 64,
                ),
                make_pol_revision_payload(
                    record="420",
                    category="imaging",
                    modality="usg",
                    exam_name="USG",
                    released_at=t_date,
                    released_at_precision="date",
                    result_id=img_id,
                    content_hash="2" * 64,
                ),
            ],
            changes_cursor="cur-pol-0",
        )
        self._assert_dry_run_matches_real(
            patient.pk,
            boot_snap,
            ("created_releases=2", "created_items=2", "reasons=imported:1"),
        )

        inc_feed = make_feed_payload(
            record="420",
            has_more=False,
            next_cursor="cur-pol-1",
            changes=[
                make_pol_feed_change(
                    record="420",
                    sequence=1,
                    change_type="updated",
                    category="imaging",
                    modality="usg",
                    exam_name="USG",
                    released_at=t_min,
                    released_at_precision="minute",
                    revision=2,
                    result_id=img_id,
                    content_hash="3" * 64,
                )
            ],
        )
        before_inc = _db_snapshot()
        dry_inc = _run_cmd(
            lambda *_, **__: json_response(inc_feed),
            "--dry-run",
            "--patient",
            str(patient.pk),
        ).getvalue()
        self.assertEqual(_db_snapshot(), before_inc)
        real_inc = _run_cmd(
            lambda *_, **__: json_response(inc_feed),
            "--patient",
            str(patient.pk),
        ).getvalue()
        for token in ("updated_releases=1", "updated_items=1", "created_releases=0"):
            self.assertIn(token, dry_inc)
            self.assertIn(token, real_inc)

        # Laboratory move into an existing target release -> dry-run and real parity.
        t_target = datetime(2026, 11, 21, 16, 0, tzinfo=UTC)
        lab_target_id = uuid.uuid4()
        create_target_feed = make_feed_payload(
            record="420",
            has_more=False,
            next_cursor="cur-pol-2",
            changes=[
                make_pol_feed_change(
                    record="420",
                    sequence=2,
                    change_type="created",
                    category="laboratory",
                    exam_name="NA",
                    released_at=t_target,
                    result_id=lab_target_id,
                    content_hash="4" * 64,
                )
            ],
        )
        enrich_target = _snap(
            "420",
            [
                make_pol_revision_payload(
                    record="420",
                    category="laboratory",
                    exam_name="NA",
                    released_at=t_target,
                    result_id=lab_target_id,
                    content_hash="4" * 64,
                )
            ],
        )
        _run_cmd(
            lambda url, *_, **__: json_response(
                enrich_target if "/laboratory-results" in url else create_target_feed
            ),
            "--patient",
            str(patient.pk),
        )
        move_feed = make_feed_payload(
            record="420",
            has_more=False,
            next_cursor="cur-pol-3",
            changes=[
                make_pol_feed_change(
                    record="420",
                    sequence=3,
                    change_type="updated",
                    category="laboratory",
                    exam_name="HB",
                    released_at=t_target,
                    released_at_precision="minute",
                    revision=2,
                    result_id=lab_id,
                    content_hash="5" * 64,
                )
            ],
        )
        before_move = _db_snapshot()
        dry_move = _run_cmd(
            lambda *_, **__: json_response(move_feed),
            "--dry-run",
            "--patient",
            str(patient.pk),
        ).getvalue()
        self.assertEqual(_db_snapshot(), before_move)
        real_move = _run_cmd(
            lambda *_, **__: json_response(move_feed),
            "--patient",
            str(patient.pk),
        ).getvalue()
        for token in ("updated_releases=1", "updated_items=1", "created_releases=0"):
            self.assertIn(token, dry_move)
            self.assertIn(token, real_move)
        self.assertEqual(
            LaboratoryReleaseEvent.objects.filter(patient=patient).count(), 2
        )

    def test_dry_run_pol_v1_move_into_soft_deleted_release_parity(self) -> None:
        from apps.labresults.tests.helpers import (
            make_pol_feed_change,
            make_pol_revision_payload,
        )

        patient, _ = make_admitted_patient(
            self.doctor, record_number="00421", admission_datetime=B0
        )
        t_keep = datetime(2026, 11, 21, 10, 0, tzinfo=UTC)
        t_soft = datetime(2026, 11, 21, 12, 30, tzinfo=UTC)
        t_soft2 = datetime(2026, 11, 21, 14, 0, tzinfo=UTC)
        t_temp = datetime(2026, 11, 21, 16, 0, tzinfo=UTC)
        id_a, id_b, id_c, id_d = (
            uuid.uuid4(),
            uuid.uuid4(),
            uuid.uuid4(),
            uuid.uuid4(),
        )

        boot_snap = _snap(
            "421",
            [
                make_pol_revision_payload(
                    record="421",
                    category="laboratory",
                    exam_name="HB",
                    released_at=t_keep,
                    released_at_precision="minute",
                    result_id=id_a,
                    content_hash="1" * 64,
                ),
                make_pol_revision_payload(
                    record="421",
                    category="laboratory",
                    exam_name="NA",
                    released_at=t_keep,
                    released_at_precision="minute",
                    result_id=id_b,
                    content_hash="2" * 64,
                ),
            ],
            changes_cursor="cur-sd-0",
        )
        _run_cmd(
            lambda *_, **__: json_response(boot_snap), "--patient", str(patient.pk)
        )

        # Create t_soft (minute) and t_soft2 (minute), then empty both by moving into t_keep.
        create_soft_feed = make_feed_payload(
            record="421",
            has_more=False,
            next_cursor="cur-sd-1",
            changes=[
                make_pol_feed_change(
                    record="421",
                    sequence=1,
                    change_type="created",
                    category="laboratory",
                    exam_name="K",
                    released_at=t_soft,
                    released_at_precision="minute",
                    result_id=id_c,
                    content_hash="3" * 64,
                ),
                make_pol_feed_change(
                    record="421",
                    sequence=2,
                    change_type="created",
                    category="laboratory",
                    exam_name="UREIA",
                    released_at=t_soft2,
                    released_at_precision="minute",
                    result_id=id_d,
                    content_hash="4" * 64,
                ),
            ],
        )
        enrich_soft1 = _snap(
            "421",
            [
                make_pol_revision_payload(
                    record="421",
                    category="laboratory",
                    exam_name="K",
                    released_at=t_soft,
                    released_at_precision="minute",
                    result_id=id_c,
                    content_hash="3" * 64,
                )
            ],
        )
        enrich_soft2 = _snap(
            "421",
            [
                make_pol_revision_payload(
                    record="421",
                    category="laboratory",
                    exam_name="UREIA",
                    released_at=t_soft2,
                    released_at_precision="minute",
                    result_id=id_d,
                    content_hash="4" * 64,
                )
            ],
        )

        def create_responder(url: str, *_: Any, **__: Any) -> HttpResponse:
            if "/laboratory-results" in url:
                if "12%3A30" in url or "12:30" in url:
                    return json_response(enrich_soft1)
                return json_response(enrich_soft2)
            return json_response(create_soft_feed)

        _run_cmd(create_responder, "--patient", str(patient.pk))

        empty_soft_feed = make_feed_payload(
            record="421",
            has_more=False,
            next_cursor="cur-sd-2",
            changes=[
                make_pol_feed_change(
                    record="421",
                    sequence=3,
                    change_type="updated",
                    category="laboratory",
                    exam_name="K",
                    released_at=t_keep,
                    released_at_precision="minute",
                    revision=2,
                    result_id=id_c,
                    content_hash="5" * 64,
                ),
                make_pol_feed_change(
                    record="421",
                    sequence=4,
                    change_type="updated",
                    category="laboratory",
                    exam_name="UREIA",
                    released_at=t_keep,
                    released_at_precision="minute",
                    revision=2,
                    result_id=id_d,
                    content_hash="6" * 64,
                ),
            ],
        )
        _run_cmd(
            lambda *_, **__: json_response(empty_soft_feed),
            "--patient",
            str(patient.pk),
        )
        self.assertEqual(
            LaboratoryReleaseEvent.objects.filter(patient=patient).count(), 1
        )

        # Case 1: Move item from multi-item release back into soft-deleted t_soft with date precision.
        restore_feed = make_feed_payload(
            record="421",
            has_more=False,
            next_cursor="cur-sd-3",
            changes=[
                make_pol_feed_change(
                    record="421",
                    sequence=5,
                    change_type="updated",
                    category="laboratory",
                    exam_name="HB",
                    released_at=t_soft,
                    released_at_precision="date",
                    revision=2,
                    result_id=id_a,
                    content_hash="7" * 64,
                )
            ],
        )
        before_restore = _db_snapshot()
        dry_restore = _run_cmd(
            lambda *_, **__: json_response(restore_feed),
            "--dry-run",
            "--patient",
            str(patient.pk),
        ).getvalue()
        self.assertEqual(_db_snapshot(), before_restore)
        real_restore = _run_cmd(
            lambda *_, **__: json_response(restore_feed),
            "--patient",
            str(patient.pk),
        ).getvalue()
        for token in (
            "created_releases=1",
            "updated_releases=0",
            "created_items=0",
            "updated_items=1",
        ):
            self.assertIn(token, dry_restore)
            self.assertIn(token, real_restore)

        rel_soft = LaboratoryRelease.objects.get(
            patient=patient, group_key=f"lab:{t_soft.astimezone(UTC).isoformat()}"
        )
        self.assertIsNone(rel_soft.last_content_update_at)
        self.assertEqual(rel_soft.released_at_precision, "date")
        self.assertFalse(
            LaboratoryReleaseEvent.all_objects.get(release=rel_soft).is_deleted
        )

        # Case 2: Single-item source created on same page -> previously soft-deleted t_soft2.
        id_e = uuid.uuid4()
        same_page_feed = make_feed_payload(
            record="421",
            has_more=False,
            next_cursor="cur-sd-4",
            changes=[
                make_pol_feed_change(
                    record="421",
                    sequence=6,
                    change_type="created",
                    category="laboratory",
                    exam_name="CR",
                    released_at=t_temp,
                    released_at_precision="minute",
                    result_id=id_e,
                    content_hash="8" * 64,
                ),
                make_pol_feed_change(
                    record="421",
                    sequence=7,
                    change_type="updated",
                    category="laboratory",
                    exam_name="CR",
                    released_at=t_soft2,
                    released_at_precision="date",
                    revision=2,
                    result_id=id_e,
                    content_hash="9" * 64,
                ),
            ],
        )
        enrich_temp = _snap(
            "421",
            [
                make_pol_revision_payload(
                    record="421",
                    category="laboratory",
                    exam_name="CR",
                    released_at=t_temp,
                    released_at_precision="minute",
                    result_id=id_e,
                    content_hash="8" * 64,
                )
            ],
        )

        def same_page_responder(url: str, *_: Any, **__: Any) -> HttpResponse:
            if "/laboratory-results" in url:
                return json_response(enrich_temp)
            return json_response(same_page_feed)

        before_same_page = _db_snapshot()
        dry_same_page = _run_cmd(
            same_page_responder, "--dry-run", "--patient", str(patient.pk)
        ).getvalue()
        self.assertEqual(_db_snapshot(), before_same_page)
        real_same_page = _run_cmd(
            same_page_responder, "--patient", str(patient.pk)
        ).getvalue()
        for token in (
            "created_releases=2",
            "updated_releases=0",
            "created_items=1",
            "updated_items=1",
        ):
            self.assertIn(token, dry_same_page)
            self.assertIn(token, real_same_page)

        rel_soft2 = LaboratoryRelease.objects.get(
            patient=patient, group_key=f"lab:{t_soft2.astimezone(UTC).isoformat()}"
        )
        self.assertIsNone(rel_soft2.last_content_update_at)
        self.assertEqual(rel_soft2.released_at_precision, "date")


class ResetLabSyncCursorsCommandTests(TestCase):
    doctor: EqmdCustomUser

    def setUp(self) -> None:
        super().setUp()
        self.doctor = make_user("reset-cmd-doctor")

    def test_requires_confirm_flag_and_leaves_db_unchanged(self) -> None:
        p1, _ = make_admitted_patient(
            self.doctor, record_number="00430", admission_datetime=B0
        )
        _bootstrap_empty(p1.pk, "430", "cur-keep")
        before = _db_snapshot()
        with self.assertRaises(CommandError) as ctx:
            call_command("reset_lab_sync_cursors")
        self.assertIn("--confirm", str(ctx.exception))
        self.assertEqual(_db_snapshot(), before)

    def test_confirm_resets_states_without_touching_clinical_rows(self) -> None:
        p1, _ = make_admitted_patient(
            self.doctor, record_number="00431", admission_datetime=B0
        )
        p2, _ = make_admitted_patient(
            self.doctor, record_number="00432", admission_datetime=B0
        )
        r1 = B0 + timedelta(hours=2)
        snap1 = _snap("431", [_rev("431", "Hb", "12.0", r1)], changes_cursor="cur-p1")
        _run_cmd(lambda *_, **__: json_response(snap1), "--patient", str(p1.pk))
        _bootstrap_empty(p2.pk, "432", "cur-p2")

        s1_before = LaboratorySyncState.objects.get(patient=p1)
        s2_before = LaboratorySyncState.objects.get(patient=p2)
        clinical_before = (
            LaboratoryRelease.objects.count(),
            LaboratoryReleaseEvent.objects.count(),
            LaboratoryResult.objects.count(),
            LaboratoryResultRevision.objects.count(),
        )

        # Single patient reset first.
        out_one = StringIO()
        call_command(
            "reset_lab_sync_cursors",
            "--confirm",
            "--patient",
            str(p1.pk),
            stdout=out_one,
        )
        s1_after = LaboratorySyncState.objects.get(patient=p1)
        s2_mid = LaboratorySyncState.objects.get(patient=p2)
        self.assertEqual(s1_after.phase, LaboratorySyncState.Phase.BOOTSTRAP)
        self.assertIsNone(s1_after.changes_cursor)
        self.assertEqual(s1_after.generation, s1_before.generation + 1)
        self.assertEqual(s1_after.last_attempt_status, "cutover_reset")
        self.assertEqual(s2_mid.phase, LaboratorySyncState.Phase.READY)
        self.assertEqual(s2_mid.changes_cursor, "cur-p2")

        # Global reset resets remaining READY state too.
        out_all = StringIO()
        call_command("reset_lab_sync_cursors", "--confirm", stdout=out_all)
        s2_after = LaboratorySyncState.objects.get(patient=p2)
        self.assertEqual(s2_after.phase, LaboratorySyncState.Phase.BOOTSTRAP)
        self.assertIsNone(s2_after.changes_cursor)
        self.assertEqual(s2_after.generation, s2_before.generation + 1)
        self.assertEqual(s2_after.last_attempt_status, "cutover_reset")
        self.assertEqual(
            (
                LaboratoryRelease.objects.count(),
                LaboratoryReleaseEvent.objects.count(),
                LaboratoryResult.objects.count(),
                LaboratoryResultRevision.objects.count(),
            ),
            clinical_before,
        )

    def test_global_reset_acquires_advisory_lock(self) -> None:
        from apps.labresults.services.locking import IntegrationAdvisoryLock

        p1, _ = make_admitted_patient(
            self.doctor, record_number="00433", admission_datetime=B0
        )
        _bootstrap_empty(p1.pk, "433", "cur-locked")
        with IntegrationAdvisoryLock() as lock:
            self.assertTrue(lock.acquired)
            with self.assertRaises(CommandError):
                call_command("reset_lab_sync_cursors", "--confirm")
        state = LaboratorySyncState.objects.get(patient=p1)
        self.assertEqual(state.phase, LaboratorySyncState.Phase.READY)
        self.assertEqual(state.changes_cursor, "cur-locked")
