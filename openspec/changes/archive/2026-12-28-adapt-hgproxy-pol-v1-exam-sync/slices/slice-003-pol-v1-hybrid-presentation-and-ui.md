# Slice 003: Hybrid `pol-v1` Presentation and UI

## Identity

- **Slice:** 003 — Hybrid `pol-v1` presentation and UI
- **Change:** `adapt-hgproxy-pol-v1-exam-sync`
- **Task:** `../tasks.md` -> S3

## Objective

Implement three-mode presentation (`natural-v1` legacy, hybrid `pol-v1`
laboratory, and individual subtype-headed `imaging`/`pathology`/`other`) across
timeline cards, copy text, and release detail views without custom page
JavaScript.

## Read first

- `AGENTS.md`
- `openspec/changes/adapt-hgproxy-pol-v1-exam-sync/design.md` — Decision 6
- `openspec/changes/adapt-hgproxy-pol-v1-exam-sync/specs/laboratory-results/spec.md`
- `apps/labresults/services/presentation.py`
- `apps/labresults/views.py`
- `apps/events/templates/events/partials/event_card_labresult.html`
- `apps/labresults/templates/labresults/release_detail.html`
- `apps/labresults/tests/test_presentation.py`
- `apps/labresults/tests/test_card_horizontal.py`
- `apps/labresults/tests/test_release_detail_layout.py`
- `apps/labresults/tests/test_permissions.py`

## Requirements

- **R1** `services/presentation.py` formats timestamps respecting
  `released_at_precision == "date"` (`DD/MM/YYYY`, omitting `00:00`) and emits
  subtype headers on card, detail, and copy text (`Laboratório`,
  `Bioimagem — <MODALITY>`, `Anatomia Patológica`, `Outros`).
- **R2** For `pol-v1` `laboratory` releases, card and copy text render the
  compact horizontal line using `analytes[i].short_name` in the closed 9-group
  clinical order (`hemograma`, `leucograma`, `coagulograma`, `eletrolitos`,
  `funcao_renal`, `perfil_hepatico`, `gasometria`, `bioquimica_outros`,
  `outros`) and analyte `order` (appending `unit` only when non-null, with no
  duplication), followed by escaped preformatted `report_text` blocks for exams
  with `analytes == []` and any non-null `notes`. Card and detail `copy_text`
  are byte-for-byte identical.
- **R3** For `pol-v1` `laboratory` detail views, render the horizontal summary
  at top, per-exam breakdown (`exam_name`, `received_at`, `solicitation_id`,
  `service_unit`, `reported_by` when non-null, analytes with `unit` and
  `reference_range`, `notes`), collapsible `report_text`, and collapsible
  immutable revision history (`payload_snapshot`).
- **R4** For `imaging`, `pathology`, and `other`, card and detail display
  subtype header, modality badge (for imaging), `exam_name`, `reported_by`
  (omitted when `None`), highlighted `diagnostic_impression` (when non-null),
  `notes` (when non-null), and collapsible full `report_text` using Bootstrap
  Collapse (`aria-expanded="false"`, `aria-controls`).
- **R5** Legacy `natural-v1` records (`identity_mode="natural-v1"`) continue
  rendering and copying identically to before; remote HTML/script content in
  all text fields is escaped; read-only permission predicates remain unchanged.

## Requirement -> Evidence

| Req | Primary evidence                                    | Secondary        |
| --- | --------------------------------------------------- | ---------------- |
| R1  | `test_presentation` (`date` omits `00:00`, headers) | Template assert  |
| R2  | `test_card_horizontal` (9 groups, unit, fallback)   | `card == detail` |
| R3  | `test_release_detail_layout` (metadata + history)   | `aria-expanded`  |
| R4  | `test_presentation` & detail (img/path/other)       | `None` omitted   |
| R5  | `natural-v1` + XSS + `test_permissions` tests       | `rg` no `\|safe` |

## Expected blast radius

```yaml
expected_files:
  - apps/labresults/services/presentation.py
  - apps/labresults/views.py
  - apps/events/templates/events/partials/event_card_labresult.html
  - apps/labresults/templates/labresults/release_detail.html
  - apps/labresults/tests/test_presentation.py
  - apps/labresults/tests/test_presentation_grouping.py
  - apps/labresults/tests/test_card_horizontal.py
  - apps/labresults/tests/test_horizontal_presentation.py
  - apps/labresults/tests/test_release_detail_layout.py
  - apps/labresults/tests/test_permissions.py
out_of_scope:
  - apps/labresults/services/bootstrap.py
  - apps/labresults/services/client.py
  - apps/events/models.py
```

Preserved behavior: legacy `natural-v1` cards, details, copy text, collapse
limits, legacy type-4 fallback without subclass, and read-only permissions
remain intact.

## Failing-before plan

- **Surface:** TDD (`RED -> GREEN -> REFACTOR`) via `./scripts/test.sh`
- **Target:** `apps.labresults.tests.test_presentation`,
  `test_card_horizontal`, `test_release_detail_layout`
- **Expected failure:** `pol-v1` laboratory releases with `analytes[]` and
  `analytes == []` do not render hybrid horizontal + fallback text, `imaging`
  cards display hardcoded `"Resultados Laboratoriais"` /
  `"Sistema — Laboratório"`, and `date` precision prints `00:00`.

## Implementation constraints

- Bootstrap 5.3 Collapse only (zero custom JS).
- Escape all remote content (never apply `|safe` to `report_text`,
  `diagnostic_impression`, `notes`, or `reported_by`).
- Operational rules and command wrappers follow `AGENTS.md`.

## Validation

- **Focused:** `./scripts/test.sh apps.labresults.tests.test_presentation
apps.labresults.tests.test_presentation_grouping
apps.labresults.tests.test_card_horizontal
apps.labresults.tests.test_horizontal_presentation
apps.labresults.tests.test_release_detail_layout
apps.labresults.tests.test_permissions`
- **Structural checks:**
  - `rg -n "<script|\|safe"
apps/events/templates/events/partials/event_card_labresult.html
apps/labresults/templates/labresults/release_detail.html` — PASS only if
    zero matches.
- **Project gates:** per `AGENTS.md`.
- **Runtime / UI verification:** verified in S4 browser harness.

## Acceptance criteria

- [ ] Every row in `Requirement -> Evidence` has passing output attached.
- [ ] Structural check reports zero `<script` or `|safe` matches in the two
      templates.
- [ ] Project gates from `AGENTS.md` pass with zero regressions in legacy
      `natural-v1` presentation.
- [ ] Worker ends strictly in `READY_FOR_REVIEW` or `BLOCKED_NEEDS_DECISION`
      (do not edit `tasks.md` or commit).

## Escalation conditions

Stop and return `BLOCKED_NEEDS_DECISION` if Bootstrap styling changes require a
Webpack asset rebuild not covered by existing classes.
