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
    items[0].update(exam_group="hemograma", exam_group_label="Hemograma",
                    exam_group_order=0, exam_item_order=1)
    items[1].update(exam_group="hemograma", exam_group_label="Hemograma",
                    exam_group_order=0, exam_item_order=2)
    items[2].update(exam_group="eletrolitos", exam_group_label="Eletrólitos",
                    exam_group_order=2, exam_item_order=1)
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
        return html[html.rfind("<button", 0, target):html.find(">", target)]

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
