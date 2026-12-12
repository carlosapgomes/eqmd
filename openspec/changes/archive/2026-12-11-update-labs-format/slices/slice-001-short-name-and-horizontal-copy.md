# S1 — Nome curto persistido, cópia horizontal e detalhe

## Identity and objective

Change: `update-labs-format`. Slice ID: `lab-008`. Tasks: `../tasks.md`, seção 1.
Dependências: nenhuma.

Persistir o nome curto fornecido pelo hgproxy somente na projeção atual do
resultado e entregar o layout horizontal no texto de cópia (card e detalhe) e
em "Resultados atuais" do detalhe. Liberações com algum item sem nome curto
continuam integralmente no layout agrupado. Estado intermediário conhecido e
aceito: o card da timeline ainda renderiza a lista agrupada, enquanto o seu
botão de copiar já entrega o texto do layout da liberação; S2 (`lab-009`)
alinha o card.

## Read first

- `AGENTS.md`, `PROJECT_CONTEXT.md`, `docs/workflows/coding-standards.md`.
- `../proposal.md`, `../design.md` (D1–D5, D7 e D8), `../verification.md`.
- `../specs/laboratory-results/spec.md` e o próprio prompt S1.
- `openspec/specs/laboratory-results/spec.md` (versão canônica atual).
- Contexto da origem, somente leitura e se disponível:
  `/projects/dev/hgproxy/openspec/changes/archive/2026-12-10-short-laboratory-exam-labels/design.md`.
- `apps/labresults/contracts.py`, `models/releases.py`, `views.py`,
  `services/{presentation,releases,checkpoints,materialization}.py`,
  `migrations/0003_laboratoryresult_clinical_group.py`,
  `templates/labresults/release_detail.html`.
- `apps/labresults/tests/{helpers,test_grouping_contract,test_presentation,
test_presentation_grouping,test_release_detail_layout}.py`.

## Requirements and planned evidence

- R1: `RemoteRevisionItem.exam_short_name: str | None`, lido por `_opt_str` e
  declarado com `field(compare=False, default=None)`; `parse_snapshot_page` e
  `parse_feed_page` aceitam payload com e sem a chave; valor que não seja
  string levanta `LabSchemaError`; a igualdade entre itens ignora o campo.
  Evidência: `test_short_name_contract.py`.
- R2: coluna nullable `LaboratoryResult.exam_short_name`
  (`CharField(max_length=500, null=True, blank=True)`, migration `0004`
  aditiva); nenhuma coluna em `LaboratoryResultRevision`; o valor é repassado
  por `_to_release_items`, `_MaterializedItem`/`_normalize_single_item`,
  `_RevisionItem`, `_create_result_with_revision` e
  `_update_result_projection` (inclusive em `update_fields`); escrito na
  criação e reescrito somente quando `update_current`; reentrega da mesma
  revisão com nome curto diferente, via `sync_patient_context_incremental`, é
  `noop`, sem `last_content_update_at` e sem regravação. Evidência:
  `test_short_name_contract.py`.
- R3: `presentation.py` expõe `uses_horizontal_layout(items)` (verdadeiro só
  com ao menos um item e todos com `exam_short_name is not None`),
  `result_label(result)` (nome curto com algum caractere não-espaço; senão
  `current_name`) e `render_horizontal_line(items)` (`"Rótulo: valor"` unidos
  por `"; "`, terminados por `";"`); `render_release_lines` devolve
  `[cabeçalho, linha]` no layout horizontal e o texto atual no agrupado;
  liberação sem itens devolve só o cabeçalho; a ordem é `group_items` achatada
  nos dois layouts; `build_copy_text` produz exatamente o formato de D5 para a
  liberação-referência (os 17 itens do exemplo do owner, com a classificação do
  catálogo da origem: `RNI` e `PCR` não classificados, por último, ordenados
  por nome); valor com quebra de linha, `;`, `<` e aspas sai verbatim.
  Evidência: `test_horizontal_presentation.py`.
- R4: `attach_lab_presentation` anexa `event.lab_horizontal` e
  `event.lab_horizontal_text` (a linha de itens, sem cabeçalho) e mantém
  `event.lab_copy_text` pelo mesmo renderizador; `_clear_lab_event` limpa os
  dois atributos; `lab_groups`, `lab_items`, `lab_collapsed` e `lab_summary`
  não mudam de regra neste slice; orçamento de três consultas preservado.
  Evidência: `test_horizontal_presentation.py`.
- R5: `release_detail` entrega `horizontal_layout` e `horizontal_text` no
  contexto; com layout horizontal, `#lab-current-results` contém um único
  `.lab-horizontal-text` com a linha de itens e nenhum `h3`; o histórico de
  revisões continua agrupado, com títulos quando há mais de um grupo e com os
  nomes completos; o `data-content` do botão de copiar é idêntico a
  `build_copy_text(release)` e ao `data-content` do card; com layout agrupado
  o HTML não muda. Evidência: `test_horizontal_presentation.py`;
  `test_release_detail_layout.py`, `test_presentation_grouping.py` e
  `test_presentation.py` verdes sem alteração de asserção.
- R6: README do app descreve o nome curto (metadado da origem, sem tabela
  local, sem backfill, congelado na escrita), os dois layouts, a regra de
  degradação e o formato horizontal da cópia; `markdownlint-cli2` limpo;
  `openspec validate update-labs-format --strict` verde.
- R7 (emenda E1, autorizada na execução): os decodificadores JSON privados
  (`_req_*`, `_opt_*`, `_parse_dt`, `_as_dict`, `_parse_meta`, `_build_*`,
  `_parse_item`, `_parse_feed_change`) e os parsers públicos
  (`parse_snapshot_page`, `parse_feed_page`) passam a viver em
  `services/schema.py`; `contracts.py` continua exportando os dois parsers
  públicos sem import circular, de modo que nenhum importador muda;
  `contracts.py` termina abaixo de 450 linhas; sem mudança de comportamento,
  de ordem de validação, de mensagem ou de código de erro; funções movidas
  sem alteração de conteúdo não contam como modificadas. Evidência: suítes
  existentes verdes sem alteração de asserção, inventário dos importadores de
  `apps.labresults.contracts` inalterado e contagem de linhas nos gates.

## Allowed files and blast radius

Novos arquivos permitidos:

- `apps/labresults/migrations/0004_laboratoryresult_exam_short_name.py`.
- `apps/labresults/tests/test_short_name_contract.py`.
- `apps/labresults/tests/test_horizontal_presentation.py`.
- `apps/labresults/services/schema.py` (emenda E1 autorizada na execução:
  extração dos decodificadores JSON de `contracts.py`; ver `../design.md`).

Integrações permitidas:

- `apps/labresults/contracts.py` (campo e leitura por `_opt_str`; emenda E1:
  mantém DTOs, erros, `JsonDict`, constantes, `HgproxyClientConfig`,
  `HttpResponse` e a reexportação de `parse_snapshot_page` e
  `parse_feed_page`).
- `apps/labresults/models/releases.py` (coluna).
- `apps/labresults/services/checkpoints.py` (`_to_release_items`).
- `apps/labresults/services/materialization.py` (`_MaterializedItem`,
  `_normalize_single_item`).
- `apps/labresults/services/releases.py` (`_RevisionItem`,
  `_create_result_with_revision`, `_update_result_projection`).
- `apps/labresults/services/presentation.py` (funções novas, despacho de
  `render_release_lines`, `attach_lab_presentation`, `_clear_lab_event`).
- `apps/labresults/views.py` (contexto).
- `apps/labresults/templates/labresults/release_detail.html` (somente o cartão
  "Resultados atuais").
- `apps/labresults/README.md`.
- O próprio `slice-001-short-name-and-horizontal-copy-prompt.md`, checkboxes.

Fora de escopo (não tocar): `event_card_labresult.html` e qualquer template de
`apps/events`; `patient_timeline.html`; `assets/`, `static/`, webpack;
`services/{client,http_transport,bootstrap,incremental,enrichment,selection,
locking,runner,reporting,preview}.py`; `management/`; `apps/labresults/urls.py`;
a tupla de `decide_existing_revision`; `check_immutable_association`;
`tests/helpers.py` (`exam_short_name` entra por `**extra`); `scripts/tests/**`;
`CARD_INLINE_ITEM_LIMIT`, `lab_collapsed` e `lab_summary` (S2). Se um teste
existente fora da lista fixar comportamento que precisa mudar, parar e
reportar em vez de alterá-lo.

## Failing-before plan

RED: `test_short_name_contract` falha por `AttributeError` em
`exam_short_name` do item parseado, por `FieldError`/`AttributeError` ao
acessar a coluna e porque `materialize_release` ignora a chave hoje;
`test_horizontal_presentation` falha por `ImportError` ao importar
`uses_horizontal_layout` e por o detalhe não conter `.lab-horizontal-text`.
Guardar saídas antes de implementar. E1: antes da extração,
`wc -l apps/labresults/contracts.py` dá 465 (acima de 450).

## Implementation constraints

TDD; menor mudança correta. Migration criada, **não aplicada** no dev
compartilhado sem aprovação; `./scripts/test.sh` aplica no banco de teste.
Nenhum catálogo local; nenhum backfill; `NULL` degrada a liberação inteira ao
layout agrupado. Rótulos e valores verbatim; nenhum `|safe`; cabeçalho da cópia
inalterado. Não alterar regras de colapso/resumo nem o card (S2). Funções de
produção definidas ou modificadas ≤ 25 linhas neste slice; métodos de teste
seguem os limites padrão do projeto (interpretação registrada pelo owner na
execução, D4; ver `../design.md`, E2); sem argumento booleano de flag (dividir
funções).
`contracts.py` abaixo de 450 linhas e `presentation.py` abaixo de 300.
Sem `# noqa` novo sem justificativa no relatório; sem `Any` novo sem
justificativa.

## Validation

Focused:

```bash
./scripts/test.sh \
  apps.labresults.tests.test_short_name_contract \
  apps.labresults.tests.test_horizontal_presentation \
  apps.labresults.tests.test_presentation \
  apps.labresults.tests.test_presentation_grouping \
  apps.labresults.tests.test_grouping_contract \
  apps.labresults.tests.test_release_detail_layout \
  apps.labresults.tests.test_revision_history
./scripts/typecheck.sh apps/labresults
docker exec eqmd_dev ruff check apps/labresults
openspec validate update-labs-format --strict
test "$(wc -l < apps/labresults/contracts.py)" -lt 450
```

Gates obrigatórios: AGENTS e coding standards; testes imediatamente após
alteração de código; `./scripts/test.sh apps.labresults apps.events`;
`markdownlint-cli2` nos `.md` tocados. Sem evidência de runtime neste slice: a
verificação em browser é S3 (`../verification.md`). Não migrar o dev
compartilhado nem usar dados reais.

## Acceptance criteria

- [ ] R1: campo opcional no contrato, fora da igualdade; payload antigo ok.
- [ ] R2: coluna só na projeção atual, com o ciclo de vida da classificação.
- [ ] R3: dois layouts por um renderizador; texto horizontal exato; `NULL`
      degrada a liberação; valores verbatim.
- [ ] R4: `lab_horizontal` e `lab_horizontal_text` no evento; ≤3 consultas.
- [ ] R5: detalhe no layout da liberação, histórico agrupado inalterado,
      cópia card==detalhe.
- [ ] R6: README atualizado; Markdown lint e `openspec validate` limpos.
- [ ] R7: decodificadores extraídos para `services/schema.py`; `contracts.py`
      abaixo de 450 linhas; importadores e comportamento inalterados.

## Escalation and evidence report

Retornar `BLOCKED_NEEDS_DECISION` se houver contradição entre proposal, design
e spec; pedido para aplicar a migration no dev compartilhado; necessidade de
tabela de abreviações local, de backfill, de tocar o card ou arquivo fora da
lista; ou se `contracts.py` ultrapassar 450 linhas. Relatório
`/tmp/sirhosp-slice-lab-008-report.md`: status, R→evidência, arquivos,
RED/GREEN, comandos/exit codes, limitações e decisões pendentes.

## Worker handoff

Implementar somente S1 após autorização. Reconstruir contexto pelas
referências, seguir AGENTS, produzir evidências e parar. Não atualizar
`tasks.md`, outros slices, commit, push, merge ou archive. Ao concluir,
retornar `READY_FOR_REVIEW` e
`REPORT_PATH=/tmp/sirhosp-slice-lab-008-report.md`; se algum gate obrigatório
estiver bloqueado, retornar o bloqueio com evidência.
