"""WMNS-S2: workbook integration for the note-section columns.

The golden split, extracted-cell literal-text safety, concatenated
`Exames` truncation and no-marker behavior-preservation scenarios live
here with their own line budget; `test_ward_map_export.py` only carries
the in-place constant/index swaps of the seven-column layout.
"""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID

from django.utils import timezone
from openpyxl.worksheet.worksheet import Worksheet

from apps.dailynotes.models import DailyNote
from apps.patients.models import Patient
from apps.patients.tests.test_ward_map_export import (
    WardMapExportFixture,
    build,
    cached_ward,
    cell_text,
    reopen,
)

AUTHOR_COLUMN = 3
LISTA_COLUMN = 4
EVOLUCAO_COLUMN = 5
EXAMES_COLUMN = 6
CONDUTA_COLUMN = 7
NOTE_COLUMNS = (LISTA_COLUMN, EVOLUCAO_COLUMN, EXAMES_COLUMN, CONDUTA_COLUMN)


class WardMapExportSectionsTests(WardMapExportFixture):
    """Section cells derive from the splitter over the latest note."""

    def note_cells(self, patient: Patient) -> tuple[str, ...]:
        sheet = self.sheet_of([patient])
        return tuple(cell_text(sheet, 2, column) for column in NOTE_COLUMNS)

    def reopened_sheet(self, patient: Patient) -> Worksheet:
        return reopen(build([cached_ward(self.ward, [patient])]))["ALA"]

    def test_golden_split_round_trip(self) -> None:
        patient = self.make_inpatient("Maria")
        self.publish(
            patient,
            content=(
                "Preamble paragraph.\n\n### Lista de problemas\n- Hipertensão\n\n"
                "### Exames\n- Hemoglobina\n\n### Conduta\n- Revisar amanhã\n"
            ),
        )
        sheet = self.reopened_sheet(patient)
        self.assertEqual(
            tuple(cell_text(sheet, 2, column) for column in NOTE_COLUMNS),
            (
                "### Lista de problemas\n- Hipertensão",
                "Preamble paragraph.",
                "### Exames\n- Hemoglobina",
                "### Conduta\n- Revisar amanhã",
            ),
        )

    def test_extracted_cell_with_equals_body_is_literal_text(self) -> None:
        patient = self.make_inpatient("Maria")
        self.publish(patient, content="### Conduta\n=SOMA(A1:A2)\x07texto\n")
        cell = self.reopened_sheet(patient).cell(row=2, column=CONDUTA_COLUMN)
        self.assertEqual(cell.value, "### Conduta\n=SOMA(A1:A2)texto")
        self.assertEqual(cell.data_type, "s")

    def test_concatenated_exames_cell_is_truncated_to_the_limit(self) -> None:
        patient = self.make_inpatient("Maria")
        first, second = "x" * 20_000, "y" * 20_000
        self.publish(
            patient,
            content=f"### Exames\n{first}\n\n## Intercorrência\n\n### Exames\n{second}\n",
        )
        cell = self.reopened_sheet(patient).cell(row=2, column=EXAMES_COLUMN)
        expected = f"### Exames\n{first}\n\n### Exames\n{second}"
        self.assertEqual(cell.value, expected[:32_767])
        self.assertEqual(len(str(cell.value)), 32_767)

    def test_no_marker_note_preserves_the_pre_change_cell(self) -> None:
        patient = self.make_inpatient("Maria")
        self.publish(patient, content="  =SOMA(A1)\x07 plano  \n\n")
        sheet = self.reopened_sheet(patient)
        self.assertEqual(
            cell_text(sheet, 2, EVOLUCAO_COLUMN), "  =SOMA(A1) plano  \n\n"
        )
        self.assertEqual(cell_text(sheet, 2, LISTA_COLUMN), "")
        self.assertEqual(cell_text(sheet, 2, EXAMES_COLUMN), "")
        self.assertEqual(cell_text(sheet, 2, CONDUTA_COLUMN), "")

    def test_patient_without_a_note_leaves_author_and_note_cells_blank(self) -> None:
        sheet = self.sheet_of([self.make_inpatient("Maria")])
        cells = tuple(
            cell_text(sheet, 2, column) for column in (AUTHOR_COLUMN, *NOTE_COLUMNS)
        )
        self.assertEqual(cells, ("", "", "", "", ""))

    def test_latest_published_note_feeds_the_section_cells(self) -> None:
        patient = self.make_inpatient("Maria")
        now = timezone.now()
        self.publish(patient, content="### Conduta\nAntiga\n", when=now)
        self.publish(
            patient, content="### Conduta\nNova\n", when=now + timedelta(hours=1)
        )
        self.assertEqual(self.note_cells(patient)[3], "### Conduta\nNova")

    def test_drafts_do_not_feed_the_section_cells(self) -> None:
        patient = self.make_inpatient("Maria")
        now = timezone.now()
        self.publish(patient, content="### Conduta\nPublicada\n", when=now)
        self.publish(patient, content="### Conduta\nRascunho\n", when=now, draft=True)
        self.assertEqual(self.note_cells(patient)[3], "### Conduta\nPublicada")

    def test_equal_timestamps_break_by_newest_primary_key(self) -> None:
        patient = self.make_inpatient("Maria")
        when = timezone.now() - timedelta(hours=3)
        older = self.publish(
            patient, content="### Conduta\nPk menor\n", when=when, note_id=UUID(int=1)
        )
        newer = self.publish(
            patient, content="### Conduta\nPk maior\n", when=when, note_id=UUID(int=2)
        )
        DailyNote.objects.filter(pk__in=[older.pk, newer.pk]).update(created_at=when)
        self.assertEqual(self.note_cells(patient)[3], "### Conduta\nPk maior")
