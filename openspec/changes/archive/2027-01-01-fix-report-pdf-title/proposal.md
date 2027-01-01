# Proposal

## Why

Users fill in the `Title` field on `/reports/create/{uuid}` (as well as on
report edit and duplicate forms), and the value is saved to `Report.title` and
shown on the detail page and patient timeline, yet it is completely omitted from
the generated PDF because `ReportPDFGenerator.generate_from_report` hardcodes
`document_title=""`. In addition, `HospitalLetterheadGenerator.generate_pdf`
passes `document_title` directly to ReportLab `Paragraph` without XML/HTML
escaping (risking parser errors or markup injection once user-entered titles are
rendered), and the report forms still label the optional `title` field in
English (`"Title"`) with a misleading `required-field` asterisk and unrendered
help text.

## What Changes

- Pass trimmed `report.title` as `document_title` from
  `ReportPDFGenerator.generate_from_report` to
  `HospitalLetterheadGenerator.generate_pdf` so non-empty titles render at the
  top of the PDF body and populate PDF `/Title` metadata (while blank or
  whitespace-only titles remain omitted).
- Escape `document_title` with `html.escape` in
  `HospitalLetterheadGenerator.generate_pdf` when constructing the ReportLab
  `DocumentTitle` `Paragraph`, while preserving the plain unescaped string for
  PDF `/Title` metadata.
- Localize the `title` field label to `"Título"` with Portuguese help text in
  report creation, update, and duplication forms (without requiring a database
  migration), remove the misleading `required-field` class from the optional
  `title` label, and render the `help_text` element matching Django's
  `aria-describedby="id_title_helptext"`.
- Existing `ReportTemplate` records that duplicate the title in Markdown
  headings will be adjusted manually by the operator in Django Admin; no
  automatic heading deduplication or data migration is part of this change.

## Capabilities

### New Capabilities

<!-- None; all behavior belongs to existing capability `reports`. -->

### Modified Capabilities

- `reports`: Update PDF generation requirements to render `Report.title` safely
  (with XML escaping and blank-title handling) and populate PDF `/Title`
  metadata, and add Portuguese label, help-text, and optional-field presentation
  requirements for the report `title` field across create, update, and duplicate
  forms.

## Impact

- `apps/reports/services/pdf_generator.py`
  (`ReportPDFGenerator.generate_from_report`)
- `apps/pdfgenerator/services/pdf_generator.py`
  (`HospitalLetterheadGenerator.generate_pdf`)
- `apps/reports/forms.py` (`ReportCreateForm`, `ReportUpdateForm`, inherited by
  `ReportDuplicateForm`)
- `apps/reports/templates/reports/report_create_form.html`,
  `apps/reports/templates/reports/report_update_form.html`, and
  `apps/reports/templates/reports/report_duplicate_form.html`
- `apps/reports/tests/test_report_pdf_view.py`,
  `apps/reports/tests/test_report_create_view.py`,
  `apps/reports/tests/test_report_edit_delete_views.py`,
  `apps/reports/tests/test_report_duplicate_view.py`, and
  `apps/pdfgenerator/tests/test_pdf_generation.py`
- No database migrations, no new dependencies, and no frontend asset rebuild
  needed.
