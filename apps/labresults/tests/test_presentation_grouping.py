"""R4: unified clinical grouping, copy text, card/detail parity and query budget."""

import re
import uuid
from html import unescape
from typing import Any

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import EqmdCustomUser
from apps.events.models import Event
from apps.labresults.models import (
    LaboratoryRelease,
    LaboratoryReleaseEvent,
    LaboratoryResult,
    LaboratoryResultRevision,
)
from apps.labresults.services.actors import ensure_laboratory_integration
from apps.labresults.services.presentation import (
    attach_lab_presentation,
    build_copy_text,
    group_items,
    group_sort_key,
    render_release_lines,
    render_result_lines,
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


def _item(name: str, value: str, **extra: Any) -> dict[str, Any]:
    row = make_items(1, name, **extra)[0]
    row["name"] = name
    row["value"] = value
    return row


def _mixed_items() -> list[dict[str, Any]]:
    return [
        _item("PCR", "3,2"),
        _item(
            "Sódio",
            "138",
            exam_group="eletrolitos",
            exam_group_label="Eletrólitos",
            exam_group_order=2,
            exam_item_order=1,
        ),
        _item(
            "Hemoglobina",
            "12,3",
            exam_group="hemograma",
            exam_group_label="Hemograma",
            exam_group_order=0,
            exam_item_order=1,
        ),
        _item(
            "Hemácias",
            "4,52",
            exam_group="hemograma",
            exam_group_label="Hemograma",
            exam_group_order=0,
            exam_item_order=0,
        ),
    ]


class PresentationGroupingTests(TestCase):
    doctor: EqmdCustomUser
    patient: Patient

    @classmethod
    def setUpTestData(cls) -> None:
        cls.doctor = make_user("grp-pres-doc")
        cls.patient = make_patient(cls.doctor)

    def _detail_url(self, release: LaboratoryRelease) -> str:
        event = LaboratoryReleaseEvent.objects.get(release=release)
        return reverse("labresults:release_detail", kwargs={"pk": event.pk})

    def _revise_hb(self, release: LaboratoryRelease) -> None:
        result = LaboratoryResult.objects.get(release=release, current_name="Hemoglobina")
        actor = ensure_laboratory_integration().technical_user
        LaboratoryResultRevision.objects.create(
            result=result, revision=2, name="Hemoglobina", value="13,1", actor=actor
        )
        result.current_value = "13,1"
        result.save(update_fields=["current_value", "updated_at"])

    def test_clinical_order_including_zero_and_outros_last(self) -> None:
        release = materialize_release(self.patient, RELEASED_AT, _mixed_items())
        rows = list(LaboratoryResult.objects.filter(release=release))
        ordered = sorted(rows, key=group_sort_key)
        self.assertEqual(
            [r.current_name for r in ordered],
            ["Hemácias", "Hemoglobina", "Sódio", "PCR"],
        )
        groups = group_items(rows)
        self.assertEqual([g.label for g in groups], ["Hemograma", "Eletrólitos", "Outros"])
        self.assertEqual(
            [i.current_name for i in groups[0].items], ["Hemácias", "Hemoglobina"]
        )

    def test_explicit_outros_merges_with_missing_and_whitespace(self) -> None:
        items = [
            _item(
                "Zinco",
                "90",
                exam_group="outros",
                exam_group_label="Outros",
                exam_group_order=999,
                exam_item_order=999,
            ),
            _item("Alfa", "1", exam_group_label="   ", exam_group_order=1),
            _item("Beta", "2"),
        ]
        release = materialize_release(self.patient, RELEASED_AT, items)
        groups = group_items(LaboratoryResult.objects.filter(release=release))
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0].label, "Outros")
        self.assertEqual([i.current_name for i in groups[0].items], ["Alfa", "Beta", "Zinco"])

    def test_aliases_with_same_order_break_ties_deterministically(self) -> None:
        shared = {
            "revision": 1,
            "exam_group": "bio",
            "exam_group_label": "Bioquímica",
            "exam_group_order": 2,
            "exam_item_order": 10,
        }
        tgp = {
            "external_result_id": uuid.UUID("00000000-0000-0000-0000-000000000002"),
            "name": "TGP",
            "value": "40",
            **shared,
        }
        alt = {
            "external_result_id": uuid.UUID("00000000-0000-0000-0000-000000000001"),
            "name": "ALT",
            "value": "42",
            **shared,
        }
        release = materialize_release(self.patient, RELEASED_AT, [tgp, alt])
        lines = render_result_lines(LaboratoryResult.objects.filter(release=release))
        self.assertEqual(lines, ["ALT: 42", "TGP: 40"])

    def test_single_group_has_no_header(self) -> None:
        item = _item(
            "Aspecto",
            "Límpido\nHemograma",
            exam_group="urinalise",
            exam_group_label="Urinálise",
            exam_group_order=4,
            exam_item_order=1,
        )
        single = materialize_release(self.patient, RELEASED_AT, [item])
        lines = render_release_lines(LaboratoryResult.objects.filter(release=single), RELEASED_AT)
        self.assertNotIn("[Urinálise]", lines)
        self.assertIn("Aspecto: Límpido\nHemograma", lines)

    def test_multiline_value_equal_to_group_label_not_treated_as_header(self) -> None:
        mixed_items = _mixed_items()
        mixed_items[0]["value"] = "3,2\nHemograma"
        mixed = materialize_release(self.patient, RELEASED_AT, mixed_items)
        copy = build_copy_text(mixed)
        self.assertIn("[Hemograma]\nHemácias: 4,52\nHemoglobina: 12,3", copy)
        self.assertIn("[Eletrólitos]\nSódio: 138", copy)
        self.assertIn("[Outros]\nPCR: 3,2\nHemograma", copy)

    def test_attach_presentation_and_query_budget(self) -> None:
        materialize_release(self.patient, RELEASED_AT, _mixed_items())
        events = list(Event.objects.select_subclasses().filter(patient=self.patient))
        with self.assertNumQueries(3):
            attach_lab_presentation(events)
        self.assertEqual(
            [i.current_name for i in events[0].lab_items],
            ["Hemácias", "Hemoglobina", "Sódio", "PCR"],
        )
        self.assertEqual(
            [g.label for g in events[0].lab_groups], ["Hemograma", "Eletrólitos", "Outros"]
        )

    def test_card_detail_and_build_copy_text_oracle(self) -> None:
        release = materialize_release(self.patient, RELEASED_AT, _mixed_items())
        self._revise_hb(release)
        self.client.force_login(self.doctor)
        timeline_html = self.client.get(
            reverse(TIMELINE_URL, kwargs={"patient_id": self.patient.pk})
        ).content.decode()
        detail_resp = self.client.get(self._detail_url(release))
        detail_html = detail_resp.content.decode()
        self.assertIn("groups", detail_resp.context)
        self.assertIn("copy_text", detail_resp.context)
        card_match = re.search(r'data-content="([^"]*)"', timeline_html)
        detail_match = re.search(r'data-content="([^"]*)"', detail_html)
        assert card_match is not None
        assert detail_match is not None
        expected = build_copy_text(release)
        self.assertEqual(unescape(card_match.group(1)), expected)
        self.assertEqual(unescape(detail_match.group(1)), expected)
        self.assertLess(detail_html.index("Hemograma"), detail_html.index("Eletrólitos"))
        self.assertLess(detail_html.index("Eletrólitos"), detail_html.index("Outros"))

    def test_detail_single_group_omits_group_header(self) -> None:
        single_item = _item(
            "Hb",
            "12",
            exam_group="g1",
            exam_group_label="<script>Grupo</script>",
            exam_group_order=1,
            exam_item_order=1,
        )
        single = materialize_release(self.patient, RELEASED_AT, [single_item])
        self.client.force_login(self.doctor)
        single_html = self.client.get(self._detail_url(single)).content.decode()
        self.assertNotIn("&lt;script&gt;Grupo", single_html)

    def test_detail_escapes_group_labels(self) -> None:
        first = _item(
            "Hb",
            "12",
            exam_group="g1",
            exam_group_label="<script>Grupo</script>",
            exam_group_order=1,
            exam_item_order=1,
        )
        second = _item(
            "Na",
            "140",
            exam_group="g2",
            exam_group_label="Eletrólitos",
            exam_group_order=2,
            exam_item_order=1,
        )
        multi = materialize_release(self.patient, RELEASED_AT, [first, second])
        self.client.force_login(self.doctor)
        multi_html = self.client.get(self._detail_url(multi)).content.decode()
        self.assertNotIn("<script>Grupo", multi_html)
        self.assertIn("&lt;script&gt;Grupo&lt;/script&gt;", multi_html)

    def _five_item_payload(self) -> list[dict[str, Any]]:
        return [
            *_mixed_items(),
            _item(
                "Leucócitos",
                "7.100",
                exam_group="hemograma",
                exam_group_label="Hemograma",
                exam_group_order=0,
                exam_item_order=2,
            ),
        ]

    def test_card_inline_at_limit_four_and_collapsed_above_four(self) -> None:
        from apps.labresults.services.presentation import CARD_INLINE_ITEM_LIMIT

        self.assertEqual(CARD_INLINE_ITEM_LIMIT, 4)
        inline_rel = materialize_release(self.patient, RELEASED_AT, _mixed_items())
        events = list(Event.objects.select_subclasses().filter(patient=self.patient))
        attach_lab_presentation(events)
        self.assertFalse(events[0].lab_collapsed)

        self.client.force_login(self.doctor)
        inline_html = self.client.get(
            reverse(TIMELINE_URL, kwargs={"patient_id": self.patient.pk})
        ).content.decode()
        card_start = inline_html.index(f'aria-labelledby="event-{inline_rel.event.pk}-title"')
        card_html = inline_html[card_start : inline_html.index("</article>", card_start)]
        self.assertNotIn('data-bs-toggle="collapse"', card_html)
        self.assertNotIn('aria-expanded="false"', card_html)
        self.assertNotIn("lab-collapse-toggle", card_html)
        self.assertIn("Hemograma", card_html)
        self.assertIn("Eletrólitos", card_html)

        long_patient = make_patient(self.doctor)
        long_rel = materialize_release(long_patient, RELEASED_AT, self._five_item_payload())
        long_events = list(Event.objects.select_subclasses().filter(patient=long_patient))
        with self.assertNumQueries(3):
            attach_lab_presentation(long_events)
        self.assertTrue(long_events[0].lab_collapsed)
        self.assertEqual(
            long_events[0].lab_summary, "5 resultados · Hemograma, Eletrólitos, Outros"
        )
        self.assertEqual(
            unescape(re.search(r'data-content="([^"]*)"', inline_html).group(1)),  # type: ignore[union-attr]
            build_copy_text(inline_rel),
        )
        long_html = self.client.get(
            reverse(TIMELINE_URL, kwargs={"patient_id": long_patient.pk})
        ).content.decode()
        match = re.search(r'data-content="([^"]*)"', long_html)
        assert match is not None
        self.assertEqual(unescape(match.group(1)), build_copy_text(long_rel))

    def test_collapsed_card_structure_and_actions_outside_collapse(self) -> None:
        from django.utils import timezone

        release = materialize_release(self.patient, RELEASED_AT, self._five_item_payload())
        release.last_content_update_at = timezone.now()
        release.save(update_fields=["last_content_update_at", "updated_at"])
        event_pk = LaboratoryReleaseEvent.objects.get(release=release).pk
        self.client.force_login(self.doctor)
        html = self.client.get(
            reverse(TIMELINE_URL, kwargs={"patient_id": self.patient.pk})
        ).content.decode()
        target_id = f"lab-items-{event_pk}"
        self.assertIn("5 resultados · Hemograma, Eletrólitos, Outros", html)
        self.assertIn('data-bs-toggle="collapse"', html)
        self.assertIn(f'data-bs-target="#{target_id}"', html)
        self.assertIn('aria-expanded="false"', html)
        self.assertIn(f'aria-controls="{target_id}"', html)
        self.assertIn(f'<div class="collapse" id="{target_id}">', html)
        self.assertIn('aria-expanded="true"', html)

        collapse_start = html.index(f'<div class="collapse" id="{target_id}">')
        collapse_end = html.index("</div>", html.index("</ul>", collapse_start))
        before_collapse = html[:collapse_start]
        inside_collapse = html[collapse_start:collapse_end]
        after_collapse = html[collapse_end:]
        self.assertIn("Copiar resultados", before_collapse)
        self.assertIn(f"/labresults/release/{event_pk}/", before_collapse)
        self.assertIn("Atualizado em", after_collapse)
        self.assertIn("Hemograma", inside_collapse)
        self.assertIn("Leucócitos: ", inside_collapse)
        self.assertLess(inside_collapse.index("Hemograma"), inside_collapse.index("Eletrólitos"))
        self.assertLess(inside_collapse.index("Eletrólitos"), inside_collapse.index("Outros"))
