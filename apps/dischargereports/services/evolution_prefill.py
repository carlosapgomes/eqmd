"""Prefill discharge report creation fields from a patient's latest DailyNote."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from apps.dailynotes.models import DailyNote
from apps.patients.models import Patient
from apps.patients.services.ward_map_note_sections import (
    MARKER_EXAMES,
    MARKER_LISTA_DE_PROBLEMAS,
    split_note_sections,
)

_LIST_MARKER_RE = re.compile(r"^\s*(?:[-*+•]|\d+[.)])\s+")
_PREFILL_MARKERS = (MARKER_LISTA_DE_PROBLEMAS, MARKER_EXAMES)


@dataclass(frozen=True)
class EvolutionPrefill:
    """Discharge report fields extracted from a patient's latest published note."""

    problems_and_diagnosis: str
    exams_list: str
    inpatient_medical_history: str
    source_datetime: datetime

    def to_initial_dict(self) -> dict[str, str]:
        """Return non-empty field values suitable for form ``initial`` data."""
        fields = {
            "problems_and_diagnosis": self.problems_and_diagnosis,
            "exams_list": self.exams_list,
            "inpatient_medical_history": self.inpatient_medical_history,
        }
        return {field: value for field, value in fields.items() if value}


def _normalize_list_lines(text: str) -> str:
    """Prefix non-blank lines lacking a Markdown list marker with ``- ``."""
    if not text:
        return ""
    normalized: list[str] = []
    for line in text.splitlines():
        if not line.strip():
            normalized.append("")
        elif _LIST_MARKER_RE.match(line):
            normalized.append(line)
        else:
            normalized.append(f"- {line.lstrip()}")
    return "\n".join(normalized)


def build_evolution_prefill(patient: Patient) -> EvolutionPrefill | None:
    """Build prefill data from ``patient``'s latest published, active DailyNote."""
    # Default EventManager excludes human/bot drafts and soft-deleted notes.
    note = (
        DailyNote.objects.filter(patient=patient)
        .order_by("-event_datetime", "-created_at", "-pk")
        .first()
    )
    if note is None or not (note.content or "").strip():
        return None

    sections = split_note_sections(
        note.content,
        markers=_PREFILL_MARKERS,
        strip_marker_heading=True,
    )
    return EvolutionPrefill(
        problems_and_diagnosis=_normalize_list_lines(sections.lista_de_problemas),
        exams_list=_normalize_list_lines(sections.exames),
        inpatient_medical_history=sections.evolucao,
        source_datetime=note.event_datetime,
    )
