# Proposal

## Why

The `hgproxy` service is replacing its legacy flowchart-based laboratory
extraction (`natural-v1`, one flat analyte per record) in-place on `/api/v1/`
with the unified `pol-v1` contract (one complete atomic exam per record
covering laboratory, imaging, pathology, and other exams). Because Option B
replaces `/api/v1/patients/{record}/laboratory-results` and
`/api/v1/patients/{record}/laboratory-changes` without a parallel `/api/v2/`
endpoint, EquipeMed must adapt before the coordinated cutover deploy.

## What Changes

- **BREAKING** Replace the `apps/labresults` `natural-v1` HTTP contract,
  DTOs, and JSON schema decoder with `pol-v1` (`identity_mode`, `source_key`,
  `solicitation_id`, `item_seq`, `category`, `modality`, `service_unit`,
  `origin`, `order_date`, `received_at`, `released_at_precision`, `analytes[]`,
  `report_text`, `diagnostic_impression`, `notes`, `reported_by`,
  `content_hash`). Add optional `category` and `modality` filters to snapshot
  requests.
- Evolve `LaboratoryRelease`, `LaboratoryResult`, and `LaboratoryResultRevision`
  to persist `pol-v1` fields while preserving all existing historical
  `natural-v1` rows untouched and keeping a single `Event.EXAM_RESULT_EVENT = 4`.
- Introduce category-aware grouping on `LaboratoryRelease`: `laboratory`
  items share a group by exact `released_at` (`group_key="lab:<utc_iso>"`),
  while `imaging`, `pathology`, and `other` materialize as one individual event
  per `external_result_id` (`group_key="item:<uuid>"`).
- Reconcile `pol-v1` revisions and conflicts using source-supplied
  `content_hash`, store `payload_snapshot` on new revisions, and allow
  `released_at` / `released_at_precision` updates in `revision + 1` (updating
  individual events in place and regrouping laboratory items without failing
  with `immutable_association_conflict`).
- Keep bootstrap lean ("from now on"): on initial import, select the newest
  eligible `laboratory` release and, if present after `admission_started_at`,
  the newest eligible exam per non-laboratory category (`imaging`, `pathology`,
  `other`), then adopt `changes_cursor` for incremental sync.
- Restrict snapshot enrichment (`fetch_omitted_group_snapshots`) to `created`
  feed items with `category == "laboratory"`, passing `category=laboratory`.
- Preserve runtime D6 safety (no silent auto-reset on `cursor_invalid`) and
  add an explicit one-shot management command
  (`reset_lab_sync_cursors --confirm`) for the coordinated cutover.
- Implement hybrid presentation for `pol-v1` laboratory releases (compact
  horizontal line + textual fallback for `analytes == []` in card/copy;
  horizontal summary + detailed per-exam breakdown and collapsible
  `report_text` in detail) and subtype-headed presentation for `imaging`,
  `pathology`, and `other` (subtype header, modality badge,
  `diagnostic_impression`, `reported_by`, collapsible `report_text`). Legacy
  `natural-v1` records remain rendered identically.
- Update test suites, browser harness fixtures/scenarios, and the coordinated
  deploy/rollback runbook (`docs/deployment/laboratory-sync.md`).

Source brief: `temp/hgproxy-pol-v1-migration-brief.md` (sanitized contract
specification from `hgproxy`).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `laboratory-results`: category-aware release grouping (`lab:` vs `item:`),
  `content_hash`-based revision updates and `released_at` refinement across
  revisions, subtype headers on `EXAM_RESULT_EVENT = 4`, `date`-precision
  display, hybrid `pol-v1` laboratory layout with textual fallback, dedicated
  imaging/pathology/other presentation (including `reported_by`), and
  preserved `natural-v1` legacy rendering.
- `laboratory-synchronization`: lean per-category initial bootstrap,
  `category=laboratory`-scoped enrichment, acceptance of `released_at` updates
  in `revision + 1` while keeping `patient` immutable, and an explicit
  one-shot `reset_lab_sync_cursors --confirm` cutover command without silent
  runtime cursor resets.

## Impact

- **Backend (`apps/labresults/`):** `contracts.py`, `services/schema.py`,
  `services/client.py`, `models/` + migration `0005_...`,
  `services/releases.py`, `services/materialization.py`,
  `services/bootstrap.py`, `services/enrichment.py`,
  `services/incremental.py`, `services/checkpoints.py`,
  `services/preview.py`, `services/presentation.py`, `views.py`, new
  management command `reset_lab_sync_cursors`.
- **Templates:** `apps/events/templates/events/partials/event_card_labresult.html`
  and `apps/labresults/templates/labresults/release_detail.html`.
- **Tests & Docs:** `apps/labresults/tests/`,
  `apps/patients/tests/test_record_invalidation_transactions.py`,
  `scripts/tests/laboratory_browser/`, `apps/labresults/README.md`, and
  `docs/deployment/laboratory-sync.md`.
- **Operations:** requires coordinated deploy with `hgproxy` `pol-v1` (pause
  cron, back up both databases, deploy both services, migrate, run explicit
  cursor reset, verify manual sync, resume cron).
- **Non-Goals:** no `/api/v2/` dual-endpoint support, no new
  `Event.event_type` values, no retroactive re-import of historical admission
  exams, no silent runtime auto-reset on `cursor_invalid`, and no local regex
  extraction of signer names from `report_text`.
