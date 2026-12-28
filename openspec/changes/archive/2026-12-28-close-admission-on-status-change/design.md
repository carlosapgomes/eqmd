# Design

## Context

In `apps/patients`, `PatientAdmission` and `Patient` share denormalized state:
`Patient.status`, `Patient.bed`, `Patient.ward`, and
`Patient.current_admission_id`. The `post_save` signal
`update_patient_admission_status` (`apps/patients/signals.py`) synchronizes
`PatientAdmission` → `Patient`, but there is no reverse sync when
`Patient.status` is mutated directly.

Production audit (`eon` / `app_eqmd`, 2026-12-28) showed:

- `status = 1 (OUTPATIENT)`: 8,114 patients, **66** with `is_active = true`
  in `patients_patientadmission`.
- `status = 2 (INPATIENT)`: 103 patients, all 103 with `is_active = true`.
- `status = 3 (EMERGENCY)`: 0 patients.
- `status = 6 (DECEASED)`: 1,037 patients, **105** with `is_active = true` in
  `patients_patientadmission`.

Because `Patient.refresh_denormalized_fields()` promotes any patient with an
active `PatientAdmission` back to `INPATIENT`, those 171 orphan rows are a
live data-corruption hazard.

## Decisions

### D1 — Post-discharge status resolution

- In `Patient.discharge_patient()` (`apps/patients/models.py`) and
  `update_patient_admission_status()` (`apps/patients/signals.py`), resolve the
  resulting status as:
  - `Patient.Status.DECEASED` when
    `discharge_type == PatientAdmission.DischargeType.DEATH`
  - `Patient.Status.OUTPATIENT` for all other discharge types.
- In `Patient.update_denormalized_fields()` (`apps/patients/models.py`),
  preserve `Patient.Status.DECEASED` alongside `Patient.Status.DISCHARGED`
  when there is no active admission.

### D2 — Atomic closure in `DeclareDeathView`

Inside `transaction.atomic()` in `DeclareDeathView.handle_status_change()`
(`apps/patients/views.py`):

- If `current_admission := patient.get_current_admission()` is present, call
  `patient.discharge_patient(...)` with:
  - `discharge_datetime=form.cleaned_data["death_time"]`
  - `discharge_type=PatientAdmission.DischargeType.DEATH`
  - `user=request.user`
  - `final_bed=patient.bed or current_admission.final_bed or
current_admission.initial_bed`
  - `discharge_diagnosis=form.cleaned_data.get("reason", "")`
- Otherwise, set `patient.status = Patient.Status.DECEASED`,
  `patient.bed = ""`, `patient.ward = None`,
  `patient.current_admission_id = None`, `patient.updated_by = request.user`,
  and `patient.save()`.

This reuses the existing `Patient.discharge_patient()` lifecycle and ensures
`DischargeEvent` creation, `discharged_by` attribution, duration calculation,
and denormalized field cleanup stay centralized.

### D3 — Atomic closure in `SetOutpatientView`

Inside `transaction.atomic()` in `SetOutpatientView.handle_status_change()`
(`apps/patients/views.py`):

- If `current_admission := patient.get_current_admission()` is present, call
  `patient.discharge_patient(...)` with:
  - `discharge_datetime=timezone.now()`
  - `discharge_type=PatientAdmission.DischargeType.ADMINISTRATIVE`
  - `user=request.user`
  - `final_bed=patient.bed or current_admission.final_bed or
current_admission.initial_bed`
  - `discharge_diagnosis=form.cleaned_data.get("reason", "")`
- Otherwise, set `patient.status = Patient.Status.OUTPATIENT`,
  `patient.bed = ""`, `patient.ward = None`,
  `patient.current_admission_id = None`, `patient.updated_by = request.user`,
  and `patient.save()`.

### D4 — `close_orphan_admissions` management command

Create `apps/patients/management/commands/close_orphan_admissions.py`:

- **Default mode (dry-run):** Read-only scan of active admissions for
  non-deleted patients with status in `[OUTPATIENT, DECEASED]`:

  ```python
  PatientAdmission.objects.filter(
      is_active=True,
      patient__is_deleted=False,
      patient__status__in=[Patient.Status.OUTPATIENT, Patient.Status.DECEASED],
  )
  ```

  Prints summary counts by patient status and planned discharge actions without
  writing to the database.

- **Apply mode:** Requires `--apply` and `--actor <username>`. Raises
  `CommandError` if `--apply` is passed without `--actor` or if the username
  does not exist.
- **Timestamp resolution:** For each orphan admission, look up the latest
  `StatusChangeEvent` with `patient=admission.patient`,
  `new_status=patient.status`, and
  `event_datetime >= admission.admission_datetime`. If none exists, fall back
  to `max(patient.updated_at, admission.admission_datetime)`. This guarantees
  the `discharge_after_admission` check constraint is always satisfied.
- **Closure:** Run each patient inside `transaction.atomic()`, calling
  `patient.discharge_patient(...)` with `discharge_type=DEATH` for `DECEASED`
  and `ADMINISTRATIVE` for `OUTPATIENT`, `user=actor`, and a clear
  `discharge_diagnosis` noting legacy orphan remediation.
- **Safety & idempotency:** Never query or touch `INPATIENT` or `EMERGENCY`
  patients. Re-running after `--apply` finds 0 orphan admissions and performs
  no writes.

## Risks and Rollback

- **No schema migration:** Code rollback is a simple revert of the Python
  changes.
- **Explicit data mutation:** `close_orphan_admissions` never runs
  automatically during deploy or migration. Every closed row records
  `discharged_by = actor` and emits a standard `DischargeEvent` for audit.
- **Double-check before production apply:** Operator runs dry-run first in
  production (`eon`), inspects the counts (expected: ~66 `OUTPATIENT`, ~105
  `DECEASED`), then runs `--apply --actor <username>`.
