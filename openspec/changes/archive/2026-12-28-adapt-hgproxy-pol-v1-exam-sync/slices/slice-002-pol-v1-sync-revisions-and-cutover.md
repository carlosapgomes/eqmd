# Slice 002: `pol-v1` Sync, Revisions, Regrouping, and Cutover Command

## Identity

- **Slice:** 002 — `pol-v1` sync, revisions, regrouping, and cutover command
- **Change:** `adapt-hgproxy-pol-v1-exam-sync`
- **Task:** `../tasks.md` -> S2

## Objective

Adapt materialization, `content_hash` revision reconciliation, `released_at`
regrouping, lean per-category bootstrap, `category=laboratory`-scoped
enrichment, dry-run preview, and add the explicit
`reset_lab_sync_cursors --confirm` cutover command.

## Read first

- `AGENTS.md`
- `openspec/changes/adapt-hgproxy-pol-v1-exam-sync/design.md` — Decisions
  3, 4 & 5
- `openspec/changes/adapt-hgproxy-pol-v1-exam-sync/specs/laboratory-synchronization/spec.md`
- `apps/labresults/services/releases.py`
- `apps/labresults/services/materialization.py`
- `apps/labresults/services/bootstrap.py`
- `apps/labresults/services/enrichment.py`
- `apps/labresults/services/incremental.py`
- `apps/labresults/services/checkpoints.py`
- `apps/labresults/services/preview.py`
- `apps/labresults/tests/test_bootstrap.py`
- `apps/labresults/tests/test_incremental.py`
- `apps/labresults/tests/test_revision_history.py`
- `apps/patients/tests/test_record_invalidation_transactions.py`

## Requirements

- **R1** `services/releases.py` and `services/materialization.py` reconcile
  `pol-v1` revisions via `content_hash`: same `(id, revision)` with different
  `content_hash` raises `LabRevisionConflictError("revision_payload_conflict")`;
  same `content_hash` is `unchanged` (no update timestamp bump);
  `revision + 1` with different `content_hash` creates a revision row carrying
  `content_hash` and `payload_snapshot` and updates the existing card.
- **R2** `check_immutable_association` enforces `patient` immutability only.
  When `pol-v1` `revision + 1` changes `released_at` or
  `released_at_precision`: individual exams (`imaging`, `pathology`, `other`)
  update `release.released_at`, `release.released_at_precision`,
  `event.event_datetime`, and `last_content_update_at` in place; `laboratory`
  items update the source release in place when it has only that item and the
  target `group_key` does not exist, or move to the target release and
  soft-delete the emptied source `LaboratoryReleaseEvent` when the target
  already exists.
- **R3** `services/bootstrap.py` selects lean per-category baseline strictly
  after `admission_started_at`: all items of the single newest `released_at`
  for `category == "laboratory"`, plus the single newest exam per non-lab
  category (`imaging`, `pathology`, `other`) with deterministic tie-breaking,
  committing all selected groups and `changes_cursor` atomically.
- **R4** `services/enrichment.py` triggers snapshot enrichment ONLY for
  `created` feed items with `category == "laboratory"`, passing
  `category="laboratory"` to `/laboratory-results` and checking local existence
  by `group_key`. `imaging`, `pathology`, and `other` trigger zero extra HTTP
  requests.
- **R5** `services/preview.py` tracks ephemeral releases by `group_key`,
  mirrors write-mode revision/regrouping outcomes, and performs zero DB writes,
  actor creation, or cache invalidations.
- **R6** `reset_lab_sync_cursors` fails without `--confirm` leaving DB
  unchanged; with `--confirm` (and optional `--patient UUID`) it resets
  `LaboratorySyncState` to `phase=bootstrap`, `changes_cursor=None`,
  `generation += 1`, `last_attempt_status="cutover_reset"` without deleting any
  clinical rows. Runtime HTTP `400 invalid_cursor` continues failing with
  `cursor_invalid` and zero auto-reset.

## Requirement -> Evidence

| Req | Primary evidence                  | Secondary        |
| --- | --------------------------------- | ---------------- |
| R1  | `test_revision_history` (rev+1)   | Update timestamp |
| R2  | `test_incremental` (refine, move) | No empty events  |
| R3  | `test_bootstrap` (lab + img)      | Multi-page lab   |
| R4  | `test_incremental`: 0 img calls   | `category=lab`   |
| R5  | `test_command` `--dry-run` parity | Cache untouched  |
| R6  | `test_command` reset flags        | `cursor_invalid` |

## Expected blast radius

```yaml
expected_files:
  - apps/labresults/services/releases.py
  - apps/labresults/services/materialization.py
  - apps/labresults/services/bootstrap.py
  - apps/labresults/services/enrichment.py
  - apps/labresults/services/incremental.py
  - apps/labresults/services/checkpoints.py
  - apps/labresults/services/preview.py
  - apps/labresults/management/commands/reset_lab_sync_cursors.py
  - apps/labresults/tests/test_bootstrap.py
  - apps/labresults/tests/test_incremental.py
  - apps/labresults/tests/test_revision_history.py
  - apps/labresults/tests/test_command.py
  - apps/labresults/tests/test_concurrency.py
  - apps/patients/tests/test_record_invalidation_transactions.py
out_of_scope:
  - apps/labresults/services/presentation.py
  - apps/labresults/templates/
```

Preserved behavior: `natural-v1` revision comparison `(name, value,
published_at)`, `cursor_invalid` non-auto-reset D6 policy, and advisory-lock
concurrency semantics remain intact.

## Failing-before plan

- **Surface:** TDD (`RED -> GREEN -> REFACTOR`) via `./scripts/test.sh`
- **Target:** `apps.labresults.tests.test_bootstrap`, `test_incremental`,
  `test_revision_history`, `test_command`
- **Expected failure:** `bootstrap` drops `imaging` when a newer `laboratory`
  release exists, `enrichment` queries `/laboratory-results` for `imaging`,
  `released_at` change in `revision + 1` raises
  `immutable_association_conflict`, and `reset_lab_sync_cursors` is missing.

## Implementation constraints

- Reuse shared `compute_group_key` and `decide_existing_revision` helpers
  across write and preview paths.
- Acquire `IntegrationAdvisoryLock` in `reset_lab_sync_cursors` when run
  without `--patient`.
- Operational rules and command wrappers follow `AGENTS.md`.

## Validation

- **Focused:** `./scripts/test.sh apps.labresults.tests.test_bootstrap
apps.labresults.tests.test_incremental
apps.labresults.tests.test_revision_history
apps.labresults.tests.test_command apps.labresults.tests.test_concurrency
apps.patients.tests.test_record_invalidation_transactions`
- **Project gates:** per `AGENTS.md`.
- **Runtime / UI verification:** não aplicável

## Acceptance criteria

- [ ] Every row in `Requirement -> Evidence` has passing output attached.
- [ ] Project gates from `AGENTS.md` pass with zero regressions on existing
      `natural-v1` sync tests.
- [ ] Worker ends strictly in `READY_FOR_REVIEW` or `BLOCKED_NEEDS_DECISION`
      (do not edit `tasks.md` or commit).

## Escalation conditions

Stop and return `BLOCKED_NEEDS_DECISION` if regrouping a laboratory item hits
an unexpected audit/soft-delete constraint on `LaboratoryReleaseEvent` or
`django-simple-history`.
