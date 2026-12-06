# S3 — Invalidação auditada exclusiva no admin

## Identity

Change: `harden-patient-record-identity`. Tasks: `tasks.md`, grupo 3.
Depende de S2 aceito. Esta é a revisão operacional anterior ao gate S4.

## Objective

O owner corrige alegações erradas no admin sem apagar histórico, e auditoria,
lookup e sync passam a considerar apenas alegações não invalidadas.

## Entry and exit boundary

Entrada: S2 aceito, portas humanas protegidas e classificação persistida.
Saída: operação admin completa de histórico/atual, decisão auditada e mesma
semântica em leitura, lookup, auditoria e sync. Não concluir com apenas colunas,
serviço sem confirmação admin ou UI sem autorização/revalidação de servidor.
A revisão até S3 é a primeira candidata operacional, mas deploy e saneamento
não pertencem ao worker. READY_FOR_REVIEW não libera S4 automaticamente.

## Read first

- `AGENTS.md`, `PROJECT_CONTEXT.md`, `openspec/config.yaml` e
  `docs/workflows/coding-standards.md`.
- [proposal.md](../proposal.md).
- [design.md](../design.md).
- Deltas em `specs/patients/spec.md` e `specs/laboratory-synchronization/spec.md`
  relativos à raiz desta change; specs canônicas correspondentes.
- `docs/adr/ADR-0007-audited-patient-record-identity-corrections.md`.

Ler design D1/D3/D5/D6/D7/D8, `apps/patients/admin.py`, `models.py`,
`signals.py`, pacote de identidade de S1/S2,
`apps/events/models.py` (RecordNumberChangeEvent),
`apps/labresults/services/selection.py`, `checkpoints.py`, `preview.py`,
`apps/labresults/tests/test_selection.py`, `test_concurrency.py`.

## Requirements

- R1 — Metadados de invalidação preservam valor/dono/reason original, exigem
  ator/data/motivo coerentes e nunca coexistem com is_current. A reserva textual
  do banco exclui invalidados e motivo só de whitespace é recusado no check SQL.
  A guarda reversa executa antes de remover schema e recusa rollback havendo
  invalidação gravada. Evidência: model/migration/ORM e reversão bloqueada.
- R2 — Apenas superusuário ativo confirma operação admin com CSRF; histórico
  pode ser invalidado sem novo atual. Campos protegidos não são editáveis
  genericamente. Linha invalidada é integralmente read-only no admin; edição
  ordinária GET/POST retorna 403, inclusive para motivo/data. Evidência:
  GET/POST, staff/inativo/anônimo, serviço direto e link editar ausente.
- R3 — Correção atual é atômica; destino hospital ou DUP gerado; soft-deletado
  recebe cache correto; erro, destino conflitante e confirmação obsoleta
  não deixam escrita parcial. Evidência: transações/concorrência e GET/POST
  admin + FK após refresh_from_db + str(assignment) + evento/cache em duplicado
  excluído, sem presumir filtro em `_base_manager`.
- R4 — Decisão tem auditoria administrativa na mesma transação, repetição não
  apaga primeira decisão, outras claims não são invalidadas automaticamente.
  Evidência: testes de LogEntry, rollback e repetição.
- R5 — Histórico e card distinguem invalidação sem reescrever evento; lookup,
  audit e sync ignoram só claims invalidadas. História legítima/deletados
  ainda bloqueiam. Não usar fallback do getter para cache sem linha atual
  válida/coerente. Evidência: rendering, seleção, relatório e permissões.
- R6 — Revalidação durante fetch recusa contexto corrigido sem checkpoint;
  dry-run não escreve e o formato remoto/zeros não muda. Evidência: clientes
  fake e testes concorrentes/preview.
- R7 — Runbook demonstra estado utilizável S3 sem depender de S4 para corrigir
  os dados que bloqueiam S4; ingestão continua desligada. Evidência: ensaio
  automatizado/sintético de migração intermediária + checklist operacional.
  A primeira release da main contém S1–S3, sem S4, via runbook eon vigente;
  S4 fica fora da main até owner confirmar implantação/saneamento e autorizar.

## Expected blast radius

- `apps/patients/services/record_identity/invalidation.py` e pacote S1/S2.
- `apps/patients/{models,admin,forms,signals,views}.py`: apenas integração.
- Novo `apps/patients/admin_record_numbers.py` para forms/handlers coesos,
  se necessário, sem concentrar regras clínicas em ModelAdmin.
- Nova migration para metadados/checks e reserva textual parcial.
- Novos templates em
  `apps/patients/templates/admin/patients/patientrecordnumber/`
  para confirmação e links de operações específicas.
- `apps/patients/templates/patients/partials/record_number_section.html`,
  `apps/events/templates/events/partials/event_card_record_change.html`.
- `apps/labresults/services/selection.py`; `checkpoints.py` apenas se
  delegação existente não bastar para revalidar corretamente.
- Novos testes `apps/patients/tests/test_record_admin_invalidation.py`,
  `test_record_invalidation_transactions.py`.
- Regressões de identidade, audit, lookup, histórico e consolidação em testes
  de S1/S2; `apps/events/tests/test_record_tracking_events.py`.
- `apps/labresults/tests/test_selection.py`, `test_concurrency.py`,
  `test_command_privacy.py`, `test_command.py`.
- Runbook de S1.

Não alterar payload hgproxy, bootstrap, feed, revisões, cron, env, compose ou
pacientes reais. Não criar undo, bulk auto-correction ou novo tipo de evento.

## Failing-before plan

Testes RED invocam novas operações admin e esperam invalidação preservada;
incluem caso sintético A errado histórico/B correto atual e duplicado excluído.
Demonstrar que staff com permissões ordinárias ainda não pode corrigir.
Testar falha de auditoria e mudança entre GET/POST antes do caminho feliz.

## Implementation constraints

Atribuição atual só é invalidada após preparar substituição, dentro da mesma
transação com locks e auditoria. Campo paciente/cause/validade não é porta
alternativa de transferência. PROTECT da referência de ator preserva decisão.
`Patient._base_manager` foi verificado sem filtro; não alterar managers globais.
O signal de cache usa `patient_id` e `Patient.all_objects`, não `Patient.objects`.
Use select_related no admin/serviço sem depender disso para mascarar FK uncached.
Cobrir também correção do soft-deletado via evento e recarga de objetos.
Adicionar a guarda reversa como última operação forward de S3, para que rode
primeiro no backward; nenhuma remoção de campo pode preceder a recusa.
Motivo só de whitespace D2 deve falhar no serviço e no check PostgreSQL.
Adaptação de consolidação mantém sua exceção auditada, não cria bypass manual.
A UI normal não oferece error_correction nem destino DUP digitável.
Não salvar linha invalidada para disparar recriação/reativação de evento antigo.

## Validation

### Requirement-to-evidence map

- R1 → `test_record_invalidation_transactions`: partial unique, checks,
  liberação do número e guarda reversa executada antes de alteração de schema.
- R2 → `test_record_admin_invalidation`: GET/POST, CSRF real, motivo obrigatório,
  usuários proibidos e edição comum/admin de linha invalidada bloqueada.
- R3 → ambos os módulos: correção atual, DUP, conflito, confirmação obsoleta,
  FK recarregada/evento/cache soft-deletado e rollback completo.
- R4 → ambos: LogEntry atômico, primeira decisão preservada e outras claims
  inalteradas; simular falha da auditoria antes do commit.
- R5 → regressões de audit/lookup/eventos + `test_selection`: badge, claim
  invalidada excluída, legítima retida e nenhum fallback para cache incoerente.
- R6 → `test_concurrency`, `test_command_privacy`, `test_command`: correção em
  voo não comita; formato remoto/estado preservados; dry-run sem escrita.
- R7 → ensaio de migrations intermediárias em banco de teste e runbook: S3
  atende correção sem S4; evidência não é autorização de produção.

### Focused validation

```bash
./scripts/test.sh \
  apps.patients.tests.test_record_admin_invalidation \
  apps.patients.tests.test_record_invalidation_transactions \
  apps.patients.tests.test_record_identity_audit \
  apps.patients.tests.test_api_views \
  apps.events.tests.test_record_tracking_events \
  apps.labresults.tests.test_selection \
  apps.labresults.tests.test_concurrency \
  apps.labresults.tests.test_command_privacy \
  apps.labresults.tests.test_command
```

Validar lint Python no container sobre arquivos Python tocados e typecheck
sobre os novos módulos do pacote `apps/patients/services/record_identity/`
usando `./scripts/typecheck.sh`. Não instalar ferramentas para vencer falhas.

### Project-required gates

Cumprir `AGENTS.md`, inclusive `./scripts/test.sh` após código e Markdown lint
nos documentos alterados. Migrations somente no banco de teste criado pelo
runner; aprovação do owner antes de aplicar em banco persistente.
Não executar comandos da seção operacional do runbook.

### Runtime/verification evidence

Ler `.pi/skills/verify-eqmd/SKILL.md`; no admin dev usar somente pacientes
sintéticos. Provar histórico invalidado, correção atual, motivo obrigatório,
badge e bloqueio staff não superusuário. Capturar evidência sem credenciais.
Dry-run de integração somente com cliente fake/teste, não contra produção.

## Acceptance criteria

- [ ] R1: checks, número liberado e rollback destrutivo bloqueado demonstrados.
- [ ] R2: autorização/CSRF e edição de linha invalidada bloqueada no servidor.
- [ ] R3: correção atual, DUP, cache soft-deletado e rollback demonstrados.
- [ ] R4: auditoria atômica, repetição e outras claims preservadas.
- [ ] R5: histórico/badge, lookup, audit e colisões efetivas demonstrados.
- [ ] R6: contexto corrigido durante fetch não comita; dry-run é não mutante.
- [ ] R7: release eon S1–S3 sem S4 e gate humano para S4 documentados.

## Escalation conditions

A lista de arquivos é o blast radius esperado, não autorização para expansão
silenciosa. Se outro arquivo for necessário, justificar e pedir aprovação
antes de alterá-lo, conforme AGENTS; expansão material ou nova decisão bloqueia.

Parar com `BLOCKED_NEEDS_DECISION` diante de contradição spec/design, nova decisão
de produto/identidade/autorização, mudança de contrato remoto, expansão material
dos arquivos listados, migration não prevista ou risco clínico/privacidade não
coberto. Não resolver achados de pacientes reais nem usar produção como fixture.
Falha preexistente, banco de teste compartilhado ou ferramenta ausente também
bloqueiam; não destruir/recriar dados para prosseguir.

## Evidence report

Escrever `/tmp/sirhosp-slice-003-report.md` com status `READY_FOR_REVIEW` ou
`BLOCKED_NEEDS_DECISION`, requisitos → testes/evidências, arquivos alterados,
RED reproduzível, GREEN, comandos e exit status, runtime, expansão inesperada,
limitações e decisões pendentes. Não incluir PHI, segredos ou diff duplicado.

## Worker handoff

Implement only this approved slice. Reconstruct context from these references,
not previous conversation. Follow repository engineering policy. Produce
failing-before evidence, the smallest correct implementation, focused checks
and required gates. Produce the evidence report and STOP. Do not update
`tasks.md`, commit, push, merge, archive, deploy, or start another slice.
If blocked, return `BLOCKED_NEEDS_DECISION`; otherwise return
`READY_FOR_REVIEW` and `REPORT_PATH=/tmp/sirhosp-slice-003-report.md`.
