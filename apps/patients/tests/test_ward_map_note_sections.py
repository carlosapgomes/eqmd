"""WMNS-S1: pure splitter of note markdown into marker sections + residual."""

from __future__ import annotations

from django.test import SimpleTestCase

from apps.patients.services.ward_map_note_sections import (
    MARKER_CONDUTA,
    MARKER_EXAMES,
    MARKER_LISTA_DE_PROBLEMAS,
    split_note_sections,
)


class SplitNoteSectionsTests(SimpleTestCase):
    def test_three_markers_split_and_preamble_is_residual(self) -> None:
        content = (
            "Preamble paragraph.\n\n"
            "### Lista de problemas\nProblem A\n\n"
            "### Exames\nBlood test\n\n"
            "### Conduta\nContinue treatment"
        )
        sections = split_note_sections(content)
        self.assertEqual(
            sections.lista_de_problemas, "### Lista de problemas\nProblem A"
        )
        self.assertEqual(sections.exames, "### Exames\nBlood test")
        self.assertEqual(sections.conduta, "### Conduta\nContinue treatment")
        self.assertEqual(sections.evolucao, "Preamble paragraph.")

    def test_qualified_headings_match_case_insensitive(self) -> None:
        content = (
            "### Exames complementares:\nCT scan\n\n"
            "### CONDUTA DISCUTIDA COM PRECEPTORIA:\nDiscussed"
        )
        sections = split_note_sections(content)
        self.assertEqual(sections.exames, "### Exames complementares:\nCT scan")
        self.assertEqual(
            sections.conduta,
            "### CONDUTA DISCUTIDA COM PRECEPTORIA:\nDiscussed",
        )
        self.assertEqual(sections.evolucao, "")

    def test_marker_colon_and_tab_boundary(self) -> None:
        content = "### Exames:\nA\n\n### Conduta\tdone"
        sections = split_note_sections(content)
        self.assertEqual(sections.exames, "### Exames:\nA")
        self.assertEqual(sections.conduta, "### Conduta\tdone")

    def test_plural_variant_does_not_match(self) -> None:
        content = "Intro\n\n### Condutas discutidas com preceptoria:\nBody"
        sections = split_note_sections(content)
        self.assertEqual(sections.conduta, "")
        self.assertEqual(sections.evolucao, content.strip())

    def test_section_ends_at_level_one_to_three_heading(self) -> None:
        content = "### Exames\nBody\n## Notes\nResidual line"
        sections = split_note_sections(content)
        self.assertEqual(sections.exames, "### Exames\nBody")
        self.assertEqual(sections.evolucao, "## Notes\nResidual line")

    def test_bare_level_three_heading_closes_section(self) -> None:
        content = "### Exames\nBody\n###\nTail"
        sections = split_note_sections(content)
        self.assertEqual(sections.exames, "### Exames\nBody")
        # Bare ### line and Tail stay in residual; seam blanks none.
        self.assertEqual(sections.evolucao, "###\nTail")

    def test_level_four_heading_stays_inside_section(self) -> None:
        content = "### Exames\nBody\n#### subheading\nMore"
        sections = split_note_sections(content)
        self.assertEqual(sections.exames, "### Exames\nBody\n#### subheading\nMore")
        self.assertEqual(sections.evolucao, "")

    def test_legacy_level_four_marker_does_not_extract(self) -> None:
        content = "#### Lista de problemas:\nBody"
        sections = split_note_sections(content)
        self.assertEqual(sections.lista_de_problemas, "")
        self.assertEqual(sections.evolucao, content)

    def test_no_space_and_indented_headings_do_not_match(self) -> None:
        content = "###Exames\nBody\n    ### Conduta\nOther"
        sections = split_note_sections(content)
        self.assertEqual(sections.exames, "")
        self.assertEqual(sections.conduta, "")
        self.assertEqual(sections.evolucao, content)

    def test_up_to_three_leading_spaces_match(self) -> None:
        content = "   ### Exames\nBody"
        sections = split_note_sections(content)
        self.assertEqual(sections.exames, "   ### Exames\nBody")

    def test_heading_line_kept_as_first_line(self) -> None:
        content = "Pre\n### Conduta discutida com preceptoria (Dr. X):\nPlan"
        sections = split_note_sections(content)
        self.assertTrue(sections.conduta.startswith("### Conduta discutida"))
        self.assertEqual(sections.evolucao, "Pre")

    def test_bodyless_section_keeps_only_heading(self) -> None:
        content = "Pre\n\n### Conduta"
        sections = split_note_sections(content)
        self.assertEqual(sections.conduta, "### Conduta")
        self.assertEqual(sections.evolucao, "Pre")

    def test_whitespace_only_body_keeps_only_heading(self) -> None:
        content = "### Exames\n\n   \n\n## Next\nTail"
        sections = split_note_sections(content)
        self.assertEqual(sections.exames, "### Exames")
        self.assertEqual(sections.evolucao, "## Next\nTail")

    def test_section_body_blank_edges_trimmed(self) -> None:
        content = "### Exames\n\n\nBody\n\n\n## Next"
        sections = split_note_sections(content)
        self.assertEqual(sections.exames, "### Exames\nBody")

    def test_repeated_sections_concatenate_with_one_blank_line(self) -> None:
        content = "### Exames\n\nFirst\n\n### Conduta\nPlan\n\n### Exames\n\nSecond\n"
        sections = split_note_sections(content)
        self.assertEqual(sections.exames, "### Exames\nFirst\n\n### Exames\nSecond")
        self.assertEqual(sections.conduta, "### Conduta\nPlan")

    def test_residual_seam_blank_lines_swallowed(self) -> None:
        content = "Before\n\n\n### Exames\nBody\n\n## Notes\nAfter"
        sections = split_note_sections(content)
        self.assertEqual(sections.evolucao, "Before\n## Notes\nAfter")

    def test_residual_edges_stripped_only_after_extraction(self) -> None:
        content = "\n\nPreamble\n\n### Conduta\nPlan\n\n"
        sections = split_note_sections(content)
        self.assertEqual(sections.evolucao, "Preamble")

    def test_missing_marker_stays_blank(self) -> None:
        content = "### Lista de problemas\nA\n\n### Conduta\nB"
        sections = split_note_sections(content)
        self.assertEqual(sections.exames, "")
        self.assertEqual(sections.evolucao, "")

    def test_fence_hides_marker_inside_backticks(self) -> None:
        content = "```\n### Conduta\n```\nText"
        sections = split_note_sections(content)
        self.assertEqual(sections.conduta, "")
        self.assertEqual(sections.evolucao, content)

    def test_fence_with_info_string(self) -> None:
        content = "```python\n### Exames\n```\nText"
        sections = split_note_sections(content)
        self.assertEqual(sections.exames, "")
        self.assertEqual(sections.evolucao, content)

    def test_three_backticks_inside_four_backtick_fence_do_not_close(self) -> None:
        content = "````\n```\n### Conduta\n````\nText"
        sections = split_note_sections(content)
        self.assertEqual(sections.conduta, "")
        self.assertEqual(sections.evolucao, content)

    def test_three_backticks_inside_tilde_fence_do_not_close(self) -> None:
        content = "~~~\n```\n### Exames\n~~~\nText"
        sections = split_note_sections(content)
        self.assertEqual(sections.exames, "")
        self.assertEqual(sections.evolucao, content)

    def test_unclosed_fence_runs_to_end(self) -> None:
        content = "Text\n```\n### Conduta"
        sections = split_note_sections(content)
        self.assertEqual(sections.conduta, "")
        self.assertEqual(sections.evolucao, content)

    def test_tilde_fence_closes_with_longer_tilde_line(self) -> None:
        content = "~~~\n### Exames\n~~~~\n### Conduta\nPlan"
        sections = split_note_sections(content)
        self.assertEqual(sections.exames, "")
        self.assertEqual(sections.conduta, "### Conduta\nPlan")
        self.assertEqual(sections.evolucao, "~~~\n### Exames\n~~~~")

    def test_backtick_fence_remainder_with_backtick_does_not_open(self) -> None:
        content = "```code```\n### Exames\nBody"
        sections = split_note_sections(content)
        self.assertEqual(sections.exames, "### Exames\nBody")
        self.assertEqual(sections.evolucao, "```code```")

    def test_fence_indented_four_spaces_does_not_open(self) -> None:
        content = "    ```\n### Exames\nBody"
        sections = split_note_sections(content)
        self.assertEqual(sections.exames, "### Exames\nBody")

    def test_verbatim_no_marker_byte_for_byte(self) -> None:
        content = "  keep  \r\nspaces  \r\n\r\n### Condutas variant  \r\n"
        sections = split_note_sections(content)
        self.assertEqual(sections.evolucao, content)
        self.assertEqual(sections.lista_de_problemas, "")
        self.assertEqual(sections.exames, "")
        self.assertEqual(sections.conduta, "")

    def test_verbatim_empty_and_whitespace_only(self) -> None:
        for content in ("", "   \n\t\n  "):
            sections = split_note_sections(content)
            self.assertEqual(sections.evolucao, content)
            self.assertEqual(sections.exames, "")

    def test_crlf_heading_matches(self) -> None:
        content = "Pre\r\n### Conduta\r\nPlan\r\n"
        sections = split_note_sections(content)
        self.assertEqual(sections.conduta, "### Conduta\r\nPlan")
        self.assertEqual(sections.evolucao, "Pre")

    def test_crlf_residual_interior_preserved(self) -> None:
        content = "Before\r\nstill before\r\n### Conduta\r\nPlan"
        sections = split_note_sections(content)
        self.assertEqual(sections.evolucao, "Before\r\nstill before")
        self.assertEqual(sections.conduta, "### Conduta\r\nPlan")

    def test_unicode_line_separator_is_not_a_line_boundary(self) -> None:
        content = "texto\u2028### Conduta\n### Exames\nBody"
        sections = split_note_sections(content)
        self.assertEqual(sections.conduta, "")
        self.assertEqual(sections.exames, "### Exames\nBody")
        self.assertEqual(sections.evolucao, "texto\u2028### Conduta")

    def test_fence_inside_section_belongs_to_section(self) -> None:
        content = (
            "### Exames\nIntro\n```\n### Conduta\ncode\n```\n"
            "Final item\n## Notes\nAfter"
        )
        sections = split_note_sections(content)
        self.assertEqual(
            sections.exames,
            "### Exames\nIntro\n```\n### Conduta\ncode\n```\nFinal item",
        )
        self.assertEqual(sections.conduta, "")
        self.assertEqual(sections.evolucao, "## Notes\nAfter")

    def test_fence_close_with_trailing_text_does_not_close(self) -> None:
        content = "```\n### Exames\n``` trailing\n### Conduta\n```\nText"
        sections = split_note_sections(content)
        self.assertEqual(sections.exames, "")
        self.assertEqual(sections.conduta, "")
        self.assertEqual(sections.evolucao, content)

    def test_fence_indented_one_to_three_spaces_opens(self) -> None:
        for indent in (" ", "  ", "   "):
            content = f"{indent}```\n### Exames\n{indent}```\nText"
            sections = split_note_sections(content)
            self.assertEqual(sections.exames, "")
            self.assertEqual(sections.evolucao, content)

    def test_repeated_exames_separated_by_non_marker_heading(self) -> None:
        content = "### Exames\nFirst\n\n## Notes\nSeparator body\n\n### Exames\nSecond"
        sections = split_note_sections(content)
        self.assertEqual(sections.exames, "### Exames\nFirst\n\n### Exames\nSecond")
        self.assertEqual(sections.evolucao, "## Notes\nSeparator body")

    def test_residual_edge_whitespace_stripped_after_extraction(self) -> None:
        sections = split_note_sections("  Pre  \n### Conduta\nPlan")
        self.assertEqual(sections.evolucao, "Pre")
        self.assertEqual(sections.conduta, "### Conduta\nPlan")

    def test_residual_interior_whitespace_untouched(self) -> None:
        content = "First  line\n  second  line  \n### Conduta\nPlan"
        sections = split_note_sections(content)
        self.assertEqual(sections.evolucao, "First  line\n  second  line")

    def test_section_cell_not_edge_whitespace_stripped(self) -> None:
        content = "### Conduta\n  Plan with spaces  \n## Next\nTail"
        sections = split_note_sections(content)
        self.assertEqual(sections.conduta, "### Conduta\n  Plan with spaces  ")
        self.assertEqual(sections.evolucao, "## Next\nTail")

    def test_crlf_fence_matches(self) -> None:
        content = "```\r\n### Exames\r\n```\r\nText"
        sections = split_note_sections(content)
        self.assertEqual(sections.exames, "")
        self.assertEqual(sections.evolucao, content)

    def test_custom_markers_leave_excluded_marker_in_residual(self) -> None:
        content = (
            "Preamble.\n\n"
            "### Lista de Problemas\nProblem A\n\n"
            "### Exames\nHemograma\n\n"
            "### Conduta\nManter dieta"
        )
        sections = split_note_sections(
            content, markers=(MARKER_LISTA_DE_PROBLEMAS, MARKER_EXAMES)
        )
        self.assertEqual(
            sections.lista_de_problemas, "### Lista de Problemas\nProblem A"
        )
        self.assertEqual(sections.exames, "### Exames\nHemograma")
        self.assertEqual(sections.conduta, "")
        self.assertEqual(sections.evolucao, "Preamble.\n### Conduta\nManter dieta")

    def test_strip_marker_heading_omits_heading_line(self) -> None:
        content = (
            "Preamble.\n\n"
            "### Lista de Problemas\n\nProblem A\n\n"
            "### Exames\nHemograma\n\n"
            "### Conduta\nManter dieta"
        )
        sections = split_note_sections(
            content,
            markers=(MARKER_LISTA_DE_PROBLEMAS, MARKER_EXAMES, MARKER_CONDUTA),
            strip_marker_heading=True,
        )
        self.assertEqual(sections.lista_de_problemas, "Problem A")
        self.assertEqual(sections.exames, "Hemograma")
        self.assertEqual(sections.conduta, "Manter dieta")
        self.assertEqual(sections.evolucao, "Preamble.")

    def test_strip_marker_heading_empty_body_yields_empty_string(self) -> None:
        content = "### Lista de Problemas\n\n   \n\n### Exames\nHemograma"
        sections = split_note_sections(content, strip_marker_heading=True)
        self.assertEqual(sections.lista_de_problemas, "")
        self.assertEqual(sections.exames, "Hemograma")

    def test_strip_marker_heading_skips_empty_repeated_section(self) -> None:
        content = "### Exames\n\n### Exames\nHemograma"
        sections = split_note_sections(content, strip_marker_heading=True)
        self.assertEqual(sections.exames, "Hemograma")

    def test_custom_markers_no_match_returns_verbatim_evolucao(self) -> None:
        content = "  Evolução\r\n### Conduta\r\nManter"
        sections = split_note_sections(
            content,
            markers=(MARKER_LISTA_DE_PROBLEMAS, MARKER_EXAMES),
            strip_marker_heading=True,
        )
        self.assertEqual(sections.lista_de_problemas, "")
        self.assertEqual(sections.exames, "")
        self.assertEqual(sections.conduta, "")
        self.assertEqual(sections.evolucao, content)
