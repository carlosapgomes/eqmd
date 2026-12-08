# Browser verification — agrupamento e collapse do card

## Escopo

Este documento amplia o harness existente (`scripts/tests/laboratory_browser.mjs`
e módulos em `scripts/tests/laboratory_browser/`). Valem integralmente as
regras de isolamento, preflight, ownership e teardown de
`openspec/changes/archive/2026-11-30-add-hgproxy-laboratory-sync/verification.md`:
banco exclusivo `test_lab_browser_<run-id>`, snapshot de código verificado,
túnel loopback, Chrome real, login real, sem dado clínico real, sem migrate no
dev compartilhado. Nenhum módulo de runtime é redesenhado.

## Mudanças no harness por slice

### S1 — formato agrupado na cópia e na fixture

- `scenarios.mjs::buildExpectedCopyText(headerLocal, items)` passa a gerar
  cabeçalhos `[label]` (suprimidos com um só grupo) e a ordenar por
  `(exam_group_order, exam_item_order, name, id)`, com ausente → "Outros" no
  fim. É a réplica JS do contrato, não da implementação Python.
- `browser_fixture.py`: os três itens da liberação inicial passam a carregar
  classificação explícita em dois grupos (dois itens em "Hemograma", um em
  "Eletrólitos"); nomes, valores e asserções existentes (`valor <1>`, texto
  multiline, 4.500 caracteres, escape) não mudam. A liberação continua com 3
  itens, portanto permanece inline após S2.
- `scenarios.mjs` exporta `openAuthenticatedTimeline` para reuso.

### S2 — cenário `collapse`

- Novo módulo `scripts/tests/laboratory_browser/scenarios_collapse.mjs` com
  `runCollapseScenario`, importado e despachado por `laboratory_browser.mjs`
  (`SUPPORTED_SCENARIOS` ganha `collapse`).
- Novo estágio `materialize-long-release` em
  `apps/labresults/tests/browser_grouping_fixture.py`, acionado pelo driver
  por arquivo-sentinela e JSON atômico em `containerRoot`
  (`triggerStageInContainer`), como `apply-correction`/`run-command`:
  materializa uma segunda liberação com 6 itens em 3 grupos (um deles
  "Outros"), incluindo um item sem classificação, aplica uma atualização real
  pós-criação nessa liberação (preenchendo `last_content_update_at`) e devolve
  os itens esperados e o `event_pk`. `browser_fixture.py` apenas despacha o
  estágio.

## Execução definida

Depois de implementar cada slice, cada cenário com um run-id próprio (nunca
reutilizar banco entre runs):

```bash
node scripts/tests/laboratory_browser.mjs \
  --scenario initial --run-id <UUID> --allow-owned-test-db
node scripts/tests/laboratory_browser.mjs \
  --scenario correction --run-id <UUID> --allow-owned-test-db
node scripts/tests/laboratory_browser.mjs \
  --scenario command --run-id <UUID> --allow-owned-test-db
```

S1 reexecuta os três cenários acima para provar que o formato agrupado da
cópia e do detalhe não regrediu nenhum fluxo. S2 reexecuta os três e acrescenta:

```bash
node scripts/tests/laboratory_browser.mjs \
  --scenario collapse --run-id <UUID> --allow-owned-test-db
```

## Cenário `collapse` — asserções obrigatórias

1. A liberação curta (3 itens) renderiza inline, sem controle de expansão, e
   mantém os itens visíveis.
2. A liberação longa (6 itens) renderiza com o controle `aria-expanded="false"`
   e o contêiner de itens **não visível** (`isVisible() === false`), não
   apenas ausente de `innerText`.
3. O resumo mostra a contagem e os rótulos na ordem clínica, com "Outros" por
   último.
4. "Copiar resultados" acionado **com o contêiner fechado** coloca na área de
   transferência o texto completo agrupado, igual a `buildExpectedCopyText`
   para os 6 itens, com feedback de sucesso.
5. Ativar o controle expande in-place: contêiner visível, itens agrupados na
   mesma ordem da cópia, `aria-expanded="true"`, rótulo alterado.
6. "Ver detalhes" abre o detalhe com o mesmo agrupamento/ordem e o botão de
   copiar cujo texto é idêntico ao do card.
7. O badge "Atualizado em…" e a atribuição "Sistema — Laboratório" estão
   visíveis com o contêiner fechado.
8. Nenhum cartão de outro tipo na timeline muda de estrutura.

Screenshots: `collapse-closed.png`, `collapse-open.png`, `collapse-detail.png`.

## Evidência e critérios de aceite

Relatório do slice inclui comando/exit code, run-id, banco isolado, hashes
host/container, asserções, screenshots e confirmação de teardown, na raiz
externa do run. Falha de Chrome, Docker, túnel ou PostgreSQL requer diagnóstico
explícito; nunca migrar ou usar o dev compartilhado para obter verde.
