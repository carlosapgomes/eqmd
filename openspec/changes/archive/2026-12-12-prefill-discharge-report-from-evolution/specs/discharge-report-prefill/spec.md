# discharge-report-prefill Specification

## Purpose

Define pre-filling of the discharge report creation form from the patient's
latest published evolution note, list-preserving text cleaning on save,
provenance notice on the create page, and Markdown rendering on the discharge
report detail page.

## ADDED Requirements

### Requirement: Latest published evolution lookup for create prefill

When rendering the discharge report creation form for a patient, the system
SHALL look up the patient's most recent published, non-deleted evolution note
ordered by event datetime, creation timestamp, and primary key descending,
excluding human drafts and bot drafts.

#### Scenario: Most recent published evolution is selected

- **WHEN** a user opens the discharge report creation page for a patient who
  has multiple published evolution notes and a newer draft or soft-deleted
  evolution note
- **THEN** the system selects the newest published, active evolution note as
  the prefill source
- **AND** ignores drafts and soft-deleted notes

#### Scenario: Patient has no published evolution

- **WHEN** a user opens the discharge report creation page for a patient with
  no published active evolution note (or only blank content)
- **THEN** the problem list, exams list, and inpatient history fields remain
  blank
- **AND** no prefill notice banner is displayed

### Requirement: Evolution section decomposition into discharge report fields

The system SHALL decompose the selected evolution note into
`problems_and_diagnosis` (from level-3 `Lista de Problemas` headings),
`exams_list` (from level-3 `Exames` headings), and `inpatient_medical_history`
(all residual content, including `Conduta` headings and bodies).

#### Scenario: Problem list and exams are extracted while conduta stays in history

- **WHEN** the latest evolution contains `### Lista de Problemas`,
  `### Exames`, `### Conduta`, and narrative evolution text
- **THEN** `problems_and_diagnosis` receives the body under `### Lista de
Problemas` without the heading line
- **AND** `exams_list` receives the body under `### Exames` without the
  heading line
- **AND** `inpatient_medical_history` receives the narrative evolution text
  together with `### Conduta` and its body

#### Scenario: Evolution without recognized markers goes to inpatient history

- **WHEN** the latest evolution contains no `### Lista de Problemas` or
  `### Exames` heading
- **THEN** `problems_and_diagnosis` and `exams_list` remain blank
- **AND** `inpatient_medical_history` receives the full evolution text

### Requirement: List normalization for prefilled problem and exam fields

For `problems_and_diagnosis` and `exams_list` populated from an evolution note,
the system SHALL ensure every non-blank line without an existing Markdown
bullet or ordered-list marker is prefixed with `"- "` so plain line-by-line
items stay formatted as lists.

#### Scenario: Unmarked lines gain bullet prefixes while marked lines stay intact

- **WHEN** an extracted `### Lista de Problemas` or `### Exames` section
  contains plain lines alongside lines starting with `"- "`, `"* "`, `"• "`,
  or `"1. "`
- **THEN** plain non-blank lines are prefixed with `"- "`
- **AND** lines that already start with a bullet or ordered-list marker are
  kept unchanged

### Requirement: Duplication and POST validation preservation

Evolution prefill SHALL apply only when initializing an unbound discharge
report creation form, leaving report duplication unchanged and preserving
user-edited POST values if validation fails.

#### Scenario: Duplicating a report ignores latest evolution

- **WHEN** a user opens the duplicate discharge report page
- **THEN** the form fields are pre-filled from the source discharge report
  rather than the latest evolution note

#### Scenario: Failed POST preserves submitted edits

- **WHEN** a user edits prefilled fields on the creation page and submits
  invalid form data (such as admission date after discharge date)
- **THEN** the re-rendered form preserves the user's submitted values rather
  than overwriting them with evolution prefill

### Requirement: Prefill provenance notice on creation page

When the discharge report creation form is pre-filled from an evolution note,
the system SHALL display a notice banner showing the source evolution's local
date and time in `DD/MM/YYYY HH:MM` format and reminding the clinician to
review the content before saving.

#### Scenario: Info banner shows source evolution timestamp

- **WHEN** the discharge report creation page loads with prefill data from a
  published evolution note
- **THEN** the page displays an info banner containing the evolution's local
  timestamp formatted as `DD/MM/YYYY HH:MM`

### Requirement: List and heading preservation on save

When cleaning discharge report text fields on save, the system SHALL preserve
single line breaks before Markdown list items (bullet or ordered) and around
Markdown headings (`#` through `######`), while continuing to unwrap
mid-sentence line breaks in prose.

#### Scenario: Ordered lists, bullet lists, and headings survive save

- **WHEN** a discharge report is saved with ordered list items (`"1. "`,
  `"2) "`), bullet items (`"- "`, `"* "`, `"+ "`, `"• "`), or headings
  (`### Conduta`) separated by single line breaks
- **THEN** those line breaks are preserved in the saved text
- **AND** mid-sentence line breaks in plain prose continue to be unwrapped

### Requirement: Markdown rendering on discharge report detail page

The discharge report detail page SHALL render the report's seven medical
content fields through the shared Markdown HTML pipeline inside
`.markdown-content` containers instead of plain `|linebreaks`.

#### Scenario: Lists and headings render as HTML elements on detail view

- **WHEN** a user views a saved discharge report whose fields contain Markdown
  lists (`"- "`, `"1. "`) or headings (`### Conduta`)
- **THEN** the detail page renders `<ul>`/`<ol>` lists and heading elements
  rather than raw Markdown syntax or `<br>`-only text
- **AND** unsafe HTML or script payloads are sanitized by the shared Markdown
  pipeline
