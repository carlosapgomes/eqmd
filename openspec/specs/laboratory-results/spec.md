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
clearly distinguished from historical values.

#### Scenario: User inspects a correction

- **WHEN** a reader opens the detail after a value changed
- **THEN** both old and current observed values are inspectable
- **AND** each is associated with its source revision and provenance
- **AND** historical values cannot be edited through that interface

#### Scenario: Initial snapshot already contains a revised result

- **WHEN** the first imported snapshot contains revision 3
- **THEN** revision 3 is retained as the first observed version
- **AND** nonexistent local copies of revisions 1 and 2 are not fabricated

### Requirement: Copy complete current results from the card

The system SHALL offer “Copiar resultados” on each imported release card. It
SHALL copy plain text containing the release date/time and every current item,
without truncation or historical values, using stable ordering and existing
clipboard success/failure feedback.

#### Scenario: Copy current group

- **WHEN** a user activates “Copiar resultados”
- **THEN** the clipboard contains the release header and all current name/value
  pairs, including text omitted from any visual preview
- **AND** items are ordered by name with stable identity as tie-breaker
- **AND** a success indicator is displayed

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
