# S2 — Card colapsável na timeline

## Identity and objective

Change: `add-lab-clinical-grouping-and-card-collapse`. Slice ID: `lab-006`.
Tasks: `../tasks.md`, seção 2. Dependências: S1 (`lab-005`) aceito.
Colapsar por padrão, dentro do próprio card, a lista de resultados de
liberações com mais de quatro itens, mantendo resumo, ações e badge visíveis;
provar em browser real. Sem JavaScript próprio, sem alterar
`patient_timeline.html`, assets ou bundle.

## Read first

- `AGENTS.md`, `PROJECT_CONTEXT.md`, `docs/workflows/coding-standards.md`.
- `../proposal.md`, `../design.md` (D4, D6 e D7), `../verification.md`.
- `../specs/laboratory-results/spec.md` e o próprio prompt S2.
- Relatório S1 (`/tmp/sirhosp-slice-lab-005-report.md`), se disponível.
- `apps/labresults/services/presentation.py` (estado após S1),
  `apps/events/templates/events/partials/{event_card_base,event_card_labresult}.html`,
  `apps/events/views.py` (bloco `event_data`), `templates/base.html:78`.
- `apps/labresults/tests/{test_presentation_grouping,browser_fixture}.py`,
  `scripts/tests/laboratory_browser.mjs`,
  `scripts/tests/laboratory_browser/scenarios.mjs`,
  `scripts/tests/test_laboratory_browser_harness.mjs`.

## Requirements and planned evidence

- R1: `CARD_INLINE_ITEM_LIMIT = 4` em `presentation.py`; `attach_lab_presentation`
  define `event.lab_collapsed` (itens atuais acima do limite) e
  `event.lab_summary` (`"N resultados · Rótulo1, Rótulo2"` — rótulos únicos na
  ordem clínica, "Outros" por último); sem consulta adicional;
  `test_presentation_grouping` cobre 4 itens inline, 5 colapsado, resumo com
  rótulos ordenados e sem duplicata, e `data-content` completo nos dois casos.
- R2: partial do card consome `event.lab_groups` (anexado por
  `attach_lab_presentation` em S1) tanto no caminho inline quanto dentro do
  Bootstrap Collapse, exibindo cabeçalhos de grupo quando houver mais de um
  grupo (idêntico ao detalhe): botão
  `data-bs-toggle="collapse" data-bs-target="#lab-items-{{ event.pk }}"`,
  `aria-expanded="false"`, `aria-controls`; contêiner `.collapse` com esse id;
  "Ver detalhes", "Copiar resultados" e o badge "Atualizado em…" fora do
  collapse; troca de rótulo/ícone por CSS em `[aria-expanded]` (Bootstrap
  atualiza o atributo), sem JavaScript; caminho inline idêntico ao detalhe;
  `test_presentation_grouping` e `test_presentation` provem a estrutura e a
  suíte de `apps.events` segue verde.
- R3: cenário `collapse` em `scripts/tests/laboratory_browser/scenarios_collapse.mjs`
  despachado por `laboratory_browser.mjs` (`SUPPORTED_SCENARIOS`), estágio
  `materialize-long-release` em `tests/browser_grouping_fixture.py` (6 itens,
  3 grupos, um sem classificação, e uma atualização real pós-criação para
  preencher `last_content_update_at`), `browser_fixture.py` só despacha;
  `test_laboratory_browser_harness.mjs` aceita `collapse` e mantém a recusa de
  cenários futuros; asserções 1–8 de `../verification.md` comprovadas.
- R4: cenários `initial`, `correction` e `command` reexecutados sem regressão
  (a liberação da fixture tem 3 itens e permanece inline).
- R5: README do app atualizado com o comportamento do card, o limite e a
  relação com a cópia; `markdownlint-cli2` limpo; `./scripts/test.sh
apps.labresults apps.events` e `node --test` do harness verdes.

## Allowed files and blast radius

Novos arquivos permitidos:

- `scripts/tests/laboratory_browser/scenarios_collapse.mjs`.
- `apps/labresults/tests/browser_grouping_fixture.py`.

Integrações permitidas:

- `apps/events/templates/events/partials/event_card_labresult.html` (inclusive
  `{% block extra_css %}` com `<style>` escopado, se necessário).
- `apps/labresults/services/presentation.py` (constante, `lab_collapsed`,
  `lab_summary`; nenhuma mudança em `render_*`/`group_items`).
- `apps/labresults/tests/{test_presentation_grouping,browser_fixture}.py`.
- `scripts/tests/laboratory_browser.mjs`,
  `scripts/tests/laboratory_browser/scenarios.mjs` (somente exportações),
  `scripts/tests/test_laboratory_browser_harness.mjs`.
- `apps/labresults/README.md`.
- O próprio `slice-002-card-collapse-prompt.md`, checkboxes.

Fora de escopo (não tocar): `patient_timeline.html`, `event_card_base.html`,
`assets/`, `static/`, `webpack.config.js`, `package.json`; `views.py`,
modelos, migration, `release_detail.html`, qualquer `services/*` além de
`presentation.py`; handler `.copy-content-btn`; `patient_timeline` JS inline.

## Failing-before plan

RED: `test_presentation_grouping` falha por ausência de `lab_collapsed`,
`lab_summary` e do controle `aria-expanded` no HTML do card com 5+ itens;
`laboratory_browser.mjs --scenario collapse` falha por cenário não suportado;
teste do harness falha por `collapse` não aceito. Guardar saídas antes de
implementar.

## Implementation constraints

TDD; menor mudança correta. Lógica no serviço, template só renderiza. Sem
JavaScript novo: usar o Collapse do `bootstrap.min.js` já carregado por
`templates/base.html` e CSS para o rótulo. Não persistir estado de expansão
(fechado é o padrão a cada carga). Não alterar texto de cópia, agrupamento ou
ordenação entregues em S1. Manter o fallback legado tipo 4 inalterado. A
liberação curta da fixture não muda. Funções ≤ 25 linhas neste slice.

<!-- markdownlint-disable MD013 -->

Acima de 300 linhas por arquivo, registrar plano de divisão; nunca ultrapassar 450. `scenarios.mjs` (308) não recebe o cenário novo; `browser_fixture.py`
(408) só despacha o estágio.

<!-- markdownlint-enable MD013 -->

## Validation

Focused:

```bash
./scripts/test.sh \
  apps.labresults.tests.test_presentation_grouping \
  apps.labresults.tests.test_presentation apps.events
./scripts/typecheck.sh apps/labresults/services/presentation.py
docker exec eqmd_dev ruff check apps/labresults/services/presentation.py
node --test scripts/tests/test_laboratory_browser_harness.mjs
```

Gates obrigatórios: AGENTS e coding standards; `./scripts/test.sh
apps.labresults apps.events`; `markdownlint-cli2` nos `.md` tocados.
Runtime: os quatro cenários em banco efêmero, um run-id por cenário, conforme
`../verification.md`:

```bash
node scripts/tests/laboratory_browser.mjs \
  --scenario collapse --run-id <UUID> --allow-owned-test-db
node scripts/tests/laboratory_browser.mjs \
  --scenario initial --run-id <UUID> --allow-owned-test-db
node scripts/tests/laboratory_browser.mjs \
  --scenario correction --run-id <UUID> --allow-owned-test-db
node scripts/tests/laboratory_browser.mjs \
  --scenario command --run-id <UUID> --allow-owned-test-db
```

Não executar jornadas/cleanup de verify-eqmd nem migrate no dev compartilhado.
Autorização do slice/ensaio e preflight são pré-requisitos; falta de ambiente
ou permissão é bloqueio explícito. Não usar dados reais como evidência.

## Acceptance criteria

- [ ] R1: limite, `lab_collapsed` e `lab_summary` no serviço, sem query extra.
- [ ] R2: card com Collapse, `aria-expanded`/`aria-controls`, ações e badge
      fora, rótulo alternável por CSS, sem JavaScript novo.
- [ ] R3: cenário `collapse` provado em Chrome real com asserções 1–8,
      screenshots e teardown confirmado.
- [ ] R4: cenários existentes reexecutados sem regressão.
- [ ] R5: README atualizado; suíte, harness e Markdown lint verdes.

## Escalation and evidence report

Retornar `BLOCKED_NEEDS_DECISION` se houver contradição, necessidade de
JavaScript novo, de alterar `patient_timeline.html`, assets/bundle, `views.py`
ou arquivo fora da lista, ou se o Collapse não estiver disponível no template
base. Relatório `/tmp/sirhosp-slice-lab-006-report.md`: status, R→evidência,
arquivos, RED/GREEN, comandos/exit codes, runtime, limitações e decisões
pendentes.

## Worker handoff

Implementar somente S2 após autorização e S1 aceito. Reconstruir contexto
pelas referências, seguir AGENTS, produzir evidências e parar. Não atualizar
`tasks.md`, outros slices, commit, push, merge ou archive. Ao concluir,
retornar `READY_FOR_REVIEW` e
`REPORT_PATH=/tmp/sirhosp-slice-lab-006-report.md`; sem runtime/gates
necessários, retornar bloqueio com evidência.
