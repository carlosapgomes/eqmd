# laboratory-synchronization Specification

## Purpose

Sincronizar resultados do hgproxy para pacientes internados no EquipeMed,
com carga inicial restrita, processamento incremental e retomada segura.

## Requirements

### Requirement: Local inpatient selection is authoritative

The synchronization SHALL select all non-deleted EquipeMed patients whose
status is exactly “Internado”. Remote census membership, collection eligibility
and admission identifiers SHALL NOT gate result queries or imports. Emergency
status SHALL NOT be included.

#### Scenario: Census disagreement does not exclude a patient

- **GIVEN** an EquipeMed inpatient with a valid record and local admission
- **WHEN** hgproxy reports a different admission or absence from its census
- **THEN** the command still queries laboratory results by record
- **AND** eligible retained results can be imported

#### Scenario: Other local statuses are excluded

- **WHEN** the command selects patients
- **THEN** emergency, outpatient, discharged, transferred, deceased and
  soft-deleted patients are not processed

### Requirement: Safe record matching and local admission boundary

The system SHALL query the valid current numeric record and use the current
local admission timestamp as a strict release boundary. Local ambiguity checks
SHALL share patient identity rules, ignoring legacy separators and leading
zeros and excluding explicitly invalidated claims. Numeric API formatting SHALL
send the hospital number without leading zeros — the form the upstream census
uses — and validate the response against that same form; leading zeros SHALL
neither distinguish local identities nor be transmitted, and stored records
SHALL NOT be rewritten.

#### Scenario: Numeric record normalization

- **WHEN** a valid local record contains presentation separators
- **THEN** the API receives its normalized numeric textual form
- **AND** leading zeros are removed from the request, not treated as distinct
  local ownership identities
- **AND** the stored EquipeMed record and the saved context key are not rewritten

#### Scenario: Upstream echoes a different form

- **WHEN** the source response carries a record that differs from the
  zero-stripped form that was requested
- **THEN** the patient fails with record_mismatch and no result is written
- **AND** no alias or zero-padded retry is attempted

#### Scenario: All-zero record is not queried

- **WHEN** the current numeric record consists only of zeros
- **THEN** the patient fails with invalid_record before any HTTP call
- **AND** other patients are still processed

#### Scenario: Invalid local prerequisites

- **WHEN** an inpatient has a temporary/non-numeric record or no unambiguous
  current local admission timestamp
- **THEN** the command reports a validation failure for that patient
- **AND** no historical results are imported without a valid boundary
- **AND** valid other inpatients can still be processed

#### Scenario: Normalization collision

- **WHEN** distinct retained patients have non-invalidated claims to the same
  canonical hospital identity, including separator and leading-zero variants
- **THEN** synchronization refuses the ambiguous association
- **AND** it does not modify either patient's identity or results

#### Scenario: Strict timestamp boundary

- **GIVEN** the local admission timestamp is B
- **WHEN** a result is released before B, exactly at B, or after B
- **THEN** only the result strictly after B is eligible
- **AND** comparison uses timezone-aware instants, not calendar-day rounding

#### Scenario: Invalidated typo no longer blocks the rightful current owner

- **GIVEN** one patient's erroneous historical claim was explicitly invalidated
- **AND** another patient's valid current claim has no other valid conflicting
  owner and satisfies admission prerequisites
- **WHEN** selection and dry-run execute
- **THEN** the invalidated claim does not cause record_collision
- **AND** no identity, result or checkpoint is modified by dry-run

#### Scenario: Legitimate historical and deleted-owner claims still block

- **GIVEN** a non-invalidated historical or soft-deleted owner's claim conflicts
  with the selected patient's current identity
- **WHEN** selection runs
- **THEN** it reports record_collision without querying that patient
- **AND** neither old age nor deletion is treated as invalidation

#### Scenario: Only the valid current hospital number is queried

- **GIVEN** a patient has legitimate historical aliases and a current number
- **WHEN** synchronization runs
- **THEN** it queries only the current number
- **AND** it does not fall back to old numbers on not-found or expand collection
- **AND** temporary, duplicate and void-marker identifiers are not queried

#### Scenario: Missing or divergent current assignment does not use a cache

- **GIVEN** a nonempty current cache has no valid matching current assignment
- **WHEN** synchronization validates the patient
- **THEN** it reports an invalid local context and performs no source query
- **AND** it does not treat the denormalized cache as an alternative identifier

#### Scenario: Invalidated current data never falls back to a stale cache

- **GIVEN** inconsistent data presents an invalidated current assignment
- **WHEN** synchronization validates the patient
- **THEN** it refuses the invalid local context
- **AND** it does not query an old cached number as a substitute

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

### Requirement: Consistent initial snapshot to incremental handoff

The system SHALL finish the complete consistent snapshot before adopting its
incremental continuation cursor. A snapshot failure SHALL NOT leave a partially
imported initial release or an advanced checkpoint. Publication during paging
SHALL remain discoverable after the handoff.

#### Scenario: Initial pagination fails

- **WHEN** a later snapshot page fails after earlier pages were read
- **THEN** no part of the initial release or continuation checkpoint is committed
- **AND** the next attempt can retry initial import safely

#### Scenario: Source publishes during initial import

- **WHEN** a result is published after the snapshot's fixed cut while its pages
  are being consumed
- **THEN** the subsequent feed continuation can deliver that result
- **AND** it is not lost by using the wall-clock time of the import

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

### Requirement: Revisions preserve the initial-history policy

The system SHALL apply newer revisions to imported release groups without a
second card. A correction alone to a group deliberately omitted from initial
import SHALL NOT create a retroactive card. Older or identical redelivery
SHALL NOT regress the current values.

#### Scenario: Correction of an imported release

- **WHEN** an updated feed item belongs to an imported release
- **THEN** the original card is updated and observed history is retained

#### Scenario: Correction of an omitted initial release

- **WHEN** only an updated item arrives for a release intentionally omitted
  during initial import and no card exists for that release
- **THEN** no retroactive card is created
- **AND** the change can be acknowledged locally by advancing the checkpoint

#### Scenario: Enrichment is ahead of the feed

- **GIVEN** a complete-group snapshot already provided revision 3
- **WHEN** a later feed page redelivers revision 2 or revision 3
- **THEN** current values remain at revision 3 without another clinical update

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

### Requirement: Context changes do not cross patient episodes

The system SHALL revalidate local status, record and admission boundary before
committing results. A changed admission, admission timestamp or record SHALL
start a new initial-import context while preserving prior events and history.
A status change alone SHALL NOT delete results or reset a valid context.

When the new context's latest eligible release already exists locally, the
system SHALL reconcile it item by item with the same revision semantics as
incremental catch-up instead of aborting the command. Identical redelivery
SHALL write nothing. Aggregate counts SHALL distinguish a release created by
the initial import from a pre-existing release that gained items or revisions.

#### Scenario: Patient is discharged during an API call

- **WHEN** the patient's status ceases to be Internado before commit
- **THEN** that pending unit is not written and its checkpoint is not advanced
- **AND** existing results remain readable

#### Scenario: New local admission or record

- **WHEN** a selected patient's admission, admission timestamp or normalized
  record differs from the saved context
- **THEN** the new context uses the latest eligible initial-release policy
- **AND** old cards are preserved and matching release cards are not duplicated

#### Scenario: Same context resumes after temporary status change

- **WHEN** the patient returns to Internado without changing record/admission
- **THEN** synchronization resumes its saved incremental checkpoint

#### Scenario: Correction happens while results are being fetched

- **GIVEN** a valid local context was selected before a source call
- **WHEN** the owner corrects its current assignment before commit
- **THEN** pre-commit validation rejects the previous context
- **AND** that result unit and checkpoint are not committed
- **AND** the next run uses the new valid current context

#### Scenario: Unrelated erroneous history is invalidated

- **GIVEN** the selected current record and admission remain valid and unchanged
- **WHEN** an unrelated historical claim is invalidated
- **THEN** that fact alone does not reset the selected context or cursor

#### Scenario: New context re-delivers an existing release with additional items

- **GIVEN** a previous context imported a release and the source later published
  one more item into that same release
- **WHEN** a new context's initial import selects that release
- **THEN** the existing release and card gain only the new item
- **AND** the run continues with the remaining patients and does not abort
- **AND** the summary counts the release as updated, not created

#### Scenario: New context re-delivers an identical release

- **WHEN** a new context's initial import selects a release whose payload is
  identical to the locally stored one
- **THEN** nothing is written and the card shows no update indicator
- **AND** the context becomes ready with the continuation cursor

#### Scenario: New context re-delivers a conflicting revision

- **GIVEN** the existing release contains an external result at the same revision
  with different content
- **WHEN** a new context's initial import re-delivers that release
- **THEN** the patient fails with a structured revision-conflict reason code
- **AND** the local data and checkpoint are preserved and other patients proceed

### Requirement: Scheduled command and non-mutating preview

The system SHALL provide `sync_lab_results` for periodic non-interactive use,
with an optional `--patient UUID` restriction and a `--dry-run` preview.
Disabled synchronization SHALL perform no external access or writes. Preview
SHALL use the same import rules without changing durable application state.

#### Scenario: Default periodic execution

- **WHEN** synchronization is enabled and the command runs without restriction
- **THEN** all locally selected inpatients are considered
- **AND** no interactive prompt or human authorship is required

#### Scenario: Dry run before any import

- **WHEN** the operator runs the enabled command with --dry-run
- **THEN** it reports planned import/update counts without clinical values
- **AND** users, states, checkpoints, events, revisions, audit and caches remain
  unchanged

#### Scenario: Restricted execution retains eligibility

- **WHEN** --patient names a patient not currently Internado
- **THEN** no laboratory import or external lookup is performed for that patient

### Requirement: Failures remain explicit and recoverable

The system SHALL use finite HTTP timeouts/retries and prevent simultaneous
command executions across hosts. Patient-specific failures SHALL preserve the
last valid checkpoint and permit other patients to proceed. Authentication or
configuration failures SHALL abort globally. An unexpected local exception
SHALL also abort globally and SHALL be reported with its exception type only,
never its message or content. Invalid cursors SHALL NOT be reset
automatically.

#### Scenario: Transient failure

- **WHEN** the source times out or responds with a retryable server failure
- **THEN** bounded retry can occur and an exhausted failure preserves local data
- **AND** later command execution can resume from the saved checkpoint

#### Scenario: Another command owns the integration lock

- **WHEN** a second command starts while the first holds the database lock
- **THEN** it reports already_running without querying the source or writing

#### Scenario: Invalid cursor or authorization

- **WHEN** the source returns HTTP 400 with error.code=invalid_cursor or rejects
  the API key with HTTP 401
- **THEN** the error is explicit and no zero-position restart occurs
- **AND** invalid_cursor is reported locally as cursor_invalid without retry
- **AND** API-key rejection aborts the run without trying every remaining patient

#### Scenario: Cursor signing is unavailable at the source

- **WHEN** the source returns HTTP 503 with
  error.code=cursor_signing_unavailable
- **THEN** the run aborts globally without retrying this configuration failure
- **AND** other patients are not queried and durable checkpoints are preserved

#### Scenario: Another bad request is not a cursor reset signal

- **WHEN** HTTP 400 has code invalid_parameter or unknown_parameter
- **THEN** it is reported as a non-retryable request-contract failure
- **AND** it is not classified as cursor_invalid or used to reset a checkpoint

#### Scenario: Broken pagination or response contract

- **WHEN** a continuation repeats a visited cursor, a page cannot be validated
  or a configured page budget is exhausted while continuation remains
- **THEN** the affected import unit fails without silent truncation
- **AND** continuation means has_more=true for the feed or non-null next_cursor
  for a snapshot, not an empty terminal feed with the same cursor

#### Scenario: Unexpected local exception

- **WHEN** a local database, operating-system or value/type error escapes a
  patient's processing
- **THEN** the run reports status aborted with reason unexpected_error and exits
  non-zero
- **AND** the sanitized log records the exception type name and nothing else
  about the exception
- **AND** patients not yet reached are not queried in that run

### Requirement: Sanitized operation without a completeness guarantee

The system SHALL expose operational counts, failure status and structured
reasons without leaking clinical content, records, credentials or cursors.
Operation documentation SHALL distinguish local polling from upstream
collection and provide a suspended three-hour cron example and safe rollback.

#### Scenario: Partial failure summary

- **WHEN** one patient fails and another succeeds
- **THEN** successful work is retained, aggregate counts distinguish failures,
  and the command exits non-zero
- **AND** logs contain no patient names, records, result values, secrets,
  complete request URLs, response bodies or cursors

#### Scenario: Successful empty query is not a completeness claim

- **WHEN** the source returns no new changes or retained but stale data
- **THEN** existing results are preserved
- **AND** the command does not claim that every hospital result was collected

#### Scenario: Operator adopts the cron example

- **WHEN** the documented schedule is reviewed before activation
- **THEN** it is suspended by default, runs every three hours without TTY and
  requires one explicitly approved scheduling origin
- **AND** rollback disables ingestion without deleting clinical history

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
