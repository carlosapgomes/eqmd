# Laboratory synchronization delta: initial import over an existing release

## MODIFIED Requirements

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
