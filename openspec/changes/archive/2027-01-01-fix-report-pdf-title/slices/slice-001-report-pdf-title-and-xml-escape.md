# Slice 001: Render report title safely in PDF body and metadata

## Identity

- **Slice:** 001 — Render report title safely in PDF body and metadata
- **Change:** `fix-report-pdf-title`
- **Task:** `../tasks.md` -> S1

## Objective

Render trimmed `Report.title` at the top of generated report PDFs and in PDF
`/Title` metadata while centrally escaping XML/HTML special characters in
`HospitalLetterheadGenerator.generate_pdf` and omitting blank titles.

## Read first

- `AGENTS.md`
- `PROJECT_CONTEXT.md`
- `openspec/changes/fix-report-pdf-title/design.md` — Decisions 1 and 2
- `openspec/changes/fix-report-pdf-title/specs/reports/spec.md` — MODIFIED
  requirement `PDF generation with letterhead and signature`
- `apps/pdfgenerator/services/pdf_generator.py` —
  `HospitalLetterheadGenerator.generate_pdf`
- `apps/reports/services/pdf_generator.py` —
  `ReportPDFGenerator.generate_from_report`
- `apps/pdfgenerator/tests/test_pdf_generation.py` — `PDFGeneratorTestCase`
- `apps/reports/tests/test_report_pdf_view.py` — `ReportPDFViewTests`
- `apps/reports/tests/test_markdown_parity.py` — `_extract_pdf_text` reference

## Requirements

- **R1** `ReportPDFGenerator.generate_from_report(report)` passes
  `(report.title or "").strip()` as `document_title` to `self.generate_pdf(...)`.
  When `report.title` has non-whitespace text (including surrounding
  whitespace), the generated PDF contains the trimmed title in extracted page-1
  text before the Markdown body text and sets PDF `/Title` metadata to the exact
  unescaped trimmed string.
- **R2** When `report.title` (or `document_title` in
  `HospitalLetterheadGenerator.generate_pdf`) is `None`, `""`, or
  whitespace-only, no `DocumentTitle` `Paragraph` is appended to the story, PDF
  `/Title` metadata is `""`, and the Markdown body, page breaks, and signature
  section render normally.
- **R3** `HospitalLetterheadGenerator.generate_pdf` normalizes `document_title`
  with `.strip()`, passes the plain unescaped string to
  `BaseDocTemplate(..., title=...)`, and passes `html.escape(normalized_title)`
  to `Paragraph(..., self.styles["DocumentTitle"])`. Titles containing `&`, `<`,
  `>`, `"`, `'`, and tag-like text (such as `Cirurgia Cabeça & Pescoço < 24h`
  or `<b>Avaliação</b> "urgente" & 'controle'`) generate HTTP 200 valid PDFs
  without ReportLab XML parser errors, render literal characters (including
  literal `<b>`/`</b>` without bold markup interpretation) in extracted PDF
  text, and store unescaped plain text in `/Title` metadata (no `&amp;`, `&lt;`,
  `&gt;`, `&quot;`, or `&#x27;` entities in `/Title`).

## Requirement -> Evidence Matrix

| Req | Primary evidence                  | Secondary evidence     |
| --- | --------------------------------- | ---------------------- |
| R1  | PDF view text order + `/Title`    | `rg` no empty title    |
| R2  | Blank/whitespace PDF & view tests | Markdown parity pass   |
| R3  | XML-special & tag-like PDF tests  | Escape body only check |

## Expected blast radius

```yaml
expected_files:
  - apps/pdfgenerator/services/pdf_generator.py
  - apps/reports/services/pdf_generator.py
  - apps/pdfgenerator/tests/test_pdf_generation.py
  - apps/reports/tests/test_report_pdf_view.py
out_of_scope:
  - apps/reports/forms.py
  - apps/reports/models.py
  - apps/reports/templates/
  - apps/reports/views/pdf_views.py
  - apps/reports/migrations/
```

Preserved behavior: letterhead, `patient_data = {}`, shared Markdown pipeline
(`parse_markdown` + `render_markdown_pdf_flowables`), `PAGE_BREAK_TOKEN` page
breaks, signature section, PDF download filename
(`Relatorio_{safe_name}_{date_str}.pdf`), and all other
`HospitalLetterheadGenerator` callers (`DischargeReportPDFGenerator`,
`DailyNotePDFGenerator`, `ConsentFormPDFGenerator`, prescriptions).

## Failing-before plan

- **Surface:** TDD (`./scripts/test.sh`)
- **Target:** new failing tests in `PDFGeneratorTestCase`
  (`test_pdf_generation.py`) and `ReportPDFViewTests` (`test_report_pdf_view.py`)
  using `pypdf.PdfReader`
- **Expected failure:** extracted PDF text lacks `report.title` and `/Title`
  metadata is `""` for non-empty titles; unescaped `< 24h`, `&`, or
  `<b>...</b>` titles raise a ReportLab `ParaParser` error (or HTTP 500 in
  `ReportPDFView`) or strip `<b>` tags as markup.

## Implementation constraints

- Use stdlib `from html import escape` in
  `apps/pdfgenerator/services/pdf_generator.py`.
- Keep `BaseDocTemplate(..., title=normalized_title)` unescaped; escape only the
  `Paragraph(...)` argument.
- Do not add automatic heading deduplication for `report.content` (existing
  templates are adjusted manually in Django Admin).
- Global engineering and quality policies follow `AGENTS.md`.

## Structural checks

- Run:

  ```bash
  rg -n 'document_title\s*=\s*""' apps/reports/services/pdf_generator.py
  ```

  Pass: 0 matches. Fail: any match.

- Inspect `HospitalLetterheadGenerator.generate_pdf`: pass when
  `BaseDocTemplate` receives unescaped `normalized_title` and `Paragraph`
  receives `escape(normalized_title)`; fail otherwise.

## Validation

- **Focused:**

  ```bash
  ./scripts/test.sh \
    apps.pdfgenerator.tests.test_pdf_generation \
    apps.reports.tests.test_report_pdf_view \
    apps.reports.tests.test_markdown_parity
  ```

- **Project gates:** per `AGENTS.md`.
- **Runtime / UI verification:** not applicable (covered by `ReportPDFView` HTTP
  response plus `pypdf.PdfReader` extraction and metadata inspection).

## Acceptance criteria

- [ ] R1 passes with failing-before -> passing `ReportPDFViewTests` proving
      trimmed title precedes Markdown body in extracted PDF text and matches
      `/Title` metadata.
- [ ] R2 passes with `PDFGeneratorTestCase` and `ReportPDFViewTests` proving
      empty or whitespace-only titles add no title paragraph, leave `/Title` empty,
      and preserve content and signature rendering.
- [ ] R3 passes with `PDFGeneratorTestCase` and `ReportPDFViewTests` proving
      `&`, `<`, `>`, `"`, `'`, and `<b>...</b>` render literally in PDF text
      without error and remain unescaped in `/Title` metadata.
- [ ] Structural checks pass and focused tests plus `AGENTS.md` gates are green
      with zero regressions in preserved behavior.
- [ ] Worker finishes strictly with `READY_FOR_REVIEW` (with collected evidence)
      or `BLOCKED_NEEDS_DECISION`, without updating `tasks.md` or committing.

## Escalation conditions

Stop and return `BLOCKED_NEEDS_DECISION` if any caller of
`HospitalLetterheadGenerator.generate_pdf` relies on raw ReportLab XML markup in
`document_title`, if a contract contradiction emerges, or if scope expands
outside `expected_files`.
