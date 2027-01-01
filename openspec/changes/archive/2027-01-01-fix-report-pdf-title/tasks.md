# Tasks

## 1. Vertical Slices

- [x] S1 — Render trimmed `Report.title` in report PDFs and `/Title` metadata
      with central XML escaping in `HospitalLetterheadGenerator.generate_pdf` and
      blank-title omission.
      Contract: `slices/slice-001-report-pdf-title-and-xml-escape.md`
- [x] S2 — Localize report title label (`"Título"`) and accessible Portuguese
      `help_text` without `required-field` across create, update, and duplicate
      forms (no migrations).
      Contract: `slices/slice-002-report-title-form-portuguese-ux.md`

## 2. Final Gate

- [x] F1 — Run the affected test suites, lint changed Python files, and verify
      zero pending migrations to confirm integration with zero regressions:

  ```bash
  ./scripts/test.sh \
    apps.pdfgenerator.tests.test_pdf_generation \
    apps.reports.tests.test_report_pdf_view \
    apps.reports.tests.test_markdown_parity \
    apps.reports.tests.test_report_create_view \
    apps.reports.tests.test_report_edit_delete_views \
    apps.reports.tests.test_report_duplicate_view
  ./scripts/lint-changed.sh
  docker exec eqmd_dev python manage.py makemigrations --check --dry-run
  ```
