# Ward-map note section columns delta

## MODIFIED Requirements

### Requirement: One sheet per surviving ward

The system SHALL create one sheet per ward that survives the applied
filters, in the map's ward order, each with the fixed columns `Leito`,
`Identificação`, `Médico/Interno`, `Lista de Problemas`, `Evolução`,
`Exames` and `Conduta` in that order.

#### Scenario: Each ward result becomes one sheet

- **GIVEN** a map result with three wards carrying patients
- **WHEN** the user exports
- **THEN** the workbook has one sheet per ward in the map's ward order
- **AND** each sheet lists only that ward's patients
- **AND** every sheet's header row carries the seven fixed columns in order

#### Scenario: An empty retained ward still has a sheet

- **GIVEN** `show_empty_wards` keeps a ward visible while other wards match
- **WHEN** the user exports
- **THEN** that ward's sheet exists with only its header row

### Requirement: Latest published evolution only

`Evolução` SHALL hold the residual text of the patient's most recent
published daily note after its marker sections are extracted, and
`Médico/Interno` SHALL hold that note's author; drafts and deleted notes
SHALL be excluded; when no published note exists the author cell and every
note-derived cell SHALL be blank.

#### Scenario: The most recent published note wins

- **GIVEN** a patient with two published notes at different times
- **WHEN** the workbook is built
- **THEN** the section cells derive from the newer note's content
- **AND** `Médico/Interno` holds the newer note's author

#### Scenario: Equal timestamps break deterministically

- **GIVEN** two published notes for one patient with identical
  `event_datetime` and `created_at`
- **WHEN** the workbook is built
- **THEN** the note with the newest primary key is exported
- **AND** its author and section cells are exported together

#### Scenario: Drafts never leak into the export

- **GIVEN** a patient whose newest notes are a bot draft and a pending human
  draft, plus one older published note
- **WHEN** the workbook is built
- **THEN** only the older published note feeds the section cells

#### Scenario: No evolution leaves the cells blank

- **GIVEN** a patient without any published note
- **WHEN** the workbook is built
- **THEN** `Médico/Interno`, `Lista de Problemas`, `Evolução`, `Exames` and
  `Conduta` are all blank

### Requirement: Sheet titles and readability

Sheet titles SHALL be the sanitized ward abbreviation capped at 31
characters without Excel-forbidden characters (`: \ / ? * [ ]`); when the
sanitized abbreviation is empty the sanitized ward name SHALL be used,
and when that is also empty the deterministic base `Ala` SHALL be used;
titles SHALL be deduplicated case-insensitively on collision, including
against suffixed titles; columns SHALL have the fixed widths 12, 48, 32,
40, 56, 40 and 40.

#### Scenario: Forbidden characters are stripped

- **GIVEN** a ward whose abbreviation contains a forbidden character
- **WHEN** the workbook is built
- **THEN** the sheet title omits that character and stays within 31
  characters

#### Scenario: Colliding sanitized titles are deduplicated

- **GIVEN** two wards whose sanitized abbreviations collide
- **WHEN** the workbook is built
- **THEN** each sheet has a distinct title via a numeric suffix

#### Scenario: A ward with no usable title text gets a base title

- **GIVEN** a ward whose abbreviation and name both sanitize to empty
- **WHEN** the workbook is built
- **THEN** the sheet title uses the deterministic base `Ala`

#### Scenario: Case-only collisions are deduplicated

- **GIVEN** two wards whose sanitized abbreviations differ only by letter
  case
- **WHEN** the workbook is built
- **THEN** each sheet has a distinct title via a numeric suffix

#### Scenario: Fixed column widths are applied

- **WHEN** any sheet is built
- **THEN** the seven columns carry the fixed widths 12, 48, 32, 40, 56, 40
  and 40

## ADDED Requirements

### Requirement: Note section extraction

Marker sections of the exported note SHALL be extracted to their columns.
A **heading line** is a line with up to three leading spaces, then one to
three `#`, then either a space/tab followed by text, or nothing but
spaces/tabs to the end of the line; a line of four or more `#` is never a
heading line. A **marker heading** is a heading line with exactly three
`#` whose text, case-folded, starts with one of the exact marker strings
`lista de problemas`, `exames` or `conduta`, with the next character after
the marker being end-of-line, a space, a tab or `:`; wording variants such
as `Condutas` do not match. A marker heading opens a section that runs
until the next heading line of level 1–3 or the end of the note; lines of
four or more `#` and non-heading lines stay inside the current section. A
**fenced code block** starts at a line of up to three leading spaces
followed by at least three backticks or at least three tildes (one
character kind only; a backtick fence's remainder SHALL NOT contain a
backtick) and ends at the first later line of the same character kind
with up to three leading spaces, at least as many repetitions and nothing
else but spaces/tabs, or at the end of the note; no line inside a fence is
a heading line. The section — its heading line plus its body with leading
and trailing blank lines trimmed — SHALL go to the matching column;
repeated sections of one marker SHALL concatenate in document order
joined by exactly one blank line. All remaining lines SHALL stay in
`Evolução`: interior lines unchanged, the blank lines at each removal seam
swallowed, and the residual's leading and trailing whitespace stripped
only when at least one section was extracted. When no marker heading
matches — including empty and whitespace-only content — the splitter's
residual SHALL equal the note's exact original content, and the
`Evolução` cell SHALL hold what the pre-change export wrote for the same
note after the existing literal-text sanitization and the 32,767-character
cap.

#### Scenario: Three markers split into their columns

- **GIVEN** a note with `### Lista de problemas`, `### Exames` and
  `### Conduta` sections plus a preamble paragraph
- **WHEN** the workbook is built
- **THEN** each marker column holds its section including its heading line
- **AND** `Evolução` holds only the preamble

#### Scenario: Qualified headings still match

- **GIVEN** a note whose headings are `### Exames complementares:` and
  `### CONDUTA DISCUTIDA COM PRECEPTORIA:`
- **WHEN** the workbook is built
- **THEN** both sections are extracted to their respective columns
- **AND** the full heading lines are kept in the cells

#### Scenario: Plural wording variants do not match

- **GIVEN** a note with a `### Condutas discutidas com preceptoria:`
  heading
- **WHEN** the workbook is built
- **THEN** that section is not extracted and stays in `Evolução`

#### Scenario: Repeated Exames blocks concatenate in order

- **GIVEN** a note with two `### Exames…` sections separated by a non-marker
  heading
- **WHEN** the workbook is built
- **THEN** the `Exames` cell holds both sections in document order joined
  by exactly one blank line
- **AND** the separating non-marker heading stays in `Evolução`

#### Scenario: Section edges are trimmed before joining

- **GIVEN** two `### Exames` sections whose bodies begin and end with
  blank lines
- **WHEN** the workbook is built
- **THEN** the blank edges are not carried into the `Exames` cell
- **AND** the sections appear joined by exactly one blank line

#### Scenario: Deeper headings stay inside the section

- **GIVEN** an `### Exames` section that contains a `#### subheading` line
- **WHEN** the workbook is built
- **THEN** the `####` line belongs to the `Exames` cell
- **AND** it does not appear in `Evolução`

#### Scenario: Non-heading variants stay in the residual

- **GIVEN** a note containing `###Exames` without a space, a 4-space
  indented `### Conduta` line and a `### Conduta` line inside a properly
  closed fenced code block
- **WHEN** the workbook is built
- **THEN** all three lines remain in `Evolução` unchanged

#### Scenario: Nested-looking fences do not close early

- **GIVEN** a four-backtick fence whose content contains a three-backtick
  line followed by `### Conduta`, all before the real four-backtick
  closing line
- **WHEN** the workbook is built
- **THEN** the three-backtick line and the `### Conduta` line stay in
  `Evolução` as code content
- **AND** the `Conduta` cell is blank

#### Scenario: Mixed fence characters do not close a fence

- **GIVEN** a tilde fence whose content contains a three-backtick line and
  `### Exames`
- **WHEN** the workbook is built
- **THEN** those lines stay in `Evolução` as code content

#### Scenario: An unclosed fence runs to the end of the note

- **GIVEN** a note whose last lines are an opening three-backtick fence
  containing `### Conduta` with no closing fence
- **WHEN** the workbook is built
- **THEN** the `### Conduta` line stays in `Evolução`

#### Scenario: A fence inside a section belongs to the section

- **GIVEN** an `### Exames` section containing a fenced code block whose
  code includes a `### Conduta` line, closed before the section's next
  heading line
- **WHEN** the workbook is built
- **THEN** the fenced lines, including the `### Conduta` line, belong to
  the `Exames` cell
- **AND** the `Conduta` cell is blank

#### Scenario: Legacy heading levels do not extract

- **GIVEN** a note whose sections use `#### Lista de problemas:`
- **WHEN** the workbook is built
- **THEN** no text is extracted and `Evolução` holds the full content

#### Scenario: A section with no body keeps its heading

- **GIVEN** a note whose last line is `### Conduta` with no text after it
- **WHEN** the workbook is built
- **THEN** the `Conduta` cell holds the heading line alone
- **AND** the heading is removed from `Evolução`

#### Scenario: A whitespace-only body keeps only the heading

- **GIVEN** a `### Exames` section whose only following lines are blank
- **WHEN** the workbook is built
- **THEN** the `Exames` cell holds the heading line alone
- **AND** the blank lines are not carried into any cell

#### Scenario: A marker without a section stays blank

- **GIVEN** a note with `### Lista de problemas` and `### Conduta` sections
  but no `### Exames` heading
- **WHEN** the workbook is built
- **THEN** the `Exames` cell is blank

#### Scenario: A note without markers is unchanged

- **GIVEN** a published note with no matching marker heading, including
  empty or whitespace-only content
- **WHEN** the workbook is built
- **THEN** the `Evolução` cell equals the cell the pre-change export wrote
  for the same note, after the existing literal-text sanitization and the
  32,767-character cap
- **AND** the splitter's residual equals the note's exact original content
- **AND** `Lista de Problemas`, `Exames` and `Conduta` are blank

#### Scenario: Residual edges are stripped only after extraction

- **GIVEN** a note that begins and ends with blank lines and contains a
  `### Conduta` section
- **WHEN** the workbook is built
- **THEN** the residual in `Evolução` carries no leading or trailing blank
  lines
- **AND** a note without any marker keeps its leading and trailing
  whitespace in `Evolução`

#### Scenario: Extracted cells are literal text

- **GIVEN** a note whose `### Conduta` section body begins with `=` and
  contains an XML-illegal control character
- **WHEN** the workbook is built, saved and reopened
- **THEN** the `Conduta` cell begins with its heading line and holds the
  body as literal text without the illegal character, and is not a formula
