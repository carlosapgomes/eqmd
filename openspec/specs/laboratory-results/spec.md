# laboratory-results Specification

## Purpose

Apresentar resultados laboratoriais importados como registros de sistema,
agrupados por liberação, consultáveis e copiáveis com histórico verificável.

## Requirements

### Requirement: Grouped laboratory release event

The system SHALL represent imported laboratory items in one result event per
patient and exact release instant. Equivalent timezone representations SHALL
identify the same instant; distinct instants SHALL remain separate groups.

#### Scenario: Several items share one release

- **WHEN** Hemoglobina and Leucócitos have the same patient and release instant
- **THEN** one timeline card contains both items
- **AND** an item with a different release instant belongs to another card

#### Scenario: Group crosses API pages

- **WHEN** items from one release are delivered across several pages
- **THEN** all accepted items belong to the same event without duplicate cards

#### Scenario: Equivalent offsets identify one release

- **WHEN** one item's release is 12:00+00:00 and another's is 09:00-03:00
- **THEN** they share a group for the same patient
- **AND** no rounding of different release instants is used to merge groups

### Requirement: Explicit technical authorship

The system SHALL attribute laboratory imports and revisions to the dedicated
identity “Sistema — Laboratório”, without interactive login, clinical profession
or administrative privileges. Imported results SHALL be definitive records,
not delegated drafts or assertions of physician approval.

#### Scenario: Imported card attribution

- **WHEN** an authorized user views an imported release
- **THEN** the card identifies it as imported automatically by the system
- **AND** its creator and updater are the technical identity
- **AND** no professional is displayed as having approved the import

#### Scenario: Technical identity is not an interactive user

- **WHEN** authentication or an administrative action is attempted using the
  technical identity
- **THEN** it cannot log in or exercise administrative or clinical privileges

#### Scenario: Provisioning cannot hijack an existing account

- **WHEN** the reserved identity name already belongs to an unlinked account
- **THEN** provisioning fails without modifying or adopting that account
- **AND** no laboratory event is attributed to it

### Requirement: Read-only human interfaces

The system SHALL allow authorized patient readers to view imported results and
SHALL reject human creation, editing and deletion of imported laboratory
records, including restoration of deleted records, through ordinary application
and admin interfaces. Synchronization SHALL remain the only supported writer.

#### Scenario: Read-only card and detail

- **WHEN** a doctor, resident, nurse, physiotherapist or student with patient
  read access views an imported release
- **THEN** current results and detail are readable
- **AND** no create, edit, delete, promote or duplicate action is offered

#### Scenario: Direct mutation cannot bypass hidden buttons

- **WHEN** a user attempts a direct write request or generic event-admin
  mutation for an imported result
- **THEN** no imported value, ownership, release identity or deletion state changes
- **AND** generic human edit/delete predicates deny the operation even for
  the recorded owner or a superuser

#### Scenario: Generic admin restore cannot mutate imported results

- **WHEN** an administrator calls the direct event restore route or applies
  restore_selected to a selection containing imported results
- **THEN** imported records keep their deletion state and clinical content
- **AND** behavior for other event types is preserved

#### Scenario: Unauthenticated reader

- **WHEN** an unauthenticated client requests a result detail or its history
- **THEN** clinical content is not disclosed

### Requirement: Exact textual content without invented clinical fields

The system SHALL preserve laboratory item labels and textual values, including
qualitative values, comparators and line breaks. It SHALL NOT infer units,
reference ranges, material, clinical interpretation or a collection identifier.
Remote content SHALL be rendered as text, not trusted markup.

#### Scenario: Qualitative and comparator values

- **WHEN** imported values include “Não reagente”, “< 0,05” and multiline text
- **THEN** their meaning and text are retained in the card and detail
- **AND** absent unit, reference and material are not invented or shown as
  misleading populated fields

#### Scenario: Hostile remote content

- **WHEN** a label or value contains HTML, script syntax, quotes or ampersands
- **THEN** the interface displays escaped text without executing markup
- **AND** copying retains the original text without HTML interpretation

### Requirement: Corrections update the original card

The system SHALL apply newer revisions and additional items to the existing
release card, retaining its identifier, original release instant and creation
time, regardless of whether the item arrives through incremental catch-up or
through the initial import of a new admission/record context. A real
post-creation change SHALL display “Atualizado em…”; identical redelivery
SHALL NOT create a new card or refresh this indicator.

#### Scenario: Corrected value

- **GIVEN** a card contains an imported value at revision 1
- **WHEN** revision 2 changes that value
- **THEN** the same card displays revision 2 and an update timestamp
- **AND** its original release instant and creation time are unchanged
- **AND** no second timeline event is created for the correction

#### Scenario: Additional item in an existing release

- **WHEN** a newly published item belongs to an already imported release
- **THEN** the same card gains the item and indicates an actual update

#### Scenario: Additional item arrives through a new context's initial import

- **GIVEN** a card was imported under a previous admission/record context
- **WHEN** a new context's initial import re-delivers the same release with an
  additional item
- **THEN** the same card gains the item and indicates an actual update
- **AND** no second card or release is created for the same release instant

#### Scenario: Initial group contains several items

- **WHEN** a group is first created with several items in the same import unit
- **THEN** it is not labeled as corrected merely because several items were saved

#### Scenario: Replay is not another clinical update

- **WHEN** the same result revision and payload are received again
- **THEN** the displayed values, event count and update timestamp remain unchanged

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

### Requirement: Copy complete current results from the card

The system SHALL offer "Copiar resultados" on each imported release card and
on the release detail view. It SHALL copy plain text containing the release
date/time and every current item, without truncation or historical values,
grouped by clinical group under the single shared ordering, using the existing
clipboard success/failure feedback.

#### Scenario: Copy current group

- **WHEN** a user activates "Copiar resultados"
- **THEN** the clipboard contains the release header and all current name/value
  pairs, including text omitted from any visual preview
- **AND** items are grouped under their source-supplied clinical group, groups
  ordered by `exam_group_order` and items by `exam_item_order`, with name and
  stable identity as tie-breakers
- **AND** each group is introduced by a "[label]" line, except when the release
  has a single group
- **AND** a success indicator is displayed

#### Scenario: Unclassified items are copied last

- **WHEN** a release mixes classified and unclassified items
- **THEN** unclassified items appear under "[Outros]" after every classified
  group, ordered by name

#### Scenario: Card and detail copy the same text

- **WHEN** the copy text produced for a card and for its detail view are
  compared
- **THEN** they are identical

#### Scenario: Multiline value is not mistaken for a group header

- **WHEN** an item value contains a line that equals a group label
- **THEN** the copied text keeps it inside that item's value and only bracketed
  lines act as group headers

#### Scenario: Long release is copied in full

- **WHEN** the text exceeds 4,000 characters
- **THEN** the entire group is copied without truncation
- **AND** the DailyNote-specific part-selection dialog is not invoked

#### Scenario: Clipboard failure

- **WHEN** the clipboard operation fails
- **THEN** failure feedback is displayed without a false success indicator

### Requirement: Existing timeline and copy contracts are preserved

The system SHALL retain the timeline's existing global ordering and other event
permissions and copy flows. The imported release SHALL show its original
clinical release time even when imported later.

#### Scenario: Late import

- **WHEN** a release is imported after its original clinical date
- **THEN** its displayed clinical timestamp is the source release instant
- **AND** the timeline keeps its existing creation-time ordering

#### Scenario: Other cards remain unchanged

- **WHEN** a user copies or edits another supported event type
- **THEN** its pre-existing behavior and permissions are preserved

#### Scenario: Legacy result event has no structured laboratory release

- **WHEN** the timeline encounters a legacy type-4 event without the new
  laboratory subclass or a linked structured release
- **THEN** it renders an escaped, neutral legacy description without exceptions
- **AND** no broken detail/edit links, fabricated results or false technical
  attribution are presented

### Requirement: Clinical group classification is source-supplied presentation metadata

The system SHALL accept the optional source classification fields
(`exam_group`, `exam_group_label`, `exam_group_order`, `exam_item_order`)
on each imported item, SHALL persist them only on the current result
projection, and SHALL use them exclusively for ordering, grouping and display.
It SHALL NOT compute or infer a clinical group locally, and the classification
SHALL NOT participate in revision identity or conflict detection.

#### Scenario: Payload without classification is accepted

- **WHEN** hgproxy delivers results without the classification fields
- **THEN** they are imported exactly as before
- **AND** their items are presented as unclassified, grouped under "Outros"
  and ordered after classified items by name

#### Scenario: Classification is stored only on the current projection

- **WHEN** an item is imported, or its current name/value is updated by a
  newer revision
- **THEN** the current result row carries the classification delivered with
  that revision
- **AND** no revision row stores a classification

#### Scenario: Reclassification is not a conflict

- **WHEN** the same result id and revision is redelivered with identical
  name, value and publication instant but a different classification
- **THEN** the item is treated as unchanged: no error, no page rollback and
  no "Atualizado em…" indicator
- **AND** the stored classification is not rewritten

#### Scenario: No local clinical catalog

- **WHEN** an imported item has no classification
- **THEN** the interface groups it under "Outros" without inventing a group,
  order or label locally

### Requirement: Timeline card collapses long releases

The imported release card SHALL render its items inline when the release has
at most four current items and SHALL render them inside a collapsed, in-place
expandable region when it has more. The collapsed state SHALL show a summary
with the item count and the ordered group labels, and SHALL keep the detail
action, the copy action (with the complete grouped text) and the update
indicator visible and operational. The region SHALL use the Bootstrap Collapse
component already loaded by the base template, with `aria-expanded` and
`aria-controls`, without custom JavaScript.

#### Scenario: Long release is collapsed by default

- **WHEN** a timeline card represents a release with more than four current
  items
- **THEN** its items are not visible until the user expands the region
- **AND** a summary line shows the item count followed by the group labels in
  clinical order
- **AND** the toggle reports `aria-expanded="false"`

#### Scenario: Short release stays inline

- **WHEN** a card represents a release with at most four current items
- **THEN** the grouped items are rendered inline exactly as on the detail
  page, with no toggle

#### Scenario: Expanding reveals the grouped items in place

- **WHEN** the user activates the toggle
- **THEN** the region expands in place showing the same grouping and ordering
  as the copy text
- **AND** `aria-expanded` switches to `"true"` and the control label changes
  accordingly

#### Scenario: Copy does not depend on expansion

- **WHEN** the user activates "Copiar resultados" while the region is
  collapsed
- **THEN** the clipboard receives the complete grouped text, identical to the
  one copied from the detail page
- **AND** the existing success/failure feedback is displayed

#### Scenario: Status stays visible while collapsed

- **WHEN** a collapsed release has a real post-creation update
- **THEN** the "Atualizado em…" indicator and the technical attribution remain
  visible without expanding

#### Scenario: Other cards are unaffected

- **WHEN** the timeline renders releases with four or fewer items or any other
  event type
- **THEN** their rendering, permissions and copy flows are unchanged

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
