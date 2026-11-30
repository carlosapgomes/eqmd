# S1 — Liberação de sistema consultável e copiável

## Identity and objective

Change: `add-hgproxy-laboratory-sync`. Slice ID: `lab-001`.
Tasks: `../tasks.md`, seção 1. Dependências: nenhuma.
Entregar uma liberação sintética materializada por serviço interno, visível
na timeline e no detalhe, com autoria técnica e cópia integral, sem chamadas
ao hgproxy; HTTP local de browser é somente sobre o banco efêmero do ensaio.

## Read first

- `AGENTS.md`, `PROJECT_CONTEXT.md`, `docs/workflows/coding-standards.md`.
- `../proposal.md`, `../design.md` D1, D2, D7 e D9; `../verification.md`.
- `../specs/laboratory-results/spec.md` e o próprio prompt S1.
- `apps/events/{models,views,admin}.py`, `apps/core/permissions/utils.py`.
- `apps/events/templates/events/{patient_timeline.html,partials/event_card_base.html}`.
- `apps/events/tests/{card_attribution_helpers,test_card_attribution_card_partials}.py`.
- `assets/index.js`, `assets/js/clipboard-utils.js`,
  `openspec/specs/dailynote-card-copy/spec.md`.

## Requirements and planned evidence

- R1: serviço materializa um grupo com vários itens/revisão observada inicial,
  tipo 4 e chaves únicas; `test_models` prova IDs e offsets equivalentes.
- R2: provisionamento seguro e idempotente da identidade D2, auditoria explícita,
  sem draft/aprovação humana; `test_models` cobre colisão e privilégios.
- R3: card e detalhe mostram conteúdo completo, origem e histórico observado;
  `test_presentation` cobre escape, auth, queries e rotas concretas. Tipo 4
  legado bruto tem fallback neutro, sem URL inválida ou falsa autoria técnica.
- R4: botão copia texto completo/current, inclusive >4.000 caracteres;
  teste do HTML decodificado + browser comprovam clipboard/feedback.
- R5: escrita humana/app/admin bloqueada, incluindo restore_event direto e
  restore_selected em lotes mistos; `test_permissions` e suíte de atribuição
  comprovam negações e preservação das ações dos outros tipos.
- R6: harness de browser isola banco/código e conclui cenário initial com
  teardown seguro; testes de segurança do harness e browser real comprovam.

## Allowed files and blast radius

Novos arquivos permitidos (chaves expandem nomes literais):

- `apps/labresults/{__init__.py,apps.py,admin.py,urls.py,views.py,README.md}`.
- `apps/labresults/models/{__init__.py,integration.py,releases.py,revisions.py}`.
- `apps/labresults/services/{__init__.py,actors.py,releases.py,presentation.py}`.
- `apps/labresults/migrations/{__init__.py,0001_initial.py}`.
- `apps/labresults/templates/labresults/release_detail.html`.
- `apps/labresults/tests/{__init__.py,helpers.py,test_models.py,test_presentation.py,test_permissions.py}`.
- `apps/events/templates/events/partials/event_card_labresult.html`.
- `apps/labresults/tests/{browser_settings.py,browser_fixture.py,browser_tunnel.py,test_browser_safety.py}`.
- `scripts/tests/{laboratory_browser.mjs,test_laboratory_browser_harness.mjs}`.
- `scripts/tests/laboratory_browser/{runtime.mjs,scenarios.mjs}`: divisão
  prevista em verification.md, sem antecipar correction/command em S1.

Integrações permitidas:

- `config/{settings,urls}.py`; `package.json` e `package-lock.json`, somente
  Playwright Core de teste conforme verification.md, sem mudar assets/bundle.
- `apps/events/{views,admin}.py`, `apps/core/permissions/utils.py`.
- `apps/events/templates/events/patient_timeline.html`.
- `apps/events/tests/{card_attribution_helpers,test_card_attribution_card_partials}.py`.
- O próprio `slice-001-system-release-prompt.md`, somente seus checkboxes.

Preservar ordenação/global filters, tags, PDFs, drafts e autoria de eventos
humanos. O fallback de testes pode usar tipo 5; card de sistema não deve ser
forçado a fixtures de draft estudantil ou promoção humana. Separar cobertura
sistêmica sem retirar assertions dos cards humanos. Não editar assets ou
bundles: reutilizar o handler atual. Não tocar `apps/events/models.py`,
accounts, patients ou hgproxy. Arquivo necessário fora da lista exige escalada.

## Failing-before plan

RED: teste de materialização falha por app/model/serviço ausente; teste de
renderização falha por falta de URL/card; teste de permissões comprova que
somente ocultar botão não basta, inclusive nas rotas de restauração.
Antes do GREEN do harness, teste de preflight deve recusar banco não exclusivo
ou manifesto divergente. Guardar saídas antes de implementar.

## Implementation constraints

Seguir política de engenharia do repositório e a menor mudança correta.
Schema planejado é aditivo; obter aprovação exigida por AGENTS/workflow antes
de criar/aplicar migrações. Nunca aplicar em banco persistente sem aprovação.
Somente primeira materialização/reentrega idêntica neste slice; aplicar uma
revisão diferente fica para S3. Não criar cliente, sync state ou comando.
Documentar em README a superfície entregue, execução initial e partes ainda
não disponíveis. Seguir verification.md para banco efêmero: não modificar a
skill existente, migrar dev compartilhado ou limpar fixtures por EventAdmin.
Manter CLI fina e separar runtime de cenários nos módulos autorizados (F-007).

<!-- markdownlint-disable MD013 -->

Acima de 300 linhas por arquivo, registrar plano de divisão; nunca ultrapassar 450. Provar o mesmo comando público e os testes com os módulos extraídos.

<!-- markdownlint-enable MD013 -->

## Validation

Focused:

```bash
./scripts/test.sh \
  apps.labresults.tests.test_models \
  apps.labresults.tests.test_presentation \
  apps.labresults.tests.test_permissions \
  apps.labresults.tests.test_browser_safety apps.events
node --test scripts/tests/test_laboratory_browser_harness.mjs
```

Gates obrigatórios: AGENTS e coding standards; testes imediatamente após
alteração de código, lint/typecheck do escopo e Markdown lint nos `.md` tocados.
Runtime: implementar e executar o cenário initial definido em
`../verification.md`, em banco efêmero, com manifestos de código e teardown.

```bash
node scripts/tests/laboratory_browser.mjs \
  --scenario initial --run-id <UUID> --allow-owned-test-db
```

Não executar jornadas/cleanup de verify-eqmd nem migrate no dev compartilhado.
Autorização do slice/ensaio e preflight são pré-requisitos; falta de ambiente
ou permissão é bloqueio explícito. Não usar dados reais como evidência.

## Acceptance criteria

- [ ] R1: dois itens de um instante produzem um card e IDs únicos.
- [ ] R2: somente identidade técnica inativa e sem privilégios é autora.
- [ ] R3: detalhe autenticado, conteúdo escapado e revisão inicial consultável.
- [ ] R4: clipboard completo e feedback comprovados na superfície real.
- [ ] R5: mutações/restaurações humanas negadas; outros eventos preservados.
- [ ] R6: browser initial provado com código correto, banco isolado e teardown.

## Escalation and evidence report

Retornar `BLOCKED_NEEDS_DECISION` se houver contradição, migração não
autorizada, nova política clínica/segurança ou necessidade de ampliar arquivos.
Relatório `/tmp/sirhosp-slice-lab-001-report.md`: status, R→evidência, arquivos,
RED/GREEN, comandos/exit codes, runtime, limitações e decisões pendentes.

## Worker handoff

Implementar somente S1 após autorização. Reconstruir contexto pelas referências,
seguir AGENTS, produzir evidências e parar. Não atualizar `tasks.md`, outros
slices, commit, push, merge ou archive. Ao concluir, retornar
`READY_FOR_REVIEW` e `REPORT_PATH=/tmp/sirhosp-slice-lab-001-report.md`;
sem runtime/gates necessários, retornar bloqueio com evidência.
