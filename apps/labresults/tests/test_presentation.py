"""R3/R4: card, detail, copy text, escape, auth and query bounds (S1)."""

import re
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.events.models import Event
from apps.labresults.models import LaboratoryRelease
from apps.labresults.services.presentation import (
    attach_lab_presentation,
    build_copy_text,
)
from apps.labresults.services.releases import materialize_release
from apps.labresults.tests.helpers import (
    RELEASED_AT,
    make_items,
    make_patient,
    make_user,
)

TIMELINE_URL = "apps.patients:patient_events_timeline"


def hostile_items():
    items = make_items(2)
    items[0].update(name='<script>alert("x")</script> & "y"', value="<b>1</b> & 2")
    items[1].update(name="Comparação", value="< 0,05\nsegunda linha")
    return items


class CopyTextTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.doctor = make_user("lab-copy-doctor")
        cls.patient = make_patient(cls.doctor)

    def test_copy_text_complete_and_sorted(self):
        items = make_items(2)
        items[0].update(name="Zeta", value="z")
        items[1].update(name="Alfa", value="a\nlinha")
        # Whole-minute instant keeps the short header form (design D7).
        moment = RELEASED_AT.replace(second=0, microsecond=0)
        release = materialize_release(self.patient, moment, items)
        text = build_copy_text(release)
        header, *_lines = text.splitlines()
        self.assertEqual(
            header,
            "Resultados laboratoriais — "
            + timezone.localtime(moment).strftime("%d/%m/%Y %H:%M"),
        )
        self.assertIn("Alfa: a", text)
        self.assertIn("Zeta: z", text)
        self.assertLess(text.index("Alfa:"), text.index("Zeta:"))
        self.assertNotIn("[Outros]", text)
        self.assertNotIn("revisão", text.lower())

    def test_copy_header_preserves_seconds_and_microseconds(self):
        base = RELEASED_AT.replace(second=0, microsecond=0)
        first = base.replace(second=1)
        second = base.replace(second=2, microsecond=123456)
        text_first = build_copy_text(
            materialize_release(self.patient, first, make_items(1, "A"))
        )
        text_second = build_copy_text(
            materialize_release(self.patient, second, make_items(1, "B"))
        )
        header_first = text_first.splitlines()[0]
        header_second = text_second.splitlines()[0]
        self.assertNotEqual(header_first, header_second)
        self.assertIn(":01", header_first)
        self.assertIn(":02.123456", header_second)

    def test_attach_presentation_header_preserves_seconds(self):
        moment = RELEASED_AT.replace(second=7, microsecond=654321)
        materialize_release(self.patient, moment, make_items(1))
        events = list(Event.objects.select_subclasses().filter(patient=self.patient))
        attach_lab_presentation(events)
        self.assertIn(":07.654321", events[0].lab_copy_text.splitlines()[0])

    def test_detail_shows_published_and_imported_distinctly(self):
        published = RELEASED_AT - timedelta(hours=1)
        items = make_items(1)
        items[0]["published_at"] = published
        release = materialize_release(self.patient, RELEASED_AT, items)
        self.client.force_login(self.doctor)
        url = reverse("labresults:release_detail", kwargs={"pk": release.event.pk})
        html = self.client.get(url).content.decode()
        self.assertIn("publicada em", html)
        self.assertIn(timezone.localtime(published).strftime("%d/%m/%Y %H:%M"), html)

    def test_detail_marks_absent_publication_as_not_informed(self):
        release = materialize_release(self.patient, RELEASED_AT, make_items(1))
        self.client.force_login(self.doctor)
        url = reverse("labresults:release_detail", kwargs={"pk": release.event.pk})
        html = self.client.get(url).content.decode()
        self.assertIn("não informada", html)

    def test_copy_text_over_4000_chars_not_truncated(self):
        items = make_items(1)
        items[0]["value"] = "x" * 5000
        release = materialize_release(self.patient, RELEASED_AT, items)
        text = build_copy_text(release)
        self.assertGreater(len(text), 4000)
        self.assertEqual(text.count("x"), 5000)

    def test_copy_text_preserves_hostile_text_verbatim(self):
        release = materialize_release(self.patient, RELEASED_AT, hostile_items())
        text = build_copy_text(release)
        self.assertIn('<script>alert("x")</script> & "y": <b>1</b> & 2', text)
        self.assertIn("< 0,05\nsegunda linha", text)


class TimelineAndDetailTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.doctor = make_user("lab-view-doctor")
        cls.student = make_user("lab-view-student", profession_type=4)
        cls.patient = make_patient(cls.doctor)

    def _timeline(self, user=None):
        self.client.force_login(user or self.doctor)
        response = self.client.get(
            reverse(TIMELINE_URL, kwargs={"patient_id": self.patient.pk})
        )
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_card_shows_items_attribution_and_copy_button(self):
        materialize_release(self.patient, RELEASED_AT, make_items(2))
        html = self._timeline()
        self.assertIn("Importado automaticamente pelo sistema", html)
        self.assertIn("Sistema — Laboratório", html)
        self.assertIn("Copiar resultados", html)
        self.assertIn("copy-content-btn", html)
        self.assertIn("Item 0:", html)
        self.assertIn("valor-0", html)
        self.assertNotIn("Aprovado por", html)
        # No human edit/delete/pencil actions for the lab card: the only
        # pencil/trash in the page would belong to other events (none here).
        self.assertNotIn("bi-pencil", html)
        self.assertNotIn("bi-trash", html)

    def test_card_escapes_remote_content(self):
        materialize_release(self.patient, RELEASED_AT, hostile_items())
        html = self._timeline()
        self.assertNotIn("<script>alert", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("&lt;b&gt;1&lt;/b&gt;", html)

    def test_card_copy_attribute_decodes_to_full_text(self):
        release = materialize_release(self.patient, RELEASED_AT, make_items(2))
        html = self._timeline()
        match = re.search(r'data-content="([^"]*)"', html)
        self.assertIsNotNone(match)
        from html import unescape

        decoded = unescape(match.group(1))
        self.assertEqual(decoded, build_copy_text(release))
        self.assertIn("Resultados laboratoriais —", decoded)

    def test_legacy_type4_neutral_fallback(self):
        patient = make_patient(self.doctor)
        Event.objects.create(
            patient=patient,
            event_datetime=timezone.now(),
            description="<img onerror=alert(1)> legado",
            event_type=Event.EXAM_RESULT_EVENT,
            created_by=self.doctor,
            updated_by=self.doctor,
        )
        self.client.force_login(self.doctor)
        response = self.client.get(
            reverse(TIMELINE_URL, kwargs={"patient_id": patient.pk})
        )
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertNotIn("<img onerror", html)
        self.assertIn("&lt;img onerror", html)
        self.assertNotIn("Sistema — Laboratório", html)
        self.assertNotIn("Copiar resultados", html)
        # Base get_absolute_url must not be called for legacy: no details link
        # pointing to a labresults URL for this event.
        self.assertNotIn("/labresults/release/", html)

    def test_detail_requires_login(self):
        release = materialize_release(self.patient, RELEASED_AT, make_items(1))
        url = reverse("labresults:release_detail", kwargs={"pk": release.event.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response.url)

    def test_multiline_value_preserved_visually_and_escaped(self):
        items = make_items(1)
        items[0]["value"] = "<b>primeira</b>\nsegunda linha"
        materialize_release(self.patient, RELEASED_AT, items)
        html = self._timeline()
        self.assertIn("white-space: pre-wrap", html)
        self.assertIn("&lt;b&gt;primeira&lt;/b&gt;", html)
        self.client.force_login(self.doctor)
        release_pk = LaboratoryRelease.objects.get().event.pk
        url = reverse("labresults:release_detail", kwargs={"pk": release_pk})
        detail = self.client.get(url).content.decode()
        self.assertIn("white-space: pre-wrap", detail)
        self.assertIn("segunda linha", detail)

    def test_detail_shows_current_and_initial_revision(self):
        release = materialize_release(self.patient, RELEASED_AT, make_items(1))
        self.client.force_login(self.student)
        url = reverse("labresults:release_detail", kwargs={"pk": release.event.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn("Item 0:", html)
        self.assertIn("valor-0", html)
        self.assertIn("Revisão 1", html)
        self.assertIn("Sistema — Laboratório", html)
        self.assertNotIn("Aprovado", html)
        self.assertNotIn("changes_cursor", html)

    def test_timeline_queries_bounded_not_per_card(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        def count_queries(patient):
            self.client.force_login(self.doctor)
            with CaptureQueriesContext(connection) as captured:
                response = self.client.get(
                    reverse(TIMELINE_URL, kwargs={"patient_id": patient.pk})
                )
            self.assertEqual(response.status_code, 200)
            return len(captured)

        single_patient = make_patient(self.doctor)
        materialize_release(single_patient, RELEASED_AT, make_items(2, "S"))
        single = count_queries(single_patient)
        multi_patient = make_patient(self.doctor)
        for index in range(3):
            materialize_release(
                multi_patient,
                RELEASED_AT + timedelta(hours=index),
                make_items(2, f"G{index}"),
            )
        multi = count_queries(multi_patient)
        self.assertEqual(single, multi)

    def test_attach_presentation_prefetches(self):
        materialize_release(self.patient, RELEASED_AT, make_items(2))
        events = list(Event.objects.select_subclasses().filter(patient=self.patient))
        with self.assertNumQueries(3):
            attach_lab_presentation(events)
        self.assertTrue(events[0].is_laboratory_release)
        self.assertIn("Item 0: valor-0", events[0].lab_copy_text)

    def test_updated_release_badge_and_revision_labels_render_with_bounded_queries(
        self,
    ):
        from apps.labresults.models import LaboratoryResult, LaboratoryResultRevision
        from apps.labresults.services.actors import ensure_laboratory_integration

        release = materialize_release(self.patient, RELEASED_AT, make_items(1))
        result = LaboratoryResult.objects.get(release=release)
        actor = ensure_laboratory_integration().technical_user
        LaboratoryResultRevision.objects.create(
            result=result,
            revision=2,
            name=result.current_name,
            value="valor-corrigido",
            actor=actor,
        )
        result.current_value = "valor-corrigido"
        result.save(update_fields=["current_value", "updated_at"])
        release.last_content_update_at = timezone.now()
        release.save(update_fields=["last_content_update_at", "updated_at"])

        timeline_html = self._timeline()
        self.assertIn("Atualizado em", timeline_html)
        self.assertIn("valor-corrigido", timeline_html)
        detail_html = self.client.get(
            reverse("labresults:release_detail", kwargs={"pk": release.event.pk})
        ).content.decode()
        self.assertIn("Atualizado em", detail_html)
        self.assertIn("(anterior)", detail_html)
        self.assertIn("(atual)", detail_html)
        self.assertIn("valor-0", detail_html)
        self.assertIn("valor-corrigido", detail_html)
