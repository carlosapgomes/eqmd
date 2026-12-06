# Slice 001 — audited legacy-sanitation preparation

## Scope

Implement exactly this slice directly as authorized by the owner. Read AGENTS,
coding standards, proposal, design and spec before tests. Stop after verification.
Do not touch production, apply migrations, commit or begin S4.

## Allowed files

- apps/patients/services/record_identity/audit.py
- apps/patients/services/record_identity/legacy_integration.py (new)
- apps/patients/services/record_identity/invalidation.py
- apps/patients/admin_record_numbers.py
- apps/patients/templates/admin/patients/patientrecordnumber/confirm_correct.html
- apps/patients/tests/test_legacy_sanitation_preparation.py (new)
- docs/workflows/patient-record-identity-runbook.md
- This change's proposal/design/spec/tasks/slice artifacts.

No model, historical migration, SQL identity expression, ordinary manual-entry
validator, import command or installed browser skill changes. Ask before expansion.

## Requirements and evidence

- R1: only proven non-current Firebase references become informational. Test
  shape/provenance/current/void/invalidated boundaries and aggregate privacy.
- R2: audit remains read-only and still reports unknown formats, collisions and
  cache inconsistencies. Test command exit semantics and before/after snapshots.
- R3: explicit admin TMP mode uses the real generator, ignores posted manual TMP,
  preserves owner-only/CSRF/reason gates and existing hospital/DUP behavior.
- R4: atomic replacement/invalidation/cache/LogEntry, preserved original fields
  and clinical events, soft-deleted ownership and idempotent repetition. Test
  successful state, failed-audit rollback and authenticated browser journey.
- R5: docs explain preparation only; no production data changes or S4 advancement.

## Validation

Keep genuine focused RED before implementation, then focused GREEN immediately
following changes. Run one full suite at the final source state.

```bash
./scripts/test.sh apps.patients.tests.test_legacy_sanitation_preparation \
  apps.patients.tests.test_record_identity_audit \
  apps.patients.tests.test_record_admin_invalidation \
  apps.patients.tests.test_record_invalidation_transactions
./scripts/test.sh
```

Container Ruff on touched Python; scoped typecheck record_identity and admin
handler; makemigrations patients --check --dry-run; migrate --check; Markdown
lint changed docs and this change; OpenSpec strict; git diff --check.
Use the existing live dev server and isolated installed Chrome only, synthetic
owned fixtures, unusable passwords before privilege grants, independently retained
certificates and finally cleanup. Do not modify external old verifiers or start
another controller. Save browser and RED/GREEN/full logs outside the repository.
