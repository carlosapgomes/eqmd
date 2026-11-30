# S3 — Novas liberações, correções e retomada atômica

## Identity and objective

Change: `add-hgproxy-laboratory-sync`. Slice ID: `lab-003`.
Tasks: `../tasks.md`, seção 3. Dependências: S1 e S2 aceitos.
Entregar feed sintético → catch-up paginado → cards novos/corrigidos e histórico,
retomável por checkpoint, sem comando/cron e sem duplicações.

## Read first

- `AGENTS.md`, `PROJECT_CONTEXT.md`, `docs/workflows/coding-standards.md`.
- `../proposal.md`, `../design.md` D4–D9, `../verification.md` e prompt S3.
- As duas specs em `../specs/`, integralmente.
- `apps/labresults/{README.md,models/,services/,tests/}` aceitos.
- `apps/labresults/templates/labresults/release_detail.html` e
  `apps/events/templates/events/partials/event_card_labresult.html`.
- Somente leitura: `/projects/dev/hgproxy/hgproxy/laboratory/{queries,cursors,publication}.py`.

## Requirements and planned evidence

- R1: todas as novas liberações pós-checkpoint e >B são importadas, incluindo
  publicação tardia com data anterior à última exibida; `test_incremental`.
- R2: correção e item adicional usam card original; atualização real ganha
  carimbo, replay não; `test_revision_history` + GET de detalhe/timeline.
- R3: correção isolada de grupo omitido não cria histórico retroativo;
  created de grupo omitido enriquece grupo inteiro; `test_incremental`.
- R4: página e checkpoint são atômicos; falha N preserva N-1; replay de UUID/
  revisão não duplica; test_incremental cobre falha antes do commit e término
  vazio com has_more=false/cursor idêntico como no-op, inclusive entre runs.
- R5: enriquecimento adiantado não sofre downgrade; payload conflitante ou
  associação imutável divergente bloqueia; `test_revision_history`.
- R6: dois consumidores do mesmo estado e mudança de contexto em voo não
  produzem duplicação/associação errada; test_concurrency com conexões
  independentes/barreiras em TransactionTestCase, não TestCase transacional.

## Allowed files and blast radius

- `apps/labresults/services/{incremental.py,enrichment.py,releases.py,checkpoints.py}`.
- `apps/labresults/services/{client.py,presentation.py}`, somente suporte
  incremental/enriquecimento ou projeção de histórico deste contrato.
- `apps/labresults/contracts.py`.
- `apps/labresults/tests/{helpers.py,test_incremental.py,test_concurrency.py,test_revision_history.py}`.
- `apps/labresults/tests/{test_bootstrap.py,test_presentation.py}` para regressão.
- `apps/labresults/tests/browser_fixture.py`,
  `scripts/tests/laboratory_browser.mjs`,
  `scripts/tests/laboratory_browser/scenarios.mjs` e
  `scripts/tests/test_laboratory_browser_harness.mjs`, somente cenário
  correction e seus testes sobre o harness aceito em S1; sem novas
  dependências ou alterações de isolamento. runtime.mjs permanece read-only.
- `apps/labresults/templates/labresults/release_detail.html` e
  `apps/events/templates/events/partials/event_card_labresult.html`.
- `apps/labresults/README.md`.
- O próprio `slice-003-incremental-revisions-prompt.md`, só checkboxes.

Não mudar schema, seleção local, bootstrap aprovado, permissões humanas,
ordenação global, assets, hgproxy ou cron. Nova migração ou ampliação de
arquivos é bloqueio a escalar. Preservar a semântica de cópia integral atual.

## Failing-before plan

RED: fixture de feed com duas liberações e correção de uma liberação já
importada não atualiza os mesmos IDs/histórico antes do serviço existir.
Segundo RED: falha depois de gravar itens e antes de checkpoint não pode
persistir metade da página. Terceiro: disputa coordenada entre conexões
independentes demonstra necessidade de compare-and-lock/constraints,
sem usar sleeps como evidência principal nem SQLite.

## Implementation constraints

Seguir política de engenharia do repositório e a menor mudança correta.
HTTP/enriquecimento fora de locks de linhas; validação atômica da geração,
contexto e cursor esperado antes de aplicar. Não adotar cursor do snapshot
de enriquecimento. Não usar released_at como cursor de consumo; ele serve
apenas para agrupamento e limite B. Registrar cada revisão observada única,
sem inventar revisões não recebidas nem marcar replay como nova atualização.
`updated` de item ainda não conhecido mas com grupo já importado acrescenta
esse item ao grupo, preservando a regra de não criar card por correção isolada.
Fim de feed vazio que repete o cursor enviado é sucesso, não loop; validar
progresso apenas quando has_more=true ou snapshot continua. Não carregar
cursores visitados de um run para outro. Mapear invalid_cursor da origem para
cursor_invalid local; propagar cursor_signing_unavailable como falha global
não retentável. README documenta exemplos, erros e retomada.
Adicionar correction no módulo scenarios.mjs, não concentrar asserções na CLI.
Observar os limites de 300/450 linhas e plano de divisão de verification.md;
não implementar command antecipadamente nem alterar runtime de S1.

## Validation

Focused:

```bash
./scripts/test.sh \
  apps.labresults.tests.test_incremental \
  apps.labresults.tests.test_revision_history \
  apps.labresults.tests.test_concurrency \
  apps.labresults.tests.test_bootstrap apps.events
```

Gates obrigatórios: AGENTS/coding standards, lint/typecheck escopados e Markdown
lint. Testes devem observar IDs, revisões, timestamps e checkpoint no banco,
não somente chamadas mockadas. Runtime conforme ../verification.md, em banco
efêmero e snapshot de código verificado; ampliar o harness de S1, sem usar
jornadas/cleanup de verify-eqmd ou migrar dev compartilhado.

```bash
node scripts/tests/laboratory_browser.mjs \
  --scenario correction --run-id <UUID> --allow-owned-test-db
```

Provar mesmo card antes/depois, histórico e cópia atual; conferir teardown.
Sem dados reais; infraestrutura não disponível exige bloqueio, não fallback.

## Acceptance criteria

- [ ] R1: backlog e publicação tardia não são perdidos.
- [ ] R2: mesmo card, histórico e carimbo de atualização corretos.
- [ ] R3: grupo omitido não reaparece por correção isolada; created enriquece.
- [ ] R4: atomicidade/replay e fim de feed vazio com mesmo cursor comprovados.
- [ ] R5: nenhuma regressão de revisão nem conflito silencioso.
- [ ] R6: corrida entre consumidores/contextos testada com PostgreSQL real.

## Escalation and evidence report

Retornar `BLOCKED_NEEDS_DECISION` se invariantes remotos não valerem, surgir
nova política de histórico/persistência ou for necessário ampliar a lista.
Relatório `/tmp/sirhosp-slice-lab-003-report.md`: status, R→evidência, arquivos,
RED/GREEN, comandos/exit codes, corrida/rollback, runtime e riscos residuais.

## Worker handoff

Implementar somente S3 aprovado com o código aceito anterior. Não atualizar
`tasks.md`, contratos, commit, push, merge, archive ou iniciar S4.
Finalizar com `READY_FOR_REVIEW` e
`REPORT_PATH=/tmp/sirhosp-slice-lab-003-report.md`, ou bloqueio com evidência.
