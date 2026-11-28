# WMNS-S1 — Note section splitter

## Identity

- Change: `add-ward-map-note-sections`.
- Task: [tasks.md §1 / 1.1](../tasks.md#1-deliver-the-section-columns).
- First vertical slice: pure text processing only. No workbook, view or
  template change.

## Objective

A pure module splits one note's raw markdown into the three marker
sections and the residual text, implementing owner decisions N1–N8.

## Read First

- `AGENTS.md` and `docs/workflows/coding-standards.md`.
- This change's proposal, [design](../design.md) and
  [delta spec](../specs/patient-map-export/spec.md).
- `apps/patients/services/ward_map_export.py` (consumer-to-be, cell
  safety precedent).

## Scope

### Included

- `apps/patients/services/ward_map_note_sections.py` (new): frozen
  `NoteSections` dataclass and `split_note_sections(content: str)`.
- `apps/patients/tests/test_ward_map_note_sections.py` (new): the full
  unit suite, no database fixtures beyond Django's test bootstrap.

### Excluded

- Any edit to `ward_map_export.py`, views, URLs or templates.
- Markdown rendering or normalization of any kind.

### Files allowed

- `apps/patients/services/ward_map_note_sections.py` (new)
- `apps/patients/tests/test_ward_map_note_sections.py` (new)

No other file may be created or modified in this slice.

## Requirements and Planned Evidence

Splitter rules (design D1, decisions N1–N8), each with a dedicated test:

- heading line shape: exactly `###` + space (1–3 leading spaces tolerated);
- marker prefix, case-insensitive, optional `:` (qualifiers accepted);
- word boundary after the marker: end-of-line, whitespace or `:`
  (`### Condutas …` does not match);
- section ends at the next level 1–3 heading line; `####`+ stays inside;
- bare `###` line and level 1–2 headings also close a section;
- fence rule per the delta spec: opening line (3+ same-kind backticks or
  tildes, ≤3 leading spaces, a backtick fence's remainder without
  backticks), closing line (same character, ≥ opening length, only
  spaces/tabs after), other character or shorter lines do not close,
  unclosed fence runs to end-of-input; a fence opened while a marker
  section is open belongs to that section (heading-like lines included;
  the section ends at the next heading line outside the fence), while a
  fence opened outside any section leaves its content in the residual;
  tests for a three-backtick line inside a four-backtick fence,
  inside a tilde fence, an unclosed fence, an info string, and a fence
  inside an open section;
- `###Exames` (no space) and 4+-space indented headings never match;
- heading line kept as the section's first line (N4);
- a section body's leading and trailing blank lines are trimmed — a
  bodyless or whitespace-only body keeps only the heading line;
- repeated sections concatenate in document order, each trimmed at its
  edges, joined by exactly one blank line;
- residual keeps original text; only seam blank lines are swallowed;
- residual stripped at the edges only when a section was extracted;
- verbatim rule (authoritative, review finding 1): no matching marker —
  including empty and whitespace-only input — returns `evolucao` equal to
  the input string exactly (byte-for-byte, CRLF and trailing whitespace
  included) and empty marker fields; there is no special empty-input case;
- CRLF tolerated in heading and fence detection (`### Conduta\r\n`
  matches).

## Failing-Before Plan

1. Write the unit tests against the missing module (import error is the
   first RED).
2. Pin the verbatim guarantee and the three-marker split first, then the
   edge scenarios.

## Implementation Constraints

- Pure module: no model imports, no queries, no I/O; only `re`, `dataclass`
  and typing.
- Named constants for the markers; functions ≤25 lines; files within the
  450/300-line budget discipline.
- Deterministic: no regex features beyond the documented ones.

## Validation

```bash
./scripts/test.sh apps.patients.tests.test_ward_map_note_sections
```

Plus AGENTS.md scoped gates (ruff check/format, typecheck) for both files.

## Acceptance Criteria

- [ ] All unit tests pass with RED → GREEN proof.
- [ ] The verbatim no-marker guarantee is tested byte-for-byte.
- [ ] No file outside the allowed list changed.

## Escalation

Stop and report `BLOCKED_NEEDS_DECISION` for: any rule that cannot be
implemented as specified, or an ambiguity the design does not resolve
(for example, a heading shape the contract does not classify).

## Evidence Report and Worker Handoff

Write `/tmp/eqmd-ward-map-note-sections/WMNS-S1-report.md` with
`READY_FOR_REVIEW` or `BLOCKED_NEEDS_DECISION`, requirement-to-evidence
mapping, changed paths, RED/GREEN proof and commands with exit statuses.

```text
Implement only approved WMNS-S1 using this contract and referenced
artifacts. Reconstruct fresh context; follow repository engineering
policy. Produce failing-before evidence, implement minimally and
validate. Write /tmp/eqmd-ward-map-note-sections/WMNS-S1-report.md and
stop for review. Do not update tasks.md, commit, push, merge, archive
or start another slice.
```
