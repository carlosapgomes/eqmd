# Tasks

## 1. Vertical Implementation Slices

- [x] S1 — Update `pol-v1` contracts, schema decoder, HTTP client filters, and
      models/migration preserving `natural-v1` history
      Contract: slices/slice-001-pol-v1-contract-client-and-models.md
- [x] S2 — Implement `content_hash` revision reconciliation, `released_at`
      regrouping, lean per-category bootstrap, filtered enrichment, dry-run
      preview, and explicit cursor reset command
      Contract: slices/slice-002-pol-v1-sync-revisions-and-cutover.md
- [x] S3 — Implement hybrid `pol-v1` laboratory presentation, subtype-headed
      imaging/pathology/other cards and details, `date`-precision formatting, and
      legacy `natural-v1` regression coverage
      Contract: slices/slice-003-pol-v1-hybrid-presentation-and-ui.md
- [x] S4 — Update browser verification harness, app README, and coordinated
      deploy/rollback runbook
      Contract: slices/slice-004-pol-v1-browser-verification-and-runbook.md

## 2. Final Change Verification

- [x] Run full test gate: `./scripts/test.sh apps.labresults` and
      `./scripts/test.sh apps.patients.tests.test_record_invalidation_transactions`
- [x] Run quality gates: `./scripts/lint-changed.sh` and `markdownlint-cli2`
      on changed `.md` files
- [x] Run browser harness checks:
      `node --test scripts/tests/test_laboratory_browser_harness.mjs` and
      `node --test scripts/tests/test_laboratory_cron.mjs`

## Workflow follow-up

- Coordinate cutover deploy with `hgproxy` `pol-v1` following
  `docs/deployment/laboratory-sync.md` (pause cron, back up both databases,
  deploy and migrate both services, run `reset_lab_sync_cursors --confirm`,
  verify manual `sync_lab_results`, resume cron).
- Archive this change and sync specs only after explicit user authorization.
