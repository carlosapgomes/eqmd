# Slice 001: Pré-preenchimento da criação a partir da última evolução

## Identity

- **Slice:** 001 — Pré-preenchimento da criação a partir da última evolução
- **Change:** `prefill-discharge-report-from-evolution`
- **Task:** `../tasks.md` -> `S1`

## Objective

Pré-preencher os campos `problems_and_diagnosis`, `exams_list` e
`inpatient_medical_history` na página de criação de relatório de alta a partir
da última evolução médica publicada, exibindo aviso discreto de origem sem
afetar duplicação ou exportação do mapa.

## Read first

- `AGENTS.md`
- `PROJECT_CONTEXT.md`
- `openspec/changes/prefill-discharge-report-from-evolution/design.md`
  (seções D1, D2, D5)
- `openspec/changes/prefill-discharge-report-from-evolution/specs/discharge-report-prefill/spec.md`
- `apps/patients/services/ward_map_note_sections.py` (`split_note_sections`,
  `_section_text`, `_marker_for`)
- `apps/patients/tests/test_ward_map_note_sections.py`
- `apps/dischargereports/views.py` (`DischargeReportCreateView`,
  `DischargeReportDuplicateView`)
- `apps/dischargereports/forms.py` (`DischargeReportCreateForm`,
  `DischargeReportDuplicateForm`)
- `apps/dischargereports/templates/dischargereports/dischargereport_create.html`

## Requirements

- **R1** `split_note_sections()` aceita `markers: tuple[str, ...] = MARKERS` e
  `strip_marker_heading: bool = False` (keyword-only), mantendo comportamento
  100% idêntico nas chamadas existentes.
- **R2** `apps/dischargereports/services/evolution_prefill.py` seleciona a
  última `DailyNote` publicada e ativa do paciente
  (`order_by("-event_datetime", "-created_at", "-pk").first()`), ignorando
  rascunhos humanos/bot e notas soft-deleted; retorna `None` se inexistente ou
  com conteúdo em branco.
- **R3** Decompõe com `markers=(MARKER_LISTA_DE_PROBLEMAS, MARKER_EXAMES)` e
  `strip_marker_heading=True`: `lista_de_problemas` → `problems_and_diagnosis`,
  `exames` → `exams_list`, residual (incluindo `### Conduta` e demais
  headings) → `inpatient_medical_history`; sem marcadores reconhecidos, todo o
  texto vai para `inpatient_medical_history`.
- **R4** Normaliza linhas não vazias sem marcador de lista (`-`, `*`, `+`, `•`,
  `\d+[.)]`) em `problems_and_diagnosis` e `exams_list` prefixando `"- "`,
  preservando linhas que já possuem marcador.
- **R5** Integração apenas em `DischargeReportCreateView.get_initial()` e
  `get_context_data()` (sem alterar `DischargeReportCreateForm.__init__`),
  preservando `DischargeReportDuplicateView` e mantendo dados submetidos em
  POST inválido.
- **R6** `dischargereport_create.html` exibe banner Bootstrap 5
  `alert alert-info` com data/hora local (`d/m/Y H:i`) da evolução usada quando
  houver pré-preenchimento, e omite o banner quando não houver.

## Expected blast radius

```yaml
expected_files:
  - apps/patients/services/ward_map_note_sections.py
  - apps/patients/tests/test_ward_map_note_sections.py
  - apps/dischargereports/services/evolution_prefill.py
  - apps/dischargereports/views.py
  - apps/dischargereports/templates/dischargereports/dischargereport_create.html
  - apps/dischargereports/tests/test_evolution_prefill.py
out_of_scope:
  - apps/patients/services/ward_map_export.py
  - apps/dischargereports/forms.py
  - apps/dischargereports/utils.py
  - apps/dischargereports/templates/dischargereports/dischargereport_detail.html
  - apps/dischargereports/services/pdf_generator.py
```

Preserved behavior: Exportação XLSX do mapa de pacientes (colunas, marcadores
e headings mantidos), fluxo de duplicação de relatório de alta,
pré-preenchimento existente de `event_datetime`/`admission_date`/
`discharge_date`, e preservação de valores submetidos em POST inválido.

## Failing-before plan

- **Surface:** TDD (`pytest`)
- **Target:** `./scripts/test.sh apps.patients.tests.test_ward_map_note_sections
apps.dischargereports.tests.test_evolution_prefill`
- **Expected failure:** `TypeError` nos kwargs novos de
  `split_note_sections()` e `ModuleNotFoundError` / campos iniciais vazios em
  `DischargeReportCreateView`.

## Implementation constraints

- Apenas restrições específicas deste slice (políticas globais seguem
  `AGENTS.md`).
- Manter assinatura padrão de `split_note_sections(content)` compatível com
  chamadores existentes.
- Não executar query de `DailyNote` no fluxo de `DischargeReportDuplicateView`.

## Validation

- **Focused:** `./scripts/test.sh
apps.patients.tests.test_ward_map_note_sections
apps.patients.tests.test_ward_map_export
apps.dischargereports.tests.test_evolution_prefill
apps.dischargereports.tests.test_duplicate_view
apps.dischargereports.tests.test_views`
- **Project gates:** `./scripts/lint-changed.sh` conforme `AGENTS.md`.
- **Runtime / UI verification:** não aplicável (coberto por testes de view
  Django sobre HTML renderizado).

## Acceptance criteria

- [ ] R1 demonstrado por evidência executável.
- [ ] R2 demonstrado por evidência executável.
- [ ] R3 demonstrado por evidência executável.
- [ ] R4 demonstrado por evidência executável.
- [ ] R5 demonstrado por evidência executável.
- [ ] R6 demonstrado por evidência executável.
- [ ] Gates aplicáveis verdes e sem regressão no comportamento preservado.

## Escalation conditions

Parar e retornar `BLOCKED_NEEDS_DECISION` se houver contradição no contrato,
decisão de produto/arquitetura/segurança/persistência não aprovada ou expansão
material de escopo.
