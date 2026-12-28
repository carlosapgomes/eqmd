# laboratory-results Specification

## Purpose

Apresentar resultados laboratoriais importados como registros de sistema,
agrupados por liberação, consultáveis e copiáveis com histórico verificável.

## Requirements

### Requirement: Grouped laboratory release event

The system SHALL represent imported exams using a single `EXAM_RESULT_EVENT`
(`4`) event type with category-aware grouping. Legacy `natural-v1` and
`pol-v1` `laboratory` items SHALL share one result event per patient and exact
release instant (`group_key="lab:<utc_iso>"`). Equivalent timezone
representations SHALL identify the same instant; distinct instants SHALL remain
separate groups. Non-laboratory `pol-v1` exams (`imaging`, `pathology`, and
`other`) SHALL materialize as one individual result event per
`external_result_id` (`group_key="item:<uuid>"`) and SHALL never merge with
laboratory groups or with other exams, even when sharing the same release
instant.

#### Scenario: Several items share one release

- **WHEN** Hemoglobina and Leucócitos (or two `laboratory` exams) have the
  same patient and release instant
- **THEN** one timeline card contains both items
- **AND** an item with a different release instant belongs to another card

#### Scenario: Individual non-laboratory exams do not collide on timestamp

- **WHEN** a `laboratory` exam, an `imaging` exam, and a `pathology` exam share
  the same patient and exact release instant
- **THEN** the system creates one event for the `laboratory` release and one
  individual event each for the `imaging` and `pathology` exams
- **AND** no uniqueness collision occurs

#### Scenario: Two imaging exams share one release instant

- **WHEN** two `imaging` exams have the same patient and release instant
- **THEN** two separate `EXAM_RESULT_EVENT` (`4`) cards are created, one per
  `external_result_id`

#### Scenario: Group crosses API pages

- **WHEN** items from one laboratory release are delivered across several pages
- **THEN** all accepted items belong to the same event without duplicate cards

#### Scenario: Equivalent offsets identify one release

- **WHEN** one laboratory item's release is `12:00+00:00` and another's is
  `09:00-03:00`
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
A source-supplied short name MAY replace the full label for display; the full
label SHALL remain stored and inspectable in the revision history, and no label
SHALL be abbreviated or rewritten locally. Remote content SHALL be rendered as
text, not trusted markup.

#### Scenario: Qualitative and comparator values

- **WHEN** imported values include “Não reagente”, “< 0,05” and multiline text
- **THEN** their meaning and text are retained in the card and detail
- **AND** absent unit, reference and material are not invented or shown as
  misleading populated fields

#### Scenario: Hostile remote content

- **WHEN** a label or value contains HTML, script syntax, quotes or ampersands
- **THEN** the interface displays escaped text without executing markup
- **AND** copying retains the original text without HTML interpretation

#### Scenario: Source-supplied short label

- **WHEN** hgproxy delivers `exam_short_name` for an item
- **THEN** the horizontal layout displays that short name followed by the
  unchanged value
- **AND** the original label remains available in the revision history

### Requirement: Corrections update the original card

The system SHALL apply newer revisions and additional items to the existing
release card, retaining its identifier and creation time, regardless of whether
the item arrives through incremental catch-up or through the initial import of
a new admission/record context. For `pol-v1` items, change and conflict
detection SHALL use the source-supplied `content_hash`. For `pol-v1` items,
`revision + 1` MAY refine `released_at` or `released_at_precision` (for
example from `"date"` to `"minute"`): individual non-laboratory events SHALL
update `released_at`, `released_at_precision`, and `event_datetime` in place;
`laboratory` items whose release instant changes SHALL move to the target
release group (updating the source release in place when it contains only that
item and the target release does not yet exist, or soft-deleting the emptied
source event when the target release already exists). A real post-creation
change SHALL display “Atualizado em…”; identical redelivery SHALL NOT create a
new card or refresh this indicator.

#### Scenario: Corrected value

- **GIVEN** a card contains an imported value at revision 1
- **WHEN** revision 2 changes that value (or arrives with a new `content_hash`
  for `pol-v1`)
- **THEN** the same card displays revision 2 and an update timestamp
- **AND** its creation time is unchanged
- **AND** no second timeline event is created for the correction

#### Scenario: Refined released_at on revision update

- **GIVEN** a `pol-v1` exam is stored at revision 1 with
  `released_at_precision="date"`
- **WHEN** revision 2 arrives with `released_at_precision="minute"` and a
  refined `released_at`
- **THEN** the system does not fail with `immutable_association_conflict`
- **AND** individual exams update their existing card timestamp in place
- **AND** laboratory exams regroup cleanly without leaving an empty active
  release card

#### Scenario: Additional item in an existing release

- **WHEN** a newly published laboratory item belongs to an already imported
  release
- **THEN** the same card gains the item and indicates an actual update

#### Scenario: Additional item arrives through a new context's initial import

- **GIVEN** a card was imported under a previous admission/record context
- **WHEN** a new context's initial import re-delivers the same release with an
  additional item
- **THEN** the same card gains the item and indicates an actual update
- **AND** no second card or release is created for the same `group_key`

#### Scenario: Initial group contains several items

- **WHEN** a group is first created with several items in the same import unit
- **THEN** it is not labeled as corrected merely because several items were
  saved

#### Scenario: Replay is not another clinical update

- **WHEN** the same result revision and `content_hash` (or legacy payload for
  `natural-v1`) are received again
- **THEN** the displayed values, event count and update timestamp remain
  unchanged

### Requirement: Consultable immutable revision history

The system SHALL expose the observed revision history in the authorized result
detail, including prior values, source revision, release instant, publication
and local import times, and technical authorship. For `pol-v1` revisions, the
system SHALL persist `content_hash` and an immutable `payload_snapshot`
containing the revision's clinical fields (`exam_name`, `category`, `modality`,
`service_unit`, `material`, `status`, `origin`, `order_date`, `received_at`,
`released_at`, `released_at_precision`, `analytes`, `report_text`,
`diagnostic_impression`, `notes`, `reported_by`). Current values SHALL remain
clearly distinguished from historical values and SHALL be visible without any
interaction. The revision history SHALL be offered on demand in a collapsed
section placed after the current values. Legacy `natural-v1` records SHALL keep
their existing revision history presentation unchanged.

#### Scenario: User inspects a correction

- **WHEN** a reader opens the detail after a value changed (including a
  `pol-v1` exam that received revision 2) and expands the revision history
- **THEN** both old and current observed values or snapshots are inspectable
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

- **WHEN** a reader opens the detail of a legacy `natural-v1` release with
  items from several clinical groups
- **THEN** current values appear in the release layout, in the same order as
  the copied text, with or without group titles accordingly
- **AND** the expanded revision history presents each item under its current
  group label and position, with its full label
- **AND** revision lines show only name, value, revision, publication and
  import information

#### Scenario: Single group renders without headers

- **WHEN** a legacy `natural-v1` release has items from a single clinical
  group, or only unclassified items
- **THEN** the grouped layout shows the items without a group header, both in
  the current values and in the revision history
- **AND** the revision history of a horizontal release also omits the header
  for a single group

### Requirement: Copy complete current results from the card

The system SHALL offer "Copiar resultados" on each imported release card and
on the release detail view. It SHALL copy plain text starting with a subtype
header line (`Laboratório`, `Bioimagem — <MODALIDADE>`, `Anatomia Patológica`,
or `Outros`) and the release date/time (omitting `HH:MM` when
`released_at_precision == "date"`), without truncation or historical values.
For legacy `natural-v1` releases, copying SHALL preserve the existing format
verbatim. For `pol-v1` `laboratory` releases, copying SHALL emit the compact
horizontal analyte line (`short_name: value_text` with `unit` appended only
when non-null, separated by `"; "` and terminated by `";"`) ordered by the
closed 9-group clinical sequence (`hemograma`, `leucograma`, `coagulograma`,
`eletrolitos`, `funcao_renal`, `perfil_hepatico`, `gasometria`,
`bioquimica_outros`, `outros`) and analyte `order`, followed by preformatted
`report_text` blocks for any exam with `analytes == []` and any non-null
`notes`. For `imaging`, `pathology`, and `other`, copying SHALL include
`exam_name`, optional `received_at`, `diagnostic_impression` (when present),
`notes` (when present), `report_text`, and `reported_by` (when present).
Copying SHALL use the existing clipboard success/failure feedback.

#### Scenario: Copy horizontal release

- **WHEN** a user activates "Copiar resultados" on a legacy `natural-v1`
  release whose current items all carry a short name
- **THEN** the clipboard contains the release header line followed by exactly
  one item line
- **AND** each item appears as `<label>: <value>` with the source-supplied
  short name as label, separated by `"; "` and terminated by `";"`
- **AND** no group label line is present
- **AND** a success indicator is displayed

#### Scenario: Copy current group

- **WHEN** a user activates "Copiar resultados" on a legacy `natural-v1`
  release presented in the grouped layout
- **THEN** the clipboard contains the release header and all current name/value
  pairs, including text omitted from any visual preview
- **AND** items are grouped under their source-supplied clinical group, groups
  ordered by `exam_group_order` and items by `exam_item_order`, with name and
  stable identity as tie-breakers
- **AND** each group is introduced by a "[label]" line, except when the release
  has a single group
- **AND** a success indicator is displayed

#### Scenario: Unclassified items are copied last

- **WHEN** a legacy `natural-v1` release presented in the grouped layout mixes
  classified and unclassified items
- **THEN** unclassified items appear under "[Outros]" after every classified
  group, ordered by name

#### Scenario: Multiline value is not mistaken for a group header

- **WHEN** an item value contains a line that equals a group label
- **THEN** the copied text keeps it verbatim inside that item's value
- **AND** in the grouped layout only bracketed lines act as group headers

#### Scenario: Copy hybrid pol-v1 laboratory release

- **WHEN** a user activates "Copiar resultados" on a `pol-v1` laboratory release
  containing a structured exam (with `analytes[]`) and an unstructured exam
  (with `analytes == []`)
- **THEN** the clipboard contains the `Laboratório` header line, the compact
  horizontal analyte line for structured items (respecting `unit` non-null and
  non-duplication), and the full `report_text` block for the unstructured exam
- **AND** a success indicator is displayed

#### Scenario: Copy imaging exam

- **WHEN** a user activates "Copiar resultados" on an `imaging` exam with
  `modality="usg"` and `reported_by` populated
- **THEN** the clipboard starts with `Bioimagem — USG` and release date/time,
  includes `exam_name`, `diagnostic_impression`, full `report_text`, and
  `reported_by`
- **AND** a success indicator is displayed

#### Scenario: Copy date-precision release omits 00:00

- **WHEN** a release has `released_at_precision="date"`
- **THEN** the copied header formats the date as `DD/MM/YYYY` without `00:00`

#### Scenario: Card and detail copy the same text

- **WHEN** the copy text produced for a card and for its detail view are
  compared
- **THEN** they are identical

#### Scenario: Long release is copied in full

- **WHEN** the text exceeds 4,000 characters
- **THEN** the entire result is copied without truncation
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

The imported release card SHALL display its subtype header at the top
(`Laboratório`, `Bioimagem — <MODALIDADE>`, `Anatomia Patológica`, or
`Outros`) and format release timestamps respecting `released_at_precision`
(`DD/MM/YYYY` when `"date"`, `DD/MM/YYYY HH:MM` when `"minute"`). For legacy
`natural-v1` releases, existing collapse and rendering behavior SHALL remain
unchanged. For `pol-v1` `laboratory` releases, the card SHALL render the
compact horizontal analyte line inline when it is at most 110 characters (and
collapse with a Bootstrap Collapse region when longer, remaining visible from
992px upward through CSS only), and SHALL render any textual fallback exams
(`analytes == []`) or `notes` below the structured line inside the same
collapsible behavior. For `imaging`, `pathology`, and `other` cards, the card
SHALL display `exam_name`, modality badge (for imaging), `reported_by` (when
non-null), highlighted `diagnostic_impression` (when non-null), and `notes`
(when non-null), with the full `report_text` placed inside a collapsed
Bootstrap Collapse region without custom JavaScript. In all modes, "Ver
detalhes", "Copiar resultados", and the "Atualizado em…" indicator SHALL remain
visible and operational.

#### Scenario: Long release is collapsed by default

- **WHEN** a timeline card represents a release that exceeds the limit of its
  layout: a grouped release with more than four current items, or a horizontal
  release whose item text exceeds 110 characters
- **THEN** on a viewport narrower than 992 pixels its items are not visible
  until the user expands the region
- **AND** a summary line shows the item count, followed by the group labels in
  clinical order in the grouped layout and by nothing else in the horizontal
  layout
- **AND** the toggle reports `aria-expanded="false"`

#### Scenario: Short release stays inline

- **WHEN** a card represents a grouped release with at most four current items,
  or a horizontal release whose item text has at most 110 characters
- **THEN** its items are rendered inline in the release layout, with no toggle
  and, in the horizontal layout, without group titles

#### Scenario: Wide viewport shows the collapsed horizontal text

- **WHEN** a horizontal release whose item text exceeds 110 characters is
  rendered on a viewport at least 992 pixels wide
- **THEN** the text is visible without any interaction
- **AND** the toggle and the collapsed summary are not displayed
- **AND** the copy action still carries the complete text

#### Scenario: Expanding reveals the grouped items in place

- **WHEN** the user activates the toggle
- **THEN** the region expands in place showing the same item sequence as the
  copy text
- **AND** `aria-expanded` switches to `"true"` and the control label changes
  accordingly

#### Scenario: Imaging card highlights impression and collapses report text

- **WHEN** a timeline card represents an `imaging` exam with `modality="ct"`,
  `diagnostic_impression`, `reported_by`, and `report_text`
- **THEN** the subtype header `Bioimagem — TC`, modality badge, `exam_name`,
  `diagnostic_impression`, and `reported_by` are visible immediately
- **AND** the full `report_text` is collapsed behind a Bootstrap Collapse toggle
  with `aria-expanded="false"` and `aria-controls`

#### Scenario: Hybrid laboratory card shows horizontal line plus textual fallback

- **WHEN** a `pol-v1` laboratory release mixes structured exams and an exam with
  `analytes == []`
- **THEN** the structured analytes render as a horizontal line and the
  unstructured exam renders below in escaped preformatted text

#### Scenario: Copy does not depend on expansion

- **WHEN** the user activates "Copiar resultados" while the region is collapsed
- **THEN** the clipboard receives the complete text, identical to the detail
  page

#### Scenario: Status stays visible while collapsed

- **WHEN** a collapsed release has a real post-creation update
- **THEN** the "Atualizado em…" indicator and the technical attribution remain
  visible without expanding

#### Scenario: Other cards are unaffected

- **WHEN** the timeline renders grouped releases or any other event type
- **THEN** their rendering, permissions and copy flows are unchanged

### Requirement: Result detail follows the shared detail page layout

The authorized result detail SHALL follow the shared layout of the clinical
event detail pages: a breadcrumb linking to the patient timeline, a header with
the subtype-appropriate title (`Resultados Laboratoriais`,
`Bioimagem — <MODALIDADE>`, `Anatomia Patológica`, or `Resultados de Exame`),
a visible back action, the shared patient context summary, and the release
metadata (respecting `released_at_precision` and showing `received_at`,
`solicitation_id`, `service_unit`, and `reported_by` when present). The copy
action with the complete current text SHALL remain in the header; the page
SHALL NOT offer write actions and SHALL NOT add page-specific JavaScript. For
`pol-v1` `laboratory` releases, the detail SHALL show the horizontal summary at
the top followed by a per-exam breakdown (analytes with `unit` and
`reference_range`, `notes`, and collapsible `report_text`). For `imaging`,
`pathology`, and `other`, the detail SHALL show highlighted
`diagnostic_impression`, `notes`, `reported_by` (when non-null), and
collapsible full `report_text`.

#### Scenario: Breadcrumb and back action lead to the patient timeline

- **WHEN** an authorized reader opens the detail
- **THEN** the breadcrumb shows a link to the patient timeline followed by the
  active item `<patient> - <release instant>`
- **AND** a back action targets the same patient timeline

#### Scenario: pol-v1 laboratory detail provides hybrid breakdown

- **WHEN** an authorized reader opens a `pol-v1` laboratory release detail
- **THEN** the horizontal summary appears at the top for quick copying
- **AND** each exam is listed with `exam_name`, metadata (`received_at`,
  `solicitation_id`, `service_unit`, `reported_by` when present), structured
  analytes with `unit` and `reference_range` (or `report_text` fallback when
  `analytes == []`), and a collapsible original `report_text` section

#### Scenario: Header keeps the copy action

- **WHEN** the detail renders
- **THEN** the copy control carries the complete current text and precedes the
  current values
- **AND** no edit or delete action is offered

### Requirement: Exam short name is source-supplied presentation metadata

The system SHALL accept the optional source field `exam_short_name` on each
imported item, SHALL persist it only on the current result projection, and
SHALL use it exclusively for display. It SHALL NOT abbreviate, rewrite or infer
a short label locally, and the short name SHALL NOT participate in revision
identity or conflict detection.

#### Scenario: Payload without the short name is accepted

- **WHEN** hgproxy delivers results without `exam_short_name`
- **THEN** they are imported exactly as before
- **AND** the stored short name is null

#### Scenario: Short name is stored only on the current projection

- **WHEN** an item is imported, or its current name/value is updated by a
  newer revision
- **THEN** the current result row carries the short name delivered with that
  revision
- **AND** no revision row stores a short name

#### Scenario: A changed short name is not a conflict

- **WHEN** the same result id and revision is redelivered with identical
  name, value and publication instant but a different short name
- **THEN** the item is treated as unchanged: no error, no page rollback and
  no "Atualizado em…" indicator
- **AND** the stored short name is not rewritten

#### Scenario: No local abbreviation table

- **WHEN** an item has no short name, or its short name is blank
- **THEN** the interface displays its full label as delivered
- **AND** no abbreviation is invented locally

### Requirement: Horizontal layout for releases with source-supplied short names

The system SHALL preserve the existing `natural-v1` layout rule verbatim for
legacy records (`identity_mode="natural-v1"`): horizontal only when every
current item has a non-null `exam_short_name`, otherwise grouped. For `pol-v1`
`laboratory` releases, the system SHALL render structured analytes
(`analytes[]`) using each analyte's `short_name` in the closed 9-group clinical
order (`hemograma`, `leucograma`, `coagulograma`, `eletrolitos`,
`funcao_renal`, `perfil_hepatico`, `gasometria`, `bioquimica_outros`, `outros`)
and analyte `order`, appending `unit` only when non-null (relying on the
`hgproxy` non-duplication invariant). Exams in the same release with
`analytes == []` SHALL render as escaped preformatted `report_text` blocks
without degrading the horizontal line of structured exams in the same release.

#### Scenario: Horizontal sequence format

- **WHEN** a horizontal release is rendered or copied
- **THEN** each item is written as `<label>: <value>` with its short name as
  label
- **AND** items are separated by `"; "` and the sequence is terminated by
  `";"`
- **AND** the order uses the release mode's shared clinical ordering

#### Scenario: Every item carries a short name

- **WHEN** a legacy `natural-v1` release has items from several clinical groups
  and all of them carry a short name
- **THEN** the release is presented in the horizontal layout
- **AND** its items appear in the shared ordering without any group title

#### Scenario: One item lacks the short name

- **WHEN** any current item of a legacy `natural-v1` release has no
  source-supplied short name
- **THEN** the whole release is presented in the grouped layout
- **AND** no release mixes both layouts

#### Scenario: Short name equal to the full label

- **WHEN** the source delivers a short name equal to the item label
- **THEN** the item appears in the horizontal sequence with that text as label

#### Scenario: Mixed pol-v1 laboratory release preserves horizontal line

- **WHEN** a `pol-v1` laboratory release contains one exam with structured
  `analytes[]` and one exam with `analytes == []`
- **THEN** the structured analytes still render in the horizontal line ordered
  by clinical group and analyte `order`
- **AND** the unstructured exam renders as a separate preformatted text block
  below

#### Scenario: Legacy natural-v1 layout rule is unchanged

- **WHEN** a legacy `natural-v1` release is rendered
- **THEN** if any item lacks `exam_short_name`, the whole release renders in
  the grouped layout exactly as before

#### Scenario: Value is not changed by the layout

- **WHEN** an item value or `report_text` contains line breaks, semicolons,
  comparators, or markup-like text
- **THEN** the sequence carries the value verbatim
- **AND** the interface renders it escaped
