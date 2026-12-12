# Tasks: update-labs-format

Todas as tarefas abaixo estão pendentes. Planejamento não é implementação.
Executar exatamente um slice por vez, na ordem, após revisão do contrato.
Cada slice inclui seus testes e evidência de falha antes da implementação.
Verificação de browser segue `verification.md` desta change em banco efêmero,
sob as regras de isolamento/teardown já aceitas no harness
(`openspec/changes/archive/2026-11-30-add-hgproxy-laboratory-sync/verification.md`).
Não usar o scaffold/cleanup da skill de supervisão nem migrar o dev
compartilhado.

## 1. S1 — Nome curto persistido, cópia horizontal e detalhe

Contrato: `slices/slice-001-short-name-and-horizontal-copy.md`.
Prompt: `slices/slice-001-short-name-and-horizontal-copy-prompt.md`.

- [x] 1.1 Escrever por TDD `apps/labresults/tests/test_short_name_contract.py`
      (contrato com e sem `exam_short_name`, tipo inválido, igualdade que
      ignora o campo; persistência na criação e em `update_current`; coluna
      ausente em revisões; reentrega idêntica com nome curto diferente como
      `noop`, sem regravação nem `last_content_update_at`) e criar a migration
      aditiva `0004_laboratoryresult_exam_short_name.py`; registrar o RED.
- [x] 1.2 Repassar o campo por `contracts.py`, `checkpoints.py`,
      `materialization.py`, `releases.py` e `models/releases.py`, mantendo o
      ciclo de vida da classificação; suíte de contrato verde.
- [x] 1.3 Escrever por TDD `apps/labresults/tests/test_horizontal_presentation.py`
      e implementar em `services/presentation.py` (`uses_horizontal_layout`,
      `result_label`, `render_horizontal_line`, despacho de
      `render_release_lines`, `event.lab_horizontal`,
      `event.lab_horizontal_text`) e o contexto de `views.py` mais o cartão
      "Resultados atuais" de `release_detail.html`; provar o texto exato de
      D5, a degradação por um item sem nome curto, valores verbatim e hostis,
      o histórico agrupado inalterado, cópia card==detalhe e ≤3 consultas.
- [x] 1.4 Atualizar o README do app (nome curto, layouts, degradação, formato
      da cópia); `markdownlint-cli2` limpo; `openspec validate
    update-labs-format --strict` e `./scripts/test.sh apps.labresults
    apps.events` verdes.
- [x] 1.5 Registrar evidências RED/GREEN, situação da migration (criada, não
      aplicada no dev compartilhado sem aprovação) e gates no relatório S1.
- [x] 1.6 (emenda E1) Extrair os decodificadores JSON de `contracts.py` para
      `apps/labresults/services/schema.py`, reexportando `parse_snapshot_page`
      e `parse_feed_page` sem import circular e sem mudança de comportamento
      ou de importadores; `contracts.py` abaixo de 450 linhas; README do app
      com o plano de divisão atualizado; gates do slice reexecutados.

## 2. S2 — Card horizontal na timeline

Contrato: `slices/slice-002-horizontal-card.md`.
Prompt: `slices/slice-002-horizontal-card-prompt.md`.

- [x] 2.1 Implementar por TDD `CARD_HORIZONTAL_CHAR_LIMIT`, `lab_collapsed` e
      `lab_summary` no layout horizontal em `services/presentation.py`,
      mantendo a regra do layout agrupado; verificar a fronteira 180/181 e o
      orçamento de consultas em `apps/labresults/tests/test_card_horizontal.py`.
- [x] 2.2 Ajustar o partial do card: linha `.lab-horizontal-text` sem títulos
      de grupo, dentro do Bootstrap Collapse existente quando colapsado, com
      ações e badge fora e sem JavaScript novo; suíte de `apps.events` e
      suítes de apresentação verdes sem alteração de asserção.
- [x] 2.3 Atualizar o README do app (card nos dois layouts, limite, resumo);
      `markdownlint-cli2` limpo; `openspec validate update-labs-format
    --strict`, `ruff format --check` nos arquivos Python alterados e
      `slice-run.sh test apps.labresults apps.events` verdes (snapshot; nunca
      `/app`).
- [x] 2.4 Registrar evidências RED/GREEN e gates no relatório S2.
- [x] 2.5 (emenda E3, após o aceite inicial do S2) Baixar
      `CARD_HORIZONTAL_CHAR_LIMIT` para 110, atualizar os testes que travam o
      valor e a fronteira e a exceção do teste do S1, e adicionar as classes
      `lab-horizontal-*` e a regra CSS a partir de 992 px no card; README;
      rodada de correção e revisão 2 dentro do orçamento do S2.

## 3. S3 — Verificação em browser do formato horizontal

Contrato: `slices/slice-003-browser-verification.md`.
Prompt: `slices/slice-003-browser-verification-prompt.md`.

- [x] 3.1 Escrever por TDD os testes unitários do oráculo e dar a
      `buildExpectedCopyText` os dois layouts; `node --test` do harness verde.
- [x] 3.2 Criar o estágio `materialize-horizontal-releases` em
      `apps/labresults/tests/browser_horizontal_fixture.py` (liberações
      `short`, com até 110 caracteres, e `long`, a referência de ~172
      caracteres, pelo caminho real de sync), o cenário `horizontal` em
      `scripts/tests/laboratory_browser/scenarios_horizontal.mjs` e o
      despacho em `laboratory_browser.mjs` e `browser_fixture.py`.
- [x] 3.3 Executar os cinco cenários em banco efêmero, um run-id por cenário,
      e registrar as asserções 1–10 de `verification.md`, os screenshots e as
      medidas de linhas a 360 px e 1280 px; critério satisfeito ou bloqueio
      com evidência.
- [x] 3.4 Atualizar o README do app (cenário `horizontal`),
      `slice-run.sh test apps.labresults` e `ruff format --check` nos Python
      alterados verdes, `markdownlint-cli2` limpo,
      `openspec validate update-labs-format --strict` verde; registrar tudo no
      relatório S3.

## Workflow follow-up

- Revisar cada relatório antes de autorizar o próximo slice; o implementer
  não inicia outro slice nem marca tarefas globais por conta própria.
- Aprovar separadamente a aplicação da migration no dev compartilhado.
- Confirmar com o owner o deploy do hgproxy que já serve `exam_short_name`
  antes de esperar o layout horizontal em produção.
- Arquivar somente após implementação aceita e revisão das evidências; este
  planejamento não autoriza commit, push ou archive.
