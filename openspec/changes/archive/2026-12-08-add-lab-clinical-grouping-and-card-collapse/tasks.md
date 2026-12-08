# Tasks: add-lab-clinical-grouping-and-card-collapse

Todas as tarefas abaixo estão pendentes. Planejamento não é implementação.
Executar exatamente um slice por vez, na ordem, após revisão do contrato.
Cada slice inclui seus testes e evidência de falha antes da implementação.
Verificação de browser segue `verification.md` desta change em banco efêmero,
sob as regras de isolamento/teardown já aceitas no harness
(`openspec/changes/archive/2026-11-30-add-hgproxy-laboratory-sync/verification.md`).
Não usar o scaffold/cleanup da skill de supervisão nem migrar o dev
compartilhado.

## 1. S1 — Classificação persistida e apresentação unificada

Contrato: `slices/slice-001-clinical-grouping-and-rendering.md`.
Prompt: `slices/slice-001-clinical-grouping-and-rendering-prompt.md`.

- [x] 1.1 Criar por TDD os campos opcionais no contrato (`compare=False`,
      `_opt_int`), as quatro colunas nullable em `LaboratoryResult`
      (migration aditiva, sem aplicar no dev) e o ciclo de vida D2; extrair a
      materialização inicial de `services/releases.py` para
      `services/materialization.py` com reexportação dos nomes públicos;
      verificar `test_grouping_contract` e `test_models` cobrindo payload sem
      campos, persistência na criação e em `update_current`, reentrega
      reclassificada como `unchanged` sem `last_content_update_at`.
- [x] 1.2 Entregar por TDD o módulo único de apresentação (`group_sort_key`,
      `group_items`, `render_result_lines`, `render_release_lines`), o texto
      de cópia agrupado com `[Grupo]` e supressão de grupo único, o detalhe
      agrupado com botão de copiar idêntico ao card, removendo o bloco inline
      duplicado; verificar `test_presentation_grouping` (ordem clínica,
      NULL→Outros, alias, multiline, oráculo card==detalhe==build_copy_text,
      orçamento de queries) e `test_presentation`.
- [x] 1.3 Alinhar o harness: `buildExpectedCopyText` no formato agrupado,
      fixture sintética com classificação em dois grupos preservada em
      `expected_items` e `_apply_browser_correction`, exportação de
      `openAuthenticatedTimeline` e testes unitários do formato agrupado em
      `test_laboratory_browser_harness.mjs`; rodar `node --test` do harness e
      os cenários `initial`, `correction` e `command` em banco efêmero
      conforme verification.md; atualizar o README do app.
- [x] 1.4 Registrar evidências RED/GREEN, situação da migration (criada, não
      aplicada no dev sem aprovação) e gates do contrato no relatório S1.

## 2. S2 — Card colapsável na timeline

Contrato: `slices/slice-002-card-collapse.md`.
Prompt: `slices/slice-002-card-collapse-prompt.md`.

- [x] 2.1 Implementar por TDD `CARD_INLINE_ITEM_LIMIT`, `lab_collapsed`,
      `lab_summary` e o partial do card consumindo `event.lab_groups` com
      Bootstrap Collapse, `aria-expanded`, `aria-controls` e rótulo
      alternável, mantendo ações e badge fora do collapse e sem JavaScript
      próprio; verificar `test_presentation_grouping` (fechado acima do limite,
      inline até o limite, resumo com rótulos ordenados, `data-content`
      completo) e a suíte de `apps.events`.
- [x] 2.2 Adicionar o cenário `collapse` em
      `scripts/tests/laboratory_browser/scenarios_collapse.mjs`, o estágio
      `materialize-long-release` em `tests/browser_grouping_fixture.py`, o
      despacho e `SUPPORTED_SCENARIOS` em `laboratory_browser.mjs` e os testes
      do harness; provar no browser fechado por padrão, resumo, expansão
      in-place, cópia integral ainda fechado, curto inline; reexecutar os
      cenários existentes.
- [x] 2.3 Atualizar README do app e rodar `markdownlint-cli2` nos Markdown
      tocados; executar `./scripts/test.sh apps.labresults apps.events` e
      `node --test scripts/tests/test_laboratory_browser_harness.mjs`;
      registrar tudo no relatório S2.

## Workflow follow-up

- Revisar cada relatório antes de autorizar o próximo slice; o implementer
  não inicia outro slice nem marca tarefas globais por conta própria.
- Aprovar separadamente a aplicação da migration no dev compartilhado.
- Arquivar somente após implementação aceita e revisão das evidências; este
  planejamento não autoriza commit, push ou archive.
