# Design

## Context

See `proposal.md` for motivation. Currently:

- `apps/patients/services/ward_map_note_sections.py` implements
  `split_note_sections(content: str) -> NoteSections`, a pure-Python Markdown
  scanner used by `apps/patients/services/ward_map_export.py` to split the
  latest published `DailyNote` into `lista_de_problemas`, `exames`, `conduta`,
  and residual `evolucao`. Today `split_note_sections` hardcodes all three
  markers and always keeps the `### ...` heading line inside each extracted
  section.
- `DischargeReportCreateView` (`apps/dischargereports/views.py`) renders
  `DischargeReportCreateForm` (`apps/dischargereports/forms.py`), which only
  pre-populates `event_datetime`, `admission_date`, and `discharge_date` in
  `__init__`. `DischargeReportDuplicateForm` inherits from
  `DischargeReportCreateForm`.
- `DischargeReport.save()` invokes `clean_discharge_report_text_fields()`
  (`apps/dischargereports/utils.py`), whose `clean_text_field()` regex
  collapses single newlines between word/number characters—breaking ordered
  lists (`1. ...\n2. ...`), unmarked line items, and headings
  (`### Conduta\n...`).
- `dischargereport_detail.html` under
  `apps/dischargereports/templates/dischargereports/` renders the seven medical
  content fields with `|linebreaks`, whereas
  `apps/dailynotes/templates/dailynotes/dailynote_detail.html` already uses the
  shared `|markdown` filter (`apps/core/templatetags/markdown_tags.py`) inside
  `.markdown-content`.

## Goals / Non-Goals

**Goals:**

- Reuse `split_note_sections()` without duplicating Markdown scanning logic or
  altering ward map XLSX export output.
- Pre-populate `problems_and_diagnosis`, `exams_list`, and
  `inpatient_medical_history` on `DischargeReportCreateView` from the latest
  published, active `DailyNote` (keeping `### Conduta` inside
  `inpatient_medical_history`).
- Keep `problems_and_diagnosis` and `exams_list` formatted as valid Markdown
  lists through save, detail rendering, and PDF generation.
- Display a clear, non-intrusive provenance banner on the create page when
  prefill occurs.

**Non-Goals:**

- Changing ward map XLSX export columns, markers, or heading retention.
- Modifying `DischargeReportDuplicateView` or `DischargeReportUpdateView`
  prefill behavior.
- Replacing `DischargeReport.get_copy_text()` plaintext clipboard output or
  `dischargereport_confirm_delete.html` truncated preview.
- Changing `DischargeReportPDFGenerator` layout or parser.

## Decisions

### D1 — Extend `split_note_sections()` with backward-compatible flags

Add keyword-only parameters to `split_note_sections()` in
`apps/patients/services/ward_map_note_sections.py`:

```python
def split_note_sections(
    content: str,
    *,
    markers: tuple[str, ...] = MARKERS,
    strip_marker_heading: bool = False,
) -> NoteSections:
```

- When called with no keyword arguments (as in `ward_map_export.py`), behavior
  is 100% identical.
- Passing `markers=(MARKER_LISTA_DE_PROBLEMAS, MARKER_EXAMES)` causes
  `### Conduta` to be treated as an unmatched heading and remain in the
  residual `evolucao`.
- Passing `strip_marker_heading=True` omits `lines[0]` (the `### ...` heading
  line) in `_section_text()`, returning only the blank-edge-trimmed body. If a
  matched section has no body lines, it yields `""`.
- **Alternative considered:** Post-processing the output of
  `split_note_sections()` in `dischargereports` or duplicating the scanner.
  Rejected because `split_note_sections` already handles fenced code blocks,
  CRLF, and case-insensitive headings cleanly, and adding two optional
  parameters avoids duplicate parsing logic.

### D2 — Dedicated `evolution_prefill` service in `DischargeReportCreateView`

Create `apps/dischargereports/services/evolution_prefill.py` with a
dataclass/helper (e.g., `build_evolution_prefill(patient)`) that:

1. Queries `DailyNote.objects.filter(patient=patient)` ordered by
   `("-event_datetime", "-created_at", "-pk")` and takes `.first()` (the
   default `EventManager` excludes human drafts, bot drafts, and soft-deleted
   notes, matching `ward_map_export.py`).
2. Returns `None` when no note exists or `note.content.strip() == ""`.
3. Calls `split_note_sections(note.content, markers=(MARKER_LISTA_DE_PROBLEMAS,
MARKER_EXAMES), strip_marker_heading=True)`.
4. Normalizes `lista_de_problemas` and `exames` line-by-line: any non-blank line
   not already starting with `"- "`, `"* "`, `"+ "`, `"• "`, or `"\d+[.)] "`
   gets `"- "` prepended.
5. Returns the prefill initial dict (`problems_and_diagnosis`, `exams_list`,
   `inpatient_medical_history`) plus `source_datetime` (`note.event_datetime`).

Wire this into `DischargeReportCreateView`:

- `get_initial()` calls the helper once (or caches the result on
  `self._evolution_prefill` during the request) and merges non-empty fields
  into `initial`.
- `get_context_data()` passes `prefill_source_datetime` to
  `dischargereport_create.html`.
- **Why in the view instead of `DischargeReportCreateForm.__init__`?**
  `DischargeReportDuplicateForm` subclasses `DischargeReportCreateForm`;
  putting evolution lookup in `DischargeReportCreateView` guarantees zero
  impact or extra queries on duplication, and Django only uses `get_initial()`
  for unbound forms so failed POST re-renders preserve user input.

### D3 — Preserve lists and headings in `clean_text_field()`

Update `clean_text_field()` in `apps/dischargereports/utils.py` so single `\n`
characters are NOT collapsed into spaces when:

- The next line starts with a list marker (`[-*+•]\s+` or `\d+[.)]\s+`), or
- Either the current line or the next line is a Markdown heading
  (`^\s{0,3}#{1,6}(?:\s|$)`).

Existing mid-sentence unwrapping, sentence-break preservation (`.!?`), and
paragraph-break (`\n\n`) preservation remain intact.

### D4 — Render detail view fields with `|markdown`

In
`apps/dischargereports/templates/dischargereports/dischargereport_detail.html`,
load `{% load markdown_tags %}` and replace `{{ report.<field>|linebreaks }}`
with `<div class="markdown-content">{{ report.<field>|markdown }}</div>` for
the seven medical content fields, reusing the `.markdown-content` CSS
conventions from `dailynote_detail.html` (headings, lists, paragraphs). The
shared `|markdown` pipeline already sanitizes HTML output against XSS.

### D5 — Provenance info banner on `dischargereport_create.html`

When `prefill_source_datetime` is present in context, render a compact
Bootstrap 5 `alert alert-info` banner inside the create card body above the
form fields showing:

`Campos pré-preenchidos a partir da última evolução de DD/MM/AAAA HH:MM. Revise
o conteúdo antes de salvar.`

## Risks / Trade-offs

- **[Risk] A patient's latest `DailyNote` has non-standard headings like
  `## Problemas` (level 2) instead of `### Lista de Problemas` (level 3)** →
  Mitigation: Consistent with ward map XLSX export, only level-3
  `### Lista de Problemas` and `### Exames` are extracted; everything else
  safely lands in `inpatient_medical_history` so no clinical text is ever lost.
- **[Risk] Existing tests for `clean_text_field()` expect mid-sentence newlines
  to collapse** → Mitigation: The new guards in `clean_text_field()` only skip
  collapsing around list markers and Markdown headings; existing prose
  unwrapping tests stay green.
- **[Risk] Detail page HTML changes for legacy plain-text reports** →
  Mitigation: Plain text paragraphs and `"- "` lists render cleanly through
  `|markdown`; `get_copy_text()` and PDF generation are unaffected.
