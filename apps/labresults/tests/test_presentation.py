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


class PolV1PresentationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.doctor = make_user("pol-pres-doctor")
        cls.patient = make_patient(cls.doctor)

    def _pol_item(self, **overrides):
        import uuid as _uuid

        from apps.labresults.tests.helpers import make_analyte_payload

        category = overrides.pop("category", "laboratory")
        analytes = overrides.pop(
            "analytes",
            [make_analyte_payload()] if category == "laboratory" else [],
        )
        base = {
            "external_result_id": _uuid.uuid4(),
            "name": overrides.pop("exam_name", "HEMOGRAMA COMPLETO"),
            "value": "",
            "revision": 1,
            "identity_mode": "pol-v1",
            "category": category,
            "modality": None,
            "source_key": "90001001_1",
            "solicitation_id": "90001001",
            "item_seq": 1,
            "service_unit": "BANCADA HEMATOLOGIA",
            "material": "SANGUE" if category == "laboratory" else None,
            "status": "LI",
            "origin": "Internação",
            "order_date": RELEASED_AT.date(),
            "received_at": RELEASED_AT - timedelta(hours=2),
            "released_at_precision": "minute",
            "analytes": analytes,
            "report_text": "Laudo completo sintetico.",
            "diagnostic_impression": None,
            "notes": None,
            "reported_by": "RESPONSAVEL EXEMPLO - CRM 0000",
            "content_hash": "a" * 64,
        }
        base.update(overrides)
        return base

    def test_date_precision_omits_00_00_in_copy_card_and_detail(self):
        from html import unescape

        from apps.labresults.services.presentation import format_release_instant

        local_midnight = timezone.localtime(RELEASED_AT).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        self.assertEqual(
            format_release_instant(local_midnight, "date"),
            local_midnight.strftime("%d/%m/%Y"),
        )
        release = materialize_release(
            self.patient,
            local_midnight,
            [self._pol_item(released_at_precision="date")],
        )
        copy_text = build_copy_text(release)
        expected_date = local_midnight.strftime("%d/%m/%Y")
        self.assertTrue(copy_text.startswith(f"Laboratório — {expected_date}\n"))
        self.assertNotIn("00:00", copy_text)

        self.client.force_login(self.doctor)
        timeline_html = self.client.get(
            reverse(TIMELINE_URL, kwargs={"patient_id": self.patient.pk})
        ).content.decode()
        card_start = timeline_html.index(
            f'aria-labelledby="event-{release.event.pk}-title"'
        )
        card_html = timeline_html[
            card_start : timeline_html.index("</article>", card_start)
        ]
        self.assertIn("Laboratório", card_html)
        self.assertIn(expected_date, card_html)
        self.assertNotIn("00:00", card_html)

        detail_html = self.client.get(
            reverse("labresults:release_detail", kwargs={"pk": release.event.pk})
        ).content.decode()
        self.assertIn(expected_date, detail_html)
        self.assertNotIn("00:00", detail_html)
        card_match = re.search(r'data-content="([^"]*)"', card_html)
        detail_match = re.search(r'data-content="([^"]*)"', detail_html)
        assert card_match is not None and detail_match is not None
        self.assertEqual(unescape(card_match.group(1)), copy_text)
        self.assertEqual(unescape(detail_match.group(1)), copy_text)

    def test_subtype_headers_and_modalities_for_imaging_pathology_other(self):
        from html import unescape

        cases = [
            ("imaging", "ct", "Bioimagem — TC", "TC"),
            ("imaging", "usg", "Bioimagem — USG", "USG"),
            ("imaging", "xray", "Bioimagem — RX", "RX"),
            ("imaging", "mri", "Bioimagem — RM", "RM"),
            ("imaging", "echo", "Bioimagem — ECO", "ECO"),
            ("imaging", None, "Bioimagem", None),
            ("pathology", None, "Anatomia Patológica", None),
            ("other", None, "Outros", None),
        ]
        self.client.force_login(self.doctor)
        for idx, (category, modality, expected_header, expected_badge) in enumerate(
            cases
        ):
            patient = make_patient(self.doctor)
            moment = (RELEASED_AT + timedelta(minutes=idx)).replace(
                second=0, microsecond=0
            )
            release = materialize_release(
                patient,
                moment,
                [
                    self._pol_item(
                        category=category,
                        modality=modality,
                        exam_name=f"Exame {category} {idx}",
                        diagnostic_impression="Conclusao sintetica",
                        notes="Nota adicional",
                        report_text="Texto integral do laudo completo.",
                    )
                ],
            )
            copy_text = build_copy_text(release)
            self.assertTrue(copy_text.startswith(f"{expected_header} — "))
            self.assertIn(f"Exame {category} {idx}", copy_text)
            self.assertIn("Conclusao sintetica", copy_text)
            self.assertIn("Nota adicional", copy_text)
            self.assertIn("Texto integral do laudo completo.", copy_text)
            self.assertIn("RESPONSAVEL EXEMPLO - CRM 0000", copy_text)

            timeline_html = self.client.get(
                reverse(TIMELINE_URL, kwargs={"patient_id": patient.pk})
            ).content.decode()
            card_start = timeline_html.index(
                f'aria-labelledby="event-{release.event.pk}-title"'
            )
            card_html = timeline_html[
                card_start : timeline_html.index("</article>", card_start)
            ]
            self.assertIn(expected_header, card_html)
            if expected_badge:
                self.assertIn(expected_badge, card_html)
            self.assertIn(f"Exame {category} {idx}", card_html)
            self.assertIn("Conclusao sintetica", card_html)
            self.assertIn("Nota adicional", card_html)
            self.assertIn("RESPONSAVEL EXEMPLO - CRM 0000", card_html)
            self.assertIn('aria-expanded="false"', card_html)
            self.assertIn("aria-controls=", card_html)
            self.assertNotIn("Resultados Laboratoriais", card_html)
            self.assertNotIn("Sistema — Laboratório", card_html)

            detail_html = self.client.get(
                reverse("labresults:release_detail", kwargs={"pk": release.event.pk})
            ).content.decode()
            card_match = re.search(r'data-content="([^"]*)"', card_html)
            detail_match = re.search(r'data-content="([^"]*)"', detail_html)
            assert card_match is not None and detail_match is not None
            self.assertEqual(unescape(card_match.group(1)), copy_text)
            self.assertEqual(unescape(detail_match.group(1)), copy_text)

    def test_non_lab_omits_reported_by_when_none_and_escapes_hostile_fields(self):
        release = materialize_release(
            self.patient,
            RELEASED_AT,
            [
                self._pol_item(
                    category="imaging",
                    modality="usg",
                    exam_name='<script>alert("exam")</script>',
                    diagnostic_impression='<b>Achado</b> & "imp"',
                    notes="<img src=x onerror=alert(1)>",
                    report_text='<script>alert("rep")</script> linha',
                    reported_by=None,
                )
            ],
        )
        copy_text = build_copy_text(release)
        self.assertNotIn("Laudado por", copy_text)

        self.client.force_login(self.doctor)
        timeline_html = self.client.get(
            reverse(TIMELINE_URL, kwargs={"patient_id": self.patient.pk})
        ).content.decode()
        card_start = timeline_html.index(
            f'aria-labelledby="event-{release.event.pk}-title"'
        )
        card_html = timeline_html[
            card_start : timeline_html.index("</article>", card_start)
        ]
        self.assertNotIn("Laudado por", card_html)
        self.assertNotIn('<script>alert("exam")', card_html)
        self.assertNotIn('<script>alert("rep")', card_html)
        self.assertNotIn("<img src=x", card_html)
        self.assertIn("&lt;script&gt;alert", card_html)
        self.assertIn("&lt;b&gt;Achado&lt;/b&gt;", card_html)

        detail_html = self.client.get(
            reverse("labresults:release_detail", kwargs={"pk": release.event.pk})
        ).content.decode()
        self.assertNotIn("Laudado por", detail_html)
        self.assertNotIn('<script>alert("exam")', detail_html)
        self.assertNotIn('<script>alert("rep")', detail_html)
        self.assertIn("&lt;script&gt;alert", detail_html)

    def test_mixed_natural_v1_and_pol_v1_laboratory_preserves_legacy_value(self):
        from html import unescape

        from apps.labresults.tests.helpers import make_analyte_payload

        legacy_item = make_items(1, "Sódio")[0]
        legacy_item.update(
            name="Sódio",
            value='<script>alert("leg")</script> 139 mEq/L',
            exam_group="eletrolitos",
            exam_group_label="Eletrólitos",
            exam_group_order=2,
            exam_item_order=1,
        )
        legacy_release = materialize_release(self.patient, RELEASED_AT, [legacy_item])
        pol_release = materialize_release(
            self.patient,
            RELEASED_AT,
            [
                self._pol_item(
                    exam_name="HEMOGRAMA COMPLETO",
                    analytes=[
                        make_analyte_payload(
                            name="Hemoglobina",
                            short_name="Hb",
                            value_text="12,4",
                            unit="g/dL",
                            group="hemograma",
                            order=1,
                        )
                    ],
                )
            ],
        )
        self.assertEqual(pol_release.pk, legacy_release.pk)

        copy_text = build_copy_text(pol_release)
        self.assertIn("Hb: 12,4 g/dL;", copy_text)
        self.assertIn("[Sódio]", copy_text)
        self.assertIn('<script>alert("leg")</script> 139 mEq/L', copy_text)

        self.client.force_login(self.doctor)
        timeline_html = self.client.get(
            reverse(TIMELINE_URL, kwargs={"patient_id": self.patient.pk})
        ).content.decode()
        card_start = timeline_html.index(
            f'aria-labelledby="event-{pol_release.event.pk}-title"'
        )
        card_html = timeline_html[
            card_start : timeline_html.index("</article>", card_start)
        ]
        self.assertIn("Hb: 12,4 g/dL;", card_html)
        self.assertIn("Sódio", card_html)
        self.assertIn(
            "&lt;script&gt;alert(&quot;leg&quot;)&lt;/script&gt; 139 mEq/L", card_html
        )
        self.assertNotIn('<script>alert("leg")', card_html)

        detail_html = self.client.get(
            reverse("labresults:release_detail", kwargs={"pk": pol_release.event.pk})
        ).content.decode()
        current_start = detail_html.index('id="lab-current-results"')
        history_start = detail_html.index('id="lab-revision-history"')
        current_html = detail_html[current_start:history_start]
        self.assertIn("Hb: 12,4 g/dL;", current_html)
        self.assertIn("Sódio", current_html)
        self.assertIn(
            "&lt;script&gt;alert(&quot;leg&quot;)&lt;/script&gt; 139 mEq/L",
            current_html,
        )
        self.assertNotIn('<script>alert("leg")', detail_html)

        card_match = re.search(r'data-content="([^"]*)"', card_html)
        detail_match = re.search(r'data-content="([^"]*)"', detail_html)
        assert card_match is not None and detail_match is not None
        self.assertEqual(unescape(card_match.group(1)), copy_text)
        self.assertEqual(unescape(detail_match.group(1)), copy_text)
