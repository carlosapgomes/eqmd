# Spec Delta

## MODIFIED Requirements

### Requirement: Latest eligible release on initial import

For a new local admission/record context, the system SHALL keep bootstrap lean
("from now on") without re-importing the full admission history. Across the
complete snapshot strictly after the local admission timestamp `B`, the system
SHALL select: (a) the most recent eligible `released_at` for
`category == "laboratory"` (including every laboratory item at that instant),
and (b) if present after `B`, the most recent eligible individual exam for each
non-laboratory category (`imaging`, `pathology`, `other`), so one category
never eclipses another on initial import. Older releases SHALL NOT generate
initial events or stored clinical revisions.

#### Scenario: Several available releases

- **GIVEN** one pre-admission release and three later laboratory releases
- **WHEN** the initial import succeeds
- **THEN** exactly the newest eligible laboratory release is represented by a
  card
- **AND** its complete item group is imported
- **AND** the other releases are not imported as initial clinical history

#### Scenario: Latest release spans multiple pages

- **WHEN** the newest laboratory release has items on several snapshot pages
- **THEN** all its items are imported into the same card
- **AND** results from older groups on those pages remain omitted

#### Scenario: Laboratory and imaging both present in initial snapshot

- **GIVEN** a snapshot strictly after admission `B` contains two laboratory
  releases (T1 and T3) and one imaging exam (T2)
- **WHEN** initial import succeeds
- **THEN** the system imports the newest laboratory release (T3) AND the newest
  imaging exam (T2)
- **AND** the older laboratory release (T1) is omitted

#### Scenario: Multiple imaging exams in initial snapshot

- **GIVEN** a snapshot strictly after admission `B` contains two imaging exams
  (T1 and T2) and no laboratory release
- **WHEN** initial import succeeds
- **THEN** only the most recent imaging exam (T2) is imported

#### Scenario: No eligible release in an accepted snapshot

- **WHEN** a valid available snapshot contains no result strictly after
  admission and its coverage ends strictly after the local admission timestamp
  `B`
- **THEN** no event is created and an empty baseline can be established
- **AND** subsequent new eligible releases are consumed incrementally

#### Scenario: Empty snapshot still reflects a previous admission

- **GIVEN** the local patient has a new admission timestamp `B`
- **WHEN** the snapshot has no eligible result and its available coverage ends
  before or exactly at `B`, or no usable coverage boundary is available
- **THEN** bootstrap remains pending and its feed cursor is not adopted
- **AND** when a later snapshot contains several eligible releases, only the
  lean per-category selection is initially imported

#### Scenario: Eligible retained results do not require matching coverage

- **WHEN** the snapshot contains eligible results but metadata describes an
  old, uninitialized or stale remote episode
- **THEN** the newest eligible group per category can still be imported
- **AND** the empty-baseline coverage rule does not become a remote census gate

#### Scenario: Patient has never been collected

- **WHEN** the snapshot is empty and its metadata is uninitialized rather than
  an accepted empty collection
- **THEN** no event is created and initial import remains pending
- **AND** the next attempt still uses the lean per-category initial policy

### Requirement: Incremental catch-up imports all new releases

After initial import, the system SHALL consume all available feed pages since
the durable checkpoint and import every newly published eligible release, not
only the most recent. Results SHALL NOT be selected by the last job's wall-clock
time. Snapshot enrichment for omitted groups SHALL run ONLY for `created` feed
items with `category == "laboratory"`, requesting `/laboratory-results` with
`category=laboratory`. Individual non-laboratory exams (`imaging`, `pathology`,
`other`) arrive complete in the feed and SHALL NOT trigger snapshot enrichment.

#### Scenario: Several releases accumulated during an outage

- **WHEN** three eligible releases (laboratory and/or imaging) appeared since
  the last successful checkpoint
- **THEN** all three are imported under their category-aware `group_key`
- **AND** the final checkpoint follows the fully processed pages

#### Scenario: Newly discovered release has an older clinical date

- **WHEN** a newly published result has a release instant after local admission
  but earlier than the latest displayed release
- **THEN** it is still imported rather than rejected as old by a date watermark

#### Scenario: New item exposes a group omitted from the initial snapshot

- **WHEN** a created `laboratory` result belongs to an eligible release omitted
  at bootstrap
- **THEN** the group is materialized with its other available laboratory items
  at a consistent source snapshot using `category=laboratory`
- **AND** failure to fetch the complete group prevents committing that feed
  page

#### Scenario: Created imaging item does not trigger enrichment

- **WHEN** a `created` feed item has `category == "imaging"` (or `"pathology"`
  or `"other"`)
- **THEN** no follow-up `/laboratory-results` snapshot request is issued for
  that timestamp
- **AND** the exam is materialized directly from the feed item

### Requirement: Atomic checkpoints and idempotent replay

The system SHALL commit a processed feed page and its checkpoint atomically.
Replaying accepted result revisions SHALL NOT duplicate groups, items or
history. Conflicting payloads (mismatched `content_hash` for `pol-v1`, or
mismatched `(name, value, published_at)` for `natural-v1`) for the same
source identity and revision SHALL fail without advancing that page's
checkpoint. The `patient` association SHALL remain immutable across
revisions; for `pol-v1` items, `released_at` changes in `revision + 1` SHALL
be accepted and applied (never rejected as `immutable_association_conflict`).

#### Scenario: Failure after materializing a page

- **WHEN** a failure occurs before its checkpoint transaction commits
- **THEN** both that page's result changes and checkpoint are rolled back
- **AND** previously committed pages remain intact

#### Scenario: Repeated page after interruption

- **WHEN** an already accepted page is delivered again
- **THEN** event, item and revision identities remain unique
- **AND** no duplicate or false correction is presented

#### Scenario: Terminal empty feed repeats its input cursor

- **WHEN** the feed returns no changes, `has_more=false` and a `next_cursor`
  equal to the cursor submitted by the consumer
- **THEN** the page completes successfully as a no-op, without retry or loop
  error
- **AND** events, revisions and content-update timestamps remain unchanged
- **AND** the same empty terminal response on a future run is also valid

#### Scenario: Conflicting source identity

- **WHEN** the same result revision has different content (`content_hash`
  mismatch for `pol-v1` or payload mismatch for `natural-v1`) or changes its
  immutable `patient` association
- **THEN** the page is rejected and its checkpoint is preserved

#### Scenario: Released timestamp refinement is accepted on revision + 1

- **WHEN** a `pol-v1` result arrives at `revision + 1` with the same `patient`
  and an updated `released_at`
- **THEN** the revision is accepted, the item is updated/regrouped, and the
  page checkpoint advances normally

## ADDED Requirements

### Requirement: Explicit one-shot cursor reset for pol-v1 cutover

Runtime synchronization SHALL keep treating HTTP 400 `invalid_cursor` as an
explicit `cursor_invalid` error with no automatic reset. For the coordinated
`natural-v1` to `pol-v1` cutover, the system SHALL provide an explicit
management command `reset_lab_sync_cursors --confirm` that resets durable
`LaboratorySyncState` checkpoints to `phase=bootstrap`, `changes_cursor=None`,
and increments `generation`, without deleting any clinical events, results, or
revisions.

#### Scenario: Command requires explicit confirmation

- **WHEN** an operator runs `reset_lab_sync_cursors` without `--confirm`
- **THEN** the command fails without modifying any `LaboratorySyncState` row

#### Scenario: Confirmed reset prepares clean pol-v1 re-bootstrap

- **WHEN** an operator runs `reset_lab_sync_cursors --confirm`
- **THEN** all `LaboratorySyncState` rows (or the single patient specified via
  `--patient UUID`) transition to `phase=bootstrap` with `changes_cursor=None`
  and incremented `generation`
- **AND** existing `LaboratoryRelease`, `LaboratoryReleaseEvent`,
  `LaboratoryResult`, and `LaboratoryResultRevision` rows remain untouched

#### Scenario: Runtime invalid_cursor still refuses auto-reset

- **WHEN** `sync_lab_results` receives HTTP 400 `invalid_cursor` during normal
  operation
- **THEN** the patient fails with `cursor_invalid` and the checkpoint is not
  reset automatically
