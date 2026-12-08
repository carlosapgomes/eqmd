# Proposal: add-lab-clinical-grouping-and-card-collapse

## Why

Os resultados laboratoriais importados do hgproxy chegam ao EquipeMed como uma
lista plana de itens por liberação. O card da timeline e a tela de detalhe
ordenam alfabeticamente por `current_name` (`presentation.py` e
`views.py::release_detail`), então um mesmo instante de liberação exibe
hemograma, eletrólitos, coagulograma e bioquímica intercalados. O texto de
"Copiar resultados" segue a mesma ordem e é montado em dois lugares duplicados
(`build_copy_text` e o bloco inline de `attach_lab_presentation`). Com ~13,5
exames por liberação observados na origem, o card ocupa grande espaço vertical
na timeline, cuja função principal é a leitura cronológica.

A change `clinical-laboratory-grouping` do hgproxy passa a entregar, em cada
resultado de `/laboratory-results` e `/laboratory-changes`, a classificação
clínica calculada por um catálogo central: `exam_group`, `exam_group_label`,
`exam_group_order` e `exam_item_order`, com fallback explícito `outros`
(`999`/`999`), sem migration nem novas revisões na origem. O EquipeMed hoje
ignora esses campos (o parser só lê chaves conhecidas) e não possui catálogo
próprio.

## What Changes

- **Contrato aditivo e opcional:** `RemoteRevisionItem` expõe os quatro campos
  de classificação como opcionais (`None` quando ausentes), fora da igualdade
  do dataclass; payload antigo do hgproxy continua válido, sem dependência de
  ordem de deploy.
- **Persistência somente na projeção atual:** `LaboratoryResult` ganha quatro
  colunas nullable; `LaboratoryResultRevision` não muda; a classificação não
  entra em `decide_existing_revision` nem dispara "Atualizado em…".
- **Apresentação unificada:** um único módulo (`presentation.py`) define a
  chave de ordenação `(exam_group_order, exam_item_order, current_name,
external_result_id)`, o agrupamento com ausente/`NULL` → "Outros" no fim, e
  o renderizador de linhas usado pelo card, pela cópia do card, pela cópia do
  detalhe e pelas duas listas do detalhe.
- **Texto de cópia agrupado:** cabeçalhos `[Grupo]` em linha própria,
  suprimidos quando há um só grupo; linhas de item continuam `Nome: Valor`.
- **Detalhe agrupado:** "Resultados atuais" e "Histórico de revisões" seguem
  o mesmo agrupamento e ordenação; a tela ganha o botão "Copiar resultados"
  com texto idêntico ao do card.
- **Card colapsável:** com mais de 4 itens, a lista fica em um Bootstrap
  Collapse fechado por padrão, com resumo (`N resultados · Grupos…`) e botão
  com `aria-expanded`/`aria-controls`; "Ver detalhes", "Copiar resultados" e
  o badge "Atualizado em…" permanecem fora do collapse. Sem JavaScript próprio;
  sem alterar `patient_timeline.html`, assets ou bundle.
- **Harness de browser:** `buildExpectedCopyText` passa ao formato agrupado, a
  fixture sintética passa a carregar classificação em dois grupos e um cenário
  `collapse` é adicionado em módulo próprio.

## Out of Scope

- Catálogo clínico local ou qualquer inferência de grupo no EquipeMed.
- Backfill da classificação de linhas já importadas (permanecem `NULL` e são
  exibidas como "Outros").
- Unidade, referência ou material (continuam não inventadas).
- Ordenação do feed/snapshot, cursores, sync, comando ou cron.
- Mudanças em `assets/`, no bundle webpack, em `patient_timeline.html` ou no
  handler genérico `.copy-content-btn`.
- CHANGELOG e notas de release.

## Capabilities

### Modified Capabilities

- `laboratory-results`: classificação clínica como metadado de apresentação
  fornecido pela origem, cópia agrupada, detalhe agrupado e card colapsável.

## Impact

- Código: `apps/labresults/contracts.py`, `views.py`,
  `services/{presentation,releases,checkpoints}.py`,
  `services/materialization.py` (extraído), `models/releases.py`,
  `migrations/0003_laboratoryresult_clinical_group.py`,
  `templates/labresults/release_detail.html`,
  `apps/events/templates/events/partials/event_card_labresult.html`, testes
  (`test_grouping_contract.py`, `test_presentation_grouping.py`,
  `browser_grouping_fixture.py` novos; `helpers.py`, `browser_fixture.py`
  ajustados) e harness (`scripts/tests/laboratory_browser.mjs`,
  `laboratory_browser/scenarios.mjs`, `laboratory_browser/scenarios_collapse.mjs`
  novo, `test_laboratory_browser_harness.mjs`).
- Banco: uma migration aditiva com quatro colunas nullable em
  `labresults_result`; aplicação no dev compartilhado exige aprovação.
- Compatibilidade hgproxy: nenhuma dependência de ordem de deploy.
