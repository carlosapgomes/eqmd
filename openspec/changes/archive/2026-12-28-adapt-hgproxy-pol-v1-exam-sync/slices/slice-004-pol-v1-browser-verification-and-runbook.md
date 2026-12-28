# Slice 004: Browser Verification Harness and Coordinated Deploy Runbook

## Identity

- **Slice:** 004 — Browser verification harness and coordinated deploy runbook
- **Change:** `adapt-hgproxy-pol-v1-exam-sync`
- **Task:** `../tasks.md` -> S4

## Objective

Update browser verification fixtures/scenarios and operational documentation
(`apps/labresults/README.md`, `docs/deployment/laboratory-sync.md`) to cover
`pol-v1` hybrid laboratory, bioimaging, `date`-precision, revision updates, and
the coordinated Option B cutover checklist.

## Read first

- `AGENTS.md`
- `openspec/changes/adapt-hgproxy-pol-v1-exam-sync/design.md` — Risks /
  Trade-offs
- `apps/labresults/README.md`
- `docs/deployment/laboratory-sync.md`
- `apps/labresults/tests/browser_fixture.py`
- `apps/labresults/tests/browser_horizontal_fixture.py`
- `scripts/tests/laboratory_browser/scenarios.mjs`

## Requirements

- **R1** Browser harness fixtures and scenarios construct valid `pol-v1`
  payloads (`source_key`, `content_hash`, `category`, `analytes[]`) covering a
  hybrid laboratory release (structured + `report_text` fallback), an `imaging`
  exam (`modality`, `diagnostic_impression`, `reported_by`, collapsible
  `report_text`), and a `revision + 1` update.
- **R2** Node harness tests (`test_laboratory_browser_harness.mjs` and
  `test_laboratory_cron.mjs`) pass without regressions.
- **R3** `docs/deployment/laboratory-sync.md` documents the Option B
  coordinated cutover checklist (pause cron, back up both DBs, deploy/migrate
  `hgproxy`, deploy/migrate `eqmd`, run `reset_lab_sync_cursors --confirm`, run
  manual `sync_lab_results`, resume cron) and asymmetric rollback notes.
- **R4** `apps/labresults/README.md` documents the `pol-v1` architecture,
  hybrid presentation, and `reset_lab_sync_cursors` command.

## Requirement -> Evidence

| Req | Primary evidence                                 | Secondary        |
| --- | ------------------------------------------------ | ---------------- |
| R1  | Updated `browser_*_fixture.py` + `scenarios.mjs` | Browser run      |
| R2  | `node --test` output for both `.mjs` suites      | Zero failures    |
| R3  | `rg` cutover steps in `laboratory-sync.md`       | `markdownlint` 0 |
| R4  | `rg` `pol-v1` & reset command in app README      | `markdownlint` 0 |

## Expected blast radius

```yaml
expected_files:
  - apps/labresults/tests/browser_fixture.py
  - apps/labresults/tests/browser_grouping_fixture.py
  - apps/labresults/tests/browser_horizontal_fixture.py
  - scripts/tests/laboratory_browser/
  - scripts/tests/test_laboratory_browser_harness.mjs
  - apps/labresults/README.md
  - docs/deployment/laboratory-sync.md
out_of_scope:
  - apps/labresults/models/
  - apps/labresults/services/
  - apps/labresults/templates/
```

Preserved behavior: suspended 3-hour cron example and sanitized logging
guarantees remain unchanged.

## Failing-before plan

- **Surface:** CLI / browser harness tests
- **Target:** `node --test scripts/tests/test_laboratory_browser_harness.mjs`
  and `apps/labresults/tests/browser_fixture.py`
- **Expected failure:** fixtures construct removed `natural-v1` payloads
  (`value_text` at top level, missing `content_hash`/`source_key`) and runbook
  lacks `reset_lab_sync_cursors --confirm` cutover instructions.

## Implementation constraints

- Operational rules (including `markdownlint-cli2` for changed `.md` files)
  follow `AGENTS.md`.
- Keep all synthetic fixtures free of real patient data.

## Validation

- **Focused:** `node --test scripts/tests/test_laboratory_browser_harness.mjs
&& node --test scripts/tests/test_laboratory_cron.mjs`
- **Structural checks:**
  - `rg -n "reset_lab_sync_cursors --confirm"
docs/deployment/laboratory-sync.md` — PASS only if present.
  - `rg -n "pol-v1" apps/labresults/README.md` — PASS only if present.
- **Project gates:** per `AGENTS.md`.
- **Runtime / UI verification:** run `scripts/tests/laboratory_browser.mjs` if
  Chrome runtime is available in the environment.

## Acceptance criteria

- [ ] Every row in `Requirement -> Evidence` has passing output attached.
- [ ] Structural checks pass and `markdownlint-cli2` reports zero errors on
      modified `.md` files.
- [ ] Project gates from `AGENTS.md` pass cleanly.
- [ ] Worker ends strictly in `READY_FOR_REVIEW` or `BLOCKED_NEEDS_DECISION`
      (do not edit `tasks.md` or commit).

## Escalation conditions

Stop and return `BLOCKED_NEEDS_DECISION` if the browser environment lacks
Chrome or requires host-level configuration outside repository scope.
