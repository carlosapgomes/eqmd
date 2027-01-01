# Spec Delta

## MODIFIED Requirements

### Requirement: PDF generation with letterhead and signature

The system SHALL generate report PDFs with hospital letterhead, render the
report's trimmed `title` at the top of the document body and in PDF `/Title`
metadata when non-empty, omit the title block and keep `/Title` empty when
`title` is empty or whitespace-only, safely escape XML/HTML characters (`&`,
`<`, `>`, quotes) before ReportLab paragraph rendering without corrupting
literal characters in rendered text or `/Title` metadata, support page breaks,
and include a signature section.

#### Scenario: PDF download available

- **WHEN** an authorized user requests a report PDF
- **THEN** the system returns a PDF with letterhead, page breaks, and signature
  section

#### Scenario: Report title rendered in PDF body and metadata

- **WHEN** a report has a non-empty `title` and an authorized user generates
  its PDF
- **THEN** the trimmed title appears in the PDF text above the Markdown content
- **AND** the PDF `/Title` metadata matches the plain trimmed title

#### Scenario: Blank or whitespace-only title omitted from PDF

- **WHEN** a report has an empty or whitespace-only `title`
- **THEN** no document title heading is rendered in the PDF body
- **AND** the PDF `/Title` metadata is empty
- **AND** the Markdown content and signature section still render normally

#### Scenario: Special XML characters in title render safely

- **WHEN** a report `title` contains characters such as `&`, `<`, `>`, `"`, or
  `'` (for example, `Cirurgia Cabeça & Pescoço < 24h` or `<b>Avaliação</b>`)
- **THEN** PDF generation succeeds without ReportLab XML parser errors
- **AND** the literal characters appear in extracted PDF text without markup
  interpretation
- **AND** the PDF `/Title` metadata stores the unescaped plain text

## ADDED Requirements

### Requirement: Report title form presentation in Portuguese

Report creation, update, and duplication forms SHALL label `title` as
`"Título"` with Portuguese help text stating it is optional and shown in the
PDF and timeline. Forms SHALL NOT apply `required-field` to the `title` label,
and SHALL render the help text with `id="id_title_helptext"`. Blank submission
and template-name fallback semantics SHALL remain unchanged.

#### Scenario: Report create form displays Portuguese optional title controls

- **WHEN** an authorized user opens `/reports/create/{patient_id}/`
- **THEN** the `title` label displays `"Título"` without the `required-field`
  class
- **AND** Portuguese help text is rendered with `id="id_title_helptext"`
  matching the input's `aria-describedby` attribute

#### Scenario: Report update and duplicate forms match Portuguese title controls

- **WHEN** an authorized user opens the report update or duplicate form
- **THEN** both render the `"Título"` label without the `required-field` class
- **AND** both display the matching Portuguese `help_text` with
  `id="id_title_helptext"`

#### Scenario: Optional title submission semantics preserved

- **WHEN** a user submits a manual report with an empty title or a
  template-based report with an empty title
- **THEN** manual submission succeeds with an empty title
- **AND** template-based submission still defaults the title to `template.name`
