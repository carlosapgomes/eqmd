"""WMX-S4: the map's export hint button teaches the section markers.

The hint popover duplicates the splitter's marker strings, so its central
contract is synchronization: this module imports the parser's ``MARKERS``
and fails if the template text drifts from the parser's rules. The button
is a ``<button type="button">`` with ``data-bs-toggle``, so the global
page-loading overlay never masks it (the hotfix regression class).
"""

from __future__ import annotations

from typing import Any

from bs4 import BeautifulSoup
from django.template import loader

from apps.patients.services.ward_map_note_sections import MARKERS
from apps.patients.tests.test_ward_map_export_view import (
    WardMapExportViewFixture,
)

HINT_MARKER = "data-map-export-hint"
TREE_ONLY_TEMPLATE = "patients/ward_patient_map_tree_only.html"
BASE_TEMPLATE = "base.html"


def template_source(name: str) -> str:
    """Return one template's raw source text for contract assertions."""
    template: Any = loader.get_template(name)
    return template.template.source


class WardMapExportHintTests(WardMapExportViewFixture):
    """One popover help button beside the export action, always rendered."""

    def map_body(self, **params: Any) -> str:
        """Render the full map page and return its decoded body."""
        return self.client.get(self.map_url(), params).content.decode("utf-8")

    def hint_buttons(self, body: str) -> list[Any]:
        """Return every hint button rendered on the page."""
        soup = BeautifulSoup(body, "html.parser")
        return soup.find_all("button", attrs={HINT_MARKER: True})

    def test_the_hint_button_renders_beside_the_enabled_export(self) -> None:
        body = self.map_body()
        buttons = self.hint_buttons(body)
        self.assertEqual(len(buttons), 1)
        button = buttons[0]
        self.assertEqual(button.get("type"), "button")
        self.assertEqual(button.get("data-bs-toggle"), "popover")
        self.assertEqual(button.get("data-bs-html"), "true")
        self.assertTrue(button.get("data-bs-placement"))
        self.assertTrue(button.get("aria-label"))
        row = button.parent
        export = row.find("a", attrs={"data-map-export": True}) if row else None
        self.assertIsNotNone(export)
        self.assertEqual(button.find("i")["class"], ["bi", "bi-question-circle"])

    def test_the_hint_button_renders_beside_the_disabled_export(self) -> None:
        body = self.map_body(q="NadaDisponivel")
        buttons = self.hint_buttons(body)
        self.assertEqual(len(buttons), 1)
        row = buttons[0].parent
        disabled = row.find("a", attrs={"data-map-export-disabled": True})
        self.assertIsNotNone(disabled)

    def test_the_hint_content_names_the_splitter_markers(self) -> None:
        body = self.map_body()
        button = self.hint_buttons(body)[0]
        popover_text = " ".join(
            str(button.get(key, "")) for key in ("data-bs-title", "data-bs-content")
        ).casefold()
        for marker in MARKERS:
            self.assertIn(marker, popover_text)
        self.assertEqual(popover_text.count("###"), len(MARKERS))

    def test_the_markers_have_separate_code_lines(self) -> None:
        button = self.hint_buttons(self.map_body())[0]
        content = BeautifulSoup(str(button["data-bs-content"]), "html.parser")
        markers = content.select("code.d-block")
        self.assertEqual(
            [marker.get_text(strip=True) for marker in markers],
            ["### Lista de problemas", "### Exames", "### Conduta"],
        )
        self.assertTrue(all("text-nowrap" in marker["class"] for marker in markers))
        self.assertEqual(len(content.select("div.bg-light code")), len(MARKERS))

    def test_the_rules_are_short_list_items_after_the_markers(self) -> None:
        button = self.hint_buttons(self.map_body())[0]
        content = BeautifulSoup(str(button["data-bs-content"]), "html.parser")
        self.assertEqual(
            [item.get_text(" ", strip=True) for item in content.select("ul > li")],
            [
                "Use 3 # e um espaço antes do nome.",
                "Dois-pontos (:) são opcionais; maiúsculas/minúsculas não importam.",
                "Pode completar o título: Exames complementares.",
                "Blocos repetidos são reunidos na mesma coluna.",
                "O restante da nota fica em Evolução.",
            ],
        )
        self.assertIsNotNone(content.select_one("div.bg-light + ul"))

    def test_the_hint_stays_out_of_the_tree_only_partial(self) -> None:
        source = template_source(TREE_ONLY_TEMPLATE)
        self.assertNotIn(HINT_MARKER, source)
        self.assertNotIn("data-bs-toggle", source)

    def test_base_template_initializes_popovers(self) -> None:
        source = template_source(BASE_TEMPLATE)
        self.assertIn('[data-bs-toggle="popover"]', source)
        self.assertIn("new bootstrap.Popover", source)
