# Tasks: add-hgproxy-laboratory-sync

Todas as tarefas abaixo estão pendentes. Planejamento não é implementação.
Executar exatamente um slice por vez, na ordem, após revisão do contrato.
Cada slice inclui seus testes e evidência de falha antes da implementação.
Verificação de browser segue verification.md em banco efêmero; não usar o
scaffold/cleanup da skill de supervisão ou migrar o dev compartilhado.

## 1. S1 — Uma liberação de sistema consultável e copiável

Contrato: `slices/slice-001-system-release.md`.
Prompt: `slices/slice-001-system-release-prompt.md`.

- [x] 1.1 Criar por TDD os modelos aditivos, identidade técnica e serviço de
      materialização inicial; verificar unicidade, colisão de conta e autoria
      com `./scripts/test.sh apps.labresults.tests.test_models`.
- [x] 1.2 Entregar detalhe, card agrupado, cópia integral e harness isolado
      com CLI fina e módulos runtime/scenarios conforme verification.md (F-007);
      verificar limites de arquivo, test_presentation, test_browser_safety,
      `node --test scripts/tests/test_laboratory_browser_harness.mjs` e cenário
      initial real conforme verification.md, com hashes/banco/teardown.
- [x] 1.3 Proteger escrita humana/admin, inclusive restauração direta e em lote,
      e fallback legado tipo 4; verificar test_permissions/test_presentation e
      preservar atribuição/cópia dos outros eventos com suíte de eventos.
- [x] 1.4 Registrar evidências RED/GREEN, migrações autorizadas e gates do
      contrato no relatório S1; não ativar ingestão nem criar cron.

## 2. S2 — Primeira importação realista pelo contrato do hgproxy

Contrato: `slices/slice-002-latest-release-bootstrap.md`.
Prompt: `slices/slice-002-latest-release-bootstrap-prompt.md`.

- [x] 2.1 Criar cliente de leitura validado e seleção de inpatients locais;
      verificar `test_client` e `test_selection` com transporte sintético,
      incluindo zeros, colisão normalizada, discordância do censo remoto e
      mapeamento exato de erros de fio/locais sem retries indevidos.
- [x] 2.2 Materializar somente a última liberação posterior à admissão após
      consumir snapshot inteiro; verificar paginação, limite estrito, vazio,
      uninitialized, coverage.before<=B e corte consistente com test_bootstrap;
      readmissão pendente seguida de múltiplas liberações importa só a última.
- [x] 2.3 Persistir contexto e handoff atômico para o feed sem importar histórico
      descartado; verificar rollback, mudança de contexto e renderização do
      resultado obtido do transporte sintético.
- [x] 2.4 Registrar RED/GREEN e gates no relatório S2; nenhum HTTP clínico real,
      comando periódico ou ativação produtiva nesta etapa.

## 3. S3 — Catch-up, correções e retomada sem duplicação

Contrato: `slices/slice-003-incremental-revisions.md`.
Prompt: `slices/slice-003-incremental-revisions-prompt.md`.

- [x] 3.1 Consumir todas as páginas incrementais com commits por página;
      verificar backlog de várias liberações, descoberta tardia e enriquecimento
      de grupo omitido e fim de feed vazio com cursor idêntico como no-op em
      test_incremental, sem erro de loop nem timestamp falso.
- [x] 3.2 Atualizar o mesmo card e histórico observável sem regressão ou falso
      badge; verificar correções, item adicional, reentrega e revisão observada
      adiantada em `test_revision_history`.
- [x] 3.3 Provar deduplicação e atomicidade no PostgreSQL real de testes,
      incluindo disputa de estado e troca de contexto em voo;
      verificar test_concurrency com TransactionTestCase, conexões
      independentes e barreiras, não TestCase com transação invisível.
- [x] 3.4 Registrar RED/GREEN, rollback e browser correction em banco efêmero
      conforme verification.md no relatório S3, estendendo scenarios.mjs sem
      exceder limites de arquivo; não resetar cursores ou ligar cron.

## 4. S4 — Comando operável por cron e ensaio de ponta a ponta

Contrato: `slices/slice-004-command-and-cron.md`.
Prompt: `slices/slice-004-command-and-cron-prompt.md`.

- [x] 4.1 Disponibilizar `sync_lab_results`, dry-run sem escrita, restrição por
      UUID, lock PostgreSQL e códigos de saída; verificar `test_command`,
      `test_lock` e snapshots de ausência de mutação.
- [x] 4.2 Cobrir falhas globais/por paciente, inclusive
      cursor_signing_unavailable sem retry por paciente, segredo e privacidade;
      verificar test_command_privacy e integração sintética
      comando → HTTP fake → banco → timeline/detalhe/cópia.
- [x] 4.3 Entregar runbook e cron suspenso separado de três horas; verificar
      `node --test scripts/tests/test_laboratory_cron.mjs`, documentação e
      markdownlint-cli2 nos Markdown alterados; runbook documenta TTL dos
      contadores/filtros com LocMemCache e seus limites entre processos.
- [x] 4.4 Executar `./scripts/test.sh`, gates de lint/typecheck do escopo e
      cenário command em scenarios.mjs no browser efêmero conforme
      verification.md, mantendo limites de arquivo e runtime aceito; registrar
      resultados no relatório S4 sem declarar coleta real/produção validadas.

## Workflow follow-up

- Revisar cada relatório antes de autorizar o próximo slice; o implementer
  não inicia outro slice nem marca tarefas globais por conta própria.
- Aprovar separadamente aplicação de migrações, ensaio com hgproxy real,
  primeira escrita e instalação/ativação do cron.
- Arquivar somente após implementação aceita e revisão das evidências;
  este planejamento não autoriza commit, push ou archive.
