# Slice 002: Preservação de listas ao salvar e Markdown no detalhe

## Identity

- **Slice:** 002 — Preservação de listas ao salvar e Markdown no detalhe
- **Change:** `prefill-discharge-report-from-evolution`
- **Task:** `../tasks.md` -> `S2`

## Objective

Preservar quebras de linha de listas Markdown e headings ao salvar relatórios
de alta e renderizar os 7 campos de conteúdo médico com `|markdown` sanitizado
na página de detalhe.

## Read first

- `AGENTS.md`
- `PROJECT_CONTEXT.md`
- `openspec/changes/prefill-discharge-report-from-evolution/design.md`
  (seções D3, D4)
- `openspec/changes/prefill-discharge-report-from-evolution/specs/discharge-report-prefill/spec.md`
- `apps/dischargereports/utils.py` (`clean_text_field`,
  `clean_discharge_report_text_fields`)
- `apps/dischargereports/tests/test_text_cleaning.py`
- `apps/dischargereports/templates/dischargereports/dischargereport_detail.html`
- `apps/dailynotes/templates/dailynotes/dailynote_detail.html` (referência
  `.markdown-content` e `|markdown`)
- `apps/core/templatetags/markdown_tags.py`

## Requirements

- **R1** `clean_text_field()` preserva quebras de linha simples antes de itens
  de lista (`-`, `*`, `+`, `•`, `\d+[.)]`) e em torno de headings Markdown (`#`
  a `######`), sem regredir a remoção de quebras indevidas no meio de
  parágrafos corridos nem quebras após `.!?` ou `\n\n`.
- **R2** `DischargeReport.save()` mantém listas ordenadas, listas com
  marcadores e headings intactos nos campos de texto persistidos.
- **R3** `dischargereport_detail.html` carrega `markdown_tags` e renderiza os
  7 campos de conteúdo médico (`problems_and_diagnosis`, `admission_history`,
  `exams_list`, `procedures_list`, `inpatient_medical_history`,
  `discharge_status`, `discharge_recommendations`) com `|markdown` dentro de
  containers `.markdown-content` (estilizados de forma consistente com
  `dailynote_detail.html`), produzindo `<ul>`/`<ol>` e headings HTML e
  sanitizando payloads XSS.

## Expected blast radius

```yaml
expected_files:
  - apps/dischargereports/utils.py
  - apps/dischargereports/tests/test_text_cleaning.py
  - apps/dischargereports/templates/dischargereports/dischargereport_detail.html
  - apps/dischargereports/tests/test_detail_markdown_rendering.py
out_of_scope:
  - apps/dischargereports/models.py
  - apps/dischargereports/templates/dischargereports/dischargereport_confirm_delete.html
  - apps/dischargereports/services/pdf_generator.py
  - apps/core/services/markdown_pipeline/
```

Preserved behavior: `get_copy_text()` em texto puro, preview truncado em
`dischargereport_confirm_delete.html`, geração de PDF e todos os testes
existentes de limpeza de prosa em `test_text_cleaning.py`.

## Failing-before plan

- **Surface:** TDD (`pytest`)
- **Target:** `./scripts/test.sh apps.dischargereports.tests.test_text_cleaning
apps.dischargereports.tests.test_detail_markdown_rendering`
- **Expected failure:** `clean_text_field()` colapsa `"1. HAS\n2. DM2"` e
  `"### Conduta\nManter"` em uma linha, e `dischargereport_detail.html` usa
  `|linebreaks` sem `<ul>`/`<ol>` ou `.markdown-content`.

## Implementation constraints

- Apenas restrições específicas deste slice (políticas globais seguem
  `AGENTS.md`).
- Usar o filtro `|markdown` existente de `markdown_tags` sem duplicar
  configuração de sanitização.

## Validation

- **Focused:** `./scripts/test.sh apps.dischargereports.tests.test_text_cleaning
apps.dischargereports.tests.test_detail_markdown_rendering
apps.dischargereports`
- **Project gates:** `./scripts/lint-changed.sh` conforme `AGENTS.md`.
- **Runtime / UI verification:** não aplicável (coberto por testes de
  renderização HTML e sanitização XSS).

## Acceptance criteria

- [ ] R1 demonstrado por evidência executável.
- [ ] R2 demonstrado por evidência executável.
- [ ] R3 demonstrado por evidência executável.
- [ ] Gates aplicáveis verdes e sem regressão no comportamento preservado.

## Escalation conditions

Parar e retornar `BLOCKED_NEEDS_DECISION` se houver contradição no contrato,
decisão de produto/arquitetura/segurança/persistência não aprovada ou expansão
material de escopo.
