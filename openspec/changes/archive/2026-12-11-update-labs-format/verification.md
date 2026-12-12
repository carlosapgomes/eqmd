# Browser verification — formato horizontal

## Escopo

Este documento amplia o harness existente (`scripts/tests/laboratory_browser.mjs`
e módulos em `scripts/tests/laboratory_browser/`). Valem integralmente as
regras de isolamento, preflight, ownership e teardown de
`openspec/changes/archive/2026-11-30-add-hgproxy-laboratory-sync/verification.md`:
banco exclusivo `test_lab_browser_<run-id>`, snapshot de código verificado,
túnel loopback, Chrome real, login real, sem dado clínico real, sem migrate no
dev compartilhado. Não usar jornadas, scaffold ou cleanup da skill
`verify-eqmd`. Nenhum módulo de runtime é redesenhado.

## Mudanças no harness (S3)

### Oráculo do texto de cópia

- `scenarios.mjs::buildExpectedCopyText(headerLocal, items)` passa a ter os
  dois layouts, como réplica do contrato e não da implementação Python:
  horizontal quando todos os itens têm `exam_short_name` do tipo string
  (rótulo = nome curto; se só tem espaços, `name`), com a linha
  `"Rótulo: valor"` unida por `"; "` e terminada por `";"`; agrupado caso
  contrário, como hoje. A ordenação por `(exam_group_order, exam_item_order,
name, external_result_id)` continua compartilhada.

### Estágio da fixture

- Novo módulo `apps/labresults/tests/browser_horizontal_fixture.py` com o
  estágio `materialize-horizontal-releases`, acionado pelo driver por
  arquivo-sentinela e JSON atômico em `containerRoot`
  (`triggerStageInContainer`), no padrão de `materialize-long-release`.
  `browser_fixture.py` apenas despacha o estágio em `_poll_stage`.
- O estágio cria, para o paciente do ensaio e pelo caminho real de sync
  (snapshot via `FakeHttpTransport`, com `exam_short_name` no payload), em
  instantes distintos dos já usados pelos outros estágios:
  - `short`: linha de até 110 caracteres (por exemplo cerca de 100), todos os
    itens com nome curto, classificação em grupos clínicos;
  - `long`: a liberação-referência do owner, 17 itens com nome curto e linha de
    ~172 caracteres (`RNI` e `PCR` sem classificação), portanto acima do
    limite de 110.
- O JSON `horizontal-releases.json` devolve `short` e `long`, cada um com
  `event_pk`, `expected_header_local`, `expected_items` (incluindo
  `exam_short_name`), `expected_summary` e `line_chars`.

### Cenário `horizontal`

- Novo módulo `scripts/tests/laboratory_browser/scenarios_horizontal.mjs` com
  `runHorizontalScenario`, importado e despachado por `laboratory_browser.mjs`
  (`SUPPORTED_SCENARIOS` e `SCENARIO_HANDLERS` ganham `horizontal`;
  `result.horizontal` recebe o resultado). O driver passa
  `triggerHorizontalReleases` no padrão de `triggerLongRelease`.

## Execução definida

Depois de implementar o slice, cada cenário com um run-id próprio (nunca
reutilizar banco entre runs):

```bash
node scripts/tests/laboratory_browser.mjs \
  --scenario horizontal --run-id <UUID> --allow-owned-test-db
node scripts/tests/laboratory_browser.mjs \
  --scenario initial --run-id <UUID> --allow-owned-test-db
node scripts/tests/laboratory_browser.mjs \
  --scenario correction --run-id <UUID> --allow-owned-test-db
node scripts/tests/laboratory_browser.mjs \
  --scenario command --run-id <UUID> --allow-owned-test-db
node scripts/tests/laboratory_browser.mjs \
  --scenario collapse --run-id <UUID> --allow-owned-test-db
```

Os quatro cenários já existentes usam liberações sem nome curto e provam que o
layout agrupado não regrediu.

## Cenário `horizontal` — asserções obrigatórias

O cenário começa no viewport de 360×800 (celular), executa as asserções 1–7,
mede as linhas, e passa para 1280×800 (desktop), onde executa as asserções
8–10 e mede de novo.

1. As liberações sem nome curto (a liberação inicial de três itens e o card
   legado) não mudam: nenhum `.lab-horizontal-text`, estrutura e ações como
   hoje.
2. Card curto: exatamente um `.lab-horizontal-text`, com `textContent` idêntico
   à linha esperada (o texto de `buildExpectedCopyText` sem a linha do
   cabeçalho); nenhum `h4`, nenhum `ul`, nenhum controle de expansão; "Ver
   detalhes" e "Copiar resultados" presentes.
3. Card longo, no celular: controle com `aria-expanded="false"` e
   `aria-controls="lab-items-<pk>"`; contêiner `#lab-items-<pk>` presente com a
   linha e **não visível** (`isVisible() === false`), não apenas ausente de
   `innerText`; resumo igual a `expected_summary` (`"17 resultados"`, sem
   `"·"`), visível; badge "Atualizado em…" (se houver) e a atribuição
   "Sistema — Laboratório" visíveis.
4. "Copiar resultados" acionado com o contêiner fechado coloca na área de
   transferência o texto completo esperado (cabeçalho e linha), com feedback de
   sucesso.
5. Ativar o controle, no celular, expande in-place: contêiner visível,
   `aria-expanded="true"`, rótulo alterado, `.lab-horizontal-text` igual à
   linha esperada.
6. Detalhe (curto e longo): `#lab-current-results .lab-horizontal-text` igual à
   linha esperada e nenhum `h3` dentro de `#lab-current-results`; após expandir
   `#lab-revision-history`, os `h3` aparecem na ordem clínica e os nomes
   completos estão presentes; a cópia do detalhe é idêntica à do card.
7. Medição de linhas a 360 px registrada conforme a seção seguinte.
8. Em 1280×800, o card longo mostra `.lab-horizontal-text` **visível sem
   nenhuma interação**, ainda que o servidor o tenha marcado como colapsado
   (`aria-expanded="false"` no controle).
9. Em 1280×800, o controle de expansão e o resumo do card longo não estão
   visíveis (`display: none` pela regra CSS).
10. Em 1280×800, nenhum cartão de outro tipo muda de estrutura, e a medição de
    linhas é registrada.

Screenshots: `horizontal-card.png`, `horizontal-long-closed.png`,
`horizontal-long-open.png`, `horizontal-detail.png`, `horizontal-360.png`,
`horizontal-desktop.png`.

## Medição do limite de caracteres

Objetivo: confirmar em Chrome real que 110 caracteres mantém até quatro linhas
no celular e que a regra CSS mostra o texto no desktop.

Método, sem elemento sintético:

1. Viewport de 360×800; recarregar a timeline; expandir o card longo.
2. Para cada `.lab-horizontal-text` dos cards curto e longo, ler
   `getBoundingClientRect().height` e o `line-height` computado; registrar
   `lines = Math.round(height / lineHeight)` e `chars = textContent.length`.
3. Repetir em 1280×800.
4. Gravar tudo em `result.horizontal.measurements` (viewport, `chars`,
   `lines` e caracteres por linha para curto e longo) e no relatório do slice.

Critério:

- Card curto (dentro do limite): não colapsado e até quatro linhas a 360 px.
- Card longo (a referência do owner, acima do limite): colapsado no celular e
  com cinco ou mais linhas a 360 px; visível sem interação a 1280 px.

Se algum falhar, o worker para com `BLOCKED_NEEDS_DECISION`, anexando as
medidas e os screenshots. Ele não ajusta a constante, a spec nem os testes por
conta própria.

## Evidência e critérios de aceite

Relatório do slice inclui comando/exit code, run-id, banco isolado, hashes
host/container, asserções, medidas, screenshots e confirmação de teardown, na
raiz externa do run. Falha de Chrome, Docker, túnel ou PostgreSQL requer
diagnóstico explícito; nunca migrar ou usar o dev compartilhado para obter
verde.
