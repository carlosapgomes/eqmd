# S4 — Ativação segura da unicidade canônica

## Identity

Change: `harden-patient-record-identity`. Tasks: `tasks.md`, grupo 4.
Depende de S3 aceito e autorização explícita após release S3 implantada e
saneamento/auditoria aprovados pelo owner. S4 não entra em main nem na imagem
intermediária antes desse gate. Não executar rollout ou saneamento real.

## Objective

PostgreSQL impede corridas e duplicações canônicas não invalidadas, com
preflight seguro e procedimento de ativação que não reescreve o legado.

## Entry and exit boundary

Entrada obrigatória: S3 aceito e confirmação explícita do owner de primeira
release S1–S3 implantada, saneamento/auditoria aprovados e autorização para S4.
Sem essa confirmação, retornar BLOCKED_NEEDS_DECISION antes de editar código,
mesmo que todos os testes de S3 estejam verdes. Não presumir o gate pela ordem
de tasks nem consultar produção para tentar verificá-lo por conta própria.
Saída: garantia canônica testada e migração/runbook revisáveis; aplicar migration
em banco persistente e publicar segunda release seguem fora do slice.

## Read first

- `AGENTS.md`, `PROJECT_CONTEXT.md`, `openspec/config.yaml` e
  `docs/workflows/coding-standards.md`.
- [proposal.md](../proposal.md).
- [design.md](../design.md).
- Deltas em `specs/patients/spec.md` e `specs/laboratory-synchronization/spec.md`
  relativos à raiz desta change; specs canônicas correspondentes.
- `docs/adr/ADR-0007-audited-patient-record-identity-corrections.md`.

Ler design D2/D3/D7/D8, migrations atuais de patients, expressão S1,
`apps/patients/tests/test_patient_record_constraint_database.py`,
runbook de S1/S3, `deploy/eon/upgrade-runbook.md` e `deploy/eon/upgrade.sh`.
O documento geral de release serve para regras CI/tag da main; sua referência
operacional a upgrade-rootless é legada para eon e não deve guiar o rollout.

## Requirements

- R1 — Constraint parcial usa a mesma identidade Python/SQL e cobre ORM direto,
  bulk, atuais/históricos/soft-deletados, sem bloquear claim invalidada.
  Evidência: testes PostgreSQL e inspeção do índice realmente criado.
- R2 — Preflight agregado recusa colisões por linha e cache incoerente, sem
  mutação. Na mesma transação, obter ACCESS EXCLUSIVE nas tabelas patient e
  patientrecordnumber, nessa ordem, antes do preflight, até commit/rollback.
  Timeout finito/deadlock abortam sem schema parcial; não promover SHARE durante
  DDL. Evidência: migration executor sujo/limpo, escritor concorrente e timeout.
- R3 — Números brutos, previous_record_number, eventos e legado com barra/zeros
  permanecem intactos. Evidência: snapshots antes/depois da migration.
- R4 — Duas transações canonicamente equivalentes têm um vencedor e um erro
  de domínio; falha mantém o atual anterior. Evidência: teste concorrente real,
  não apenas mocking de IntegrityError.
- R5 — Runbook cobre versões S3/S4, gates, privacidade, backup e rollback
  preservando invalidação; nenhum teste ou comando ativa coleta. Evidência:
  ensaio em banco de teste e checklist operacional revisado. No eon usar
  upgrade.sh vigente com migrate gated; primeira tag main contém S1–S3 sem S4,
  segunda release só após saneamento e autorização, nunca pular migration
  final numa primeira imagem já contendo S4 para tentar corrigir depois.
- R6 — Suite completa e regressões de sync/temporários/consolidação passam.
  Evidência: logs de comandos com exit status; ADR continua Proposed até decisão.

## Expected blast radius

- Nova migration posterior a S3; estado de constraints em
  `apps/patients/models.py`.
- `apps/patients/services/record_identity/expressions.py` e auditoria,
  somente ajustes de reutilização/paridade necessários ao preflight.
- `apps/patients/services/patient_identity.py` para tradução de violação,
  caso o nome efetivo da constraint exija adaptação.
- `apps/patients/tests/test_patient_record_constraint_database.py`,
  `test_record_identity_normalization.py`,
  `test_record_identity_audit.py` e
  `test_record_invalidation_transactions.py`.
- `docs/workflows/patient-record-identity-runbook.md`;
  atualizar `docs/workflows/record-number-consolidation-runbook.md` apenas
  para remeter à identidade nova e à revisão de planos antigos.
- ADR-0007 somente esclarecimentos de implementação, sem mudança de status
  ou política sem revisão do owner.

Nenhuma migration histórica, script de deploy, regra de cron, configuração
hgproxy ou número persistido é reescrito. Não misturar remoção de barras
com ativação de constraint.

## Failing-before plan

Adicionar testes de ORM/race com variantes "0012345/6" e "123456" que demonstram
a insuficiência do índice textual anterior. Exercitar migration partindo de S3:
legado sujo falha sem mudanças; legado limpo com barra passa sem reformatar.
Todas as alterações de schema desses testes ficam no banco isolado de testes.

## Implementation constraints

Não usar índice UNIQUE simplesmente sobre coluna editável derivada;
a expressão funcional deve proteger também bulk e SQL direto. Não retirar
proteção antiga antes de a substituição estar garantida atomicamente.
Não tratar zero colisões entre pacientes como zero colisões entre linhas.
Não usar fake migrations nem executar rollback destrutivo no ambiente dev.
Runbook deve impedir deploy de uma imagem com migration final sobre legado
sujo antes de o owner dispor de S3, sem depender de editar arquivos no servidor.
Não integrar S4 em main até o gate humano; não executar upgrade-rootless no eon.
A manutenção deve drenar escritores antes de adquirir os locks D7. Não prometer
que toda transação SQL arbitrária evita deadlock: provar aborto seguro integral
em timeout/deadlock e ausência de promoção de lock durante a troca de índice.

## Validation

### Requirement-to-evidence map

- R1 → `test_patient_record_constraint_database` + matriz S1: índice instalado
  de fato, ORM/bulk, internos e exclusão de claims invalidadas.
- R2 → teste de migration com legado sujo/limpo, escritor separado, timeout e
  rollback sem schema parcial; verificar locks antes de qualquer preflight.
- R3 → snapshots de atribuições, previous numbers e eventos antes/depois.
- R4 → duas conexões/transações reais com chave equivalente; exatamente um
  vencedor e erro de domínio com atual anterior preservado no perdedor.
- R5 → runbook: releases separadas/gates do eon, guarda S3 e rollback compatível;
  não apresentar resultado de teste como evidência de saneamento real.
- R6 → comandos focados abaixo + suite completa conforme política do projeto.

### Focused validation

```bash
./scripts/test.sh \
  apps.patients.tests.test_patient_record_constraint_database \
  apps.patients.tests.test_record_identity_normalization \
  apps.patients.tests.test_record_identity_audit \
  apps.patients.tests.test_record_invalidation_transactions \
  apps.labresults
./scripts/test.sh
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

Evidência de migrations e concorrência no banco de testes PostgreSQL isolado.
Nenhum acesso a eon, backup real, alteração de env ou primeira coleta está
incluído. Registrar gates operacionais ainda pendentes para o owner.

## Acceptance criteria

- [ ] R1: índice real e paridade entre todas as portas demonstrados.
- [ ] R2: locks prévios e aborto seguro em timeout/concorrência demonstrados.
- [ ] R3: nenhum número/histórico bruto foi reformatado.
- [ ] R4: corrida real tem um vencedor e rollback de domínio correto.
- [ ] R5: duas etapas e rollback compatível documentados, sem ativação.
- [ ] R6: suite completa e regressões relevantes verdes.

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

Escrever `/tmp/sirhosp-slice-004-report.md` com status `READY_FOR_REVIEW` ou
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
`READY_FOR_REVIEW` and `REPORT_PATH=/tmp/sirhosp-slice-004-report.md`.
