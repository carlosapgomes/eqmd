# Design

## Context

See `proposal.md` for motivation and `specs/reports/spec.md` for behavioral
requirements.

Currently:

- `ReportPDFGenerator.generate_from_report`
  (`apps/reports/services/pdf_generator.py`) hardcodes `document_title=""`, a
  leftover from mirroring `ConsentFormPDFGenerator` (whose `ConsentForm` model
  has no `title` field).
- `HospitalLetterheadGenerator.generate_pdf`
  (`apps/pdfgenerator/services/pdf_generator.py`) passes `document_title`
  verbatim both to `BaseDocTemplate(..., title=document_title)` and to
  `Paragraph(document_title, self.styles["DocumentTitle"])` without XML/HTML
  escaping. Existing callers only pass static literals without special
  characters.
- `ReportCreateForm` and `ReportUpdateForm` (`apps/reports/forms.py`) already
  configure Portuguese `label` and `help_text` for `content` inside `__init__`,
  but leave `title` with the model defaults (`verbose_name="Title"`,
  `help_text="Optional title for the report"`). The three report form templates
  (`report_create_form.html`, `report_update_form.html`,
  `report_duplicate_form.html`) apply the `required-field` CSS class to the
  `title` label and omit rendering `form.title.help_text` even though Django
  emits `aria-describedby="id_title_helptext"`.

## Goals / Non-Goals

**Goals:**

- Render trimmed `report.title` at the top of the report PDF body and populate
  PDF `/Title` metadata when non-empty.
- Centrally escape `document_title` for ReportLab `Paragraph` rendering while
  preserving unescaped plain text in PDF `/Title` metadata.
- Localize the `title` field label and help text to Portuguese and remove the
  misleading `required-field` class across create, update, and duplicate forms
  with zero database migrations.

**Non-Goals:**

- No automatic heading deduplication in `report.content` and no template data
  migration (the operator will adjust existing `ReportTemplate` records in
  Django Admin).
- No changes to the PDF download filename or `patient_data = {}`.
- No model `verbose_name`/`help_text` change and no Django migrations.
- No changes to `ReportUpdateForm` syncing `Event.description`.
- No label changes to `document_date` or `template`.

## Decisions

### 1. Pass trimmed `report.title` from `ReportPDFGenerator`

In `ReportPDFGenerator.generate_from_report`
(`apps/reports/services/pdf_generator.py`), compute:

```python
document_title = (report.title or "").strip()
```

and pass `document_title=document_title` to `self.generate_pdf(...)`. Keep the
shared markdown pipeline, `PAGE_BREAK_TOKEN` handling, `patient_data = {}`, and
`_create_signature_section` unchanged.

- **Rationale:** Minimal, localized change that reuses the existing
  `DocumentTitle` flowable and `/Title` metadata path in
  `HospitalLetterheadGenerator`.

### 2. Normalize and XML-escape `document_title` in `HospitalLetterheadGenerator`

In `HospitalLetterheadGenerator.generate_pdf`
(`apps/pdfgenerator/services/pdf_generator.py`):

- Import `escape` from `html`.
- Normalize `normalized_title = document_title.strip() if document_title else ""`.
- Pass `title=normalized_title` (unescaped plain text) to `BaseDocTemplate`.
- When `normalized_title` is non-empty, append
  `Paragraph(escape(normalized_title), self.styles["DocumentTitle"])`.

- **Rationale:** Protects `ReportPDFGenerator` and every other subclass or
  caller (`BasePDFView`, `DischargeReportPDFGenerator`,
  `DailyNotePDFGenerator`, prescriptions) in a single place without
  double-escaping PDF metadata. ReportLab 4.4.2 decodes `html.escape` entities
  (`&amp;`, `&lt;`, `&gt;`, `&quot;`, `&#x27;`) cleanly back to literal glyphs.
- **Alternative discarded:** Escaping only inside `ReportPDFGenerator`. That
  would leave `HospitalLetterheadGenerator.generate_pdf` vulnerable for other
  dynamic titles (such as `BasePDFView`).

### 3. Form-level Portuguese `title` label, help text, and template markup

In `apps/reports/forms.py`, configure inside both `ReportCreateForm.__init__`
(inherited by `ReportDuplicateForm`) and `ReportUpdateForm.__init__`:

```python
self.fields["title"].label = "Título"
self.fields["title"].help_text = (
    "Título opcional exibido no documento PDF e na linha do tempo"
)
```

In `apps/reports/templates/reports/report_create_form.html`,
`apps/reports/templates/reports/report_update_form.html`, and
`apps/reports/templates/reports/report_duplicate_form.html`:

- Remove the `required-field` class from the `form.title` `<label>`.
- Render the help text element matching Django's `aria-describedby` attribute:

```html
{% if form.title.help_text %}
<div id="{{ form.title.id_for_label }}_helptext" class="form-text">
  {{ form.title.help_text }}
</div>
{% endif %}
```

- **Rationale:** Mirrors the existing `content` field configuration pattern in
  `apps/reports/forms.py` and avoids unnecessary model migrations.

### 4. Operational handling of duplicate Markdown headings in templates

Existing `ReportTemplate` records whose `markdown_body` already begins with a
heading matching the report title will be updated manually by the operator in
Django Admin.

## Risks / Trade-offs

- **Visual duplication on existing reports/templates** -> Existing reports and
  templates whose Markdown starts with `# <Title>` will show both the centered
  `DocumentTitle` and the Markdown heading until templates are adjusted in
  Django Admin (explicitly accepted by the user).
- **Plain-text assumption in `document_title`** -> Any caller passing ReportLab
  XML markup in `document_title` would now see literal tags; codebase audit
  confirmed all callers pass plain text only.

## Migration Plan

No database migrations or static asset rebuilds are required. Deploy code
normally; the operator can adjust existing `ReportTemplate` entries in Django
Admin as needed.
