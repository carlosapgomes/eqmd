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
