# Design

## Context

`hgproxy` replaces `natural-v1` (one flat analyte per record) in-place on
`/api/v1/patients/{record}/laboratory-results` and
`/api/v1/patients/{record}/laboratory-changes` with `pol-v1` (one complete
atomic exam per record covering `laboratory`, `imaging`, `pathology`, and
`other`). There is no parallel `/api/v2/` endpoint (Option B), so both services
require a coordinated deploy.

Existing EquipeMed code is already cleanly isolated inside `apps/labresults/`
with only three light cross-app touchpoints (`apps/events/views.py`,
`apps/events/admin.py`, and `apps/core/permissions/utils.py`). Historical
`natural-v1` rows must stay readable in production.

## Goals / Non-Goals

**Goals:**

- Consume the full `pol-v1` contract cleanly without local heuristics for
  signer names, unit deduplication, or canonical payload hashing.
- Preserve a single `Event.EXAM_RESULT_EVENT = 4` type while preventing
  timestamp collisions across categories and individual non-laboratory exams.
- Preserve all historical `natural-v1` records and their existing rendering.
- Keep initial bootstrap lean ("from now on") without one category eclipsing
  another.
- Support `content_hash`-based revision reconciliation and safe `released_at`
  refinement in `revision + 1`.
- Deliver the hybrid presentation for `pol-v1` laboratory releases and
  subtype-headed presentation for `imaging`, `pathology`, and `other`.
- Keep D6 runtime `cursor_invalid` safety via an explicit one-shot reset
  command for cutover.

**Non-Goals:**

- Parallel `/api/v2/` client support.
- New `Event.event_type` values for imaging/pathology.
- Retroactive re-import of full admission history.
- Automatic silent cursor reset in runtime on `cursor_invalid`.
- Local regex extraction of `reported_by` from `report_text`.

## Decisions

### 1. Data Model Evolution (preserving `natural-v1` history)

- **`LaboratoryRelease`** (`apps/labresults/models/releases.py`):
  - Add `category` (`CharField(max_length=32, default="laboratory")`) with
    choices `laboratory`, `imaging`, `pathology`, `other`.
  - Add `released_at_precision` (`CharField(max_length=16, default="minute")`).
  - Add `group_key` (`CharField(max_length=128)`), populated for existing rows
    via migration using `f"lab:{released_at.astimezone(UTC).isoformat()}"`.
  - Replace `UniqueConstraint(["integration", "patient", "released_at"])` with
    `UniqueConstraint(["integration", "patient", "group_key"], name="lab_release_unique_group_key")`.
  - Helper `compute_group_key(category, released_at, external_result_id)`:
    - `"laboratory"` → `f"lab:{released_at.astimezone(UTC).isoformat()}"`
    - `"imaging" | "pathology" | "other"` → `f"item:{external_result_id}"`
  - Keep `LaboratoryReleaseEvent` as `Event.EXAM_RESULT_EVENT = 4`.

- **`LaboratoryResult`** (`apps/labresults/models/releases.py`):
  - Add `identity_mode` (`CharField(max_length=32, default="natural-v1")` so
    all pre-existing rows are automatically labeled `"natural-v1"`).
  - Add nullable/defaulted `pol-v1` fields: `category` (default
    `"laboratory"`), `modality`, `source_key`, `solicitation_id`, `item_seq`,
    `service_unit`, `material`, `status`, `origin`, `order_date`,
    `received_at`, `released_at_precision` (default `"minute"`), `analytes`
    (`JSONField(default=list)`), `report_text` (default `""`),
    `diagnostic_impression`, `notes`, `reported_by`, `content_hash`.
  - Retain `current_name` (`= exam_name`), `current_value` (defensive summary
    for admin/fallback), and legacy `exam_group*`/`exam_short_name` columns for
    `natural-v1` readability.

- **`LaboratoryResultRevision`** (`apps/labresults/models/revisions.py`):
  - Add `content_hash` (`CharField(max_length=64, null=True, blank=True)`).
  - Add `payload_snapshot` (`JSONField(null=True, blank=True)`) storing the
    immutable clinical snapshot for `pol-v1` revisions.

_Alternative considered:_ separate `Event.IMAGING_RESULT_EVENT` and model.
Rejected because the user prefers a single `EXAM_RESULT_EVENT = 4` with a
subtype header at the top of the card/detail/copy, avoiding changes across
event filters, permissions, and admin.

### 2. `pol-v1` Contracts, Schema Decoder, and HTTP Client

- Update `RemoteRevisionItem` in `apps/labresults/contracts.py` to represent
  `pol-v1` fields (`identity_mode`, `source_key`, `solicitation_id`,
  `item_seq`, `category`, `modality`, `service_unit`, `material`, `status`,
  `origin`, `order_date`, `received_at`, `released_at`,
  `released_at_precision`, `analytes: tuple[RemoteAnalyte, ...]`,
  `report_text`, `diagnostic_impression`, `notes`, `reported_by`,
  `content_hash`).
- Add `RemoteAnalyte` frozen dataclass (`section`, `name`, `short_name`,
  `value_text`, `unit`, `reference_range`, `group`, `order`).
- Validate `category` against `{"laboratory", "imaging", "pathology", "other"}`,
  `modality` against `{None, "usg", "ct", "xray", "mri", "echo"}`,
  `released_at_precision` against `{"minute", "date"}`, `order_date` as ISO
  date, and `content_hash` as 64-char hex string in `services/schema.py`.
- Add optional `category` and `modality` query parameters to
  `HgproxyLaboratoryClient.fetch_laboratory_snapshot_page` and
  `iter_laboratory_snapshot_pages` in `services/client.py`.

### 3. Revision Reconciliation and `released_at` Regrouping

- `decide_existing_revision` in `services/releases.py`:
  - For `pol-v1` items (`content_hash` present): compare `same_rev.content_hash`
    against `item.content_hash` for `revision_payload_conflict` detection; for
    `revision > max_revision`, mark `"updated"` when `content_hash` differs
    from the latest stored revision (or `"unchanged"` otherwise).
  - For `natural-v1` items (no `content_hash`): retain the existing
    `(name, value, published_at)` comparison.
- `check_immutable_association`: enforce `actual_patient_id ==
expected_patient_id` only. Remove the hard error on `released_at` mismatch
  for `pol-v1` items.
- When `revision + 1` changes `released_at` (or `released_at_precision`):
  - **Individual (`imaging`/`pathology`/`other`):** update
    `release.released_at`, `release.released_at_precision`,
    `event.event_datetime`, and `release.last_content_update_at` in place.
  - **Laboratory (`laboratory`):** compute `target_group_key`.
    - If source release has only this item and target release does not exist:
      update source release `group_key`, `released_at`,
      `released_at_precision`, and `event.event_datetime` in place.
    - Otherwise: get-or-create target release, move
      `result.release = target_release`, mark target release updated, and if
      source release now has zero results, soft-delete its
      `LaboratoryReleaseEvent` (keeping DB rows intact for audit).
- Keep `services/preview.py` aligned by keying its ephemeral release store on
  `group_key` instead of bare `released_at`.

### 4. Lean Per-Category Bootstrap and Filtered Enrichment

- **`services/bootstrap.py`:** replace single `_MaxGroupAccumulator` with a
  per-category accumulator:
  - For `category == "laboratory"`: retain all items sharing the single newest
    `released_at > admission_started_at`.
  - For each of `"imaging"`, `"pathology"`, `"other"`: retain the single newest
    exam with `released_at > admission_started_at` (tie-break deterministically
    by `source_key`, `id`).
  - Commit all selected release groups and adopt `changes_cursor` atomically.
- **`services/enrichment.py`:** trigger `fetch_omitted_group_snapshots` only
  for `created` feed items with `category == "laboratory"`, passing
  `category="laboratory"` to `/laboratory-results` and checking local
  existence by `group_key="lab:<utc_iso>"`. Non-laboratory exams arrive
  complete in the feed and never trigger enrichment.

### 5. Explicit Cutover Cursor Reset

- Keep `cursor_invalid` as a non-auto-resetting error in runtime (D6).
- Add management command `apps/labresults/management/commands/reset_lab_sync_cursors.py`:
  - Supports `--confirm` (required; refuses to mutate without it) and optional
    `--patient UUID`.
  - Inside a transaction (and under advisory lock when running globally), sets
    `phase=BOOTSTRAP`, `changes_cursor=None`, increments `generation`, and
    records `last_attempt_status="cutover_reset"` without touching any clinical
    rows (`LaboratoryRelease*`, `LaboratoryResult*`).

### 6. Three-Mode Hybrid Presentation

In `apps/labresults/services/presentation.py`:

- Closed clinical order map for `pol-v1` `analytes[i].group`:
  `hemograma` (10) → `leucograma` (20) → `coagulograma` (30) → `eletrolitos`
  (40) → `funcao_renal` (50) → `perfil_hepatico` (60) → `gasometria` (70) →
  `bioquimica_outros` (80) → `outros` (999), then `(analyte.order,
analyte.name)`.
- Subtype headers:
  - `laboratory` → `"Laboratório"` (detail title `"Resultados Laboratoriais"`)
  - `imaging` → `"Bioimagem — <MODALITY>"` (fallback `"Bioimagem"` if null)
  - `pathology` → `"Anatomia Patológica"`
  - `other` → `"Outros"` (detail title `"Resultados de Exame"`)
- Date formatting helper respects `released_at_precision == "date"` (outputs
  `DD/MM/YYYY` with no `00:00`).
- Dispatch per release:
  1. **Legacy `natural-v1`:** unchanged existing rendering/copy behavior.
  2. **`pol-v1` `laboratory` (hybrid):**
     - Horizontal line from all `analytes[]` across structured exams using
       `short_name` and `value_text` (appending `unit` separated by a space
       only when `unit` is non-null, trusting the `hgproxy` non-duplication
       invariant).
     - Textual fallback blocks (`report_text` escaped and preformatted) for any
       exam with `analytes == []`, plus `notes` when present.
     - Card and copy text share the same renderer (collapse threshold 110 chars
       for the horizontal line; visible from `992px` upward via CSS).
     - Detail view renders horizontal summary at top + per-exam breakdown
       (`exam_name`, `received_at`, `solicitation_id`, `service_unit`,
       `reported_by`, analytes with `unit` and `reference_range`, `notes`,
       collapsible `report_text`) + collapsible revision history.
  3. **`pol-v1` `imaging` / `pathology` / `other`:**
     - Card shows subtype header, modality badge (imaging), `exam_name`,
       `reported_by` (when non-null), highlighted `diagnostic_impression` (when
       non-null), `notes` (when non-null), and collapsible full `report_text`.
     - Detail shows the same fields with metadata and collapsible revision
       history.

Templates `event_card_labresult.html` and `release_detail.html` use Bootstrap
5.3 Collapse only (no custom JS).

## Risks / Trade-offs

- **Coordinated deploy (Option B):** no dual `/api/v2/` window. Mitigation:
  follow the cutover checklist in `docs/deployment/laboratory-sync.md` (pause
  cron, back up both DBs, deploy `hgproxy` + migrate, deploy `eqmd` + migrate,
  run `reset_lab_sync_cursors --confirm`, run manual `sync_lab_results`, verify
  zero schema/cursor errors, re-enable cron).
- **Asymmetric rollback:** rolling back `eqmd` alone after `pol-v1` rows are
  written breaks rendering of new rows. Mitigation: mandatory pre-deploy DB
  backups and forward-fix preference.
- **Mixed-precision `date` grouping in laboratory:** multiple lab exams falling
  back to `order_date` share the same date-precision timestamp. Accepted as
  clinical fallback; `released_at_precision="date"` avoids showing misleading
  `00:00`, and `revision + 1` refinement moves exams when minute precision
  becomes available.
- **File size growth:** keep presentation helpers cleanly decomposed so
  `services/presentation.py` and `services/releases.py` remain readable.
