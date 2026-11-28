# Proposal: Ward-map note section columns

## Why

The exported `Evolução` column currently dumps the whole daily note into one
cell: the ward round reads the narrative mixed with the problem list and the
exam results that the team already writes as separate markdown sections
(`### Lista de problemas`, `### Exames`, `### Conduta`). The team asked for
dedicated columns so the spreadsheet is directly usable at the round, and
`Conduta` — a column that exists in the workbook but is always blank —
finally carries content.

## What Changes

- New pure splitter service that divides one note's raw markdown into
  marker sections (`Lista de Problemas`, `Exames`, `Conduta`) and the
  remaining text, using the owner-approved line-prefix matching rule.
- The workbook's column set becomes `Leito`, `Identificação`,
  `Médico/Interno`, `Lista de Problemas`, `Evolução`, `Exames`, `Conduta`
  in that order, with new fixed widths.
- `Evolução` holds the residual text (everything that is not a marker
  section); repeated `### Exames` blocks concatenate in document order.
- Everything else in the export is unchanged: queries, permission gates,
  409 refusal, filename, sheet titles, button, cell text safety.

## Capabilities

### Modified Capabilities

- `patient-map-export`: column set/order/widths, evolution/conduta cell
  contents, new section-extraction requirement.

## Impact

- New code: `apps/patients/services/ward_map_note_sections.py`,
  `apps/patients/tests/test_ward_map_note_sections.py`,
  `apps/patients/tests/test_ward_map_export_sections.py` (workbook-level
  integration scenarios).
- Existing edits: `apps/patients/services/ward_map_export.py` (column
  constants, widths and the row-values change, ~15 lines) and
  `apps/patients/tests/test_ward_map_export.py` (in-place constant and
  column-index swaps only — the file is at its 450-line hard limit).
- No new dependency, no schema/migration, no JavaScript, no build change,
  no endpoint, template or URL change.

## Non-Goals

- No change to note editing, note structure validation or templates.
- No rendering/normalization of markdown inside cells (cells keep the raw
  text the author typed, as today).
- No support for heading levels other than `###` for the markers (legacy
  `####`/`#####` notes degrade to today's behavior: full text in
  `Evolução`).
- No new column beyond the two requested; no renaming of `Médico/Interno`.
- No CSV/PDF export and no summary sheet.

## Owner Decisions (2026-11-20)

Original export decisions D1–D9 (2026-11-19) remain in force. New
decisions:

- N1: marker matching is line-prefix, case-insensitive, with an optional
  trailing `:` — the team omits the colon frequently. The word boundary
  after the marker is a space, `:` or end-of-line. Matching is strictly on
  the three exact marker strings; wording variants (for example `Lista dos
problemas`) never match.
- N2: only heading level 3 (`###` followed by a space) marks a section.
- N3: a section ends at the next heading of level 1–3; deeper headings
  (level 4+) stay inside the current section.
- N4: a section cell keeps its heading line (raw markdown, including
  qualifiers such as `### Conduta discutida com preceptoria (Dr. X):`).
  Data justification: 606 of 608 level-3 `Conduta` headings in the dev base
  carry clinically meaningful qualifiers; stripping the heading line would
  discard them. This supersedes the feasibility draft's "without the
  heading line" (owner may still veto before implementation).
- N5: repeated blocks of one marker concatenate in document order —
  each block trimmed at its edges — separated by exactly one blank line;
  a section with no body keeps only its heading line; a marker with no
  matching section yields a blank cell.
- N6: column labels are `Lista de Problemas` and `Exames`; `Médico/Interno`
  keeps its label.
- N7: fixed widths 12 / 48 / 32 / 40 / 56 / 40 / 40.
- N8: fenced code blocks, 4+-space indented lines and `###Marker` without
  a space never match (a CommonMark-semantics approximation; the exact
  fence rule is normative in the delta spec); when no marker matches —
  including empty and whitespace-only content — the splitter returns the
  input unchanged as the residual, and the workbook behaves exactly as
  the pre-change export for the same note.
- Implementation alternative A: a line-based splitter module (no
  markdown-pipeline dependency), chosen over an AST walk for cell fidelity
  and smaller surface. Full analysis:
  `prompts/ward_map_note_sections_feasibility.md`.

## Delivery

Planning only: two vertical slices — WMNS-S1 (pure splitter + unit tests),
WMNS-S2 (workbook integration + regression suite). Implementation requires
operator approval and runs one slice at a time. This proposal does not
authorize shared dev-data changes, Git commits, merge or archive.

An independent read-only plan review (fresh-context reviewer,
`openai-codex/gpt-6.1-terra:high`, report at
`/tmp/eqmd-ward-map-note-sections/plan-review-report.md`) returned
`APPROVE WITH CHANGES` with seven findings, all incorporated: the
authoritative verbatim rule for every no-marker input (including empty
and whitespace-only), the two-level no-change guarantee (splitter exact /
workbook pre-change behavior after cell sanitization and cap), the
normative fence rule (opening/closing shapes, same character and minimum
length, unclosed fences), the fully restated heading/boundary/residual
rules in the delta requirement, the new workbook-integration test module
replacing the infeasible in-place-only test plan, the formula-prefix
scenario restated on the section body, and the acknowledged coverage loss
from plural wording variants. A preliminary fallback review
(`openrouter/deepseek/deepseek-v3.1-terminus`, kept at
`plan-review-report.fallback-deepseek.md` while the codex provider was
broken) had already contributed three smaller findings, also incorporated.
