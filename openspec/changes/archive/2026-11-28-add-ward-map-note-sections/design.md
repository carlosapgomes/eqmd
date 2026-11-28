# Design: Ward-map note section columns

## Context

`apps/patients/services/ward_map_export.py` builds the workbook from the
already-resolved map rows: five columns, `Conduta` always blank, and
`Evolução` receiving the latest published note's full raw content. No
section parser exists anywhere in the system; the copy dialog splits notes
by size, not by headings. The team, however, writes structured notes:
dev-base measurements (2026-11-20, 175,272 published notes) show 824 notes
with a level-3 `### Lista de problemas…` heading, 1,075 with `### Exames…`,
774 with `### Conduta…`, 295 carrying all three, and 273 with two or more
`### Exames` blocks. Full data:
`prompts/ward_map_note_sections_feasibility.md`.

Heading variability found in the data and addressed by the decisions:
qualifiers after the marker (`### Conduta discutida com preceptoria:` —
606 of 608 Conduta headings), trailing colons, mixed case, `####`/`#####`
legacy levels, `###Marker` without a space (not a heading in CommonMark),
and indented or fenced `###` lines (code blocks). The measured prefix
counts include plural/variant wordings (for example `### Condutas …`)
that the approved strict word boundary intentionally excludes: the
coverage loss is expected and accepted (review finding 7).

## D1. Splitter contract (pure module)

`apps/patients/services/ward_map_note_sections.py` exposes:

```python
@dataclass(frozen=True)
class NoteSections:
    lista_de_problemas: str = ""
    exames: str = ""
    conduta: str = ""
    evolucao: str = ""

def split_note_sections(content: str) -> NoteSections
```

Rules (owner decisions N1–N8):

- **Heading line**: `^ {0,3}###[ \t]+…` (exactly three `#`, at least one
  space/tab, at most three leading spaces). Level 1–3 headings with the same
  shape (`^ {0,3}#{1,3}[ \t]+` or a bare `#{1,3}` line) are section
  boundaries; level 4+ headings are ordinary content lines.
- **Marker match**: the heading text, case-folded, starts with one of
  `lista de problemas`, `exames`, `conduta`, and the next character is
  end-of-line, a space/tab, or `:` (N1). Prefix qualifiers are accepted
  (`### Exames complementares`, `### Conduta discutida…`). Matching is
  strictly on those three exact marker strings: near-wording variants
  (for example `Lista dos problemas`) never match and stay in the
  residual.
- **Fenced code blocks** (fence rule, normative in the delta spec): a
  fence opens at a line of up to three leading spaces followed by at
  least three backticks or at least three tildes (one character kind
  only; a backtick fence's remainder must not contain a backtick) and
  closes at the first later line of the same character kind, up to three
  leading spaces, at least as many repetitions and nothing else but
  spaces/tabs, or at the end of the note. Lines of the other character
  kind or shorter length do not close an open fence (a three-backtick
  line inside a four-backtick or a tilde fence is code content). Inside
  an open fence no line is a heading line. A fence opened while a marker
  section is open belongs to that section — its lines, including
  heading-like lines, go to the section's cell, and the section ends at
  the next heading line outside the fence; a fence opened outside any
  section leaves its content in the residual (N8).
- **Section content**: every line until the next level 1–3 heading line,
  including deeper `####`/`#####` headings. The heading line itself is
  kept as the section's first line (N4); the body's leading and trailing
  blank lines are trimmed, so a bodyless or whitespace-only body keeps
  only the heading line.
- **Concatenation**: repeated sections of one marker join in document
  order, each trimmed at its edges, separated by exactly one blank line
  (N5).
- **Residual (`evolucao`)**: all lines that are not part of a marker
  section, in original order. Removing a section also swallows the blank
  lines at the seam (before and after) so no double blanks appear; no
  other text changes. Leading/trailing whitespace of the residual is
  stripped only when at least one section was extracted.
- **Verbatim guarantee (N8)**: when no marker matches — including empty
  and whitespace-only input — `evolucao` equals the input string exactly
  (no normalization, no CRLF rewrite, no strip) and the three marker
  fields are empty. This rule is authoritative; there is no special
  empty-input case (review finding 1). At the workbook boundary the
  guarantee is behavior-preservation: the `Evolução` cell holds what the
  pre-change export wrote for the same note, that is the residual after
  the existing `_literal_text` sanitization and the 32,767-character cap
  (review finding 2).
- CRLF is not normalized globally; a heading or fence match tolerates a
  trailing `\r`, and the verbatim guarantee returns CRLF content
  unchanged.

## D2. Workbook integration

`ward_map_export.py`:

- `COLUMN_HEADERS` becomes the seven labels in order (N6); `COLUMN_WIDTHS`
  becomes `(12, 48, 32, 40, 56, 40, 40)` (N7).
- `_write_patient_row` splits the note content through
  `split_note_sections` and writes `lista_de_problemas`, the residual
  `evolucao`, `exames` and `conduta` as the fourth to seventh values.
- No note (`evolution is None`): the row keeps today's `author, content =
evolution or ("", "")` unpacking and the empty content flows through the
  splitter (empty input → all fields empty), so the author cell and every
  note-derived cell are blank, as today.
- All cells still go through `_write_text_cell` / `_literal_text`
  (explicit string data type, XML-illegal strip, 32,767 cap) — the
  concatenated `exames` cell is capped like any other. Because of N4 the
  extracted cells begin with their heading line, so formula-prefix safety
  for extracted cells is asserted on the section **body** (review finding
  6); the existing marker-free leading-`=` round-trip test keeps covering
  a cell that itself begins with `=`.

## D3. Code placement and budgets

- The splitter is a new sibling module with no Django imports beyond
  typing; it is pure text processing and fully unit-testable without the
  database.
- `ward_map_export.py` grows by ~15 lines (346 → ~361, under the 450 hard
  limit; its docstring already blesses future module splits).
- `test_ward_map_export.py` sits at 449/450. In-place swaps only
  (review finding 5): the header and width constants, the column
  indices read by the evolution, literal-text and truncation helpers
  (today column 4), and the five-column header/row loops become the
  seven-column equivalents. No scenario is moved or weakened.
- Workbook-level integration scenarios (three-marker golden split
  round-trip, extracted-cell literal-text safety, concatenated-`Exames`
  truncation, no-marker behavior preservation) live in a new module
  with a fresh line budget:
  `apps/patients/tests/test_ward_map_export_sections.py`.
  Pure splitter rules live in `test_ward_map_note_sections.py`.
- Functions stay ≤25 lines; named constants for markers and widths.

## D4. Invariants preserved

Enrichment queries (identity + `DISTINCT ON` latest published note),
drafts/deleted exclusion, soft-deleted row drop (D9), sheet titles, header
styling, filename, 409 refusal, button states, permissions, and the
endpoint's context parity are all untouched. The only behavioral change is
inside the workbook cells.

## Risks

- **Heading heterogeneity** (legacy levels, no-space, indented): those
  lines simply stay in the residual — graceful degradation to today's
  behavior, no data loss (N2, N8).
- **Qualifier loss if N4 were reversed**: stripping heading lines would
  drop text like "discutida com preceptoria (Dr. X)" in 606/608 Conduta
  cases; N4 keeps it. Owner veto remains possible until implementation
  starts.
- **File-limit pressure on `test_ward_map_export.py`**: resolved by the
  split of concerns above — in-place constant/index swaps only, new
  scenarios in the two new test modules (review finding 5).
- **Concatenation reaching the 32,767 cap**: already handled per cell by
  `_literal_text`; covered by a dedicated unit test.
