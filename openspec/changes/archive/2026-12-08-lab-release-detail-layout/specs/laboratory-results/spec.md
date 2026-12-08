# laboratory-results Delta

## MODIFIED Requirements

### Requirement: Consultable immutable revision history

The system SHALL expose the observed revision history in the authorized result
detail, including prior values, source revision, release instant, publication
and local import times, and technical authorship. Current values SHALL remain
clearly distinguished from historical values and SHALL be visible without any
interaction. The revision history SHALL be offered on demand in a collapsed
section placed after the current values; once expanded, current values and
their revision history SHALL be presented grouped by the source-supplied
clinical group and in the shared ordering; group labels SHALL reflect the
current classification of the item and SHALL never be attributed to individual
revisions.

#### Scenario: User inspects a correction

- **WHEN** a reader opens the detail after a value changed and expands the
  revision history
- **THEN** both old and current observed values are inspectable
- **AND** each is associated with its source revision and provenance
- **AND** historical values cannot be edited through that interface

#### Scenario: Initial snapshot already contains a revised result

- **WHEN** the first imported snapshot contains revision 3
- **THEN** revision 3 is retained as the first observed version
- **AND** nonexistent local copies of revisions 1 and 2 are not fabricated

#### Scenario: Revision history is collapsed by default

- **WHEN** a reader opens the detail
- **THEN** the current values are visible and the revision history is collapsed
- **AND** a control with `aria-expanded="false"` and `aria-controls`
  identifies the collapsed section

#### Scenario: Revision history expands on demand

- **WHEN** the reader activates the history control
- **THEN** the revision history becomes visible without reloading the page
- **AND** the control reports `aria-expanded="true"`

#### Scenario: Detail groups current values like the copy text

- **WHEN** a reader opens the detail of a release with items from several
  clinical groups
- **THEN** current values are grouped under their group label in the same
  order as the copied text
- **AND** the expanded revision history presents each item under the same
  group label and position as its current value
- **AND** revision lines show only name, value, revision, publication and
  import information

#### Scenario: Single group renders without headers

- **WHEN** a release has items from a single clinical group, or only
  unclassified items
- **THEN** the detail shows the items without a group header, both in the
  current values and in the revision history

## ADDED Requirements

### Requirement: Result detail follows the shared detail page layout

The authorized result detail SHALL follow the shared layout of the clinical
event detail pages: a breadcrumb whose first item links to the patient
timeline and whose active item names the patient and the release instant, a
header with the page title, a visible back action targeting the patient
timeline, the shared patient context summary and the release metadata. The
copy action with the complete current text SHALL remain in the header; the
page SHALL NOT offer write actions and SHALL NOT add page-specific JavaScript.

#### Scenario: Breadcrumb and back action lead to the patient timeline

- **WHEN** an authorized reader opens the detail
- **THEN** the breadcrumb shows a link to the patient timeline followed by the
  active item `<patient> - <release instant>`
- **AND** a back action targets the same patient timeline

#### Scenario: Header keeps the copy action

- **WHEN** the detail renders
- **THEN** the copy control carries the complete current text and precedes the
  current values
- **AND** no edit or delete action is offered
