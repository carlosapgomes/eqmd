# S1 — Classificação persistida e apresentação unificada

## Identity and objective

Change: `add-lab-clinical-grouping-and-card-collapse`. Slice ID: `lab-005`.
Tasks: `../tasks.md`, seção 1. Dependências: nenhuma.
Persistir a classificação clínica fornecida pelo hgproxy somente na projeção
atual do resultado e entregar **uma** ordenação/agrupamento para a cópia e as
duas listas da tela de detalhe, além da ordenação clínica de `event.lab_items`,
de `event.lab_groups` e do texto de cópia agrupado por `[Grupo]` no card
(`event.lab_copy_text`). Cabeçalhos visuais de grupo e collapse em
`event_card_labresult.html` ficam para S2 (em S1 o card mantém lista plana na
ordem clínica).

## Read first

- `AGENTS.md`, `PROJECT_CONTEXT.md`, `docs/workflows/coding-standards.md`.
- `../proposal.md`, `../design.md` (D1–D5 e D8), `../verification.md`.
- `../specs/laboratory-results/spec.md` e o próprio prompt S1.
- `openspec/specs/laboratory-results/spec.md` (versão canônica atual).
- Contexto da origem, somente leitura:
  `/projects/dev/hgproxy/openspec/changes/clinical-laboratory-grouping/`.
- `apps/labresults/{contracts.py,views.py}`, `services/{presentation,releases,
checkpoints,preview}.py`, `models/releases.py`, `migrations/0002_*.py`,
  `templates/labresults/release_detail.html`,
  `apps/events/templates/events/partials/event_card_labresult.html`.
- `apps/labresults/tests/{helpers,test_presentation,test_models}.py`,
  `browser_fixture.py`; `scripts/tests/laboratory_browser/scenarios.mjs`.

## Requirements and planned evidence

- R1: contrato aceita `exam_group`, `exam_group_label`, `exam_group_order` e
  `exam_item_order` como opcionais (`None`), fora da igualdade do dataclass;
  payload sem os campos parseia como hoje; `test_grouping_contract` prova
  com/sem campos e que `!=` entre itens ignora a classificação.
- R2: quatro colunas nullable em `LaboratoryResult`, nenhuma em
  `LaboratoryResultRevision`; escritas na criação e reescritas só junto de
  `current_name`/`current_value`; reentrega idêntica reclassificada é
  `unchanged`, sem erro e sem `last_content_update_at`; `test_grouping_contract`
  e `test_models` provam nullabilidade, persistência e ausência de escrita.
- R3: materialização inicial extraída de `services/releases.py` para
  `services/materialization.py` com reexportação dos nomes públicos;
  `releases.py` abaixo de 450 linhas; importações existentes seguem válidas;
  `test_models`, `test_revision_history`, `test_bootstrap` e `test_command`
  passam sem mudança de import.
- R4: `presentation.py` expõe `group_sort_key`, `group_items`,
  `render_result_lines`, `render_release_lines`; `build_copy_text` e
  `attach_lab_presentation` usam o mesmo renderizador (bloco inline removido);
  `attach_lab_presentation` mantém `event.lab_items` na ordem clínica e anexa
  `event.lab_groups` (de `group_items`); `release_detail` entrega `groups` e
  `copy_text`; botão de copiar no detalhe com texto idêntico ao card;
  `test_presentation_grouping` cobre ordem clínica (incluindo ordem `0`),
  ausente→"Outros" no fim, alias com mesmo `order`, valor multiline contendo
  rótulo, grupo único sem cabeçalho, oráculo card==detalhe==`build_copy_text` e
  orçamento de ≤3 queries; `test_presentation` continua verde.
- R5: harness alinhado (`buildExpectedCopyText` agrupado, fixture com
  classificação em dois grupos preservada em `expected_items` e na correção,
  `openAuthenticatedTimeline` exportado, testes unitários de
  `buildExpectedCopyText` agrupado em `test_laboratory_browser_harness.mjs`);
  `node --test` do harness e cenários `initial`, `correction`, `command` em
  banco efêmero conforme `../verification.md`.
- R6: README do app descreve a superfície nova, o trade-off de classificação
  obsoleta e o formato da cópia; `markdownlint-cli2` limpo nos `.md` tocados.

## Allowed files and blast radius

Novos arquivos permitidos:

- `apps/labresults/services/materialization.py`.
- `apps/labresults/migrations/0003_laboratoryresult_clinical_group.py`.
- `apps/labresults/tests/{test_grouping_contract,test_presentation_grouping}.py`.
- `apps/labresults/tests/grouping_helpers.py`, somente se `**extra` em
  `helpers.py` não bastar.

Integrações permitidas:

- `apps/labresults/contracts.py` (campos, `_opt_int`).
- `apps/labresults/models/releases.py` e `apps/labresults/views.py`.
- `apps/labresults/services/{presentation,releases,checkpoints}.py`.
- `apps/labresults/templates/labresults/release_detail.html`.
- `apps/labresults/tests/{helpers,test_presentation,browser_fixture}.py`:
  `helpers.py` somente `**extra` em `make_items`, `make_revision_payload` e
  `make_feed_change`; `test_presentation.py` somente estender
  `test_copy_text_complete_and_sorted`; `browser_fixture.py` classificação dos
  três itens iniciais, repasse em `handshake["expected_items"]` e preservação/
  repasse em `_apply_browser_correction` (`make_feed_change` e
  `expected_items_after_correction`).
- `scripts/tests/laboratory_browser/scenarios.mjs`: `buildExpectedCopyText` e
  exportação de `openAuthenticatedTimeline`.
- `scripts/tests/test_laboratory_browser_harness.mjs`: testes unitários para
  `buildExpectedCopyText` agrupado.
- `apps/labresults/README.md`.
- O próprio `slice-001-clinical-grouping-and-rendering-prompt.md`, checkboxes.

Fora de escopo (não tocar): `event_card_labresult.html` e qualquer template
de `apps/events`; `patient_timeline.html`; `assets/`, `static/`, webpack;
`services/{client,http_transport,bootstrap,incremental,enrichment,selection,
locking,runner,reporting,preview}.py`; `management/`; `apps/labresults/urls.py`;
a decision tuple em `decide_existing_revision`; `check_immutable_association`;
comando, cron, `LAB_RESULTS_SYNC_ENABLED`. Se um teste existente fixar o
formato alfabético antigo da cópia, alterar apenas essa asserção e registrar.

## Failing-before plan

RED: `test_grouping_contract` falha por `AttributeError` nos campos novos e
por `FieldError` nas colunas; `test_presentation_grouping` falha por ausência
de `group_items`, por texto sem `[Hemograma]`, por ordem alfabética e por não
existir botão de copiar no detalhe; `buildExpectedCopyText` atual não produz
cabeçalhos. Guardar saídas antes de implementar.

## Implementation constraints

TDD; menor mudança correta. Migration criada, **não aplicada** no dev
compartilhado sem aprovação; `./scripts/test.sh` aplica no banco de teste.
Extração de `releases.py` é obrigatória antes de adicionar campos (438 linhas
hoje cruzariam 450). Nenhum catálogo local; nenhum backfill; ausente/`NULL`
vira "Outros" só na apresentação. Ordenação em Python pela chave única; o
`order_by` do queryset vira ordem estável de pré-carregamento. Rótulos chegam
verbatim da origem; nenhum `|safe`. Preservar o orçamento de consultas, o
escape e o fallback legado tipo 4. `preview.py` não muda (dry-run não
persiste). Funções ≤ 25 linhas neste slice.

<!-- markdownlint-disable MD013 -->

Acima de 300 linhas por arquivo, registrar plano de divisão; nunca ultrapassar 450. `contracts.py` permanece abaixo de 450; o plano de extrair `_parse_*`
para `services/schema.py` continua documentado no README.

<!-- markdownlint-enable MD013 -->

## Validation

Focused:

```bash
./scripts/test.sh \
  apps.labresults.tests.test_grouping_contract \
  apps.labresults.tests.test_presentation_grouping \
  apps.labresults.tests.test_presentation \
  apps.labresults.tests.test_models \
  apps.labresults.tests.test_revision_history \
  apps.labresults.tests.test_bootstrap apps.labresults.tests.test_command
./scripts/typecheck.sh apps/labresults
docker exec eqmd_dev ruff check apps/labresults
node --test scripts/tests/test_laboratory_browser_harness.mjs
```

Gates obrigatórios: AGENTS e coding standards; testes imediatamente após
alteração de código; `./scripts/test.sh apps.labresults apps.events`;
`markdownlint-cli2` nos `.md` tocados. Runtime: cenários `initial`,
`correction` e `command` em banco efêmero, um run-id por cenário, conforme
`../verification.md`:

```bash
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

- [ ] R1: campos opcionais no contrato, fora da igualdade; payload antigo ok.
- [ ] R2: colunas só na projeção atual; reclassificação não é conflito nem
      "Atualizado em…".
- [ ] R3: `materialization.py` extraído com reexportação; `releases.py` < 450.
- [ ] R4: uma chave/um renderizador; cópia agrupada; detalhe agrupado com
      cópia idêntica ao card; ≤3 queries preservado.
- [ ] R5: harness alinhado; `node --test` e três cenários verdes em banco
      efêmero com teardown confirmado.
- [ ] R6: README atualizado; Markdown lint limpo.

## Escalation and evidence report

Retornar `BLOCKED_NEEDS_DECISION` se houver contradição, pedido para aplicar
a migration no dev compartilhado, necessidade de catálogo local, de alterar
assets/bundle ou de tocar arquivo fora da lista. Relatório
`/tmp/sirhosp-slice-lab-005-report.md`: status, R→evidência, arquivos,
RED/GREEN, comandos/exit codes, runtime, limitações e decisões pendentes.

## Worker handoff

Implementar somente S1 após autorização. Reconstruir contexto pelas
referências, seguir AGENTS, produzir evidências e parar. Não atualizar
`tasks.md`, outros slices, commit, push, merge ou archive. Ao concluir,
retornar `READY_FOR_REVIEW` e
`REPORT_PATH=/tmp/sirhosp-slice-lab-005-report.md`; sem runtime/gates
necessários, retornar bloqueio com evidência.
