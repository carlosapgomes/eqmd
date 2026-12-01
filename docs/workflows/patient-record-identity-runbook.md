# Patient Record Identity Audit Runbook

## Purpose

`audit_patient_record_numbers` compares retained patient record-number
assignments and non-empty current caches against the shared identity
rules (ADR-0007, design D2/D3/D6). It is strictly read-only: it never
rewrites a stored number, invalidates an assignment, repairs a cache,
creates users, events, or files, or calls the hospital API. Findings are
for the owner's decisions, not automatic corrections.

## Before running

- Run only against a database you are authorized to inspect, such as the
  isolated test database. Never run it against production or a restored
  clinical copy as a substitute for a synthetic-fixture test.
- Keep the output on a private operator console. The default output is
  aggregate-only; detail flags may expose record values, identifiers,
  and, with `--show-patients`, names. Never copy detail output into the
  repository or a shared report.
- Do not run the operational examples in this runbook during
  implementation or review; they are documented for the authorized
  operator only.

## Running the audit

From inside the `eqmd_dev` container:

```bash
docker exec eqmd_dev python manage.py audit_patient_record_numbers
```

Aggregate output reports, without names, record numbers, identifiers,
CPF, or CNS:

- assignments audited;
- canonical collision groups, split between different owners and the
  same patient, with the number of involved rows;
- all-zero legacy numbers and unexpected legacy formats;
- non-empty current caches with a missing, divergent, or multiple
  current assignment;
- legacy separator rows as informational inventory only;
- separate counts for temporary (`TMP-`), duplicate (`DUP-`), voided,
  invalidated, hospital, and legacy rows.

Exit status is `1` when actionable findings exist (collisions,
unexpected formats, all-zero legacy numbers, or cache inconsistencies)
and `0` when the audit is clean. Legacy separators or leading zeros
alone do not fail the audit. An operational failure is reported as a
command error, distinct from a completed audit with findings.

## Private detail

```bash
docker exec eqmd_dev python manage.py audit_patient_record_numbers --show-records
```

`--show-records` adds the affected record values and assignment and
patient identifiers for private review. Names never appear with this
flag alone, and CPF, CNS, and clinical exam values never appear.

```bash
docker exec eqmd_dev python manage.py audit_patient_record_numbers --show-patients
```

`--show-patients` is the private operator option: it implies record
detail and adds patient names. Use it only on a private console and
only when the collision requires clinical context.

## Synthetic examples

The examples below use synthetic test fixtures only; they are the
cases covered by `test_record_identity_audit`.

- Two patients holding `0012345/6` and `123456` form one different-owner
  collision group (same hospital identity, `hospital:123456`) and the
  command exits `1`.
- Two equivalent rows for one patient are reported as a same-patient
  group, distinguished from a different-owner collision; both remain
  actionable for final uniqueness.
- A soft-deleted owner's claim is still audited and still reserves its
  identity.
- A non-empty cache with no current assignment is a missing-current
  inconsistency; a cache whose current assignment has a different
  identity is divergent. A matching cache, even with a legacy slash,
  is consistent.
- A single `123/456` row with a matching cache is informational only:
  the separator inventory counts it and the command exits `0`.
- A non-invalidated `0000` row is an actionable all-zero finding. The
  raw value is preserved and nothing is invalidated automatically.
- `TMP-`, `DUP-`, and `::voided::` rows are counted in their own
  namespaces; digits inside them are never treated as hospital numbers.

## What the audit does not do

- It does not choose a patient as the rightful owner.
- It does not rewrite, delete, or invalidate any assignment.
- It does not repair an orphan or divergent cache.
- It does not create a correction plan, execution file, or deploy gate.
- It does not prove that a future uniqueness constraint or correction
  workflow already exists.

## Follow-up

Findings require the owner's explicit decisions through a separate,
approved procedure. Re-run the audit after any authorized correction
and require a clean result before relying on canonical uniqueness.
In S1 there are no invalidation columns yet, so the invalidated count
is always zero; historical void markers are counted separately.
