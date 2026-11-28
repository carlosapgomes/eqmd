# WMNS-S2 — Workbook section columns

## Identity

- Change: `add-ward-map-note-sections`.
- Task: [tasks.md §1 / 1.2](../tasks.md#1-deliver-the-section-columns).
- Depends on WMNS-S1 being accepted. One vertical slice: workbook builder
  integration and regression only. No endpoint, URL or template change.

## Objective

The workbook carries the seven approved columns in order and widths, with
`Lista de Problemas`, `Evolução` (residual), `Exames` and `Conduta` fed by
the accepted splitter.

## Read First

- `AGENTS.md` and `docs/workflows/coding-standards.md`.
- This change's proposal, [design](../design.md) and
  [delta spec](../specs/patient-map-export/spec.md).
- The WMNS-S1 contract, module and tests.
- `apps/patients/services/ward_map_export.py` and
  `apps/patients/tests/test_ward_map_export.py`.

## Scope

### Included

- `ward_map_export.py`: `COLUMN_HEADERS`/`COLUMN_WIDTHS` update (seven
  columns) and `_write_patient_row` consuming `split_note_sections`.
- `test_ward_map_export.py`: **in-place swaps only** — the header/width
  constants, the column indices used by the evolution/literal-text/truncation
  helpers (today column 4) and the five-column header/row loops become the
  seven-column equivalents; selection invariants (latest note, drafts,
  no-note blanks) keep their scenarios with updated indices. No scenario
  is deleted or weakened (review finding 5).
- `test_ward_map_export_sections.py` (new): workbook-level integration
  scenarios with a fresh line budget — three-marker golden split round-trip
  (heading lines included, residual in `Evolução`), extracted-cell
  literal-text safety on a section body beginning with `=` plus an
  XML-illegal character, concatenated multi-`Exames` truncation at 32,767,
  and the no-marker behavior-preservation scenario (cell equals the
  pre-change result after sanitization and cap).
- Regression suites: `apps.patients` and the full test suite.

### Excluded

- Any change to `ward_map_note_sections.py` beyond import (fix requests go
  back to WMNS-S1 review).
- Any edit to views, URLs, templates or the button.

### Files allowed

- `apps/patients/services/ward_map_export.py`
- `apps/patients/tests/test_ward_map_export.py`
- `apps/patients/tests/test_ward_map_export_sections.py` (new)

No other file may be created or modified in this slice.

## Requirements and Planned Evidence

- Header row and widths: seven labels in the approved order, widths
  12/48/32/40/56/40/40. Evidence: header/width assertions.
- Split integration: a note with the three markers plus preamble produces
  the split cells (heading lines included, per N4) and the residual in
  `Evolução`. Evidence: the golden round-trip in the new module.
- No-note patient: author and all four note-derived cells blank. Evidence:
  updated no-note scenario.
- No-marker note: `Evolução` equals the pre-change cell result for the same
  note (after `_literal_text` sanitization and cap). Evidence: the new
  behavior-preservation scenario.
- Selection invariants unchanged: latest published note wins; drafts
  excluded; `DISTINCT ON` tie-break. Evidence: existing scenarios re-run
  under the new layout.
- Cell safety on extracted cells: literal text, XML strip, 32,767 cap
  (including a concatenated multi-`Exames` cell); the formula-prefix
  scenario uses a section **body** beginning with `=` because N4 keeps the
  heading as the cell's first line (review finding 6); the existing
  marker-free leading-`=` round-trip keeps covering a cell that begins
  with `=`. Evidence: round-trip assertions in both test modules.
- No drift elsewhere: full suite green.

## Failing-Before Plan

1. Update the header/width assertions first (RED against the old five
   columns).
2. Pin the golden split round-trip in the new module before touching
   `_write_patient_row`.

## Implementation Constraints

- `test_ward_map_export.py` stays at its 450-line hard limit: in-place
  constant/index swaps only, no net line growth, no deleted scenarios
  (review finding 5); all new scenarios go to
  `test_ward_map_export_sections.py`.
- `ward_map_export.py` stays under 450 lines; the splitter call replaces
  the direct content pass-through (no duplicated parsing logic).
- No change to queries, sheet titles, filename, styles or the view.

## Validation

```bash
./scripts/test.sh apps.patients.tests.test_ward_map_export \
  apps.patients.tests.test_ward_map_note_sections
./scripts/test.sh apps.patients
```

Then the full suite, plus AGENTS.md scoped gates for the changed files.

## Acceptance Criteria

- [ ] Seven columns in order with the approved widths.
- [ ] Section cells match the splitter output; residual in `Evolução`.
- [ ] No-note, no-marker and selection invariants green.
- [ ] `apps.patients` and the full suite pass; no file outside the allowed
      list changed; `test_ward_map_export.py` stays within 450 lines.

## Escalation

Stop and report `BLOCKED_NEEDS_DECISION` for: any WMNS-S1 splitter gap
found at integration time, or an unavoidable need to exceed the test-file
line budget (do not self-solve by weakening tests).

## Evidence Report and Worker Handoff

Write `/tmp/eqmd-ward-map-note-sections/WMNS-S2-report.md` with
`READY_FOR_REVIEW` or `BLOCKED_NEEDS_DECISION`, requirement-to-evidence
mapping, changed paths, RED/GREEN proof and commands with exit statuses.

```text
Implement only approved WMNS-S2 using this contract and referenced
artifacts. Reconstruct fresh context; follow repository engineering
policy. Produce failing-before evidence, implement minimally and
validate. Write /tmp/eqmd-ward-map-note-sections/WMNS-S2-report.md and
stop for review. Do not update tasks.md, commit, push, merge, archive
or start another slice.
```
