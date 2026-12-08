# Browser verification — detalhe no layout comum e histórico colapsado

## Escopo

Valem integralmente as regras de isolamento, preflight, ownership e teardown de
`openspec/changes/archive/2026-11-30-add-hgproxy-laboratory-sync/verification.md`:
banco exclusivo `test_lab_browser_<run-id>`, snapshot de código, túnel
loopback, Chrome real, login real, sem dado clínico real, sem migrate no dev
compartilhado. Nenhum módulo de runtime é redesenhado; nenhuma fixture muda.

## Mudanças no harness

- `scenarios.mjs`: novo `expandDetailHistory(page, check)` — exige
  `aria-expanded="false"` e `#lab-revision-history` invisível, clica no
  controle, espera `.show`, exige `aria-expanded="true"` e visível — chamado
  antes de qualquer leitura de `body.innerText()` do detalhe nos cenários
  `initial`, `correction` e `command`; novo `checkDetailNavigation(page,
check)` (breadcrumb com link para a timeline e "Voltar" para a timeline) no
  cenário `initial`; `correction` lê o texto antes de expandir para provar
  que valores atuais aparecem e linhas de revisão não.
- `scenarios_collapse.mjs`: cabeçalhos e itens atuais lidos em
  `#lab-current-results` (o corte no `h2` "Histórico" deixa de existir).

## Comandos

```bash
./scripts/test.sh apps.labresults
node --test scripts/tests/test_laboratory_browser_harness.mjs
node scripts/tests/laboratory_browser.mjs \
  --scenario initial --run-id <UUID> --allow-owned-test-db
node scripts/tests/laboratory_browser.mjs \
  --scenario correction --run-id <UUID> --allow-owned-test-db
node scripts/tests/laboratory_browser.mjs \
  --scenario command --run-id <UUID> --allow-owned-test-db
node scripts/tests/laboratory_browser.mjs \
  --scenario collapse --run-id <UUID> --allow-owned-test-db
```

## Asserções obrigatórias no detalhe

1. Breadcrumb com `aria-label="breadcrumb"`, primeiro item linkando para a
   timeline do paciente e item ativo com o nome do paciente.
2. Botão "Voltar" com `href` na timeline do paciente.
3. Antes da expansão: `#lab-revision-history` invisível, controle com
   `aria-expanded="false"`, valores atuais e "Atualizado em" visíveis, nenhuma
   linha "Revisão" em `innerText`.
4. Depois do clique: `.show`, visível, `aria-expanded="true"`; "Revisão N",
   valores antigos e ator técnico legíveis em `innerText`.
5. Nenhum `form` em `.container`; cópia do detalhe idêntica à do card.
