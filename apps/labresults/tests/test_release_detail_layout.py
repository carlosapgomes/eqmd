"""Shared detail layout and collapsed revision history (lab-007, R1)."""

from datetime import timedelta

from django.test import TestCase
from django.urls import reverse

from apps.labresults.services.releases import materialize_release
from apps.labresults.tests.helpers import (
    RELEASED_AT,
    make_items,
    make_patient,
    make_user,
)

TIMELINE_URL = "apps.patients:patient_events_timeline"
DETAIL_URL = "labresults:release_detail"
HISTORY_ID = "lab-revision-history"
CURRENT_ID = "lab-current-results"


def grouped_items():
    items = make_items(3)
    items[0].update(
        exam_group="hemograma",
        exam_group_label="Hemograma",
        exam_group_order=0,
        exam_item_order=1,
    )
    items[1].update(
        exam_group="hemograma",
        exam_group_label="Hemograma",
        exam_group_order=0,
        exam_item_order=2,
    )
    items[2].update(
        exam_group="eletrolitos",
        exam_group_label="Eletrólitos",
        exam_group_order=2,
        exam_item_order=1,
    )
    return items


class ReleaseDetailLayoutTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.doctor = make_user("lab-layout-doctor")
        cls.patient = make_patient(cls.doctor)
        cls.release = materialize_release(cls.patient, RELEASED_AT, grouped_items())
        cls.timeline_url = reverse(TIMELINE_URL, kwargs={"patient_id": cls.patient.pk})

    def _detail(self, release=None):
        self.client.force_login(self.doctor)
        response = self.client.get(
            reverse(DETAIL_URL, kwargs={"pk": (release or self.release).event.pk})
        )
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def _history_start(self, html):
        return html.index(f'id="{HISTORY_ID}"')

    def _toggle_tag(self, html):
        """Opening tag of the history control (the base layout has other toggles)."""
        target = html.index(f'data-bs-target="#{HISTORY_ID}"')
        return html[html.rfind("<button", 0, target) : html.find(">", target)]

    def test_breadcrumb_and_back_action_lead_to_timeline(self):
        html = self._detail()
        self.assertIn('aria-label="breadcrumb"', html)
        self.assertIn("Timeline do Paciente", html)
        self.assertIn(f'href="{self.timeline_url}"', html)
        active = f"{self.patient.name} - "
        self.assertIn(active, html)
        self.assertIn("Voltar", html)
        self.assertIn("bi-arrow-left", html)

    def test_patient_context_and_release_metadata_are_rendered(self):
        html = self._detail()
        self.assertIn("patient-context-summary", html)
        self.assertIn("Importado automaticamente pelo sistema", html)
        self.assertIn("Sistema — Laboratório", html)
        self.assertIn(RELEASED_AT.strftime("%d/%m/%Y"), html)

    def test_copy_button_precedes_current_results(self):
        html = self._detail()
        self.assertIn("Copiar resultados", html)
        self.assertIn("copy-content-btn", html)
        self.assertLess(html.index("copy-content-btn"), html.index(CURRENT_ID))

    def test_history_is_collapsed_after_current_results(self):
        html = self._detail()
        start = self._history_start(html)
        tag = self._toggle_tag(html)
        self.assertIn('data-bs-toggle="collapse"', tag)
        self.assertIn(f'aria-controls="{HISTORY_ID}"', tag)
        self.assertIn('aria-expanded="false"', tag)
        self.assertNotIn('aria-expanded="true"', tag)
        self.assertIn(f'<div class="collapse" id="{HISTORY_ID}">', html)
        self.assertLess(html.index(CURRENT_ID), start)
        self.assertLess(html.index("valor-0"), start)
        self.assertGreater(html.index("Revisão 1"), start)
        self.assertGreater(html.index("publicada em"), start)

    def test_history_is_the_last_card_of_the_page(self):
        html = self._detail()
        start = self._history_start(html)
        last_card = html.rfind('class="card shadow-sm')
        self.assertGreater(last_card, html.index(CURRENT_ID))
        self.assertLess(last_card, start)
        self.assertLess(start, html.index("<footer"))

    def test_groups_keep_the_same_order_in_both_sections(self):
        html = self._detail()
        start = self._history_start(html)
        current, history = html[:start], html[start:]
        self.assertLess(current.index("Hemograma"), current.index("Eletrólitos"))
        self.assertLess(history.index("Hemograma"), history.index("Eletrólitos"))

    def test_single_group_renders_without_headers_in_both_sections(self):
        release = materialize_release(
            self.patient, RELEASED_AT - timedelta(hours=1), make_items(2)
        )
        html = self._detail(release)
        self.assertNotIn("Outros", html)
        self.assertNotIn(">Hemograma<", html)
        self.assertEqual(html.count(f'id="{HISTORY_ID}"'), 1)

    def test_detail_offers_no_write_actions(self):
        html = self._detail()
        self.assertNotIn("bi-pencil", html)
        self.assertNotIn("bi-trash", html)
        self.assertNotIn("Aprovado por", html)


class PolV1ReleaseDetailTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.doctor = make_user("pol-detail-doctor")
        cls.patient = make_patient(cls.doctor)

    def test_pol_v1_laboratory_detail_breakdown_collapsible_report_and_history(self):
        import uuid as _uuid

        from django.utils import timezone

        from apps.labresults.contracts import HgproxyClientConfig
        from apps.labresults.services.client import HgproxyLaboratoryClient
        from apps.labresults.services.incremental import (
            sync_patient_context_incremental,
        )
        from apps.labresults.tests.helpers import (
            FakeHttpTransport,
            bootstrap_ready_context,
            json_response,
            make_admitted_patient,
            make_analyte_payload,
            make_feed_payload,
            make_pol_feed_change,
            make_pol_revision_payload,
        )

        patient, _ = make_admitted_patient(
            self.doctor,
            record_number="00991",
            admission_datetime=RELEASED_AT - timedelta(days=2),
        )
        exam1_id = _uuid.uuid4()
        exam2_id = _uuid.uuid4()
        date_moment = timezone.localtime(RELEASED_AT).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        received = RELEASED_AT - timedelta(hours=3)
        ctx = bootstrap_ready_context(
            patient,
            "991",
            RELEASED_AT - timedelta(days=2),
            items=[
                make_pol_revision_payload(
                    record="991",
                    result_id=exam1_id,
                    exam_name="HEMOGRAMA COMPLETO",
                    solicitation_id="90001001",
                    item_seq=1,
                    service_unit="BANCADA HEMATOLOGIA",
                    received_at=received,
                    released_at=date_moment,
                    released_at_precision="date",
                    reported_by="DR. LAUDADOR - CRM 111",
                    notes="Nota do hemograma",
                    report_text="TEXTO INTEGRAL DO HEMOGRAMA",
                    analytes=[
                        make_analyte_payload(
                            name="Hemoglobina",
                            short_name="Hb",
                            value_text="11,2",
                            unit="g/dL",
                            reference_range="13,0 - 17,0",
                            group="hemograma",
                            order=1,
                        )
                    ],
                    content_hash="1" * 64,
                ),
                make_pol_revision_payload(
                    record="991",
                    result_id=exam2_id,
                    exam_name="HEMOCULTURA",
                    solicitation_id="90001002",
                    item_seq=2,
                    service_unit="MICROBIOLOGIA",
                    received_at=received,
                    released_at=date_moment,
                    released_at_precision="date",
                    reported_by=None,
                    analytes=[],
                    report_text="Amostra negativa parcial.",
                    content_hash="2" * 64,
                ),
            ],
            changes_cursor="cur-pol-0",
        )
        refined_moment = RELEASED_AT + timedelta(minutes=15)
        feed = make_feed_payload(
            record="991",
            has_more=False,
            next_cursor="cur-pol-1",
            changes=[
                make_pol_feed_change(
                    record="991",
                    sequence=1,
                    change_type="updated",
                    revision=2,
                    result_id=exam1_id,
                    exam_name="HEMOGRAMA COMPLETO",
                    solicitation_id="90001001",
                    item_seq=1,
                    service_unit="BANCADA HEMATOLOGIA",
                    received_at=received,
                    released_at=refined_moment,
                    released_at_precision="minute",
                    reported_by="DR. LAUDADOR - CRM 111",
                    notes="Nota do hemograma",
                    report_text="TEXTO INTEGRAL DO HEMOGRAMA REV 2",
                    analytes=[
                        make_analyte_payload(
                            name="Hemoglobina",
                            short_name="Hb",
                            value_text="12,5",
                            unit="g/dL",
                            reference_range="13,0 - 17,0",
                            group="hemograma",
                            order=1,
                        )
                    ],
                    content_hash="3" * 64,
                )
            ],
        )
        cfg = HgproxyClientConfig(
            base_url="https://hgproxy.internal",
            api_key="test-key",
            attempts=2,
            max_pages_per_patient=50,
        )
        client = HgproxyLaboratoryClient(
            cfg, transport=FakeHttpTransport(lambda *_: json_response(feed))
        )
        sync_patient_context_incremental(client, ctx)

        from apps.labresults.models import LaboratoryResult
        from apps.labresults.services.presentation import format_release_instant

        release = LaboratoryResult.objects.get(external_result_id=exam1_id).release
        release2 = LaboratoryResult.objects.get(external_result_id=exam2_id).release
        self.assertNotEqual(release.pk, release2.pk)
        received_display = format_release_instant(received)
        expected_date = date_moment.strftime("%d/%m/%Y")

        self.client.force_login(self.doctor)
        html = self.client.get(
            reverse(DETAIL_URL, kwargs={"pk": release.event.pk})
        ).content.decode()

        current_start = html.index(f'id="{CURRENT_ID}"')
        history_start = html.index(f'id="{HISTORY_ID}"')
        current = html[current_start:history_start]
        history = html[history_start:]

        self.assertIn("Resultados Laboratoriais", html)
        self.assertIn("Hb: 12,5 g/dL;", current)
        self.assertIn("HEMOGRAMA COMPLETO", current)
        self.assertIn(f"Recebido em: {received_display}", current)
        self.assertIn("90001001", current)
        self.assertIn("BANCADA HEMATOLOGIA", current)
        self.assertIn("DR. LAUDADOR - CRM 111", current)
        self.assertIn("13,0 - 17,0", current)
        self.assertIn("Nota do hemograma", current)
        self.assertIn("TEXTO INTEGRAL DO HEMOGRAMA REV 2", current)
        self.assertIn('aria-expanded="false"', current)
        self.assertIn('aria-controls="lab-exam-report-1"', current)
        self.assertIn('id="lab-exam-report-1"', current)

        rev1_block = history[history.index("Revisão 1") : history.index("Revisão 2")]
        self.assertIn(f"liberação {expected_date}", rev1_block)
        self.assertNotIn(f"liberação {expected_date} 00:00", rev1_block)
        self.assertIn("Revisão 1", history)
        self.assertIn("Revisão 2", history)
        self.assertIn("11,2 g/dL", history)
        self.assertIn("12,5 g/dL", history)

        html2 = self.client.get(
            reverse(DETAIL_URL, kwargs={"pk": release2.event.pk})
        ).content.decode()
        current2_start = html2.index(f'id="{CURRENT_ID}"')
        history2_start = html2.index(f'id="{HISTORY_ID}"')
        current2 = html2[current2_start:history2_start]
        self.assertIn(expected_date, html2[:current2_start])
        self.assertNotIn(f"{expected_date} 00:00", html2[:current2_start])
        self.assertIn("HEMOCULTURA", current2)
        self.assertIn(f"Recebido em: {received_display}", current2)
        self.assertIn("90001002", current2)
        self.assertIn("MICROBIOLOGIA", current2)
        self.assertIn("Amostra negativa parcial.", current2)
        self.assertNotIn('data-bs-target="#lab-exam-report-', current2)

    def test_pol_v1_imaging_detail_layout_and_history(self):
        import uuid as _uuid

        from apps.labresults.contracts import HgproxyClientConfig
        from apps.labresults.models import LaboratoryResult
        from apps.labresults.services.client import HgproxyLaboratoryClient
        from apps.labresults.services.incremental import (
            sync_patient_context_incremental,
        )
        from apps.labresults.services.presentation import format_release_instant
        from apps.labresults.tests.helpers import (
            FakeHttpTransport,
            bootstrap_ready_context,
            json_response,
            make_admitted_patient,
            make_feed_payload,
            make_pol_feed_change,
            make_pol_revision_payload,
        )

        patient, _ = make_admitted_patient(
            self.doctor,
            record_number="00992",
            admission_datetime=RELEASED_AT - timedelta(days=2),
        )
        exam_id = _uuid.uuid4()
        received = RELEASED_AT - timedelta(hours=1)
        received_display = format_release_instant(received)
        ctx = bootstrap_ready_context(
            patient,
            "992",
            RELEASED_AT - timedelta(days=2),
            items=[
                make_pol_revision_payload(
                    record="992",
                    result_id=exam_id,
                    exam_name="TOMOGRAFIA DE TORAX",
                    solicitation_id="9000555",
                    item_seq=1,
                    service_unit="TOMOGRAFIA",
                    material=None,
                    category="imaging",
                    modality="ct",
                    received_at=received,
                    released_at=RELEASED_AT,
                    analytes=[],
                    diagnostic_impression="Sem derrame pleural (rev 1).",
                    notes="Exame sem contraste.",
                    report_text="Laudo inicial da tomografia de tórax.",
                    reported_by="DR. IMAGEM - CRM 9999",
                    content_hash="4" * 64,
                )
            ],
            changes_cursor="cur-img-0",
        )
        feed = make_feed_payload(
            record="992",
            has_more=False,
            next_cursor="cur-img-1",
            changes=[
                make_pol_feed_change(
                    record="992",
                    sequence=1,
                    change_type="updated",
                    revision=2,
                    result_id=exam_id,
                    exam_name="TOMOGRAFIA DE TORAX",
                    solicitation_id="9000555",
                    item_seq=1,
                    service_unit="TOMOGRAFIA",
                    material=None,
                    category="imaging",
                    modality="ct",
                    received_at=received,
                    released_at=RELEASED_AT,
                    analytes=[],
                    diagnostic_impression="Sem derrame pleural.",
                    notes="Exame sem contraste.",
                    report_text="Laudo detalhado da tomografia de tórax.",
                    reported_by="DR. IMAGEM - CRM 9999",
                    content_hash="5" * 64,
                )
            ],
        )
        cfg = HgproxyClientConfig(
            base_url="https://hgproxy.internal",
            api_key="test-key",
            attempts=2,
            max_pages_per_patient=50,
        )
        client = HgproxyLaboratoryClient(
            cfg, transport=FakeHttpTransport(lambda *_: json_response(feed))
        )
        sync_patient_context_incremental(client, ctx)

        release = LaboratoryResult.objects.get(external_result_id=exam_id).release
        self.client.force_login(self.doctor)
        html = self.client.get(
            reverse(DETAIL_URL, kwargs={"pk": release.event.pk})
        ).content.decode()
        current_start = html.index(f'id="{CURRENT_ID}"')
        history_start = html.index(f'id="{HISTORY_ID}"')
        meta_and_current = html[:history_start]
        current = html[current_start:history_start]
        history = html[history_start:]

        self.assertIn("Bioimagem — TC", meta_and_current)
        self.assertIn("Sistema — Bioimagem", meta_and_current)
        self.assertNotIn("Resultados Laboratoriais", html)
        self.assertNotIn("Sistema — Laboratório", meta_and_current)
        self.assertIn("Recebimento:", meta_and_current)
        self.assertIn(received_display, meta_and_current)
        self.assertIn("9000555", meta_and_current)
        self.assertIn("TOMOGRAFIA", meta_and_current)

        self.assertIn("TOMOGRAFIA DE TORAX", current)
        self.assertIn("Sem derrame pleural.", current)
        self.assertIn("Exame sem contraste.", current)
        meta_start = html.index("<!-- Release metadata -->")
        body_before_history = html[meta_start:history_start]
        self.assertIn("DR. IMAGEM - CRM 9999", current)
        self.assertEqual(body_before_history.count("Laudado por:"), 1)
        self.assertEqual(body_before_history.count("DR. IMAGEM - CRM 9999"), 1)
        self.assertEqual(current.count("TC"), 1)
        self.assertIn("Laudo detalhado da tomografia de tórax.", current)
        self.assertIn('aria-expanded="false"', current)
        self.assertIn('aria-controls="lab-report-detail"', current)
        self.assertIn('id="lab-report-detail"', current)

        self.assertIn("Revisão 1", history)
        self.assertIn("Revisão 2", history)
        self.assertIn("Sem derrame pleural (rev 1).", history)
        self.assertIn("Laudo inicial da tomografia de tórax.", history)
        self.assertIn("Sem derrame pleural.", history)
        self.assertIn("Laudo detalhado da tomografia de tórax.", history)
        self.assertIn("Exame sem contraste.", history)
        self.assertIn("DR. IMAGEM - CRM 9999", history)

        last_card = html.rfind('class="card shadow-sm')
        self.assertGreater(last_card, current_start)
        self.assertLess(last_card, history_start)
