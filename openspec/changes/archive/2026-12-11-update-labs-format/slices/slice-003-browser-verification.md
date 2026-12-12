# S3 — Verificação em browser do formato horizontal

## Identity and objective

Change: `update-labs-format`. Slice ID: `lab-010`. Tasks: `../tasks.md`, seção 3.
Dependências: S1 (`lab-008`) e S2 (`lab-009`) aceitos e a emenda E3 do S2
(limite 110 e colapso responsivo) aceita.

Provar em Chrome real, no harness existente e em banco efêmero, o formato
horizontal no card, no detalhe e na cópia, além do limite de caracteres a
360 px; alinhar o oráculo JavaScript aos dois layouts; reexecutar os cenários
já existentes para provar que o layout agrupado não regrediu.

## Read first

- `AGENTS.md`, `PROJECT_CONTEXT.md`, `docs/workflows/coding-standards.md`.
- `../proposal.md`, `../design.md` (D3, D5 e D6), `../verification.md`.
- `../specs/laboratory-results/spec.md` e o próprio prompt S3.
- `openspec/changes/archive/2026-11-30-add-hgproxy-laboratory-sync/verification.md`
  (regras de isolamento, preflight e teardown).
- Relatórios S1 e S2 (`/tmp/sirhosp-slice-lab-008-report.md`,
  `/tmp/sirhosp-slice-lab-009-report.md`), se disponíveis.
- `scripts/tests/laboratory_browser.mjs`, `laboratory_browser/{runtime,
scenarios,scenarios_collapse}.mjs`,
  `scripts/tests/test_laboratory_browser_harness.mjs`.
- `apps/labresults/tests/{browser_fixture,browser_grouping_fixture}.py`,
  `apps/labresults/tests/helpers.py` (`make_revision_payload`, `**extra`).
- `apps/labresults/services/presentation.py` (estado após S2).

## Requirements and planned evidence

- R1: `scenarios.mjs::buildExpectedCopyText(headerLocal, items)` reproduz os
  dois layouts conforme `../verification.md`; a ordenação continua
  compartilhada; `test_laboratory_browser_harness.mjs` ganha testes
  unitários de: linha horizontal, degradação para o agrupado com um item sem
  nome curto e rótulo igual ao nome.
- R2: estágio `materialize-horizontal-releases` em
  `apps/labresults/tests/browser_horizontal_fixture.py` (liberações `short`,
  linha de até 110 caracteres, e `long`, a referência do owner com ~172
  caracteres, pelo caminho real de sync, JSON `horizontal-releases.json`);
  `browser_fixture.py` apenas despacha em `_poll_stage`.
- R3: cenário `horizontal` em
  `scripts/tests/laboratory_browser/scenarios_horizontal.mjs`, despachado por
  `laboratory_browser.mjs` (`SUPPORTED_SCENARIOS`, `SCENARIO_HANDLERS`,
  `triggerHorizontalReleases`, `result.horizontal`); `parseCliArgs` aceita
  `horizontal` e continua recusando cenário desconhecido; o teste "runtime and
  scenarios contain no destructive deletion or vacuous checks" continua verde
  com o módulo novo.
- R4: asserções 1–10 de `../verification.md` comprovadas no cenário
  `horizontal`, com os seis screenshots.
- R5: medição de linhas a 360 px e a 1280 px registrada em
  `result.horizontal.measurements` e no relatório; critério de
  `../verification.md` (emenda E3) satisfeito ou bloqueio com as medidas.
- R6: cenários `initial`, `correction`, `command` e `collapse` reexecutados
  sem regressão, cada um com run-id próprio e teardown confirmado;
  `node --test scripts/tests/test_laboratory_browser_harness.mjs` e
  `slice-run.sh test apps.labresults` verdes.
- R7: README do app descreve o cenário `horizontal` no bloco do harness;
  `markdownlint-cli2` limpo; `openspec validate update-labs-format --strict`
  verde.

## Allowed files and blast radius

Novos arquivos permitidos:

- `scripts/tests/laboratory_browser/scenarios_horizontal.mjs`.
- `apps/labresults/tests/browser_horizontal_fixture.py`.

Integrações permitidas:

- `scripts/tests/laboratory_browser.mjs` (`SUPPORTED_SCENARIOS`, despacho,
  `result.horizontal`).
- `scripts/tests/laboratory_browser/scenarios.mjs` (`buildExpectedCopyText` e
  exportações).
- `scripts/tests/test_laboratory_browser_harness.mjs`.
- `apps/labresults/tests/browser_fixture.py` (somente o despacho do estágio
  novo e o import correspondente).
- `apps/labresults/README.md`.
- O próprio `slice-003-browser-verification-prompt.md`, checkboxes.

Fora de escopo (não tocar): `laboratory_browser/runtime.mjs`,
`browser_settings.py`, `browser_tunnel.py`, `scenarios_collapse.mjs` (salvo
import de helper exportado), `package.json`, `package-lock.json`; templates,
serviços, modelos, migration e testes Python de unidade (S1/S2). Não instalar
pacote, não baixar browser, não usar dado clínico real, não migrar ou apontar
o dev compartilhado para outro checkout.

## Failing-before plan

RED: `laboratory_browser.mjs --scenario horizontal --run-id <UUID>` falha com
`unsupported scenario: horizontal` antes de criar qualquer banco; o teste novo
de `parseCliArgs` com `horizontal` falha; o teste novo de
`buildExpectedCopyText` com itens com nome curto falha porque o texto sai
agrupado; o estágio `materialize-horizontal-releases` não produz
`horizontal-releases.json`. Guardar saídas antes de implementar.

## Implementation constraints

TDD também no harness: teste do oráculo antes de alterar `buildExpectedCopyText`.
Réplica do contrato em JavaScript, nunca da implementação Python. As liberações
nova usam instantes distintos dos estágios existentes e não alteram as
liberações já usadas pelos outros cenários. Sem elemento sintético: as medidas
vêm dos cards reais. Sem mudança em runtime, isolamento ou lifecycle do
harness. Cada arquivo até 300 linhas quando possível e nunca acima de 450.
Funções de produção definidas ou modificadas ≤ 25 linhas; métodos de teste
seguem os limites padrão do projeto. Sem `Any` novo sem justificativa.

Ambiente de execução: o harness de browser já usa o próprio snapshot em `/tmp`
do container (`runtime.mjs`) e não muda. Para a suíte Django, `ruff` e `mypy`,
o container `eqmd_dev` monta outro checkout (`/projects/dev/eqmd`) em `/app`:
não use `./scripts/test.sh`, `./scripts/typecheck.sh` nem grave em `/app`;
use o helper de snapshot indicado no brief (`slice-run.sh` abaixo).

## Validation

Focused:

```bash
node --test scripts/tests/test_laboratory_browser_harness.mjs
slice-run.sh test apps.labresults
slice-run.sh ruff check apps/labresults
slice-run.sh ruff format --check \
  apps/labresults/tests/browser_fixture.py \
  apps/labresults/tests/browser_horizontal_fixture.py
openspec validate update-labs-format --strict
```

Gates obrigatórios: AGENTS e coding standards; `markdownlint-cli2` nos `.md`
tocados. Runtime: os cinco cenários em banco efêmero, um run-id por cenário,
conforme `../verification.md`:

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

Autorização do slice/ensaio e preflight são pré-requisitos; falta de ambiente
ou permissão é bloqueio explícito. Não executar jornadas/cleanup de
`verify-eqmd` nem migrate no dev compartilhado. Não usar dados reais como
evidência.

## Acceptance criteria

- [ ] R1: oráculo JavaScript com os dois layouts e testes unitários.
- [ ] R2: estágio `materialize-horizontal-releases` pelo caminho real de sync.
- [ ] R3: cenário `horizontal` despachado e aceito pela CLI.
- [ ] R4: asserções 1–8 provadas em Chrome real, com screenshots e teardown.
- [ ] R5: medidas a 360 px e 1280 px registradas; critério satisfeito ou
      bloqueio com evidência.
- [ ] R6: quatro cenários existentes reexecutados sem regressão.
- [ ] R7: README atualizado; Markdown lint e `openspec validate` limpos.

## Escalation and evidence report

Retornar `BLOCKED_NEEDS_DECISION` se o critério de linhas a 360 px falhar
(anexando as medidas), se houver contradição entre proposal, design, spec e
`../verification.md`, necessidade de alterar runtime/isolamento do harness,
instalar dependência, tocar arquivo fora da lista, ou se um cenário existente
regredir. Relatório `/tmp/sirhosp-slice-lab-010-report.md`: status, R→evidência,
arquivos, RED/GREEN, comandos/exit codes, run-ids, banco, medidas, screenshots,
teardown, limitações e decisões pendentes.

## Worker handoff

Implementar somente S3 após autorização e S1/S2 aceitos. Reconstruir contexto
pelas referências, seguir AGENTS, produzir evidências e parar. Não atualizar
`tasks.md`, outros slices, commit, push, merge ou archive. Ao concluir,
retornar `READY_FOR_REVIEW` e
`REPORT_PATH=/tmp/sirhosp-slice-lab-010-report.md`; sem runtime/gates
necessários, retornar bloqueio com evidência.
