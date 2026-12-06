# Laboratory synchronization identity delta

## MODIFIED Requirements

### Requirement: Safe record matching and local admission boundary

The system SHALL query the valid current numeric record and use the current
local admission timestamp as a strict release boundary. Local ambiguity checks
SHALL share patient identity rules, ignoring legacy separators and leading
zeros and excluding explicitly invalidated claims. Numeric API formatting SHALL
remain compatible, preserving leading zeros in requests and response validation.

#### Scenario: Numeric record normalization

- **WHEN** a valid local record contains presentation separators
- **THEN** the API receives its normalized numeric textual form
- **AND** leading zeros remain preserved in the API request, not distinct
  local ownership identities
- **AND** the stored EquipeMed record is not rewritten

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

### Requirement: Context changes do not cross patient episodes

The system SHALL revalidate local status, record and admission boundary before
committing results. A changed admission, admission timestamp or record SHALL
start a new initial-import context while preserving prior events and history.
A status change alone SHALL NOT delete results or reset a valid context.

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
