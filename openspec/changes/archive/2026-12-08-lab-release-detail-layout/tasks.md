# Tasks: lab-release-detail-layout

Todas as tarefas abaixo estão pendentes. Planejamento não é implementação.
Executar exatamente um slice, após revisão do contrato. Verificação de browser
segue `verification.md` desta change em banco efêmero, sob as regras de
isolamento/teardown já aceitas no harness
(`openspec/changes/archive/2026-11-30-add-hgproxy-laboratory-sync/verification.md`).
Não usar o scaffold/cleanup da skill de supervisão nem migrar o dev
compartilhado.

## 1. S1 — Detalhe no layout comum e histórico colapsado

Contrato: `slices/slice-001-detail-layout.md`.
Prompt: `slices/slice-001-detail-layout-prompt.md`.

- [x] 1.1 Escrever por TDD `apps/labresults/tests/test_release_detail_layout.py`
      (breadcrumb/retorno, cópia no cabeçalho, histórico colapsado após os
      valores atuais, ordem dos grupos nas duas seções, grupo único sem
      cabeçalhos, sem ações de escrita); registrar o RED antes de tocar no
      template.
- [x] 1.2 Reescrever `release_detail.html` conforme D1–D3 (breadcrumb,
      cabeçalho desktop/móvel com copiar + Voltar, contexto do paciente,
      metadados, `#lab-current-results`, `#lab-revision-history` colapsado,
      CSS escopado para o ícone); manter as linhas de revisão e o
      `data-content` da cópia; `./scripts/test.sh apps.labresults` verde.
- [x] 1.3 Alinhar o harness (D5): `expandDetailHistory` e
      `checkDetailNavigation` em `scenarios.mjs` usados por `initial`,
      `correction` e `command`; `scenarios_collapse.mjs` lê
      `#lab-current-results`; `node --test` do harness verde e os quatro
      cenários executados em banco efêmero conforme `verification.md`.
- [x] 1.4 Atualizar o README do app (layout do detalhe, histórico colapsado);
      `markdownlint-cli2` limpo; `openspec validate lab-release-detail-layout
  --strict`.
- [x] 1.5 Registrar evidências RED/GREEN e resultado dos cenários no relatório
      S1.
