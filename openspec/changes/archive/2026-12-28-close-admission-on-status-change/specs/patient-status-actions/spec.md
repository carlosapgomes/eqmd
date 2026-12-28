# Delta Spec: patient-status-actions

## ADDED Requirements

### Requirement: Declaring death closes active admission

When a valid death declaration is submitted through `DeclareDeathView`, the
system SHALL close any active `PatientAdmission` for the patient and clear
location and active-admission denormalized fields atomically.

#### Scenario: Inpatient with active admission is declared deceased

- **WHEN** an authenticated, authorized user submits a valid POST to
  `patients:declare_death` with `death_time` and `reason` for a patient who has
  an active `PatientAdmission`
- **THEN** that `PatientAdmission` is updated to `is_active = False`,
  `discharge_type = PatientAdmission.DischargeType.DEATH`,
  `discharge_datetime = death_time`, `discharged_by = request.user`, and
  `discharge_diagnosis = reason`
- **AND** `patient.status` is `Patient.Status.DECEASED`
- **AND** `patient.bed` is `""`, `patient.ward` is `None`, and
  `patient.current_admission_id` is `None`

#### Scenario: Patient without active admission is declared deceased

- **WHEN** an authenticated, authorized user submits a valid POST to
  `patients:declare_death` for a patient with no active `PatientAdmission`
- **THEN** `patient.status` is `Patient.Status.DECEASED`
- **AND** `patient.bed` is `""`, `patient.ward` is `None`, and
  `patient.current_admission_id` is `None`

### Requirement: Setting outpatient closes active admission

When a valid outpatient status change is submitted through `SetOutpatientView`,
the system SHALL close any active `PatientAdmission` for the patient and clear
location and active-admission denormalized fields atomically.

#### Scenario: Inpatient with active admission is moved to outpatient

- **WHEN** an authenticated, authorized user submits a valid POST to
  `patients:set_outpatient` for a patient who has an active `PatientAdmission`
- **THEN** that `PatientAdmission` is updated to `is_active = False`,
  `discharge_type = PatientAdmission.DischargeType.ADMINISTRATIVE`,
  `discharged_by = request.user`, and `discharge_diagnosis` populated from the
  submitted reason
- **AND** `patient.status` is `Patient.Status.OUTPATIENT`
- **AND** `patient.bed` is `""`, `patient.ward` is `None`, and
  `patient.current_admission_id` is `None`

#### Scenario: Patient without active admission is moved to outpatient

- **WHEN** an authenticated, authorized user submits a valid POST to
  `patients:set_outpatient` for a patient with no active `PatientAdmission`
- **THEN** `patient.status` is `Patient.Status.OUTPATIENT`
- **AND** `patient.bed` is `""`, `patient.ward` is `None`, and
  `patient.current_admission_id` is `None`

### Requirement: Death discharge preserves deceased status

Closing a `PatientAdmission` with `discharge_type = DischargeType.DEATH` SHALL
set and preserve `patient.status = Patient.Status.DECEASED` rather than
overwriting it with `OUTPATIENT`.

#### Scenario: discharge_patient with death discharge type sets DECEASED

- **WHEN** `patient.discharge_patient(...)` is called with
  `discharge_type = PatientAdmission.DischargeType.DEATH`
- **THEN** the admission is closed (`is_active = False`)
- **AND** `patient.status` is `Patient.Status.DECEASED`

#### Scenario: Discharge signal preserves DECEASED for death discharges

- **WHEN** `update_patient_admission_status` runs for a closed
  `PatientAdmission` whose `discharge_type` is `DischargeType.DEATH`
- **THEN** `patient.status` is updated to `Patient.Status.DECEASED`
- **AND** for all other `DischargeType` values, `patient.status` is updated to
  `Patient.Status.OUTPATIENT`

#### Scenario: update_denormalized_fields preserves DECEASED

- **WHEN** `patient.update_denormalized_fields()` runs on a patient with
  `status = Patient.Status.DECEASED` and no active admissions
- **THEN** `patient.status` remains `Patient.Status.DECEASED`

### Requirement: Safe remediation of legacy orphan active admissions

The system SHALL provide a management command `close_orphan_admissions` to
audit and close active `PatientAdmission` records whose patient is already in
`OUTPATIENT (1)` or `DECEASED (6)`.

#### Scenario: Default run is read-only dry-run

- **WHEN** `manage.py close_orphan_admissions` is invoked without `--apply`
- **THEN** it reports matching orphan admissions without modifying any
  `PatientAdmission` or `Patient` row

#### Scenario: Apply mode requires an explicit actor

- **WHEN** `manage.py close_orphan_admissions --apply` is invoked without
  `--actor <username>` (or with an unknown username)
- **THEN** it fails with a command error and performs no mutations

#### Scenario: Apply mode closes orphans safely and idempotently

- **WHEN** `manage.py close_orphan_admissions --apply --actor <username>` is
  invoked
- **THEN** active admissions for `DECEASED` patients are closed with
  `discharge_type = DEATH` while keeping `patient.status == DECEASED`
- **AND** active admissions for `OUTPATIENT` patients are closed with
  `discharge_type = ADMINISTRATIVE` while keeping
  `patient.status == OUTPATIENT`
- **AND** `discharge_datetime` is always greater than or equal to
  `admission_datetime`
- **AND** `INPATIENT` and `EMERGENCY` patients are never modified
- **AND** a second invocation reports zero orphan admissions and performs no
  further writes
