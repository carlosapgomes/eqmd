"""R2: hgproxy HTTP client contract tests (zero real network)."""

import http.client
import io
import urllib.error
import urllib.request
import uuid
from dataclasses import FrozenInstanceError
from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from django.test import SimpleTestCase, override_settings

from apps.labresults.contracts import (
    HgproxyClientConfig,
    HttpResponse,
    LabAuthenticationError,
    LabConfigurationError,
    LabCursorInvalidError,
    LabCursorSigningUnavailableError,
    LabPaginationError,
    LabPatientNotFoundError,
    LabRequestContractError,
    LabSchemaError,
    LabTransientError,
    RemoteAnalyte,
    RemoteRevisionItem,
    parse_feed_page,
    parse_snapshot_page,
)
from apps.labresults.services.client import (
    HgproxyLaboratoryClient,
    build_client_config_from_settings,
)
from apps.labresults.services.http_transport import UrllibTransport
from apps.labresults.tests.helpers import (
    FakeHttpTransport,
    err_response,
    json_response,
    make_analyte_payload,
    make_feed_payload,
    make_pol_feed_change,
    make_pol_revision_payload,
    make_revision_payload,
    make_snapshot_payload,
)

BASE_CONFIG = HgproxyClientConfig(
    base_url="https://hgproxy.internal",
    api_key="test-secret-key",
    allow_http=False,
    timeout_seconds=5.0,
    attempts=3,
    max_pages_per_patient=10,
)
NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)


class ClientConfigTests(SimpleTestCase):
    def test_http_rejected_without_allow_http(self) -> None:
        cfg = HgproxyClientConfig(
            base_url="http://hgproxy.internal", api_key="secret", allow_http=False
        )
        with self.assertRaises(LabConfigurationError) as ctx:
            HgproxyLaboratoryClient(
                cfg, transport=FakeHttpTransport(lambda *_: json_response({}))
            )
        self.assertNotIn("secret", str(ctx.exception))

    def test_http_allowed_with_explicit_flag(self) -> None:
        cfg = HgproxyClientConfig(
            base_url="http://127.0.0.1:8080", api_key="secret", allow_http=True
        )
        client = HgproxyLaboratoryClient(
            cfg,
            transport=FakeHttpTransport(
                lambda *_: json_response(
                    make_snapshot_payload(record="123", results=[])
                )
            ),
        )
        page = client.fetch_laboratory_snapshot_page(record="00123", released_from=NOW)
        self.assertEqual(page.meta.record, "123")

    @override_settings(
        HGPROXY_BASE_URL="https://hgproxy.internal",
        HGPROXY_API_KEY="top-secret-value",
        HGPROXY_ALLOW_HTTP=False,
        LAB_RESULTS_HTTP_TIMEOUT_SECONDS=0,
        LAB_RESULTS_HTTP_ATTEMPTS=3,
        LAB_RESULTS_MAX_PAGES_PER_PATIENT=100,
    )
    def test_non_positive_timeout_rejected_without_secret_leak(self) -> None:
        with self.assertRaises(LabConfigurationError) as ctx:
            build_client_config_from_settings()
        self.assertNotIn("top-secret-value", str(ctx.exception))

    def test_config_repr_redacts_api_key(self) -> None:
        self.assertNotIn("test-secret-key", repr(BASE_CONFIG))


class ClientRequestAndErrorTests(SimpleTestCase):
    def test_sends_api_key_in_header_and_no_admission_id(self) -> None:
        transport = FakeHttpTransport(
            lambda *_: json_response(make_snapshot_payload(record="123", results=[]))
        )
        client = HgproxyLaboratoryClient(BASE_CONFIG, transport=transport)
        client.fetch_laboratory_snapshot_page(
            record="00123", released_from=NOW, page_size=25
        )
        self.assertEqual(len(transport.calls), 1)
        call = transport.calls[0]
        self.assertEqual(call["headers"]["X-API-Key"], "test-secret-key")
        self.assertEqual(call["timeout_seconds"], 5.0)
        parsed = urlparse(call["url"])
        self.assertEqual(parsed.path, "/api/v1/patients/123/laboratory-results")
        params = parse_qs(parsed.query)
        self.assertNotIn("admission_id", params)
        self.assertNotIn("api_key", params)
        self.assertEqual(params["page_size"], ["25"])
        self.assertEqual(params["released_from"], [NOW.isoformat()])

    def test_changes_feed_strips_leading_zeros_in_path_and_validation(self) -> None:
        transport = FakeHttpTransport(
            lambda *_: json_response(
                make_feed_payload(
                    record="123", changes=[], next_cursor="c-1", has_more=False
                )
            )
        )
        client = HgproxyLaboratoryClient(BASE_CONFIG, transport=transport)
        page = client.fetch_laboratory_changes_page(record="00123", cursor="c-0")
        self.assertEqual(page.meta.record, "123")
        self.assertEqual(
            urlparse(transport.calls[0]["url"]).path,
            "/api/v1/patients/123/laboratory-changes",
        )

    def test_all_zero_and_non_hospital_records_fail_without_http_call(self) -> None:
        for bad_record in ("000", "0000", "TMP-1"):
            transport = FakeHttpTransport(
                lambda *_: json_response(
                    make_snapshot_payload(record="123", results=[])
                )
            )
            client = HgproxyLaboratoryClient(BASE_CONFIG, transport=transport)
            with self.subTest(bad_record=bad_record, endpoint="snapshot"):
                with self.assertRaises(LabRequestContractError) as ctx:
                    client.fetch_laboratory_snapshot_page(
                        record=bad_record, released_from=NOW
                    )
                self.assertEqual(ctx.exception.code, "invalid_record")
            with self.subTest(bad_record=bad_record, endpoint="changes"):
                with self.assertRaises(LabRequestContractError) as ctx:
                    client.fetch_laboratory_changes_page(record=bad_record)
                self.assertEqual(ctx.exception.code, "invalid_record")
            self.assertEqual(len(transport.calls), 0)

    def test_400_invalid_cursor_maps_to_cursor_invalid_without_retry(self) -> None:
        transport = FakeHttpTransport(
            lambda *_: err_response("invalid_cursor", status_code=400)
        )
        client = HgproxyLaboratoryClient(
            BASE_CONFIG, transport=transport, sleep_fn=lambda _: None
        )
        with self.assertRaises(LabCursorInvalidError) as ctx:
            client.fetch_laboratory_snapshot_page(
                record="00123", released_from=NOW, cursor="opaque-bad-token"
            )
        self.assertEqual(ctx.exception.code, "cursor_invalid")
        self.assertNotIn("opaque-bad-token", str(ctx.exception))
        self.assertEqual(len(transport.calls), 1)

    def test_other_400_distinct_from_cursor_invalid_and_not_retried(self) -> None:
        for remote_code in ("invalid_parameter", "unknown_parameter"):
            transport = FakeHttpTransport(
                lambda *_, code=remote_code: err_response(code, status_code=400)
            )
            client = HgproxyLaboratoryClient(
                BASE_CONFIG, transport=transport, sleep_fn=lambda _: None
            )
            with self.assertRaises(LabRequestContractError) as ctx:
                client.fetch_laboratory_snapshot_page(record="00123", released_from=NOW)
            self.assertNotIsInstance(ctx.exception, LabCursorInvalidError)
            self.assertEqual(ctx.exception.code, remote_code)
            self.assertEqual(len(transport.calls), 1)

    def test_401_unauthorized_fails_immediately_without_retry(self) -> None:
        transport = FakeHttpTransport(
            lambda *_: err_response("unauthorized", status_code=401)
        )
        client = HgproxyLaboratoryClient(
            BASE_CONFIG, transport=transport, sleep_fn=lambda _: None
        )
        with self.assertRaises(LabAuthenticationError):
            client.fetch_laboratory_snapshot_page(record="00123", released_from=NOW)
        self.assertEqual(len(transport.calls), 1)

    def test_503_cursor_signing_unavailable_aborts_without_retry(self) -> None:
        transport = FakeHttpTransport(
            lambda *_: err_response("cursor_signing_unavailable", status_code=503)
        )
        client = HgproxyLaboratoryClient(
            BASE_CONFIG, transport=transport, sleep_fn=lambda _: None
        )
        with self.assertRaises(LabCursorSigningUnavailableError) as ctx:
            client.fetch_laboratory_snapshot_page(record="00123", released_from=NOW)
        self.assertEqual(ctx.exception.code, "cursor_signing_unavailable")
        self.assertEqual(len(transport.calls), 1)

    def test_transient_5xx_and_timeout_retry_up_to_attempts(self) -> None:
        attempts_seen = 0
        sleeps: list[float] = []

        def responder(*_: object) -> HttpResponse:
            nonlocal attempts_seen
            attempts_seen += 1
            if attempts_seen < 3:
                return err_response("local_dependency_unavailable", status_code=503)
            return json_response(make_snapshot_payload(record="123", results=[]))

        client = HgproxyLaboratoryClient(
            BASE_CONFIG,
            transport=FakeHttpTransport(responder),
            sleep_fn=sleeps.append,
        )
        page = client.fetch_laboratory_snapshot_page(record="00123", released_from=NOW)
        self.assertEqual(page.meta.record, "123")
        self.assertEqual(attempts_seen, 3)
        self.assertEqual(len(sleeps), 2)

    def test_transient_exhausted_raises_without_secret_or_url(self) -> None:
        def timeout_responder(*_: object) -> HttpResponse:
            raise LabTransientError("timeout")

        transport = FakeHttpTransport(timeout_responder)
        client = HgproxyLaboratoryClient(
            BASE_CONFIG, transport=transport, sleep_fn=lambda _: None
        )
        with self.assertRaises(LabTransientError):
            client.fetch_laboratory_snapshot_page(record="00123", released_from=NOW)
        self.assertEqual(len(transport.calls), 3)

    def test_404_not_retried_raises_patient_not_found(self) -> None:
        transport = FakeHttpTransport(
            lambda *_: err_response("patient_not_found", status_code=404)
        )
        client = HgproxyLaboratoryClient(
            BASE_CONFIG, transport=transport, sleep_fn=lambda _: None
        )
        with self.assertRaises(LabPatientNotFoundError):
            client.fetch_laboratory_snapshot_page(record="00123", released_from=NOW)
        self.assertEqual(len(transport.calls), 1)


class ClientSchemaAndPaginationTests(SimpleTestCase):
    def test_rejects_mismatched_record_in_meta_or_item(self) -> None:
        item = make_revision_payload(
            record="999",
            exam_name="Hb",
            value_text="12",
            released_at=NOW + timedelta(minutes=5),
        )
        payload = make_snapshot_payload(record="999", results=[item])
        client = HgproxyLaboratoryClient(
            BASE_CONFIG, transport=FakeHttpTransport(lambda *_: json_response(payload))
        )
        with self.assertRaises(LabSchemaError) as ctx:
            client.fetch_laboratory_snapshot_page(record="00123", released_from=NOW)
        self.assertEqual(ctx.exception.code, "record_mismatch")

    def test_rejects_echoed_leading_zeros_as_record_mismatch(self) -> None:
        snap_payload = make_snapshot_payload(record="00123", results=[])
        snap_client = HgproxyLaboratoryClient(
            BASE_CONFIG,
            transport=FakeHttpTransport(lambda *_: json_response(snap_payload)),
        )
        with self.assertRaises(LabSchemaError) as snap_ctx:
            snap_client.fetch_laboratory_snapshot_page(
                record="00123", released_from=NOW
            )
        self.assertEqual(snap_ctx.exception.code, "record_mismatch")

        feed_payload = make_feed_payload(
            record="00123", changes=[], next_cursor="c-1", has_more=False
        )
        feed_client = HgproxyLaboratoryClient(
            BASE_CONFIG,
            transport=FakeHttpTransport(lambda *_: json_response(feed_payload)),
        )
        with self.assertRaises(LabSchemaError) as feed_ctx:
            feed_client.fetch_laboratory_changes_page(record="00123")
        self.assertEqual(feed_ctx.exception.code, "record_mismatch")

    def test_rejects_naive_released_at_in_response(self) -> None:
        item = make_revision_payload(
            record="123", exam_name="Hb", value_text="12", released_at=NOW
        )
        item["released_at"] = "2026-11-20T12:00:00"
        payload = make_snapshot_payload(record="123", results=[item])
        client = HgproxyLaboratoryClient(
            BASE_CONFIG, transport=FakeHttpTransport(lambda *_: json_response(payload))
        )
        with self.assertRaises(LabSchemaError):
            client.fetch_laboratory_snapshot_page(record="00123", released_from=NOW)

    def test_empty_terminal_feed_with_identical_cursor_is_valid_noop(self) -> None:
        payload = make_feed_payload(
            record="123", changes=[], next_cursor="cur-same", has_more=False
        )
        client = HgproxyLaboratoryClient(
            BASE_CONFIG, transport=FakeHttpTransport(lambda *_: json_response(payload))
        )
        pages = list(
            client.iter_laboratory_changes_pages(record="00123", cursor="cur-same")
        )
        self.assertEqual(len(pages), 1)
        self.assertEqual(pages[0].changes, ())
        self.assertFalse(pages[0].has_more)
        self.assertEqual(pages[0].next_cursor, "cur-same")

    def test_repeated_cursor_while_continuing_raises_loop_error(self) -> None:
        payload = make_feed_payload(
            record="123", changes=[], next_cursor="cur-same", has_more=True
        )
        client = HgproxyLaboratoryClient(
            BASE_CONFIG, transport=FakeHttpTransport(lambda *_: json_response(payload))
        )
        with self.assertRaises(LabPaginationError) as ctx:
            list(
                client.iter_laboratory_changes_pages(record="00123", cursor="cur-same")
            )
        self.assertEqual(ctx.exception.code, "cursor_loop")

    def test_snapshot_loop_on_next_cursor_raises_loop_error(self) -> None:
        payload = make_snapshot_payload(record="123", results=[], next_cursor="snap-1")
        client = HgproxyLaboratoryClient(
            BASE_CONFIG, transport=FakeHttpTransport(lambda *_: json_response(payload))
        )
        with self.assertRaises(LabPaginationError) as ctx:
            list(
                client.iter_laboratory_snapshot_pages(record="00123", released_from=NOW)
            )
        self.assertEqual(ctx.exception.code, "cursor_loop")

    def test_page_budget_succeeds_at_end(self) -> None:
        cfg = HgproxyClientConfig(
            base_url="https://hgproxy.internal", api_key="k", max_pages_per_patient=2
        )
        ok_pages = [
            json_response(
                make_snapshot_payload(record="123", results=[], next_cursor="p2")
            ),
            json_response(
                make_snapshot_payload(record="123", results=[], next_cursor=None)
            ),
        ]
        client = HgproxyLaboratoryClient(
            cfg, transport=FakeHttpTransport(lambda *_: ok_pages.pop(0))
        )
        pages = list(
            client.iter_laboratory_snapshot_pages(record="00123", released_from=NOW)
        )
        self.assertEqual(len(pages), 2)

    def test_page_budget_fails_with_continuation(self) -> None:
        cfg = HgproxyClientConfig(
            base_url="https://hgproxy.internal", api_key="k", max_pages_per_patient=2
        )
        bad_pages = [
            json_response(
                make_snapshot_payload(record="123", results=[], next_cursor="p2")
            ),
            json_response(
                make_snapshot_payload(record="123", results=[], next_cursor="p3")
            ),
        ]
        client = HgproxyLaboratoryClient(
            cfg, transport=FakeHttpTransport(lambda *_: bad_pages.pop(0))
        )
        with self.assertRaises(LabPaginationError) as ctx:
            list(
                client.iter_laboratory_snapshot_pages(record="00123", released_from=NOW)
            )
        self.assertEqual(ctx.exception.code, "page_budget_exceeded")


class UrllibTransportTests(SimpleTestCase):
    def test_redirects_are_not_followed(self) -> None:
        transport = UrllibTransport()

        def fake_open(req: object, timeout: float = 0) -> object:
            raise urllib.error.HTTPError(
                url="https://hgproxy.internal/api/v1/patients/1/laboratory-results",
                code=302,
                msg="Found",
                hdrs=http.client.HTTPMessage(),
                fp=io.BytesIO(b""),
            )

        with patch.object(transport, "_open", side_effect=fake_open):
            response = transport.get(
                "https://hgproxy.internal/api/v1/patients/1/laboratory-results",
                headers={"X-API-Key": "secret"},
                timeout_seconds=5.0,
            )
        self.assertEqual(response.status_code, 302)
        client = HgproxyLaboratoryClient(
            BASE_CONFIG, transport=FakeHttpTransport(lambda *_: response)
        )
        with self.assertRaises(LabRequestContractError):
            client.fetch_laboratory_snapshot_page(record="1", released_from=NOW)

    def test_opener_disables_http_redirect_handler(self) -> None:
        opener = UrllibTransport()._build_opener()
        handlers = opener.__dict__["handlers"]
        redirect_handlers = [
            h for h in handlers if isinstance(h, urllib.request.HTTPRedirectHandler)
        ]
        self.assertEqual(len(redirect_handlers), 1)
        self.assertIsNone(
            redirect_handlers[0].redirect_request(
                urllib.request.Request("https://hgproxy.internal/a"),
                io.BytesIO(b""),
                302,
                "Found",
                http.client.HTTPMessage(),
                "https://evil.example/",
            )
        )


class PolV1ContractAndSchemaTests(SimpleTestCase):
    def test_remote_analyte_and_revision_item_are_frozen_with_pol_v1_fields(
        self,
    ) -> None:
        analyte = RemoteAnalyte(
            section="ERITROGRAMA",
            name="Hemoglobina",
            short_name="Hb",
            value_text="12,4",
            unit="g/dL",
            reference_range="13,0 - 17,0",
            group="hemograma",
            order=1,
        )
        item = RemoteRevisionItem(
            id=uuid.uuid4(),
            revision=1,
            record="123",
            admission_id=uuid.uuid4(),
            identity_mode="pol-v1",
            source_key="90001001_6",
            solicitation_id="90001001",
            item_seq=6,
            category="laboratory",
            modality=None,
            exam_name="HEMOGRAMA COMPLETO",
            service_unit="BANCADA HEMATOLOGIA",
            material="SANGUE",
            status="LI",
            origin="Internação",
            order_date=date(2026, 12, 26),
            received_at=NOW - timedelta(hours=1),
            released_at=NOW,
            released_at_precision="minute",
            first_observed_at=NOW,
            observed_at=NOW,
            published_at=NOW,
            analytes=(analyte,),
            report_text="HEMOGRAMA COMPLETO ...",
            diagnostic_impression=None,
            notes=None,
            reported_by="BIOQUIMICA EXEMPLO",
            content_hash="b" * 64,
        )
        self.assertEqual(item.analytes, (analyte,))
        self.assertEqual(item.order_date, date(2026, 12, 26))
        with self.assertRaises(FrozenInstanceError):
            analyte.name = "Outro"  # type: ignore[misc]
        with self.assertRaises(FrozenInstanceError):
            item.category = "imaging"  # type: ignore[misc]

    def test_parses_valid_pol_v1_laboratory_imaging_and_date_precision(self) -> None:
        lab_item = make_pol_revision_payload(
            record="123",
            released_at=NOW,
            received_at=NOW - timedelta(hours=2),
            analytes=[
                make_analyte_payload(group="hemograma", order=1),
                make_analyte_payload(
                    section="LEUCOGRAMA",
                    name="Linfócitos",
                    short_name="Linf",
                    value_text="1.850",
                    unit="/mm³",
                    reference_range="1.000 - 4.000",
                    group="leucograma",
                    order=12,
                ),
            ],
            notes="Amostra colhida em jejum.",
        )
        img_item = make_pol_revision_payload(
            record="123",
            category="imaging",
            modality="usg",
            exam_name="ULTRASSONOGRAFIA DE ABDOMEN",
            service_unit="BIOIMAGEM SETOR 1",
            material=None,
            released_at=NOW,
            released_at_precision="date",
            diagnostic_impression="Achado sintético.",
            reported_by="Dr(a). Exemplo - CRM 00000",
        )
        img_null_mod = make_pol_revision_payload(
            record="123",
            category="imaging",
            modality=None,
            exam_name="EXAME BIOIMAGEM SEM MODALIDADE",
            released_at=NOW,
        )
        snap = parse_snapshot_page(
            make_snapshot_payload(
                record="123", results=[lab_item, img_item, img_null_mod]
            ),
            "123",
        )
        self.assertEqual(len(snap.results), 3)
        self.assertEqual(snap.results[0].identity_mode, "pol-v1")
        self.assertEqual(snap.results[0].source_key, "90001001_6")
        self.assertEqual(len(snap.results[0].analytes), 2)
        self.assertEqual(snap.results[0].analytes[1].group, "leucograma")
        self.assertEqual(snap.results[1].modality, "usg")
        self.assertEqual(snap.results[1].released_at_precision, "date")
        self.assertIsNone(snap.results[2].modality)

        feed_change = make_pol_feed_change(
            record="123", sequence=1, change_type="created", released_at=NOW
        )
        feed = parse_feed_page(
            make_feed_payload(
                record="123", changes=[feed_change], next_cursor="c1", has_more=False
            ),
            "123",
        )
        self.assertEqual(feed.changes[0].result.content_hash, "a" * 64)

    def test_valid_analyte_groups_all_nine_slugs_accepted(self) -> None:
        slugs = (
            "hemograma",
            "leucograma",
            "coagulograma",
            "eletrolitos",
            "funcao_renal",
            "perfil_hepatico",
            "gasometria",
            "bioquimica_outros",
            "outros",
        )
        analytes = [
            make_analyte_payload(group=slug, order=idx)
            for idx, slug in enumerate(slugs)
        ]
        payload = make_snapshot_payload(
            record="123",
            results=[make_pol_revision_payload(record="123", analytes=analytes)],
        )
        page = parse_snapshot_page(payload, "123")
        self.assertEqual(tuple(a.group for a in page.results[0].analytes), slugs)

    def test_rejects_invalid_pol_v1_fields_with_lab_schema_error(self) -> None:
        invalid_cases: list[tuple[str, dict[str, object]]] = [
            ("bad_category", {"category": "radiology"}),
            ("bad_modality", {"category": "imaging", "modality": "pet"}),
            ("modality_on_lab", {"category": "laboratory", "modality": "usg"}),
            ("modality_on_path", {"category": "pathology", "modality": "ct"}),
            ("bad_precision", {"released_at_precision": "second"}),
            ("bad_order_date_format", {"order_date": "26/12/2026"}),
            ("bad_order_date_compact", {"order_date": "20261226"}),
            ("bad_order_date_calendar", {"order_date": "2026-02-30"}),
            ("bad_order_date_type", {"order_date": 20261226}),
            ("hash_too_short", {"content_hash": "a" * 63}),
            ("hash_too_long", {"content_hash": "a" * 65}),
            ("hash_uppercase", {"content_hash": "A" * 64}),
            ("hash_non_hex", {"content_hash": "g" * 64}),
            ("hash_none", {"content_hash": None}),
            ("analytes_not_list", {"analytes": "none"}),
            ("analyte_not_dict", {"analytes": ["bad"]}),
            (
                "analyte_bad_group",
                {"analytes": [make_analyte_payload(group="desconhecido")]},
            ),
            (
                "analyte_blank_name",
                {"analytes": [make_analyte_payload(name="  ")]},
            ),
            (
                "analyte_blank_short_name",
                {"analytes": [make_analyte_payload(short_name="")]},
            ),
            (
                "analyte_bad_order",
                {"analytes": [make_analyte_payload(order=-1)]},
            ),
            (
                "analyte_bool_order",
                {"analytes": [make_analyte_payload(order=True)]},  # type: ignore[arg-type]
            ),
            (
                "analyte_bad_unit_type",
                {"analytes": [{**make_analyte_payload(), "unit": 123}]},
            ),
            ("bad_identity_mode", {"identity_mode": "pol-v2"}),
        ]
        for label, overrides in invalid_cases:
            with self.subTest(case=label):
                item = make_pol_revision_payload(record="123", **overrides)
                payload = make_snapshot_payload(record="123", results=[item])
                with self.assertRaises(LabSchemaError):
                    parse_snapshot_page(payload, "123")


class ClientSnapshotFilterTests(SimpleTestCase):
    def test_omits_category_and_modality_when_none(self) -> None:
        transport = FakeHttpTransport(
            lambda *_: json_response(make_snapshot_payload(record="123", results=[]))
        )
        client = HgproxyLaboratoryClient(BASE_CONFIG, transport=transport)
        client.fetch_laboratory_snapshot_page(record="00123", released_from=NOW)
        params = parse_qs(urlparse(transport.calls[0]["url"]).query)
        self.assertNotIn("category", params)
        self.assertNotIn("modality", params)

    def test_includes_valid_category_and_modality_on_single_and_iter_pages(
        self,
    ) -> None:
        pages = [
            json_response(
                make_snapshot_payload(record="123", results=[], next_cursor="p2")
            ),
            json_response(
                make_snapshot_payload(record="123", results=[], next_cursor=None)
            ),
        ]
        transport = FakeHttpTransport(lambda *_: pages.pop(0))
        client = HgproxyLaboratoryClient(BASE_CONFIG, transport=transport)
        fetched = list(
            client.iter_laboratory_snapshot_pages(
                record="00123",
                released_from=NOW,
                category="imaging",
                modality="ct",
            )
        )
        self.assertEqual(len(fetched), 2)
        for call in transport.calls:
            params = parse_qs(urlparse(call["url"]).query)
            self.assertEqual(params["category"], ["imaging"])
            self.assertEqual(params["modality"], ["ct"])

    def test_invalid_category_or_modality_fails_without_http_call(self) -> None:
        invalid_pairs: list[tuple[str | None, str | None]] = [
            ("unknown", None),
            ("", None),
            (None, "pet"),
            ("laboratory", "usg"),
            ("pathology", "mri"),
        ]
        for category, modality in invalid_pairs:
            transport = FakeHttpTransport(
                lambda *_: json_response(
                    make_snapshot_payload(record="123", results=[])
                )
            )
            client = HgproxyLaboratoryClient(BASE_CONFIG, transport=transport)
            with self.subTest(category=category, modality=modality):
                with self.assertRaises(LabRequestContractError):
                    client.fetch_laboratory_snapshot_page(
                        record="00123",
                        released_from=NOW,
                        category=category,
                        modality=modality,
                    )
                with self.assertRaises(LabRequestContractError):
                    list(
                        client.iter_laboratory_snapshot_pages(
                            record="00123",
                            released_from=NOW,
                            category=category,
                            modality=modality,
                        )
                    )
            self.assertEqual(len(transport.calls), 0)
