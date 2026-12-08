# Proposal: lab-release-detail-layout

## Why

A página de detalhe de resultados laboratoriais
(`apps/labresults/templates/labresults/release_detail.html`) é a única
página de detalhe de evento clínico fora do layout comum do EquipeMed: não tem
breadcrumb, não tem botão de retorno à timeline do paciente, não mostra o
contexto do paciente (`components/_patient_context_summary.html`) e deixa o
histórico de revisões de todos os itens sempre expandido, ocupando a maior
parte da página mesmo quando o leitor só quer os valores atuais. As páginas de
detalhe de evolução (`dailynotes/dailynote_detail.html`), nota simples,
relatório, anamnese e prescrição seguem o mesmo esqueleto: breadcrumb
(`Timeline do Paciente` → item ativo), cabeçalho com título e ações, contexto
do paciente e conteúdo em cartões.

O owner identificou os dois problemas na verificação pós-deploy da v0.15.0.

## What Changes

- **Detalhe no layout comum:** breadcrumb com link para a timeline do paciente
  e item ativo (`<paciente> - <liberação>`), cabeçalho com título e ações
  (copiar + **Voltar** para a timeline), contexto do paciente e metadados da
  liberação em cartão, valores atuais no cartão "Resultados atuais".
- **Histórico colapsado:** o histórico de revisões observadas passa a viver em
  um cartão no fim da página, fechado por padrão, aberto por um controle
  Bootstrap Collapse (`#lab-revision-history`, `aria-expanded`/
  `aria-controls`), sem JavaScript próprio; o miolo (grupos, ordem, linhas de
  revisão) não muda.
- **Spec:** requisito "Consultable immutable revision history" modificado
  (histórico sob demanda) e novo requisito "Result detail follows the shared
  detail page layout".
- **Harness:** os cenários `initial`, `correction` e `command` do ensaio em
  Chrome real passam a expandir o histórico antes de ler o texto visível e a
  exigir breadcrumb/retorno; o cenário `collapse` passa a ler os valores
  atuais em `#lab-current-results`.

## Impact

- Afetado: `apps/labresults/templates/labresults/release_detail.html`,
  `apps/labresults/tests/test_release_detail_layout.py` (novo),
  `scripts/tests/laboratory_browser/{scenarios,scenarios_collapse}.mjs`,
  `apps/labresults/README.md`, `openspec/specs/laboratory-results/spec.md`.
- Sem mudança em modelos, migration, serviços, view, URL, permissões ou texto
  de cópia; sem JavaScript ou asset novo (Bootstrap Collapse e o handler global
  de `.copy-content-btn` já vêm de `base.html`).
- Rollout: release de patch, sem etapa de deploy especial.
