"""R3-R5: horizontal layout, copy text parity, detail and query budget."""

import re
import uuid
from datetime import timedelta
from html import unescape

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import EqmdCustomUser
from apps.events.models import Event
from apps.labresults.models import (
    LaboratoryRelease,
    LaboratoryReleaseEvent,
    LaboratoryResult,
)
from apps.labresults.services.presentation import (
    attach_lab_presentation,
    build_copy_text,
    render_horizontal_line,
    render_release_lines,
    result_label,
    uses_horizontal_layout,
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
CURRENT_ID = "lab-current-results"
HISTORY_ID = "lab-revision-history"

# name, value, short, group, label, group_order, item_order
REFERENCE_SPEC: tuple[
    tuple[str, str, str, str | None, str | None, int | None, int | None], ...
] = (
    ("HEMÁCIAS", "3,35", "HEMÁCIAS", "hemograma", "Hemograma", 0, 0),
    ("Hemoglobina", "9,8", "Hb", "hemograma", "Hemograma", 0, 1),
    ("Hematócrito", "30,1", "Ht", "hemograma", "Hemograma", 0, 2),
    ("VCM", "90", "VCM", "hemograma", "Hemograma", 0, 3),
    ("HCM", "29,2", "HCM", "hemograma", "Hemograma", 0, 4),
    ("CHCM", "32,5", "CHCM", "hemograma", "Hemograma", 0, 5),
    ("RDW", "12,1", "RDW", "hemograma", "Hemograma", 0, 6),
    ("Plaquetas", "230", "Plq", "hemograma", "Hemograma", 0, 7),
    ("Leucócitos", "7.940", "Leuco", "hemograma", "Hemograma", 0, 8),
    ("Sódio", "136", "Na", "eletrolitos", "Eletrólitos", 2, 1),
    ("Potássio", "4,4", "K", "eletrolitos", "Eletrólitos", 2, 2),
    ("Cálcio", "8,7", "Ca", "eletrolitos", "Eletrólitos", 2, 3),
    ("Magnésio", "2,1", "Mg", "eletrolitos", "Eletrólitos", 2, 4),
    ("Ureia", "43", "Ur", "bioquimica", "Bioquímica", 3, 1),
    ("Creatinina", "1,3", "Cr", "bioquimica", "Bioquímica", 3, 2),
    ("PCR", "12", "PCR", None, None, None, None),
    ("RNI", "1,1", "RNI", None, None, None, None),
)
EXPECTED_REFERENCE_LINE = (
    "HEMÁCIAS: 3,35; Hb: 9,8; Ht: 30,1; VCM: 90; HCM: 29,2; CHCM: 32,5; "
    "RDW: 12,1; Plq: 230; Leuco: 7.940; Na: 136; K: 4,4; Ca: 8,7; Mg: 2,1; "
    "Ur: 43; Cr: 1,3; PCR: 12; RNI: 1,1;"
)


def _reference_items() -> list[dict[str, object]]:
    items: list[dict[str, object]] = []
    for name, value, short, group, label, group_order, item_order in REFERENCE_SPEC:
        row: dict[str, object] = {
            "external_result_id": uuid.uuid4(),
            "name": name,
            "value": value,
            "revision": 1,
            "exam_short_name": short,
        }
        if group is not None:
            row.update(
                exam_group=group,
                exam_group_label=label,
                exam_group_order=group_order,
                exam_item_order=item_order,
            )
        items.append(row)
    return items


def _item(name: str, value: str, **extra: object) -> dict[str, object]:
    row = make_items(1, name, **extra)[0]
    row["name"] = name
    row["value"] = value
    return row


class HorizontalPresentationTests(TestCase):
    doctor: EqmdCustomUser
    patient: Patient

    @classmethod
    def setUpTestData(cls) -> None:
        cls.doctor = make_user("horiz-pres-doc")
        cls.patient = make_patient(cls.doctor)

    def _detail(self, release: LaboratoryRelease) -> str:
        self.client.force_login(self.doctor)
        event_pk = LaboratoryReleaseEvent.objects.get(release=release).pk
        resp = self.client.get(
            reverse("labresults:release_detail", kwargs={"pk": event_pk})
        )
        self.assertEqual(resp.status_code, 200)
        return resp.content.decode()

    def test_reference_release_exact_horizontal_copy_text(self) -> None:
        moment = RELEASED_AT.replace(second=0, microsecond=0)
        release = materialize_release(self.patient, moment, _reference_items())
        header = "Resultados laboratoriais — " + timezone.localtime(moment).strftime(
            "%d/%m/%Y %H:%M"
        )
        self.assertEqual(
            build_copy_text(release), f"{header}\n{EXPECTED_REFERENCE_LINE}"
        )
        lines = render_release_lines(
            LaboratoryResult.objects.filter(release=release), moment
        )
        self.assertEqual(lines, [header, EXPECTED_REFERENCE_LINE])

    def test_uses_horizontal_layout_and_result_label_rules(self) -> None:
        short = _item("Hemoglobina", "9,8", exam_short_name="Hb")
        blank = _item("Sódio", "136", exam_short_name="   ")
        release = materialize_release(self.patient, RELEASED_AT, [short, blank])
        rows = {
            r.current_name: r for r in LaboratoryResult.objects.filter(release=release)
        }
        self.assertTrue(uses_horizontal_layout([rows["Hemoglobina"]]))
        self.assertFalse(uses_horizontal_layout([]))
        # Blank (non-NULL) still counts as available for layout, but label falls back.
        self.assertTrue(uses_horizontal_layout(list(rows.values())))
        self.assertEqual(result_label(rows["Hemoglobina"]), "Hb")
        self.assertEqual(result_label(rows["Sódio"]), "Sódio")
        self.assertEqual(
            render_horizontal_line(list(rows.values())), "Hb: 9,8; Sódio: 136;"
        )

    def test_one_missing_short_name_degrades_whole_release_to_grouped(self) -> None:
        items = [
            _item(
                "Hemoglobina",
                "9,8",
                exam_short_name="Hb",
                exam_group="hemograma",
                exam_group_label="Hemograma",
                exam_group_order=0,
                exam_item_order=1,
            ),
            _item(
                "Sódio",
                "136",
                exam_group="eletrolitos",
                exam_group_label="Eletrólitos",
                exam_group_order=2,
                exam_item_order=1,
            ),
        ]
        release = materialize_release(self.patient, RELEASED_AT, items)
        self.assertFalse(
            uses_horizontal_layout(
                list(LaboratoryResult.objects.filter(release=release))
            )
        )
        text = build_copy_text(release)
        self.assertIn("[Hemograma]\nHemoglobina: 9,8", text)
        self.assertIn("[Eletrólitos]\nSódio: 136", text)
        self.assertNotIn("Hb: 9,8; Sódio", text)

    def test_empty_release_lines_header_only(self) -> None:
        lines = render_release_lines([], RELEASED_AT)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("Resultados laboratoriais — "))

    def test_hostile_and_multiline_values_verbatim_in_horizontal_copy(self) -> None:
        items = [
            _item(
                '<script>alert("x")</script>',
                "<b>1</b> & 2; fim",
                exam_short_name="Hb",
                exam_item_order=1,
            ),
            _item(
                "Comparação",
                "< 0,05\nsegunda; linha",
                exam_short_name="Cmp",
                exam_item_order=2,
            ),
        ]
        release = materialize_release(self.patient, RELEASED_AT, items)
        text = build_copy_text(release)
        self.assertIn("Hb: <b>1</b> & 2; fim; Cmp: < 0,05\nsegunda; linha;", text)

    def test_attach_sets_horizontal_attrs_and_clears_legacy(self) -> None:
        release = materialize_release(self.patient, RELEASED_AT, _reference_items())
        events = list(Event.objects.select_subclasses().filter(patient=self.patient))
        with self.assertNumQueries(3):
            attach_lab_presentation(events)
        event = events[0]
        self.assertTrue(event.lab_horizontal)
        self.assertEqual(event.lab_horizontal_text, EXPECTED_REFERENCE_LINE)
        self.assertEqual(event.lab_copy_text, build_copy_text(release))
        # E3: horizontal line (172 chars) exceeds the 110-char limit.
        self.assertTrue(event.lab_collapsed)
        self.assertEqual(event.lab_summary, "17 resultados")

        legacy_patient = make_patient(self.doctor)
        Event.objects.create(
            patient=legacy_patient,
            event_datetime=timezone.now(),
            description="legado",
            event_type=Event.EXAM_RESULT_EVENT,
            created_by=self.doctor,
            updated_by=self.doctor,
        )
        legacy = list(Event.objects.select_subclasses().filter(patient=legacy_patient))
        attach_lab_presentation(legacy)
        self.assertFalse(legacy[0].lab_horizontal)
        self.assertEqual(legacy[0].lab_horizontal_text, "")

    def test_detail_horizontal_current_grouped_history_and_copy_parity(self) -> None:
        release = materialize_release(self.patient, RELEASED_AT, _reference_items())
        html = self._detail(release)
        current_start = html.index(f'id="{CURRENT_ID}"')
        history_start = html.index(f'id="{HISTORY_ID}"')
        current = html[current_start:history_start]
        history = html[history_start:]
        self.assertIn("lab-horizontal-text", current)
        self.assertIn(EXPECTED_REFERENCE_LINE, current)
        self.assertNotIn("<h3", current)
        # History stays grouped with full labels.
        self.assertIn("Hemograma", history)
        self.assertIn("Eletrólitos", history)
        self.assertIn("Bioquímica", history)
        self.assertIn("Hemoglobina", history)
        self.assertIn("Leucócitos", history)
        self.assertLess(history.index("Hemograma"), history.index("Eletrólitos"))
        # Copy parity detail == build_copy_text
        detail_match = re.search(r'data-content="([^"]*)"', html)
        assert detail_match is not None
        self.assertEqual(unescape(detail_match.group(1)), build_copy_text(release))

    def test_card_and_detail_copy_text_identical_horizontal(self) -> None:
        release = materialize_release(self.patient, RELEASED_AT, _reference_items())
        self.client.force_login(self.doctor)
        timeline = self.client.get(
            reverse(TIMELINE_URL, kwargs={"patient_id": self.patient.pk})
        ).content.decode()
        detail = self._detail(release)
        card_match = re.search(r'data-content="([^"]*)"', timeline)
        detail_match = re.search(r'data-content="([^"]*)"', detail)
        assert card_match is not None and detail_match is not None
        self.assertEqual(unescape(card_match.group(1)), unescape(detail_match.group(1)))
        self.assertEqual(unescape(detail_match.group(1)), build_copy_text(release))

    def test_detail_grouped_unchanged_without_short_names(self) -> None:
        items = [
            _item(
                "Hemoglobina",
                "9,8",
                exam_group="hemograma",
                exam_group_label="Hemograma",
                exam_group_order=0,
                exam_item_order=1,
            ),
            _item(
                "Sódio",
                "136",
                exam_group="eletrolitos",
                exam_group_label="Eletrólitos",
                exam_group_order=2,
                exam_item_order=1,
            ),
        ]
        release = materialize_release(self.patient, RELEASED_AT, items)
        html = self._detail(release)
        current = html[
            html.index(f'id="{CURRENT_ID}"') : html.index(f'id="{HISTORY_ID}"')
        ]
        self.assertNotIn("lab-horizontal-text", current)
        self.assertIn("Hemograma", current)
        self.assertIn("Hemoglobina: ", current)

    def test_detail_escapes_horizontal_text(self) -> None:
        items = [_item("<b>Hb</b>", "<script>x</script>", exam_short_name="<i>Hb</i>")]
        release = materialize_release(
            self.patient, RELEASED_AT + timedelta(hours=3), items
        )
        html = self._detail(release)
        current = html[
            html.index(f'id="{CURRENT_ID}"') : html.index(f'id="{HISTORY_ID}"')
        ]
        self.assertIn("&lt;i&gt;Hb&lt;/i&gt;", current)
        self.assertIn("&lt;script&gt;x&lt;/script&gt;", current)
        self.assertNotIn("<script>x</script>", current)
