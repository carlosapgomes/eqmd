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
- proven historical Firebase references as informational integration inventory;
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

## S2: classified transitions and numeric entry

- New assignments carry one `change_kind`: `initial` (definitive or
  server-generated `TMP-`), `temporary_regularization` (previous current
  was `TMP-`), or `hospital_update`. Existing rows are
  `legacy_unknown`; no cause is inferred. `error_correction` is not
  available in ordinary flows and cannot be set through the generic
  admin or a normal record-change form.
- New manual hospital numbers accept only 3..50 ASCII digits with at
  least one nonzero digit. Slash, letters, internal separators,
  Unicode digits, and all-zero values are rejected server-side on
  creation, normal change, quick change/regularization, and the
  managed update service. `TMP-` keeps its specific reserved-prefix
  message, checked before the generic digits-only message. The help
  text is: "Informe somente os números do prontuário, incluindo o
  último dígito. Não use a barra exibida pelo sistema do hospital.
  Ex.: 1234567/8 → 12345678." Editing metadata of a persisted legacy
  assignment does not force its number to be reformatted.
- Conflict checks and the exact record-number lookup use the S1
  identity (legacy separators and leading zeros do not distinguish
  hospital numbers; historical and soft-deleted rows still reserve).
  The lookup accepts a slash in the path, returns 200 `found=false`
  with no owner, 200 for one owner (preferring the current row when
  that patient has several equivalent rows), and 409
  `found=false` with `error=record_collision` and no patient list
  when several valid owners remain. A `::voided::` marker never
  resolves.
- The generic Django admin cannot add a `PatientRecordNumber` for
  anyone, and its edit form freezes patient, number, current flag,
  previous number, classification, and actor fields. A persisted
  historical row cannot be reactivated via the signal without
  deactivating the real current row.
- Trusted `DUP-` consolidation destinations and server-generated
  `TMP-` values remain available through their controlled doors;
  manual alphanumeric entry is not a bypass. Plans authored against
  old canonical keys are refused as stale.

## S3: audited admin invalidation and correction

- Only an authenticated, active superuser can confirm either admin
  operation (historical invalidation without a replacement, or current
  correction with an atomic replacement). Ordinary staff permissions
  never suffice; confirmation requires CSRF and a server-side reason
  that is nonempty after D2 trimming. The generic admin add stays
  closed, identity/classification/actor/invalidation fields are
  read-only, and an invalidated row is fully read-only in ordinary
  admin and clinical edit paths (HTTP 403, no edit link).
- Invalidated rows preserve the original value, patient, and reason;
  they carry coherent `invalidated_at`/`invalidated_by` (PROTECT)/
  `invalidation_reason`, are never current, and no longer reserve the
  number (partial textual reservation under the same constraint name).
  S4 later replaces that textual reservation with the canonical
  identity while keeping the same constraint name.
  Current correction creates the replacement (`error_correction`,
  D4 hospital digits or a server-generated `DUP-` destination chosen
  explicitly by the owner) and invalidates the old row in the same
  transaction as its admin `LogEntry`; audit failure rolls back.
  Repetition preserves the first decision; other claims are untouched
  and remain for separate owner review.
- Reservation, discovery, lookup, audit, and sync ignore only
  explicitly invalidated rows; legitimate history and soft-deleted
  owners still reserve. The sync resolves an actual valid current
  assignment (never a cache fallback). Dry-run/preview makes no
  durable changes. Invalidated rows appear as historical inventory
  (badge "Atribuição invalidada por erro"), not actionable findings,
  and their original events are preserved.
- The S3 migration (`patients.0007_*`) installs a reverse guard as its
  last forward operation: rollback first refuses while any
  `invalidated_at` is recorded, before any schema removal.

## Preparation: historical integration references and generated TMP correction

Historical Firebase push keys are not hospital numbers. The audit treats them
as informational only when all three conditions hold: non-current assignment,
key shape `-[A-Za-z0-9_-]{19}` after the explicit D2 external trim, and exact
import reason `Firebase key (old registration number)` or
`Importação inicial - chave do sistema antigo`. Their original values and
legacy namespace reservation remain intact. Current keys, missing provenance,
malformed keys and unrelated legacy formats still require review. Collisions
and cache inconsistencies remain actionable independently of this inventory.
No Firebase connection, reimport, deletion or automatic invalidation occurs.

The active-superuser current-correction confirmation also offers an explicit
server-generated `TMP-` destination when the definitive hospital number is not
known. It ignores manually posted internal codes, requires a reason and CSRF,
and uses the same atomic replacement/invalidation/cache/admin-audit transaction.
The old raw value and clinical events are retained. Soft-deleted owners are not
restored. Normal manual TMP entry stays forbidden; no leading-zero heuristic
selects records for conversion. Existing hospital/DUP destinations remain valid.

These tools prepare later owner-reviewed sanitation. Deployment and every real
correction require separate approval; this preparation neither cleans production
nor satisfies the S4 operational gate by itself.

## S1-S3 operational release (first main release, no S4)

The first operational release is a tagged `v*` cut of `main`
containing S1-S3 only, without the S4 migration. On eon, deploy with
the current `deploy/eon/upgrade.sh` runbook (backup first, gated
additive migrations, ingestion and cron remain off). There is no
rollout in this implementation slice and no operational command in
this document was executed here.

Owner procedure after that release:

1. Run the read-only audit; review findings privately.
2. Correct only assignments proven wrong, individually, in the admin
   (historical invalidation or current correction as above).
3. Re-run the audit and require no actionable findings before
   relying on the S3 state. Orphan/divergent caches and unknown
   formats require a separate owner decision; the auditor never
   repairs them.
4. S4 (canonical functional uniqueness) stays outside `main` and
   outside this release until the owner confirms the S3 release is
   deployed, sanitation is complete, and separately authorizes S4.
   Only then is a second release with the S4 migration gate
   published.

## S4: canonical reservation activation (second release, gated)

Distinguish the releases: the deployed S1-S3 intermediate release is
`0.13.1` at revision `6763218`, containing `patients.0007` and the
textual partial reservation. The supplemental preparation is part of
that deployed baseline, not S4. S4 is a later tagged release of `main`
with `patients.0008`; do not include it in the S3 image and do not ship
an image containing S4 without applying its final migration in the
same release.

S4 does not sanitize, reformat, merge, or revalidate any record. The
read-only audit remains the source of findings and the owner remains
the decision-maker. Run the audit and complete every required
administrative correction first; do not use an S4 preflight failure as
a substitute for reviewing the audit privately.

### Activation checklist (owner, maintenance window)

1. Confirm the owner gate: S3 deployed, audit with no actionable
   findings reviewed privately, and explicit authorization for S4.
2. Take and verify a fresh backup using the eon upgrade procedure.
   Record its hashes and location outside the repository; never use a
   restored clinical copy as a test fixture.
3. Drain writers: stop application/cron writers that can create or
   change record assignments and keep laboratory ingestion and cron
   off. The migration itself locks both tables, but draining avoids an
   external writer holding an incompatible lock order and causing the
   finite lock timeout to abort the release.
4. Obtain explicit approval for the gated migration step, then use the
   current `deploy/eon/upgrade.sh` with its digest pin, mandatory
   backup, `migrate --plan` review, and gated migrate. Do not edit
   deploy files on the server, skip the final migration, or use
   `--fake`.
5. The S4 migration acquires `ACCESS EXCLUSIVE` on `patients_patient`
   then `patients_patientrecordnumber`, before any preflight query,
   with a finite `lock_timeout`; preflight and the index swap are one
   atomic transaction. A timeout, deadlock, canonical collision, or
   cache inconsistency aborts the whole migration without partial
   schema changes.
6. After migrate, confirm `patients.0008` is applied, the installed
   `unique_patient_record_number_lifetime` index is the canonical
   partial expression over non-invalidated rows, and the aggregate
   audit is clean. Validate login and the strict health gate.
7. Only then resume writers. Collection remains a separate decision;
   nothing in S4 activates ingestion, cron, or laboratory writes.

### Rollback and invalidations

Prefer an application rollback compatible with the new schema; do not
reverse data decisions. If the schema must return to S3, reverse S4
removes the canonical partial index and reinstates the S3 textual
partial constraint in one atomic Django schema operation. The 0008
reverse function is `migrations.RunPython.noop`: it does not execute
the forward activation preflight, the explicit D7 lock-acquisition
routine, or its five-second `lock_timeout`. Django's schema DDL still
takes the locks it requires, so plan the rollback as a separately
approved, writer-drained procedure instead of assuming the forward
preflight ran. The S3 reverse guard still refuses any reversal that
would remove recorded invalidation metadata. Preserve every
invalidation and its original number; never revalidate rows, delete
metadata, or reintroduce unconditional reservation. If a number was
legitimately reassigned after an invalidation, unconditional
reservation can fail, so the partial form is the compatible fallback.

Restoring a database backup is a separate owner-approved procedure,
never an automatic upgrade step. Backup, migrate, and rollback
execution each require explicit approval. No command in this runbook
was executed by the implementation slice, and no test result is
presented as evidence of real sanitation.

## Follow-up

Findings require the owner's explicit decisions through a separate,
approved procedure. Re-run the audit after any authorized correction
and require a clean result before relying on canonical uniqueness.
Historical void markers are counted separately from invalidations.
