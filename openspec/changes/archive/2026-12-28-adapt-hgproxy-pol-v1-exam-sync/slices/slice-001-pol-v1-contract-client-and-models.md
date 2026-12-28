# Slice 001: `pol-v1` Contract, Client Filters, and Models

## Identity

- **Slice:** 001 — `pol-v1` contract, client filters, and models
- **Change:** `adapt-hgproxy-pol-v1-exam-sync`
- **Task:** `../tasks.md` -> S1

## Objective

Update `apps/labresults` typed contracts, JSON schema decoder, snapshot HTTP
client filters, and database models/migrations to support `pol-v1` atomic exams
while preserving existing `natural-v1` records.

## Read first

- `AGENTS.md`
- `openspec/changes/adapt-hgproxy-pol-v1-exam-sync/design.md` — Decisions 1 & 2
- `openspec/changes/adapt-hgproxy-pol-v1-exam-sync/specs/laboratory-results/spec.md`
- `apps/labresults/contracts.py`
- `apps/labresults/services/schema.py`
- `apps/labresults/services/client.py`
- `apps/labresults/models/releases.py`
- `apps/labresults/models/revisions.py`
- `apps/labresults/tests/test_models.py`
- `apps/labresults/tests/test_client.py`

## Requirements

- **R1** `contracts.py` defines frozen `RemoteAnalyte` (`section`, `name`,
  `short_name`, `value_text`, `unit`, `reference_range`, `group`, `order`) and
  updates `RemoteRevisionItem` with all `pol-v1` fields (`identity_mode`,
  `source_key`, `solicitation_id`, `item_seq`, `category`, `modality`,
  `service_unit`, `material`, `status`, `origin`, `order_date`, `received_at`,
  `released_at`, `released_at_precision`, `analytes`, `report_text`,
  `diagnostic_impression`, `notes`, `reported_by`, `content_hash`).
- **R2** `services/schema.py` validates `pol-v1` payloads strictly and raises
  `LabSchemaError` on: invalid `category` (outside `laboratory`, `imaging`,
  `pathology`, `other`); non-null `modality` outside `usg`, `ct`, `xray`,
  `mri`, `echo` or paired with `category != "imaging"`; `released_at_precision`
  outside `{"minute", "date"}`; non-ISO `order_date`; `content_hash` not
  matching 64 lowercase/hex chars; or invalid `analytes[i]` fields including
  `group` outside the closed 9-slug enum (`hemograma`, `leucograma`,
  `coagulograma`, `eletrolitos`, `funcao_renal`, `perfil_hepatico`,
  `gasometria`, `bioquimica_outros`, `outros`).
- **R3** `services/client.py` accepts optional `category` and `modality` on
  `fetch_laboratory_snapshot_page` and `iter_laboratory_snapshot_pages`,
  omits them from query params when `None`, includes them when valid, and
  raises `LabRequestContractError` without an HTTP call on invalid values.
- **R4** `models/releases.py`, `models/revisions.py`, and migration `0005_...`:
  backfill existing `LaboratoryRelease` rows with `category="laboratory"`,
  `released_at_precision="minute"`, and `group_key="lab:<utc_iso>"` _before_
  replacing `lab_release_unique_group` with
  `UniqueConstraint(["integration", "patient", "group_key"],
name="lab_release_unique_group_key")`; add `pol-v1` fields on
  `LaboratoryResult` with existing rows retaining `identity_mode="natural-v1"`;
  add nullable `content_hash` and `payload_snapshot` (`JSONField`) on
  `LaboratoryResultRevision`.
- **R5** Two individual non-laboratory releases (`imaging`, `pathology`, or
  `other`) and one `laboratory` release sharing the same `patient` and
  `released_at` persist without uniqueness collision;
  `Event.EXAM_RESULT_EVENT = 4` remains unchanged.

## Requirement -> Evidence

| Req | Primary evidence                    | Secondary       |
| --- | ----------------------------------- | --------------- |
| R1  | Unit test for `RemoteAnalyte` & DTO | Lint pass       |
| R2  | Schema tests for `LabSchemaError`   | Valid fixtures  |
| R3  | `test_client` query & error tests   | No HTTP call    |
| R4  | Migration backfill test             | `rg` constraint |
| R5  | `test_models`: lab + 2 img          | `rg` event type |

## Expected blast radius

```yaml
expected_files:
  - apps/labresults/contracts.py
  - apps/labresults/services/schema.py
  - apps/labresults/services/client.py
  - apps/labresults/models/releases.py
  - apps/labresults/models/revisions.py
  - apps/labresults/migrations/0005_*.py
  - apps/labresults/tests/helpers.py
  - apps/labresults/tests/test_models.py
  - apps/labresults/tests/test_client.py
out_of_scope:
  - apps/labresults/services/presentation.py
  - apps/labresults/templates/
  - apps/events/
```

Preserved behavior: existing `natural-v1` rows remain readable with
`identity_mode="natural-v1"`, `category="laboratory"`, and
`group_key="lab:<utc_iso>"`.

## Failing-before plan

- **Surface:** TDD (`RED -> GREEN -> REFACTOR`) via `./scripts/test.sh`
- **Target:** `apps.labresults.tests.test_models` and
  `apps.labresults.tests.test_client`
- **Expected failure:** `RemoteRevisionItem` lacks `pol-v1` fields, snapshot
  client rejects/omits `category`/`modality`, and two `imaging`
  `LaboratoryRelease` rows at the same `released_at` collide on
  `lab_release_unique_group`.

## Implementation constraints

- Backfill `group_key` on PostgreSQL before adding
  `lab_release_unique_group_key`.
- Operational rules and command wrappers follow `AGENTS.md`.

## Validation

- **Focused:** `./scripts/test.sh apps.labresults.tests.test_models
apps.labresults.tests.test_client`
- **Structural checks:**
  - `rg -n "lab_release_unique_group" apps/labresults/models/` — PASS only if
    `lab_release_unique_group_key` is present and old constraint name is gone.
  - `rg -n "EXAM_RESULT_EVENT = 4" apps/events/models.py` — PASS if unchanged.
- **Project gates:** per `AGENTS.md`.
- **Runtime / UI verification:** não aplicável

## Acceptance criteria

- [ ] Every row in `Requirement -> Evidence` has passing output attached.
- [ ] Structural checks pass as specified.
- [ ] Project gates from `AGENTS.md` pass with zero regressions on existing
      `natural-v1` records.
- [ ] Worker ends strictly in `READY_FOR_REVIEW` or `BLOCKED_NEEDS_DECISION`
      (do not edit `tasks.md` or commit).

## Escalation conditions

Stop and return `BLOCKED_NEEDS_DECISION` if the `pol-v1` schema brief
contradicts existing `hgproxy` fixtures, requires altering `Event.event_type`,
or forces a destructive change to existing `natural-v1` rows.
