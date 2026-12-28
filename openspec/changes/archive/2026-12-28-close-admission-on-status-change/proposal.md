# Proposal

## Why

In production (`eon` / `app_eqmd`), a read-only audit found **171** active
patients with inconsistent admission state: **66** with
`Patient.Status.OUTPATIENT (1)` and **105** with `Patient.Status.DECEASED (6)`
that still have an open `PatientAdmission` (`is_active=True`). Only
`Patient.discharge_patient()` closes active admissions, whereas
`DeclareDeathView` and `SetOutpatientView` directly mutate `patient.status` and
`patient.bed` without closing the admission or clearing `ward` and
`current_admission_id`. Furthermore, `Patient.discharge_patient()`,
`update_patient_admission_status`, and `Patient.update_denormalized_fields()`
unconditionally map discharged states to `OUTPATIENT` instead of preserving
`DECEASED` on death discharges. Calling `Patient.refresh_denormalized_fields()`
on any of those 171 patients flips them back to `INPATIENT (2)` — including
deceased patients.

## What Changes

- Close any active `PatientAdmission` when declaring death (`DeclareDeathView`)
  using `DischargeType.DEATH` and the declared `death_time`, or clear `bed`,
  `ward`, and `current_admission_id` when no active admission exists.
- Close any active `PatientAdmission` when setting a patient to outpatient
  (`SetOutpatientView`) using `DischargeType.ADMINISTRATIVE`, or clear `bed`,
  `ward`, and `current_admission_id` when no active admission exists.
- Resolve post-discharge status to `Patient.Status.DECEASED` when
  `discharge_type == PatientAdmission.DischargeType.DEATH` in both
  `Patient.discharge_patient()` and `update_patient_admission_status`, keeping
  `Patient.Status.OUTPATIENT` for all other discharge types.
- Preserve `Patient.Status.DECEASED` (alongside `DISCHARGED`) in
  `Patient.update_denormalized_fields()`.
- Add a safe, idempotent management command (`close_orphan_admissions`) that
  defaults to read-only dry-run and requires explicit
  `--apply --actor <username>` to close legacy orphan active admissions for
  `OUTPATIENT` and `DECEASED` patients without touching `INPATIENT` or
  `EMERGENCY` patients.

### Non-goals

- No database schema migration.
- No UI, modal, or template changes.
- No changes to `EmergencyAdmissionView` or `TransferPatientView`.
- No automatic execution of data remediation during deploy or migrations;
  operators run `close_orphan_admissions` explicitly after dry-run review.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `patient-status-actions`: Require `DeclareDeathView`, `SetOutpatientView`,
  and death discharges to close active `PatientAdmission` records atomically
  while preserving `DECEASED`, and provide a safe dry-run-first remediation
  command for legacy orphan active admissions.

## Impact

- `apps/patients/models.py`: `Patient.discharge_patient()` and
  `Patient.update_denormalized_fields()`.
- `apps/patients/signals.py`: `update_patient_admission_status`.
- `apps/patients/views.py`: `DeclareDeathView` and `SetOutpatientView`.
- `apps/patients/management/commands/close_orphan_admissions.py` (new).
- `apps/patients/tests/`: `test_status_changes.py`, `test_signals.py`,
  `test_business_logic.py`, and `test_close_orphan_admissions.py` (new).
- No external API, dependency, or schema changes.
