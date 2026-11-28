# Verification: Ward-map note section columns

## Scope

This change touches only the workbook builder's cell contents and column
set. The endpoint, button, permissions, refusal rule, filename and sheet
titles are unchanged; their verification remains the previous change's
evidence. No browser evidence is required unless the operator explicitly
requests homologation.

## Primary fixture (isolated test database)

Standard `seed_warm_cache`-based map fixtures with published notes that
exercise, per patient:

- one note with the three clean markers plus a preamble (split scenario);
- one note with qualified headings (`### Exames complementares:`,
  `### CONDUTA DISCUTIDA COM PRECEPTORIA:`) and two `### Exames` blocks;
- one note with only legacy `####` sections (stays whole in `Evolução`);
- one note without any marker (byte-identical export);
- one patient with no published note (all note-derived cells blank);
- safety variants: a section starting with `=`, a control character inside
  a section, a section long enough to approach the 32,767-character cap.

## Required evidence

1. WMNS-S1: splitter unit tests (RED → GREEN), commands and exit statuses
   in `/tmp/eqmd-ward-map-note-sections/WMNS-S1-report.md`.
2. WMNS-S2: the in-place workbook-test swaps, the new integration module
   (`test_ward_map_export_sections.py`), `apps.patients` and the full test
   suite, in `/tmp/eqmd-ward-map-note-sections/WMNS-S2-report.md`.
3. Both reports carry requirement-to-test mapping and the changed-path
   list.

## Evidence location

`/tmp/eqmd-ward-map-note-sections/` (harness-managed, outside the repo).
