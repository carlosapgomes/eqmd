# Laboratory synchronization delta: transport without leading zeros

## MODIFIED Requirements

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
