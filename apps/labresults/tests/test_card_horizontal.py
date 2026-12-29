"""S2/R1-R3: horizontal timeline card, char-limit collapse and summary."""

import re
from html import unescape

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import EqmdCustomUser
from apps.events.models import Event
from apps.labresults.models import LaboratoryRelease, LaboratoryReleaseEvent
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
from apps.patients.models import Patient

TIMELINE_URL = "apps.patients:patient_events_timeline"


def _item(name: str, value: str, **extra: object) -> dict[str, object]:
    row = make_items(1, name, **extra)[0]
    row["name"] = name
    row["value"] = value
    return row


def _grouped(name: str, value: str, order: int) -> dict[str, object]:
    return _item(
        name,
        value,
        exam_short_name=name,
        exam_group="hemograma",
        exam_group_label="Hemograma",
        exam_group_order=0,
        exam_item_order=order,
    )


class CardHorizontalTests(TestCase):
    doctor: EqmdCustomUser
    patient: Patient

    @classmethod
    def setUpTestData(cls) -> None:
        cls.doctor = make_user("card-horiz-doc")
        cls.patient = make_patient(cls.doctor)

    def _card_html(self, release: LaboratoryRelease) -> str:
        self.client.force_login(self.doctor)
        event_pk = LaboratoryReleaseEvent.objects.get(release=release).pk
        html = self.client.get(
            reverse(TIMELINE_URL, kwargs={"patient_id": self.patient.pk})
        ).content.decode()
        start = html.index(f'aria-labelledby="event-{event_pk}-title"')
        return html[start : html.index("</article>", start)]

    def _attach(self, release: LaboratoryRelease) -> Event:
        events = list(Event.objects.select_subclasses().filter(patient=self.patient))
        with self.assertNumQueries(3):
            attach_lab_presentation(events)
        matched = [e for e in events if e.lab_release.pk == release.pk]
        self.assertEqual(len(matched), 1)
        return matched[0]

    def test_char_limit_constant_is_110(self) -> None:
        from apps.labresults.services.presentation import CARD_HORIZONTAL_CHAR_LIMIT

        self.assertEqual(CARD_HORIZONTAL_CHAR_LIMIT, 110)

    def test_char_limit_constant_and_boundary_110_111(self) -> None:
        for value_len, collapsed, summary in (
            (105, False, "1 resultado"),
            (106, True, "1 resultado"),
        ):
            patient = make_patient(self.doctor)
            materialize_release(
                patient,
                RELEASED_AT,
                [_item("Hemoglobina", "x" * value_len, exam_short_name="Hb")],
            )
            events = list(Event.objects.select_subclasses().filter(patient=patient))
            attach_lab_presentation(events)
            expected = f"Hb: {'x' * value_len};"
            self.assertEqual(len(expected), 110 if value_len == 105 else 111)
            self.assertTrue(events[0].lab_horizontal)
            self.assertEqual(events[0].lab_horizontal_text, expected)
            self.assertEqual(events[0].lab_collapsed, collapsed)
            self.assertEqual(events[0].lab_summary, summary)
            self.assertNotIn("·", events[0].lab_summary)
        from apps.labresults.services.presentation import CARD_HORIZONTAL_CHAR_LIMIT

        self.assertEqual(CARD_HORIZONTAL_CHAR_LIMIT, 110)

    def test_horizontal_inline_up_to_limit_visible_without_toggle(self) -> None:
        items = [
            _grouped("Hb", "9,8", 1),
            _grouped("Ht", "30,1", 2),
            _grouped("Leuco", "7.940", 3),
        ]
        release = materialize_release(self.patient, RELEASED_AT, items)
        event = self._attach(release)
        self.assertFalse(event.lab_collapsed)
        card = self._card_html(release)
        self.assertIn('<p class="lab-horizontal-text"', card)
        self.assertIn("Hb: 9,8; Ht: 30,1; Leuco: 7.940;", card)
        self.assertEqual(event.lab_horizontal_text, "Hb: 9,8; Ht: 30,1; Leuco: 7.940;")
        self.assertNotIn("<h4", card)
        self.assertNotIn("<ul", card)
        self.assertNotIn('data-bs-toggle="collapse"', card)
        self.assertNotIn('aria-expanded="false"', card)
        self.assertNotIn("lab-collapse-toggle", card)
        self.assertNotIn(f'id="lab-items-{event.pk}"', card)

    def test_horizontal_above_limit_collapsed_count_only_summary(self) -> None:
        items = [_grouped("Hb", "9,8", 1), _grouped("Ht", "30,1", 2)]
        items.append(_grouped("Leuco", "y" * 200, 3))
        release = materialize_release(self.patient, RELEASED_AT, items)
        release.last_content_update_at = timezone.now()
        release.save(update_fields=["last_content_update_at", "updated_at"])
        event = self._attach(release)
        self.assertTrue(event.lab_collapsed)
        self.assertEqual(event.lab_summary, "3 resultados")
        self.assertNotIn("·", event.lab_summary)
        card = self._card_html(release)
        target = f"lab-items-{event.pk}"
        self.assertIn("3 resultados", card)
        self.assertIn('data-bs-toggle="collapse"', card)
        self.assertIn('aria-expanded="false"', card)
        self.assertIn(f'aria-controls="{target}"', card)
        self.assertIn(
            f'<div class="collapse lab-horizontal-collapse" id="{target}">', card
        )
        self.assertIn("Ver resultados", card)
        self.assertIn("Ocultar resultados", card)
        collapse_start = card.index(
            f'<div class="collapse lab-horizontal-collapse" id="{target}">'
        )
        self.assertIn('<p class="lab-horizontal-text"', card[collapse_start:])
        self.assertIn(event.lab_horizontal_text.split(";")[0] + ";", card)
        self.assertNotIn("<h4", card[collapse_start:])
        self.assertNotIn("<ul", card[collapse_start:])
        # Copy, detail and update badge stay outside the collapse.
        self.assertIn("Copiar resultados", card[:collapse_start])
        self.assertIn(f"/labresults/release/{event.pk}/", card[:collapse_start])
        self.assertIn("Atualizado em", card[collapse_start:])
        match = re.search(r'data-content="([^"]*)"', card)
        assert match is not None
        self.assertEqual(unescape(match.group(1)), build_copy_text(release))

    def test_horizontal_collapsed_responsive_classes_and_css(self) -> None:
        items = [_grouped("Hb", "9,8", 1), _grouped("Ht", "30,1", 2)]
        items.append(_grouped("Leuco", "y" * 200, 3))
        release = materialize_release(self.patient, RELEASED_AT, items)
        event = self._attach(release)
        self.assertTrue(event.lab_collapsed)
        self.assertTrue(event.lab_horizontal)
        card = self._card_html(release)
        self.assertIn("lab-horizontal-collapse", card)
        self.assertIn("lab-horizontal-toggle", card)
        self.assertIn("lab-horizontal-summary", card)
        self.client.force_login(self.doctor)
        full = self.client.get(
            reverse(TIMELINE_URL, kwargs={"patient_id": self.patient.pk})
        ).content.decode()
        self.assertIn("<style>", full)
        self.assertIn("@media (min-width: 992px)", full)
        self.assertIn(".lab-horizontal-collapse.collapse:not(.show)", full)

    def test_grouped_collapsed_has_no_responsive_classes_or_css(self) -> None:
        items = [
            _item(
                f"Item{i}",
                "v",
                exam_group="hemograma",
                exam_group_label="Hemograma",
                exam_group_order=0,
                exam_item_order=i,
            )
            for i in range(5)
        ]
        patient = make_patient(self.doctor)
        materialize_release(patient, RELEASED_AT, items)
        events = list(Event.objects.select_subclasses().filter(patient=patient))
        attach_lab_presentation(events)
        self.assertFalse(events[0].lab_horizontal)
        self.assertTrue(events[0].lab_collapsed)
        self.client.force_login(self.doctor)
        full = self.client.get(
            reverse(TIMELINE_URL, kwargs={"patient_id": patient.pk})
        ).content.decode()
        card = full[
            full.index(f'aria-labelledby="event-{events[0].pk}-title"') : full.index(
                "</article>",
                full.index(f'aria-labelledby="event-{events[0].pk}-title"'),
            )
        ]
        self.assertNotIn("lab-horizontal-collapse", card)
        self.assertNotIn("lab-horizontal-toggle", card)
        self.assertNotIn("lab-horizontal-summary", card)
        style_start = full.index("</article>")
        card_style = full[style_start : full.index("</style>", style_start)]
        self.assertNotIn("@media (min-width: 992px)", card_style)

    def test_hostile_horizontal_escaped_in_html_verbatim_in_copy(self) -> None:
        hostile_value = '<script>alert("x")</script> & "aspas"'
        items = [
            _item(
                "Hemoglobina",
                hostile_value,
                exam_short_name="<i>Hb</i>",
                exam_item_order=1,
            )
        ]
        release = materialize_release(self.patient, RELEASED_AT, items)
        card = self._card_html(release)
        self.assertIn("&lt;i&gt;Hb&lt;/i&gt;", card)
        self.assertIn("&lt;script&gt;alert", card)
        self.assertNotIn("<script>alert", card)
        self.assertNotIn("<i>Hb</i>", card)
        match = re.search(r'data-content="([^"]*)"', card)
        assert match is not None
        self.assertEqual(unescape(match.group(1)), build_copy_text(release))
        self.assertIn(hostile_value, unescape(match.group(1)))


class PolV1HybridCardTests(TestCase):
    doctor: EqmdCustomUser
    patient: Patient

    @classmethod
    def setUpTestData(cls) -> None:
        cls.doctor = make_user("pol-card-doc")
        cls.patient = make_patient(cls.doctor)

    def _pol_lab_item(
        self, name: str, analytes: list[dict[str, object]], **extra: object
    ):
        import uuid as _uuid

        item: dict[str, object] = {
            "external_result_id": _uuid.uuid4(),
            "name": name,
            "value": "",
            "revision": 1,
            "identity_mode": "pol-v1",
            "category": "laboratory",
            "source_key": f"900_{name}",
            "solicitation_id": "900",
            "item_seq": 1,
            "service_unit": "BANCADA",
            "material": "SANGUE",
            "status": "LI",
            "origin": "Internação",
            "order_date": RELEASED_AT.date(),
            "received_at": RELEASED_AT,
            "released_at_precision": "minute",
            "analytes": analytes,
            "report_text": f"Relatório {name}",
            "diagnostic_impression": None,
            "notes": None,
            "reported_by": "BIOQ - CRF 123",
            "content_hash": "b" * 64,
        }
        item.update(extra)
        return item

    def test_pol_v1_laboratory_9_group_clinical_order_and_unit_rules(self) -> None:
        from apps.labresults.tests.helpers import make_analyte_payload

        analytes = [
            make_analyte_payload(
                name="Out",
                short_name="Out",
                value_text="1",
                unit=None,
                group="outros",
                order=1,
            ),
            make_analyte_payload(
                name="Bioq",
                short_name="Bioq",
                value_text="2",
                unit="mg/dL",
                group="bioquimica_outros",
                order=1,
            ),
            make_analyte_payload(
                name="pH",
                short_name="pH",
                value_text="7,38",
                unit=None,
                group="gasometria",
                order=1,
            ),
            make_analyte_payload(
                name="TGO",
                short_name="TGO",
                value_text="25",
                unit="U/L",
                group="perfil_hepatico",
                order=1,
            ),
            make_analyte_payload(
                name="Cr",
                short_name="Cr",
                value_text="1,1",
                unit="mg/dL",
                group="funcao_renal",
                order=2,
            ),
            make_analyte_payload(
                name="Ur",
                short_name="Ur",
                value_text="30",
                unit="mg/dL",
                group="funcao_renal",
                order=1,
            ),
            make_analyte_payload(
                name="Na",
                short_name="Na",
                value_text="138",
                unit="mEq/L",
                group="eletrolitos",
                order=1,
            ),
            make_analyte_payload(
                name="RNI",
                short_name="RNI",
                value_text="1,0",
                unit=None,
                group="coagulograma",
                order=1,
            ),
            make_analyte_payload(
                name="Linf",
                short_name="Linf",
                value_text="24% / 1850 /mm³",
                unit=None,
                group="leucograma",
                order=1,
            ),
            make_analyte_payload(
                name="Hb",
                short_name="Hb",
                value_text="12,4",
                unit="g/dL",
                group="hemograma",
                order=1,
            ),
        ]
        release = materialize_release(
            self.patient,
            RELEASED_AT,
            [self._pol_lab_item("PAINEL", analytes)],
        )
        events = list(Event.objects.select_subclasses().filter(patient=self.patient))
        with self.assertNumQueries(3):
            attach_lab_presentation(events)
        expected_line = (
            "Hb: 12,4 g/dL; Linf: 24% / 1850 /mm³; RNI: 1,0; Na: 138 mEq/L; "
            "Ur: 30 mg/dL; Cr: 1,1 mg/dL; TGO: 25 U/L; pH: 7,38; Bioq: 2 mg/dL; Out: 1;"
        )
        self.assertEqual(events[0].lab_horizontal_text, expected_line)
        self.assertTrue(events[0].lab_horizontal)
        self.assertTrue(events[0].lab_collapsed)
        self.assertIn(expected_line, build_copy_text(release))

    def test_pol_v1_hybrid_card_and_copy_text_with_fallback_and_notes(self) -> None:
        from apps.labresults.tests.helpers import make_analyte_payload

        structured = self._pol_lab_item(
            "HEMOGRAMA",
            [
                make_analyte_payload(
                    name="Hemoglobina",
                    short_name="Hb",
                    value_text="12,4",
                    unit="g/dL",
                    group="hemograma",
                    order=1,
                )
            ],
            item_seq=1,
            notes="Amostra sem hemólise.",
        )
        unstructured = self._pol_lab_item(
            "UROCULTURA",
            [],
            item_seq=2,
            report_text="<b>Cultura</b> negativa após 48h.",
            notes="Sem crescimento.",
        )
        release = materialize_release(
            self.patient, RELEASED_AT, [structured, unstructured]
        )
        self.client.force_login(self.doctor)
        timeline_html = self.client.get(
            reverse(TIMELINE_URL, kwargs={"patient_id": self.patient.pk})
        ).content.decode()
        event_pk = LaboratoryReleaseEvent.objects.get(release=release).pk
        card_start = timeline_html.index(f'aria-labelledby="event-{event_pk}-title"')
        card = timeline_html[card_start : timeline_html.index("</article>", card_start)]

        self.assertIn("Laboratório", card)
        self.assertIn("Hb: 12,4 g/dL;", card)
        self.assertNotIn("UROCULTURA", card)
        self.assertNotIn("Amostra sem hemólise.", card)
        self.assertNotIn("Sem crescimento.", card)
        self.assertNotIn("<b>Cultura</b>", card)

        detail_html = self.client.get(
            reverse("labresults:release_detail", kwargs={"pk": event_pk})
        ).content.decode()
        self.assertIn("UROCULTURA", detail_html)
        self.assertIn("&lt;b&gt;Cultura&lt;/b&gt; negativa após 48h.", detail_html)
        self.assertNotIn("<b>Cultura</b>", detail_html)
        self.assertIn("Amostra sem hemólise.", detail_html)
        self.assertIn("Sem crescimento.", detail_html)

        card_match = re.search(r'data-content="([^"]*)"', card)
        detail_match = re.search(r'data-content="([^"]*)"', detail_html)
        assert card_match is not None and detail_match is not None
        copied = unescape(card_match.group(1))
        self.assertEqual(copied, unescape(detail_match.group(1)))
        self.assertEqual(copied, build_copy_text(release))
        self.assertEqual(len(copied.splitlines()), 2)
        self.assertEqual(copied.splitlines()[1], "Hb: 12,4 g/dL;")

    def _card_and_detail(self, release: LaboratoryRelease) -> tuple[str, str, int]:
        self.client.force_login(self.doctor)
        event_pk = LaboratoryReleaseEvent.objects.get(release=release).pk
        timeline_html = self.client.get(
            reverse(TIMELINE_URL, kwargs={"patient_id": self.patient.pk})
        ).content.decode()
        start = timeline_html.index(f'aria-labelledby="event-{event_pk}-title"')
        card = timeline_html[start : timeline_html.index("</article>", start)]
        detail_html = self.client.get(
            reverse("labresults:release_detail", kwargs={"pk": event_pk})
        ).content.decode()
        return card, detail_html, event_pk

    def test_pol_v1_microbiology_single_fallback_badge_title_and_copy(self) -> None:
        moment = RELEASED_AT.replace(second=0, microsecond=0)
        long_report = "Pseudomonas aeruginosa sensível a Meropenem. " * 4
        exam_name = "TSA CULTURA ISOLADO 1(FRAGMENTO DE TENDAO)"
        release = materialize_release(
            self.patient,
            moment,
            [
                self._pol_lab_item(
                    exam_name,
                    [],
                    service_unit="BANCADA MICROBIOLOGIA - HGRS",
                    report_text=long_report,
                )
            ],
        )
        card, detail_html, event_pk = self._card_and_detail(release)
        collapse_marker = f'<div class="collapse" id="lab-items-{event_pk}">'
        collapse_start = card.index(collapse_marker)

        self.assertIn("lab-subtype-header", card)
        self.assertIn(">Laboratório</span>", card)
        self.assertIn("lab-sublabel-badge", card)
        self.assertIn(">Microbiologia</span>", card)
        self.assertNotIn("lab-modality-badge", card)
        self.assertIn(exam_name, card[:collapse_start])
        self.assertNotIn(exam_name, card[collapse_start:])
        self.assertIn(f'<span class="fw-semibold">{exam_name}</span>', card)

        self.assertIn("lab-sublabel-badge", detail_html)
        self.assertIn(">Microbiologia</span>", detail_html)

        expected_header = "Laboratório — Microbiologia — " + timezone.localtime(
            moment
        ).strftime("%d/%m/%Y %H:%M")
        card_match = re.search(r'data-content="([^"]*)"', card)
        detail_match = re.search(r'data-content="([^"]*)"', detail_html)
        assert card_match is not None and detail_match is not None
        self.assertEqual(unescape(card_match.group(1)).splitlines()[0], expected_header)
        self.assertEqual(
            unescape(detail_match.group(1)).splitlines()[0], expected_header
        )
        self.assertEqual(build_copy_text(release).splitlines()[0], expected_header)

    def test_pol_v1_non_microbiology_single_fallback_has_no_badge(self) -> None:
        moment = RELEASED_AT.replace(second=0, microsecond=0)
        long_report = "Resultado descritivo sem analitos estruturados. " * 4
        exam_name = "ELETROFORESE DE PROTEINAS"
        release = materialize_release(
            self.patient,
            moment,
            [
                self._pol_lab_item(
                    exam_name,
                    [],
                    service_unit="BANCADA BIOQUIMICA",
                    report_text=long_report,
                )
            ],
        )
        card, detail_html, event_pk = self._card_and_detail(release)
        collapse_start = card.index(f'<div class="collapse" id="lab-items-{event_pk}">')

        self.assertNotIn("lab-sublabel-badge", card)
        self.assertNotIn("Microbiologia", card)
        self.assertNotIn("lab-sublabel-badge", detail_html)
        self.assertIn(exam_name, card[:collapse_start])
        self.assertNotIn(exam_name, card[collapse_start:])

        expected_header = "Laboratório — " + timezone.localtime(moment).strftime(
            "%d/%m/%Y %H:%M"
        )
        self.assertEqual(build_copy_text(release).splitlines()[0], expected_header)

    def test_pol_v1_multiple_fallback_exams_summary_and_inner_titles(self) -> None:
        long_report = "Texto de laudo descritivo para colapsar o card. " * 4
        two_release = materialize_release(
            self.patient,
            RELEASED_AT,
            [
                self._pol_lab_item(
                    "CULTURA A",
                    [],
                    item_seq=1,
                    service_unit="MICROBIOLOGIA",
                    report_text=long_report,
                ),
                self._pol_lab_item(
                    "CULTURA B",
                    [],
                    item_seq=2,
                    service_unit="MICROBIOLOGIA",
                    report_text=long_report,
                ),
            ],
        )
        card_two, _, pk_two = self._card_and_detail(two_release)
        collapse_two = card_two.index(f'<div class="collapse" id="lab-items-{pk_two}">')
        self.assertIn("2 exames · CULTURA A; CULTURA B", card_two[:collapse_two])
        self.assertIn("CULTURA A", card_two[collapse_two:])
        self.assertIn("CULTURA B", card_two[collapse_two:])

        patient_three = make_patient(self.doctor)
        three_release = materialize_release(
            patient_three,
            RELEASED_AT,
            [
                self._pol_lab_item("EXAME 1", [], item_seq=1, report_text=long_report),
                self._pol_lab_item("EXAME 2", [], item_seq=2, report_text=long_report),
                self._pol_lab_item("EXAME 3", [], item_seq=3, report_text=long_report),
            ],
        )
        events = list(Event.objects.select_subclasses().filter(patient=patient_three))
        attach_lab_presentation(events)
        self.assertEqual(events[0].lab_summary, "3 exames · EXAME 1; EXAME 2 (+1)")
        self.assertIsNone(events[0].lab_fallback_single_title)
        self.client.force_login(self.doctor)
        pk_three = LaboratoryReleaseEvent.objects.get(release=three_release).pk
        html_three = self.client.get(
            reverse(TIMELINE_URL, kwargs={"patient_id": patient_three.pk})
        ).content.decode()
        start = html_three.index(f'aria-labelledby="event-{pk_three}-title"')
        card_three = html_three[start : html_three.index("</article>", start)]
        collapse_three = card_three.index(
            f'<div class="collapse" id="lab-items-{pk_three}">'
        )
        self.assertIn("3 exames · EXAME 1; EXAME 2 (+1)", card_three[:collapse_three])
        for name in ("EXAME 1", "EXAME 2", "EXAME 3"):
            self.assertIn(name, card_three[collapse_three:])

    def test_pol_v1_mixed_microbiology_and_routine_release_has_no_badge(self) -> None:
        moment = RELEASED_AT.replace(second=0, microsecond=0)
        long_report = "Texto de laudo longo o bastante para colapsar o card. " * 4
        release = materialize_release(
            self.patient,
            moment,
            [
                self._pol_lab_item(
                    "HEMOCULTURA",
                    [],
                    item_seq=1,
                    service_unit="BANCADA MICROBIOLOGIA",
                    report_text=long_report,
                ),
                self._pol_lab_item(
                    "OUTRO EXAME",
                    [],
                    item_seq=2,
                    service_unit="BANCADA BIOQUIMICA",
                    report_text=long_report,
                ),
            ],
        )
        card, detail_html, _ = self._card_and_detail(release)
        self.assertNotIn("lab-sublabel-badge", card)
        self.assertNotIn("Microbiologia", card)
        self.assertNotIn("lab-sublabel-badge", detail_html)
        expected_header = "Laboratório — " + timezone.localtime(moment).strftime(
            "%d/%m/%Y %H:%M"
        )
        self.assertEqual(build_copy_text(release).splitlines()[0], expected_header)

    def test_pol_v1_hostile_fallback_exam_name_escaped_in_card_verbatim_in_copy(
        self,
    ) -> None:
        hostile_name = '<script>alert("x")</script> & CULTURA'
        long_report = "Crescimento bacteriano em andamento. " * 5
        release = materialize_release(
            self.patient,
            RELEASED_AT,
            [
                self._pol_lab_item(
                    hostile_name,
                    [],
                    service_unit="MICROBIOLOGIA",
                    report_text=long_report,
                )
            ],
        )
        card, _, event_pk = self._card_and_detail(release)
        collapse_start = card.index(f'<div class="collapse" id="lab-items-{event_pk}">')
        self.assertNotIn("<script>alert", card[:collapse_start])
        self.assertIn(
            "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt; &amp; CULTURA",
            card[:collapse_start],
        )
        card_match = re.search(r'data-content="([^"]*)"', card)
        assert card_match is not None
        self.assertIn(hostile_name, unescape(card_match.group(1)))
