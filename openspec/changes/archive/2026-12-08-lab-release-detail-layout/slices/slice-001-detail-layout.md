# S1 — Detalhe no layout comum e histórico colapsado

## Identity and objective

Change: `lab-release-detail-layout`. Slice ID: `lab-007`. Tasks: `../tasks.md`,
seção 1. Dependências: change `add-lab-clinical-grouping-and-card-collapse`
arquivada (agrupamento, `groups`/`show_group_headers`/`copy_text` no contexto
do detalhe). Levar a página de detalhe de resultados laboratoriais ao layout
comum das páginas de detalhe clínicas (breadcrumb, retorno, contexto do
paciente, cartões) mantendo a ação de copiar, e mover o histórico de revisões
para um cartão Bootstrap Collapse fechado por padrão no fim da página; provar
em Chrome real. Sem JavaScript próprio, sem asset novo, sem mudança de view.

## Read first

- `AGENTS.md`, `PROJECT_CONTEXT.md`, `docs/workflows/coding-standards.md`.
- `../proposal.md`, `../design.md` (D1–D6), `../verification.md`.
- `../specs/laboratory-results/spec.md` e o próprio prompt S1.
- `apps/labresults/templates/labresults/release_detail.html` (estado atual).
- `apps/dailynotes/templates/dailynotes/dailynote_detail.html`,
  `apps/simplenotes/templates/simplenotes/simplenote_detail.html` (padrão),
  `templates/components/_patient_context_summary.html`,
  `apps/events/templates/events/partials/event_card_labresult.html` (CSS do
  `[aria-expanded]`).
- `apps/labresults/views.py::release_detail`,
  `apps/labresults/tests/{test_presentation,test_presentation_grouping}.py`,
  `apps/labresults/tests/helpers.py`.
- `scripts/tests/laboratory_browser/{scenarios,scenarios_collapse}.mjs`,
  `scripts/tests/test_laboratory_browser_harness.mjs`.

## Requirements and planned evidence

- R1: `test_release_detail_layout.py` novo cobre: breadcrumb
  (`aria-label="breadcrumb"`, "Timeline do Paciente", URL da timeline, nome do
  paciente) e "Voltar" (`bi-arrow-left`, mesma URL); `patient-context-summary`
  e metadados ("Importado automaticamente pelo sistema", "Sistema —
  Laboratório", "Atualizado em" quando `last_content_update_at`);
  `copy-content-btn` com `data-content` antes de `#lab-current-results`;
  histórico em `<div class="collapse" id="lab-revision-history">` com controle
  `data-bs-toggle="collapse"`, `data-bs-target`, `aria-expanded="false"`,
  `aria-controls`, posicionado após os valores atuais; "Revisão 1" e
  "publicada em" só dentro do histórico; ordem dos grupos igual nas duas
  seções; grupo único sem cabeçalho nas duas seções; sem `bi-pencil`/
  `bi-trash`.
- R2: `release_detail.html` reescrito conforme D1–D3: título `Resultados
Laboratoriais - <paciente>`; breadcrumb; cabeçalhos desktop/móvel com
  copiar + Voltar; contexto do paciente (ids `mobile-labrelease-details`/
  `desktop-labrelease-details`); cartão de metadados; `#lab-current-results`
  com `card-header bg-medical-light`; cartão do histórico com botão no
  `card-header`, `#lab-revision-history` fechado, ícone alternável por CSS
  escopado em `{% block extra_css %}`; linhas de revisão e `data-content`
  inalterados; arquivo ≤ 300 linhas.
- R3: harness (D5): `expandDetailHistory` e `checkDetailNavigation` exportados
  em `scenarios.mjs`; `initial` chama ambos; `correction` lê o texto fechado
  (valores atuais visíveis, sem "Revisão") antes de expandir; `command`
  expande antes de ler; `scenarios_collapse.mjs` escopa em
  `#lab-current-results`; `test_laboratory_browser_harness.mjs` verde; os
  quatro cenários verdes em banco efêmero (asserções 1–5 de
  `../verification.md`).
- R4: `./scripts/test.sh apps.labresults apps.events` verde (nenhum teste
  existente regredido: o HTML continua contendo "Revisão N", "(anterior)",
  "(atual)", "publicada em", "não informada", "white-space: pre-wrap",
  "Importado automaticamente pelo sistema", "Sistema — Laboratório",
  "Copiar resultados", "copy-content-btn").
- R5: README do app atualizado (layout do detalhe, histórico colapsado);
  `markdownlint-cli2` limpo; `openspec validate lab-release-detail-layout
--strict` verde.

## Allowed files and blast radius

Novos arquivos permitidos:

- `apps/labresults/tests/test_release_detail_layout.py`.
- O próprio `slice-001-detail-layout-prompt.md`, checkboxes.

Integrações permitidas:

- `apps/labresults/templates/labresults/release_detail.html`.
- `scripts/tests/laboratory_browser/scenarios.mjs` (helper + chamadas nos
  três cenários + checks de navegação),
  `scripts/tests/laboratory_browser/scenarios_collapse.mjs` (seletor).
- `apps/labresults/README.md`.

Fora de escopo (não tocar): `views.py`, `urls.py`, modelos, migrations,
`services/*`, `patient_timeline.html`, `event_card_*`, `base.html`,
`base_app.html`, `components/_patient_context_summary.html`, `assets/`,
`static/`, `package.json`, fixtures do harness (`browser_fixture.py`,
`browser_grouping_fixture.py`), `laboratory_browser.mjs`,
`test_laboratory_browser_harness.mjs` (salvo se um check novo exigir).

## Failing-before plan

RED: `test_release_detail_layout` falha por ausência de breadcrumb, "Voltar",
`patient-context-summary`, do collapse `#lab-revision-history` e de
`#lab-current-results`. Guardar saídas antes de implementar. Os cenários de
browser só podem piorar (passam a exigir o controle), nunca regredir em
asserções antigas.

## Implementation constraints

TDD; menor mudança correta; template só renderiza o que `release_detail` já
entrega (`release`, `groups`, `show_group_headers`, `copy_text`). Sem
JavaScript novo: Collapse do `bootstrap.min.js` já carregado por `base.html`;
handler global de `.copy-content-btn` em `main-bundle.js`. Não persistir estado
de expansão (fechado a cada carga). Não alterar texto de cópia, agrupamento,
ordenação nem o conteúdo das linhas de revisão. Escapar todo conteúdo remoto
como hoje. Funções/testes curtos; arquivo de template ≤ 300 linhas.

<!-- markdownlint-disable MD013 -->

Acima de 300 linhas por arquivo, registrar plano de divisão; nunca ultrapassar 450. `scenarios.mjs` (≈340 após o helper) não recebe cenário novo.

<!-- markdownlint-enable MD013 -->

## Validation

Focused:

```bash
./scripts/test.sh apps.labresults.tests.test_release_detail_layout
./scripts/test.sh \
  apps.labresults.tests.test_presentation \
  apps.labresults.tests.test_presentation_grouping \
  apps.labresults.tests.test_revision_history
node --test scripts/tests/test_laboratory_browser_harness.mjs
```

Gates obrigatórios: AGENTS e coding standards; `./scripts/test.sh
apps.labresults apps.events`; `markdownlint-cli2` nos `.md` tocados. Runtime:
os quatro cenários em banco efêmero, um run-id por cenário, conforme
`../verification.md`.

Não executar jornadas/cleanup de verify-eqmd nem migrate no dev compartilhado.
Autorização do slice/ensaio e preflight são pré-requisito; falta de ambiente
ou permissão é bloqueio explícito. Não usar dados reais como evidência.

## Acceptance criteria

- [x] R1: testes novos do layout verdes, com RED registrado.
- [x] R2: detalhe no layout comum, cópia mantida, histórico colapsado sem JS.
- [x] R3: harness alinhado; quatro cenários verdes em Chrome real.
- [x] R4: suíte de `apps.labresults` e `apps.events` verde.
- [x] R5: README, lint e `openspec validate --strict` verdes.

## Escalation and evidence report

Retornar `BLOCKED_NEEDS_DECISION` se houver contradição, necessidade de
JavaScript novo, de alterar `views.py`, `base*.html`, assets, fixtures ou
arquivo fora da lista, ou se o partial de contexto do paciente exigir contexto
que a view não entrega. Relatório `/tmp/eqmd-slice-lab-007-report.md`: status,
R→evidência, arquivos, RED/GREEN, comandos/exit codes, runtime, limitações e
decisões pendentes.

## Worker handoff

Implementar somente S1 após autorização. Reconstruir contexto pelas
referências, seguir AGENTS, produzir evidências e parar. Não atualizar
`tasks.md`, commit, push, merge ou archive. Ao concluir, retornar
`READY_FOR_REVIEW` e `REPORT_PATH=/tmp/eqmd-slice-lab-007-report.md`; sem
runtime/gates necessários, retornar bloqueio com evidência.
