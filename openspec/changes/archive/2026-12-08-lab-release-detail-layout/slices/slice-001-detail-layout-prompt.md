# Prompt S1 — Detalhe no layout comum e histórico colapsado

Você é o implementador do slice `lab-007` da change
`lab-release-detail-layout` do EquipeMed (Django 5.2, PostgreSQL, Bootstrap
5.3). Trabalhe em `/app` (container `eqmd_dev`), execute exatamente este
slice e pare.

## Ordem de leitura obrigatória

1. `AGENTS.md`.
2. `openspec/changes/lab-release-detail-layout/{proposal,design,verification}.md`.
3. `openspec/changes/lab-release-detail-layout/specs/laboratory-results/spec.md`.
4. `openspec/changes/lab-release-detail-layout/slices/slice-001-detail-layout.md`
   (contrato: R1–R5, arquivos permitidos, fora de escopo).
5. `docs/workflows/coding-standards.md`.
6. Os templates de referência listados em "Read first" do contrato.

## Tarefa

Em TDD (RED antes de implementar, saídas guardadas):

1. Criar `apps/labresults/tests/test_release_detail_layout.py` cobrindo R1.
2. Reescrever `apps/labresults/templates/labresults/release_detail.html`
   conforme D1–D3 e R2. Manter o wrapper `div.container`; manter as linhas de
   revisão e o `data-content` da cópia exatamente como estão; sem JavaScript.
3. Alinhar o harness conforme D5/R3 (`expandDetailHistory`,
   `checkDetailNavigation`, leitura em `#lab-current-results`).
4. Atualizar `apps/labresults/README.md` (R5).
5. Rodar os gates do contrato e os quatro cenários de browser com run-ids
   distintos em banco efêmero (`--allow-owned-test-db`), um por vez.

## Restrições

- Só toque os arquivos permitidos no contrato. Nada de `views.py`, assets,
  `base*.html`, fixtures ou cenários novos.
- Sem migrate no dev compartilhado; sem dados reais; sem commit/push.
- `body.innerText()` ignora conteúdo colapsado: todo cenário que lê o detalhe
  precisa expandir o histórico antes (exceto a leitura proposital "fechado"
  do cenário `correction`).
- Se algo no contrato contradisser o código ou faltasse ambiente, pare e
  retorne `BLOCKED_NEEDS_DECISION` com evidência.

## Comandos de validação

```bash
./scripts/test.sh apps.labresults
./scripts/test.sh apps.events
node --test scripts/tests/test_laboratory_browser_harness.mjs
docker exec eqmd_dev ruff check apps/labresults/tests/test_release_detail_layout.py
npx markdownlint-cli2 apps/labresults/README.md
openspec validate lab-release-detail-layout \
  --strict
```

Cenários (um run-id novo por cenário):

```bash
node scripts/tests/laboratory_browser.mjs \
  --scenario initial --run-id <UUID> --allow-owned-test-db
node scripts/tests/laboratory_browser.mjs \
  --scenario correction --run-id <UUID> --allow-owned-test-db
node scripts/tests/laboratory_browser.mjs \
  --scenario command --run-id <UUID> --allow-owned-test-db
node scripts/tests/laboratory_browser.mjs \
  --scenario collapse --run-id <UUID> --allow-owned-test-db
```

## Entrega

Escreva `/tmp/eqmd-slice-lab-007-report.md` (status, R→evidência, arquivos,
RED/GREEN, comandos e exit codes, resultado dos cenários com screenshots,
limitações). Marque os checkboxes de "Acceptance criteria" do contrato.
Retorne `READY_FOR_REVIEW` e `REPORT_PATH=/tmp/eqmd-slice-lab-007-report.md`,
ou `BLOCKED_NEEDS_DECISION` com o motivo. Pare.
