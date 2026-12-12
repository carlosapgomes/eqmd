# Proposal

## Why

When creating a new discharge report (`Relatório de Alta`), clinicians
currently face empty textareas and must manually copy-paste problems,
lab/imaging exams, and clinical course from the patient's latest evolution note
(`DailyNote`). Meanwhile, the ward map XLSX export already decomposes the
latest published `DailyNote` into structured Markdown sections (`### Lista de
Problemas`, `### Exames`, residual `Evolução`); reusing this decomposition on
discharge report creation—and ensuring list items survive saving and render
properly—eliminates repetitive manual copying while keeping clinician review
intact.

## What Changes

- **Pre-fill discharge report create view from latest valid evolution**: On
  `GET` to `DischargeReportCreateView`, look up the patient's most recent
  published, non-deleted `DailyNote` (excluding human and bot drafts) and
  pre-populate `problems_and_diagnosis` (from `### Lista de Problemas`),
  `exams_list` (from `### Exames`), and `inpatient_medical_history` (from all
  residual content, including `### Conduta` and any other headings/sections).
- **Strip extracted marker headings and normalize list items**: Remove the
  leading `### Lista de Problemas` / `### Exames` heading lines from the
  pre-filled `problems_and_diagnosis` and `exams_list` fields, and ensure
  non-blank lines in those two fields without an existing list marker are
  prefixed with `"- "` so they remain structured lists.
- **Show pre-fill origin notice on create form**: Display a concise Bootstrap 5
  info banner at the top of `dischargereport_create.html` indicating the
  date/time (`DD/MM/YYYY HH:MM`) of the source evolution used to pre-fill the
  fields and reminding the clinician to review before saving.
- **Preserve Markdown lists and headings on save**: Update `clean_text_field()`
  in `apps/dischargereports/utils.py` so single line breaks before list markers
  (`-`, `*`, `+`, `•`, `\d+[.)]`) or around Markdown headings (`#{1,6}`) are
  preserved rather than collapsed into spaces.
- **Render medical content as Markdown on detail view**: Update
  `dischargereport_detail.html` to render the seven medical content fields
  using the shared `|markdown` template filter inside `.markdown-content`
  containers instead of `|linebreaks`.

## Capabilities

### New Capabilities

- `discharge-report-prefill`: Pre-filling the discharge report creation form
  from the patient's latest published evolution note using shared Markdown
  section splitting, list-safe text cleaning, pre-fill provenance notice, and
  Markdown rendering on the discharge report detail page.

### Modified Capabilities

<!-- None: patient-map-export and discharge-report-actions unchanged. -->

## Impact

- `apps/patients/services/ward_map_note_sections.py`: Backward-compatible
  optional parameters on `split_note_sections()` (`markers`,
  `strip_marker_heading`).
- `apps/dischargereports/services/evolution_prefill.py` (new): Latest published
  `DailyNote` lookup, section splitting, and list-item normalization for
  create-time prefill.
- `apps/dischargereports/views.py`: `DischargeReportCreateView.get_initial()`
  and `get_context_data()` integration (leaving `DischargeReportDuplicateView`
  and `DischargeReportDuplicateForm` untouched).
- `apps/dischargereports/utils.py`: `clean_text_field()` list/heading
  preservation.
- `apps/dischargereports/templates/dischargereports/dischargereport_create.html`:
  Subtle pre-fill info banner.
- `apps/dischargereports/templates/dischargereports/dischargereport_detail.html`:
  Switch medical content fields from `|linebreaks` to `|markdown`.
- Automated tests in `apps/patients/tests/` and `apps/dischargereports/tests/`.
