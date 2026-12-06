# patients Specification

## Purpose

Define patient creation and update behavior for hospital record number handling.

## Requirements

### Requirement: Patient creation with initial record number

The system SHALL require an initial hospital record number when creating a
patient through the patient creation flow.

#### Scenario: Create patient with initial record number

- **GIVEN** an authenticated user with permission to add patients
- **WHEN** the user submits the patient creation form with valid patient data
  and a valid initial record number
- **THEN** the system creates the `Patient`
- **AND** the system creates exactly one related `PatientRecordNumber`
- **AND** the created record number is marked as current
- **AND** `Patient.current_record_number` equals the submitted record number
- **AND** the user is redirected to the patient detail page

#### Scenario: Missing initial record number blocks patient creation

- **GIVEN** an authenticated user with permission to add patients
- **WHEN** the user submits the patient creation form without an initial record
  number
- **THEN** the form is invalid
- **AND** no `Patient` is created
- **AND** no `PatientRecordNumber` is created

#### Scenario: Invalid initial record number blocks patient creation

- **GIVEN** an authenticated user with permission to add patients
- **WHEN** the user submits the patient creation form with an invalid initial
  record number format
- **THEN** the form is invalid using the existing record number format rules
- **AND** no `Patient` is created
- **AND** no `PatientRecordNumber` is created

#### Scenario: Record number persistence failure rolls back patient creation

- **GIVEN** valid patient data and a valid initial record number
- **WHEN** persisting `PatientRecordNumber` fails after patient persistence has
  started
- **THEN** the database transaction is rolled back
- **AND** no partial `Patient` remains saved
- **AND** no partial `PatientRecordNumber` remains saved

### Requirement: Patient creation UI exposes record number field

The system SHALL show the initial hospital record number field only on the
current patient creation page.

#### Scenario: Patient creation page shows record number field

- **GIVEN** an authenticated user with permission to add patients
- **WHEN** the user opens the patient creation page
- **THEN** the page shows a "Prontuário Hospitalar" section
- **AND** the page shows the `initial_record_number` input
- **AND** the field communicates that future changes must use the proper
  prontuário flow

#### Scenario: Patient update page does not show record number field

- **GIVEN** an authenticated user with permission to change a patient
- **WHEN** the user opens the patient update page
- **THEN** the page does not show the `initial_record_number` input
- **AND** the page does not show the "Prontuário Hospitalar" creation section

### Requirement: Patient update does not change record number

The system SHALL keep patient record number changes restricted to the dedicated
record number workflow after patient creation.

#### Scenario: Updating patient profile ignores posted initial record number

- **GIVEN** a patient with an existing current `PatientRecordNumber`
- **WHEN** a user submits the patient update form with personal/contact changes
  and an unexpected `initial_record_number` POST value
- **THEN** the patient personal/contact data is updated
- **AND** no new `PatientRecordNumber` is created
- **AND** the existing current record number remains unchanged

### Requirement: Similar patient identity review during creation

The system SHALL search active and soft-deleted patients before interactive
patient creation using normalized name and the same date of birth. Name
normalization SHALL ignore case, diacritics, punctuation, and repeated spaces. A
different normalized name SHALL be a candidate when PostgreSQL trigram
similarity is at least 0.80.

#### Scenario: Exact normalized name and birthday require review

- **GIVEN** an existing patient whose normalized name and birthday match the
  submitted patient
- **WHEN** an authorized user submits the patient creation form
- **THEN** no new patient is created on that submission
- **AND** the form shows a possible-duplicate warning
- **AND** the user can open the existing patient for review
- **AND** the user can explicitly confirm creation if there is no strong
  identifier or record-number conflict

#### Scenario: Similar name and same birthday require review

- **GIVEN** an existing patient with the same birthday
- **AND** the normalized names are different
- **AND** their trigram similarity is at least 0.80
- **WHEN** an authorized user submits the patient creation form
- **THEN** no new patient is created on that submission
- **AND** the form shows a possible-duplicate warning
- **AND** the user can explicitly confirm creation if there is no strong
  identifier or record-number conflict

#### Scenario: Similar name with different birthday does not warn

- **GIVEN** an existing patient with a similar normalized name
- **AND** the existing birthday differs from the submitted birthday
- **WHEN** an authorized user submits otherwise valid patient data
- **THEN** this existing patient is not returned by the name-based review
- **AND** creation proceeds when no other conflict exists

#### Scenario: Explicit confirmation permits a possible homonym

- **GIVEN** only advisory name-and-birthday candidates exist
- **WHEN** the user reviews the warning and explicitly confirms creation
- **THEN** the system reruns the candidate search on the confirmed POST
- **AND** the system creates the patient if no strong identifier or
  record-number conflict exists

#### Scenario: Soft-deleted patient is included in review

- **GIVEN** a soft-deleted patient whose normalized name and birthday match
- **WHEN** an authorized user submits the patient creation form
- **THEN** the soft-deleted patient appears as a candidate
- **AND** the warning identifies its deleted state
- **AND** no patient is created without explicit review

### Requirement: Strong CPF and CNS conflict prevention

The system SHALL normalize and validate non-empty CPF and CNS values entered in
interactive patient create and profile-update flows. An exact valid CPF or CNS
match with another active or soft-deleted patient SHALL be a strong conflict,
not an advisory name match.

#### Scenario: Existing valid CPF blocks patient creation

- **GIVEN** another patient has the submitted valid normalized CPF
- **WHEN** a user submits the patient creation form
- **THEN** the form is invalid
- **AND** no patient or record number is created
- **AND** duplicate-review confirmation cannot override the conflict

#### Scenario: Existing valid CNS blocks patient creation

- **GIVEN** another patient has the submitted valid normalized CNS
- **WHEN** a user submits the patient creation form
- **THEN** the form is invalid
- **AND** no patient or record number is created
- **AND** duplicate-review confirmation cannot override the conflict

#### Scenario: Existing valid identifier blocks profile reassignment

- **GIVEN** two different patients
- **AND** one patient owns a valid normalized CPF or CNS
- **WHEN** a user updates the other patient with that identifier
- **THEN** the profile form is invalid
- **AND** the other patient's profile remains unchanged

#### Scenario: Own identifier is accepted on profile update

- **GIVEN** a patient already has a valid CPF or CNS
- **WHEN** the profile form is submitted without changing that identifier
- **THEN** the patient is excluded from its own conflict search
- **AND** the unchanged identifier does not create a conflict

#### Scenario: Invalid new CPF or CNS is rejected

- **GIVEN** a non-empty new or changed CPF or CNS fails its digit count or
  checksum validation
- **WHEN** the create or profile-update form is validated
- **THEN** the corresponding field has a validation error
- **AND** no change is persisted

#### Scenario: Unchanged invalid legacy identifier does not block unrelated edit

- **GIVEN** a patient has an invalid legacy CPF or CNS value
- **WHEN** a user edits another profile field without changing that identifier
- **THEN** the unchanged legacy value does not by itself invalidate the form
- **AND** the unrelated valid profile change can be saved

### Requirement: Minimal duplicate-candidate disclosure

The system SHALL minimize the patient data disclosed by duplicate warnings.

#### Scenario: Warning omits raw personal identifiers

- **GIVEN** one or more duplicate candidates are shown during patient creation
- **WHEN** the warning is rendered
- **THEN** it may show name, birthday, current record number, deletion state,
  and evidence type
- **AND** it does not show raw CPF, CNS, address, or phone values
- **AND** existing authentication, authorization, and CSRF protections remain
  enforced

### Requirement: CNS terminology in patient forms

The system SHALL describe `healthcard_number` as CNS or Cartão Nacional de Saúde
in patient create and profile-update interfaces.

#### Scenario: Patient forms use CNS terminology

- **WHEN** an authorized user opens patient create or profile update
- **THEN** the health-card field is labeled as CNS or Cartão Nacional de Saúde
- **AND** no patient form describes it as a private health-plan card

### Requirement: Lifetime reservation of hospital record numbers

The system SHALL reserve every non-invalidated hospital record assignment
throughout retained history, including soft-deleted owners. Hospital identity
comparison SHALL ignore supported legacy presentation separators and leading
zeros. Controlled internal identifiers SHALL remain distinct from hospital
numbers. Explicitly invalidated assignments SHALL NOT reserve their old number.

#### Scenario: Current record number owned by another patient is rejected

- **GIVEN** a current record number is assigned to one patient
- **WHEN** creation or record-change flow submits its canonical equivalent for
  another patient
- **THEN** the form is invalid
- **AND** no patient or record assignment is created or changed

#### Scenario: Historical record number cannot be reused

- **GIVEN** a record number exists as a non-invalidated historical assignment
- **WHEN** any patient creation or record-change flow submits its canonical
  equivalent
- **THEN** the form is invalid
- **AND** the historical assignment remains unchanged

#### Scenario: Same patient cannot reactivate an old number

- **GIVEN** a patient has a non-invalidated historical record number
- **WHEN** a user tries to assign its canonical equivalent again to that same
  patient
- **THEN** the form is invalid
- **AND** no repeated assignment is created

#### Scenario: Soft-deleted patient keeps record numbers reserved

- **GIVEN** a non-invalidated record number belongs to a soft-deleted patient
- **WHEN** another patient creation or record-change flow submits its canonical
  equivalent
- **THEN** the form is invalid
- **AND** the number remains reserved

#### Scenario: Record change is atomic on conflict

- **GIVEN** a patient has a current record number
- **WHEN** a requested new number conflicts or persistence fails
- **THEN** the previous assignment remains current
- **AND** the denormalized current record number remains unchanged
- **AND** no partial assignment is saved

#### Scenario: Concurrent assignment has one winner

- **GIVEN** two concurrent transactions submit the same available canonical
  record number
- **WHEN** both transactions attempt to persist it
- **THEN** exactly one transaction creates the assignment
- **AND** the other receives the known duplicate-record outcome
- **AND** the database contains exactly one assignment for that canonical key

#### Scenario: Slash and zero variants identify the same hospital number

- **GIVEN** a valid retained assignment stores "0012345/6"
- **WHEN** another creation or replacement submits "123456"
- **THEN** the assignment is rejected as reserved, including under concurrency
- **AND** the stored historical value is not rewritten

#### Scenario: Explicit invalidation releases an erroneous claim

- **GIVEN** the owner invalidated an erroneous historical assignment
- **AND** no other non-invalidated assignment reserves its hospital identity
- **WHEN** the rightful patient's creation or replacement submits that number
- **THEN** the invalidated line alone does not block assignment
- **AND** the original erroneous claim remains visible in audit history

#### Scenario: Internal and voided identifiers are not hospital aliases

- **WHEN** identity checks inspect temporary, duplicate or legacy void markers
- **THEN** their embedded digits are not interpreted as hospital numbers
- **AND** their controlled internal reservation remains separate

### Requirement: Record-number history is immutable in ordinary flows

The system SHALL preserve persisted record-number assignments as audit history.
Ordinary application and admin flows SHALL create a new assignment for a change
and SHALL NOT mutate or delete the assigned number. An explicit owner-only
administrative invalidation SHALL preserve the original number and patient,
record its decision separately, and remove only that assignment's reservation.

#### Scenario: Existing assignment number cannot be edited

- **GIVEN** a persisted record-number assignment
- **WHEN** a user or admin attempts to change its `record_number` value
- **THEN** the change is rejected
- **AND** the stored assignment remains unchanged

#### Scenario: Existing assignment cannot be deleted ordinarily

- **GIVEN** a persisted current or historical record-number assignment
- **WHEN** a user or admin invokes an ordinary delete action
- **THEN** deletion is rejected
- **AND** non-invalidated assignments remain reserved

### Requirement: Safe activation of the global record constraint

The system SHALL activate canonical reservation uniqueness only after a
non-mutating preflight confirms no non-invalidated assignment collisions or
inconsistent current caches remain. The check and activation SHALL prevent
intervening writes. Dirty data SHALL NOT be merged, deleted or reformatted.

#### Scenario: Dirty database blocks constraint activation

- **GIVEN** two non-invalidated assignments share a canonical record-number key
- **WHEN** the constraint migration is applied
- **THEN** the migration aborts before changing the schema
- **AND** it reports aggregate collision counts without exposing record numbers
  or patient identifiers
- **AND** it does not merge, delete, or rewrite data

#### Scenario: Clean database activates constraint

- **GIVEN** all non-invalidated assignments have distinct canonical keys
- **AND** current caches match their assignments
- **WHEN** the constraint migration is applied
- **THEN** the global PostgreSQL constraint is created
- **AND** existing assignments remain otherwise unchanged

#### Scenario: Canonical activation does not require legacy reformatting

- **GIVEN** a valid unique legacy number contains a slash or leading zeros
- **WHEN** canonical uniqueness is activated
- **THEN** activation succeeds without changing that stored number

#### Scenario: Current cache inconsistency blocks activation

- **GIVEN** a nonempty current cache has no matching valid current assignment
- **WHEN** canonical uniqueness activation is attempted
- **THEN** activation aborts with aggregate diagnostics
- **AND** the preflight does not repair the cache

#### Scenario: Writers cannot intervene in preflight and activation

- **WHEN** final constraint activation inspects retained assignments and current
  caches
- **THEN** its transaction blocks writes to both sets of data through activation
- **AND** lock timeout or deadlock aborts without partial schema changes

#### Scenario: Destructive rollback refuses recorded invalidations

- **GIVEN** any assignment has an invalidation decision
- **WHEN** reversal would remove its invalidation metadata
- **THEN** reversal is refused before removing metadata or changing constraints
- **AND** every recorded decision remains intact

#### Scenario: Administrative correction is available before final activation

- **GIVEN** legacy canonical collisions require owner decisions
- **WHEN** rollout is prepared
- **THEN** an intermediate version provides audit and administrative correction
- **AND** final canonical activation waits for those decisions and revalidation
- **AND** ingestion remains disabled during the transition

### Requirement: Audited consolidation of record-number collisions

The system SHALL resolve canonical record-number collision groups only through
operator-recorded clinical decisions, with an auditable trail on every touched
row and a zero-collision verification before the lifetime constraint may be
applied.

#### Scenario: Discovery reports collision groups

- **GIVEN** non-invalidated retained assignments whose shared canonical
  reservation identities collide
- **WHEN** the consolidation discovery runs
- **THEN** it reports the number of collision groups and involved rows in
  aggregate
- **AND** per-record detail is shown only through an explicit operator-facing
  option
- **AND** patient names and birthdays may appear only under the explicit
  operator-console clinical flag, which also marks rows whose patients likely
  are the same person (normalized name plus birthday match)
- **AND** CPF and CNS never appear in command output, logs, or reports

#### Scenario: Same-person groups may be pre-drafted

- **GIVEN** the operator authorizes the matching criterion (normalized name plus
  birthday equality)
- **WHEN** a decision scaffold is emitted with pre-drafting enabled
- **THEN** groups whose every row matches the criterion receive drafted keep and
  void/renumber actions with a recorded rationale
- **AND** groups with any non-matching row keep their placeholders
- **AND** nothing is mutated; execution still requires the operator's reviewed
  plan

#### Scenario: Dry run mutates nothing

- **GIVEN** a validated decision plan
- **WHEN** the consolidation command runs without `--execute`
- **THEN** every planned operation is attempted inside a rolled-back transaction
- **AND** the database state is byte-identical afterwards

#### Scenario: Erroneous historical row is voided, not deleted

- **GIVEN** an operator decision that an assignment does not own the colliding
  number
- **WHEN** the consolidation executes on a non-current historical row
- **THEN** the row's `record_number` is rewritten to a derived marker that
  preserves the original value verbatim, carries the decision reference, and is
  unique per row
- **AND** `change_reason` records the clinical rationale plus the decision
  reference
- **AND** `updated_by` records the operator
- **AND** the row is never deleted

#### Scenario: Erroneous current number is renumbered through the append flow

- **GIVEN** an operator decision to renumber a patient whose current assignment
  holds the colliding number
- **WHEN** the consolidation executes
- **THEN** the patient receives the decided new number through the existing
  audited append flow, deactivating the old row
- **AND** the deactivated old row is then voided with the derived marker

#### Scenario: Execution verifies zero collisions before finishing

- **GIVEN** a decision plan covering every live collision group
- **WHEN** the consolidation executes with `--execute`
- **THEN** all operations and a discovery re-run happen in one transaction
- **AND** any error or any remaining collision group rolls back everything
- **AND** the lifetime constraint migration remains applicable only against
  databases whose aggregate collision count is zero

#### Scenario: Consolidation plans do not silently reuse old comparison keys

- **GIVEN** a saved plan was authored against a previous canonical comparison
- **WHEN** its group keys or assignment membership no longer match discovery
- **THEN** execution refuses the stale plan before mutation
- **AND** a new owner-reviewed plan is required

### Requirement: Record numbers must contain at least one alphanumeric character

The system SHALL reject placeholder-only record values in trusted legacy and
consolidation validation. New manual hospital-number inputs SHALL instead meet
the digits-only entry requirement and its reserved-prefix rules; the legacy
alphanumeric base rule SHALL NOT authorize letters or punctuation in those
inputs. Retained legacy values SHALL NOT be reformatted by these validations.

#### Scenario: Form rejects placeholder-only record number

- **WHEN** a user submits a record number containing only punctuation (for
  example `---`) through any patient or record-number form
- **THEN** validation fails with a clear digits-only hospital-number message
- **AND** no partial patient or assignment is saved

#### Scenario: Managed renumber flow rejects placeholder-only value

- **WHEN** `update_current_record_number` is called with a placeholder-only
  value from any programmatic path
- **THEN** it raises a `ValidationError` before writing anything

#### Scenario: Consolidation plan validation rejects junk renumber target

- **WHEN** a consolidation plan contains a `renumber` action whose
  `new_record_number` contains no letter or digit
- **THEN** plan validation fails with a precise message and execution is refused

### Requirement: Patient profile update behavior

The system SHALL preserve inpatient location (`ward` and `bed`) when updating
only personal/contact information in the patient update flow.

#### Scenario: Update personal data for admitted patient

- **GIVEN** a patient with active admission and existing `ward`/`bed`
- **WHEN** a user updates personal/contact fields in patient update
- **THEN** the patient personal data is updated
- **AND** `ward` and `bed` remain unchanged
- **AND** the active admission remains active

### Requirement: Admission denormalization consistency

The system SHALL synchronize both `ward` and `bed` from active admission into
patient denormalized fields.

#### Scenario: Active admission saves patient location

- **GIVEN** an active admission with `ward` and bed data
- **WHEN** the admission save signal updates denormalized patient fields
- **THEN** patient `ward` equals admission `ward`
- **AND** patient `bed` equals admission bed (`final_bed` or `initial_bed`)

### Requirement: Temporary record generation on patient creation

The system SHALL allow creating a patient without a definitive hospital
record number. When the temporary option is selected, the system SHALL
generate the record number server-side with the reserved `TMP-` prefix,
SHALL require a reason, and SHALL record that reason in the record-number
audit trail. The generated number SHALL be unique under the lifetime
record-number constraint. The definitive-number creation flow SHALL remain
unchanged.

#### Scenario: Create patient with temporary record

- **WHEN** a user creates a patient selecting the temporary option with a
  reason
- **THEN** the patient's current record number starts with `TMP-`
- **AND** the current record-number row stores the informed reason in its
  change-reason audit field

#### Scenario: Temporary creation without reason is rejected

- **WHEN** a user submits the temporary option with an empty reason
- **THEN** the form is rejected with a validation error on the reason field

#### Scenario: Definitive creation flow is unchanged

- **WHEN** a user creates a patient typing an initial record number without
  the temporary option
- **THEN** behavior is identical to the pre-existing flow, including the
  default initial change reason

### Requirement: Temporary record prefix is reserved for generated records

The system SHALL reserve the `TMP-` prefix for system-generated temporary
numbers. Manually typed values starting with `TMP-` SHALL be rejected at
every manual write door (creation form, record-number update forms, and
the managed record-number update method). Regularization of a temporary
number to a definitive number SHALL reuse the existing record-number
change flow and SHALL preserve the temporary row in history.

#### Scenario: Manually typed temporary prefix is rejected

- **WHEN** a user types a number starting with `TMP-` in the creation form
  or in any record-number update form
- **THEN** the value is rejected with a message explaining the prefix is
  reserved for generated temporary records

#### Scenario: Managed update cannot introduce a temporary prefix

- **WHEN** the managed record-number update method is called with a value
  starting with `TMP-`
- **THEN** it raises a validation error before any write

#### Scenario: Regularization preserves history

- **WHEN** a patient with a generated temporary number is updated to a
  definitive number through the existing change flow
- **THEN** the definitive number becomes the current row
- **AND** the temporary row is retained with `is_current` false
- **AND** the new row records the temporary number as its previous number

### Requirement: Temporary record pending dashboard

The system SHALL provide a staff-only dashboard listing patients whose
current record number is temporary, ordered oldest first, showing the
temporary number, pending age, informed reason, and creator, plus an
aggregate count of pending temporaries by creator. Patients without a
temporary current record number SHALL be excluded.

#### Scenario: Staff lists pending temporary records

- **WHEN** a staff user opens the pending dashboard and temporary records
  exist
- **THEN** the dashboard lists them oldest first with number, pending age,
  reason, and creator
- **AND** shows the aggregate count by creator

#### Scenario: Non-staff user is denied

- **WHEN** an authenticated non-staff user requests the dashboard
- **THEN** access is denied

#### Scenario: Definitive patients are excluded

- **WHEN** the dashboard is rendered
- **THEN** only patients whose current record number starts with the
  temporary prefix are listed

### Requirement: Classified record-number transitions

The system SHALL record one transition classification for each new assignment:
initial, temporary regularization, hospital update or error correction.
Legacy assignments SHALL retain an explicit unknown classification rather than
having their cause inferred from free text. Classification SHALL NOT itself
invalidate a previous assignment.

#### Scenario: Initial definitive or temporary creation

- **WHEN** an authorized user creates a patient using a definitive number or
  the controlled temporary generator
- **THEN** the initial assignment has the initial classification
- **AND** the temporary identifier remains recognizable as internal

#### Scenario: Temporary regularization

- **GIVEN** a patient currently uses a generated temporary number
- **WHEN** an authorized user assigns a definitive hospital number
- **THEN** the transition is classified as temporary regularization
- **AND** the previous temporary line remains retained and non-current

#### Scenario: Hospital updates a legitimate number

- **WHEN** an authorized user records a new hospital number for the patient
- **THEN** the transition is classified as hospital update
- **AND** the previous legitimate assignment continues reserving its identity
- **AND** neither number's previous validity is inferred from search success

#### Scenario: Classification cannot bypass correction authorization

- **WHEN** a non-superuser submits an error-correction classification through
  a normal record-change request or generic admin edit
- **THEN** the request cannot invalidate or release any assignment
- **AND** persisted transition classification cannot be edited generically

#### Scenario: Legacy transition cause remains unknown

- **WHEN** existing assignments receive the new classification metadata
- **THEN** their cause is unknown
- **AND** their original numbers, reasons and events remain unchanged

### Requirement: Digits-only new hospital record entries

The system SHALL accept only 3..50 ASCII digits containing at least one nonzero
digit for new manual hospital numbers in creation, replacement, regularization
and administrative correction. Slash and other separators SHALL be rejected,
not silently sanitized. Reserved temporary-prefix diagnostics SHALL precede
generic numeric errors. Controlled internal identifiers and unchanged legacy
values SHALL retain separate supported paths.

#### Scenario: User submits the hospital display slash

- **WHEN** a new hospital-number entry contains "1234567/8"
- **THEN** validation rejects it before any write
- **AND** help explains using "12345678", including the final digit

#### Scenario: New all-zero identifiers are rejected

- **WHEN** a new manual hospital number contains only zeros
- **THEN** server validation rejects it before any write
- **AND** the message explains that a hospital number cannot contain only zeros
- **AND** a nonzero number such as "000123" is not rejected for leading zeros

#### Scenario: Reserved temporary prefix retains its specific diagnostic

- **WHEN** a manually entered hospital number starts with TMP-, in any case
- **THEN** validation reports the reserved temporary-prefix message before a
  generic digits-only error
- **AND** no assignment is saved

#### Scenario: Quick replacement exposes the actionable validation error

- **WHEN** quick replacement or temporary regularization rejects a slash or
  another invalid hospital number
- **THEN** the user sees the applicable validation message and entry guidance
- **AND** the current assignment remains unchanged

#### Scenario: Numeric keyboard is not the security boundary

- **WHEN** a caller bypasses browser controls and submits letters, punctuation,
  internal whitespace, scientific notation or non-ASCII digits
- **THEN** server-side entry validation rejects the number
- **AND** no partial patient or replacement is saved

#### Scenario: Every manual entry surface explains the same rule

- **WHEN** creation, normal replacement, quick replacement, regularization
  or administrative correction is displayed
- **THEN** its hospital-number input is text with a numeric keyboard hint
- **AND** accessible help says to omit the hospital's slash and keep all digits
- **AND** obsolete alphanumeric hospital examples are not offered

#### Scenario: Existing formatted record remains readable and editable in context

- **GIVEN** a retained assignment contains a slash
- **WHEN** its history is read or permitted unrelated metadata is edited
- **THEN** its original number remains unchanged
- **AND** the user is not forced to replace it merely to edit metadata

#### Scenario: Internal identifiers are not manually typed hospital numbers

- **WHEN** a user manually types a TMP or DUP identifier as a hospital number
- **THEN** entry is rejected
- **AND** server-generated temporaries and the trusted duplicate procedure
  remain available without accepting arbitrary alphanumeric hospital numbers

### Requirement: Owner-only audited assignment invalidation

The system SHALL provide explicit Django admin correction only for an active
authenticated superuser. It SHALL preserve original assignment identity,
patient, reason and events, recording server-side actor, time and a mandatory
invalidation reason separately. Ordinary staff permissions SHALL NOT authorize
invalidation, reassignment or editing its audit metadata.

#### Scenario: Owner invalidates an already historical erroneous assignment

- **GIVEN** a non-current assignment was incorrectly attached to a patient
- **WHEN** the superuser confirms invalidation with a nonempty reason
- **THEN** the assignment is marked invalidated without changing its number
- **AND** its current successor and patient cache remain unchanged
- **AND** the decision and administrative audit record commit together

#### Scenario: Current correction succeeds atomically

- **GIVEN** the current number belongs to another patient
- **WHEN** the owner confirms a valid replacement and correction reason
- **THEN** one replacement becomes current with error-correction classification
- **AND** the erroneous old assignment becomes non-current and invalidated
- **AND** the current cache agrees with the replacement
- **AND** all changes and administrative audit commit atomically

#### Scenario: Retained duplicate uses a controlled internal replacement

- **GIVEN** the owner identifies a retained duplicate patient, including one
  already soft-deleted
- **WHEN** the owner explicitly chooses the generated duplicate identifier
  destination while correcting its current claim
- **THEN** a unique internal DUP identifier replaces the erroneous current claim
- **AND** its current cache is updated even when soft-deleted
- **AND** no clinical content or patient is merged, deleted or transferred

#### Scenario: Another claim is not invalidated automatically

- **GIVEN** other historical assignments also claim the same hospital number
- **WHEN** the owner corrects one selected assignment
- **THEN** the other assignments remain unchanged
- **AND** remaining claims are shown for separate review

#### Scenario: Forged or unauthorized correction is rejected

- **WHEN** an anonymous user, inactive user or staff non-superuser submits
  a correction request or forged validity fields
- **THEN** no assignment, cache or audit metadata changes
- **AND** server authorization does not rely on hiding the admin button

#### Scenario: Stale confirmation or conflicting destination

- **WHEN** the current assignment changed after confirmation was opened or
  the replacement is reserved or persistence fails
- **THEN** the operation refuses stale state or rolls back completely
- **AND** no invalidated current line, partial replacement or partial audit remains

#### Scenario: Generic administrative creation and reactivation are closed

- **WHEN** a user with ordinary add or change permissions submits generic
  administrative creation or edits a retained assignment's owner, current flag,
  previous number, classification or audit actors
- **THEN** creation is unavailable and protected fields cannot be changed
- **AND** making an old assignment current cannot deactivate the real current
  assignment as a hidden side effect

#### Scenario: Invalidated assignment cannot be edited ordinarily

- **GIVEN** an assignment has been invalidated
- **WHEN** an otherwise permitted user requests its ordinary edit page or POSTs
  changes to its original reason or effective date
- **THEN** the ordinary edit request is denied with HTTP 403
- **AND** the admin treats the assignment as read-only and its card has no edit
  action
- **AND** the original reason, date and invalidation decision remain unchanged

#### Scenario: Soft-deleted correction survives uncached relation access

- **GIVEN** a retained duplicate patient is soft-deleted
- **WHEN** the owner opens and confirms correction using freshly loaded objects
- **THEN** the administrative page, audit and record-change event succeed
- **AND** the replacement and denormalized current cache agree
- **AND** no restoration of the patient is required

#### Scenario: Repeated invalidation preserves the first decision

- **GIVEN** an assignment was already invalidated
- **WHEN** invalidation is requested again
- **THEN** the original actor, timestamp and reason are not overwritten
- **AND** no extra correction or reactivation is performed

#### Scenario: Historical display distinguishes invalidation from renumbering

- **WHEN** patient history or its record-change card shows an invalidated claim
- **THEN** it is explicitly labeled as invalidated by error
- **AND** the original number and historical event content remain recoverable
- **AND** no clinical event is hard-deleted or rewritten to conceal the mistake

### Requirement: Read-only retrospective record audit

The system SHALL provide audit_patient_record_numbers to inspect retained
assignments and current caches with the shared identity rules. It SHALL report
canonical collisions, unexpected formats and inconsistent current state without
writes or network access. Legacy slash formatting alone SHALL be informational,
not a request to rewrite data.

#### Scenario: Aggregate audit protects identity information

- **WHEN** the command runs without detail flags
- **THEN** output contains aggregate category counts and no names, numbers,
  patient or assignment identifiers, CPF or CNS
- **AND** temporary, duplicate, voided and invalidated rows are counted separately

#### Scenario: Operator explicitly requests private detail

- **WHEN** the command runs with --show-records
- **THEN** it may print affected record values and identifiers for review
- **AND** names appear only with --show-patients
- **AND** neither option prints CPF, CNS or clinical exam values

#### Scenario: All retained owners are inspected

- **GIVEN** current, historical and soft-deleted owners have equivalent numbers
- **WHEN** the audit runs
- **THEN** non-invalidated claims are grouped by canonical identity
- **AND** repeated rows for one patient are distinguished from different owners
- **AND** invalidated or void-marker claims do not recreate hospital ownership

#### Scenario: All-zero legacy numbers are findings rather than rewrites

- **GIVEN** a non-invalidated retained hospital number consists only of zeros
- **WHEN** the retrospective audit runs
- **THEN** it reports an actionable legacy anomaly with nonzero finding status
- **AND** it preserves the raw value and its conservative reservation
- **AND** no assignment is automatically invalidated

#### Scenario: Invalidated malformed values remain historical inventory

- **GIVEN** an explicitly invalidated assignment retains an all-zero or
  otherwise unexpected original number
- **WHEN** the retrospective audit runs
- **THEN** that value is included only in invalidated historical inventory
- **AND** its preserved format alone does not cause actionable finding status

#### Scenario: Preview performs no hidden persistence

- **WHEN** the command completes successfully or reports findings
- **THEN** assignments, caches, users, events, histories and checkpoints are
  unchanged
- **AND** no source API, cache invalidation, automatic file or execution plan
  is created

#### Scenario: Findings and failures have explicit status

- **WHEN** actionable collisions, unexpected formats or inconsistent current
  state are found
- **THEN** the command exits nonzero with aggregate category diagnostics
- **AND** formatting-only inventory does not by itself cause a failing status
- **AND** an operational failure is distinguished from a completed audit

### Requirement: Canonical exact record lookup preserves ownership validity

The system SHALL resolve exact hospital-record lookups using the shared numeric
identity, independent of legacy slash presentation or leading zeros. It SHALL
NOT identify a patient through an invalidated claim or silently select one
patient when multiple valid owners remain.

#### Scenario: Search input includes legacy presentation

- **GIVEN** one valid retained assignment stores "0012345/6"
- **WHEN** an authorized exact lookup searches "123456" or "0012345/6"
- **THEN** both identify that valid owner under existing disclosure permissions
- **AND** the stored assignment is not reformatted

#### Scenario: Repeated equivalent rows for one patient have one owner

- **GIVEN** two non-invalidated equivalent rows belong to the same patient
- **WHEN** an exact record lookup runs
- **THEN** it returns HTTP 200 for that single owner, prioritizing its current
  assignment where applicable
- **AND** the audit still reports the duplicate rows for uniqueness activation

#### Scenario: Voided markers do not resolve an exact hospital identity

- **WHEN** lookup input contains a legacy void marker in any letter case
- **THEN** the response is HTTP 200 with found=false
- **AND** embedded digits are not used to identify a hospital patient

#### Scenario: Exact lookup has conflicting owners or only invalidated claims

- **WHEN** the exact identity has multiple valid owners or only invalidated
  claims
- **THEN** lookup reports ambiguity with HTTP 409, found=false and
  error=record_collision, or absence with the existing HTTP 200 found=false
- **AND** it never asserts ownership from the first matching row
- **AND** ambiguous responses do not disclose a list of patient identities
