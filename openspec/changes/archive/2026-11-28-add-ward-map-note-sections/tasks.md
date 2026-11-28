# Tasks: Ward-map note section columns

## 1. Deliver the section columns

- [x] 1.1 WMNS-S1 — Note section splitter: the pure line-based splitter
      with marker matching, boundary rules, fence handling, concatenation
      and the verbatim no-marker guarantee, unit tested without the
      database.
      Contract:
      [WMNS-S1](slices/slice-001-note-sections-splitter.md).
      Evidence: `/tmp/eqmd-ward-map-note-sections/WMNS-S1-report.f33b35e7.md`
      (39 tests OK; implementation review plus two fix rounds applied;
      accepted by the operator on 2026-11-28).
- [x] 1.2 WMNS-S2 — Workbook section columns: seven fixed columns in the
      approved order and widths, section cells fed by the splitter,
      in-place swaps in the at-limit workbook tests plus a new
      workbook-integration test module, and the regression suites.
      Contract:
      [WMNS-S2](slices/slice-002-workbook-section-columns.md).
      Evidence:
      `/tmp/eqmd-ward-map-note-sections/WMNS-S2-report.a2437be2.md`
      (module suites, apps.patients 1054 OK with the flaky tie-break fix,
      implementation review APPROVE WITH CHANGES resolved by the full
      suite; accepted by the operator on 2026-11-28; full suite log
      `/tmp/wmns-s2-full-suite.log` — 4279 tests OK, skipped=60).
- [x] 1.3 Archive the change (parent-owned after operator acceptance):
      sync the canonical spec and run `openspec archive`.

## Execution Boundary

Planning only. Implementation requires operator approval and runs one
vertical slice at a time. The worker does not update this file, commit,
merge, archive or start another change. Shared dev-data changes and the
shared cache generator are excluded; isolated test-database fixtures are
permitted under the standard test command.

## Requirement Coverage

- Note section extraction — WMNS-S1 (splitter unit tests) and WMNS-S2
  (workbook-level split round-trip in the new integration module).
- One sheet per surviving ward (seven columns) — WMNS-S2.
- Latest published evolution only — WMNS-S2 (selection invariants
  re-pinned).
- Sheet titles and readability (new widths) — WMNS-S2.
- Cells are literal text — WMNS-S1 (splitter safety scenarios) and
  WMNS-S2 (round-trip, body-prefixed `=` and 32,767 cap).
- Export mirrors the applied map result / availability control — unchanged
  by this change; WMNS-S2 regression suites prove no drift.
