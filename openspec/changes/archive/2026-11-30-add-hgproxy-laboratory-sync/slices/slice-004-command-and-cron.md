# S4 — Comando periódico, simulação e operação segura

## Identity and objective

Change: `add-hgproxy-laboratory-sync`. Slice ID: `lab-004`.
Tasks: `../tasks.md`, seção 4. Dependências: S1–S3 aceitos.
Entregar comando → cliente sintético → persistência → UI, com dry-run,
exclusão mútua e exemplo de cron suspenso, pronto para revisão operacional.

## Read first

- `AGENTS.md`, `PROJECT_CONTEXT.md`, `docs/workflows/coding-standards.md`.
- `../proposal.md`, `../design.md` D2, D6–D9 e Migration Plan;
  `../verification.md`.
- As duas specs em `../specs/`, integralmente, e próprio prompt S4.
- `apps/labresults/{README.md,services/,models/,tests/}` aceitos.
- `deploy/eon/cron/eqmd.cron.example`,
  `docs/security/user-lifecycle-cronjobs.md`, `scripts/tests/test_cron_schedule.mjs`.
- `scripts/test.sh`, `scripts/typecheck.sh` e `config/settings.py`.

## Requirements and planned evidence

- R1: comando seleciona todos os inpatients locais, sem interação/autoria humana;
  `test_command` cobre bootstrap e duas execuções incrementais pelo cliente fake.
- R2: --dry-run usa regras reais sem persistir ator, resultados, checkpoints,
  histórico, estado de tentativas ou cache; snapshot antes/depois em teste,
  incluindo múltiplas páginas e ator ainda não provisionado.
- R3: lock não bloqueante vale entre processos/conexões e é liberado em todos
  os términos; `test_lock`, incluindo conexão perdida sem continuação unlocked.
- R4: erro local preserva checkpoint e deixa outros pacientes progredirem;
  config/auth inválida e 503 cursor_signing_unavailable abortam globalmente
  sem retry; 400 invalid_cursor gera cursor_invalid local sem reset. Testar
  exit codes/checkpoints e uma única chamada no erro global de assinatura.
- R5: logs/console não vazam PHI/chave/cursor, disabled não faz I/O, --patient
  mantém seleção e retries/paginação têm teto; `test_command_privacy` e spies.
- R6: runbook e cron separados suspensos documentam 3h, uma origem, sem TTY,
  pré-requisitos, aprovação e rollback sem exclusão; teste Node de artefato.
  Runbook explica LocMemCache por processo: até 300s em filtros/autores e
  contagens por tipo, 60s nas gerais; a listagem dos cards não usa esse cache.
- R7: integração sintética e browser comprovam última carga, nova liberação,
  correção no mesmo card, histórico e cópia atual; suíte completa sem regressão.

## Allowed files and blast radius

- `apps/labresults/management/{__init__.py,commands/__init__.py,commands/sync_lab_results.py}`.
- `apps/labresults/services/{runner.py,locking.py,preview.py,reporting.py}`.
- `apps/labresults/services/{bootstrap.py,incremental.py,checkpoints.py,actors.py,releases.py}`,
  somente seams necessários para planejar/aplicar o mesmo fluxo sem escrita
  no preview; sem alterar seleção ou semântica clínica aprovada.
- `apps/labresults/tests/{helpers.py,test_command.py,test_lock.py,test_command_privacy.py}`.
- `apps/labresults/tests/browser_fixture.py`,
  `scripts/tests/laboratory_browser.mjs`,
  `scripts/tests/laboratory_browser/scenarios.mjs` e
  `scripts/tests/test_laboratory_browser_harness.mjs`, só cenário command e
  seus testes sobre harness aceito; runtime.mjs permanece read-only.
- `apps/labresults/README.md`, `config/settings.py`.
- `docs/deployment/laboratory-sync.md`.
- `deploy/cron/laboratory-results.cron.example`.
- `scripts/tests/test_laboratory_cron.mjs`.
- O próprio `slice-004-command-and-cron-prompt.md`, só checkboxes.

Não alterar schema, bundles, hgproxy, cinco jobs/runbooks históricos da
migração eon, Compose, secrets ou redes. Nenhuma instalação/ativação de cron,
primeira escrita real, reinicialização de containers ou mudança de volume.
Ampliar a lista exige decisão explícita.

## Failing-before plan

RED: call_command não encontra `sync_lab_results`; integração comando → cliente
fake → banco falha. RED de simulação compara todas as tabelas afetáveis/cache,
não apenas contagem de eventos. RED de lock usa duas conexões PostgreSQL reais
para provar exclusão e finally. Teste Node falha pela ausência do cron/runbook.

## Implementation constraints

Seguir política de engenharia do repositório e a menor mudança correta.
Preview não pode chamar gravações e depois depender de rollback como única
proteção: planejar com estado efêmero, mesma seleção/validação, sem signals,
usuários criados, cache invalidado ou sequência de auditoria alterada.

Provisionar ator apenas em execução com escrita autorizada. Não adicionar
--user, --force, --reset-cursor ou bootstrap automático para cursor inválido.
Credenciais exclusivamente em configuração privada; nenhuma URL/corpo remoto
em exceção exibida. Comando disabled/already_running/no-op retorna 0; falhas
reais retornam não-zero; não confundir falha com consulta vazia disponível.
Execuções sem novidades com cursor repetido em página terminal vazia retornam
0 e não geram retry, histórico extra ou falso carimbo de atualização.
Adicionar command em scenarios.mjs, preservando CLI fina e runtime aceito.
Respeitar limites de 300/450 linhas e plano de divisão de verification.md;
novos módulos fora da allowlist continuam exigindo escalada.

## Validation

Focused:

```bash
./scripts/test.sh \
  apps.labresults.tests.test_command \
  apps.labresults.tests.test_lock \
  apps.labresults.tests.test_command_privacy
node --test scripts/tests/test_laboratory_cron.mjs
```

Integração final obrigatória:

```bash
./scripts/test.sh
./scripts/typecheck.sh apps/labresults
markdownlint-cli2 "apps/labresults/**/*.md" docs/deployment/laboratory-sync.md
```

Executar também lint escopado conforme coding standards; todos os comandos
Python pelo container conforme AGENTS. Browser isolado conforme
../verification.md, com o cenário de comando e cliente hgproxy fake:

```bash
node scripts/tests/laboratory_browser.mjs \
  --scenario command --run-id <UUID> --allow-owned-test-db
```

Não usar jornadas/cleanup da skill de supervisão nem migrar o dev compartilhado.
Confirmar hashes, banco exclusivo e teardown. Nenhum teste de live hgproxy por
padrão. Infraestrutura indisponível é bloqueio, não R7 aceito somente com mocks.
Este ensaio não prova cron real ou coleta produtiva.

## Acceptance criteria

- [ ] R1: execução completa produz resultados corretos pelo comando público.
- [ ] R2: simulação preserva todo estado durável/cache, mesmo sem ator inicial.
- [ ] R3: execução concorrente é recusada e lock sempre tem dono válido.
- [ ] R4: falhas e retomada têm estados/exit codes verificáveis, sem reset.
- [ ] R5: limites/disabled/--patient/privacidade têm casos negativos cobertos.
- [ ] R6: cron permanece suspenso, documentação é testada e lintada.
- [ ] R7: suíte/gates e UI sintética têm evidências reais, não só assertions
      de mocks.

## Escalation and evidence report

Retornar `BLOCKED_NEEDS_DECISION` para rede/credencial ausente em ensaio real,
ativação/migração não autorizada, mudança de contrato ou arquivo fora da lista.
Relatório `/tmp/sirhosp-slice-lab-004-report.md`: status, R→evidência, arquivos,
RED/GREEN, comandos/exit codes, runtime, falhas/limitações e gates pendentes.

## Worker handoff

Implementar somente S4 aprovado. Não atualizar `tasks.md`, contratos, commit,
push, merge ou archive. Nunca habilitar cron com base no simples aceite de
código. Finalizar com `READY_FOR_REVIEW` e
`REPORT_PATH=/tmp/sirhosp-slice-lab-004-report.md`, ou bloqueio fundamentado.
