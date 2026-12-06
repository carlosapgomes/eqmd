# S2 — Trocas classificadas e entrada hospitalar numérica

## Identity

Change: `harden-patient-record-identity`. Tasks: `tasks.md`, grupo 2.
Depende de S1 aceito.

## Objective

Novas entradas hospitalares são exclusivamente numéricas e toda nova transição
tem classificação coerente, preservando legado e identificadores internos.

## Entry and exit boundary

Entrada: S1 aceito, parser/expressão disponíveis e auditoria legada funcionando.
Saída: todas as portas humanas gerenciadas gravam/classificam sob as mesmas
regras, com admin genérico fechado e lookup coerente. A única evolução de
schema deste slice é a classificação; não há invalidação nem garantia canônica
concorrente no banco. Não concluir após alterar apenas forms ou apenas admin.

## Read first

- `AGENTS.md`, `PROJECT_CONTEXT.md`, `openspec/config.yaml` e
  `docs/workflows/coding-standards.md`.
- [proposal.md](../proposal.md).
- [design.md](../design.md).
- Deltas em `specs/patients/spec.md` e `specs/laboratory-synchronization/spec.md`
  relativos à raiz desta change; specs canônicas correspondentes.
- `docs/adr/ADR-0007-audited-patient-record-identity-corrections.md`.

Ler design D1/D2/D4 e código:
`apps/patients/forms.py`, `models.py`, `validators.py`, `admin.py`,
`views.py` (trocas e RecordNumberLookupAPIView), `signals.py`,
`services/patient_identity.py`, `temporary_record.py`,
`consolidation_plan.py`, `consolidation_prefill.py`,
`patient_record_consolidation.py`. Ler os templates listados abaixo.

## Requirements

- R1 — Inicial, regularização TMP e atualização hospitalar recebem enum correto;
  legado recebe unknown sem inferência. Não antecipar as novas operações admin
  de S3; a consolidação excepcional existente continua na porta confiável.
  Evidência: testes de fluxo e migration.
- R2 — Todos os novos números manuais hospitalares validam dígitos e exibem ajuda;
  POST direto inválido reverte criação/troca. Metadados de legado não exigem
  reformatar número. Rejeitar sequências só de zeros; preservar erro específico
  TMP- antes do formato genérico e mostrar erros reais na troca rápida e
  regularização. Evidência: forms, admin, serviço, views e navegador.
- R3 — Conflitos e lookup usam identidade S1; lookup ambíguo não retorna first.
  Reserva legítima inclui histórico e soft delete. Evidência: testes com barra
  e zeros, incluindo resolução da URL com slash e HTTP 409 na ambiguidade;
  um titular com duas linhas retorna 200, não 409; marcador voided retorna
  found=false. Formato armazenado e permissão de divulgação permanecem.
- R4 — TMP e DUP controlados continuam funcionais; plano de consolidação obsoleto
  é recusado, sem liberar entrada alfanumérica humana. Evidência: regressões.
- R5 — Desabilitar add genérico no ModelAdmin, inclusive para superusuário;
  congelar paciente/número/is_current/previous_record_number/kind/autores e
  timestamps. POST normal não obtém error_correction nem reativa histórico
  persistido pelo signal, inclusive com instância obsoleta. Evidência: add/edit
  diretos, staff com permissões e atual real preservado após tentativa.

## Expected blast radius

- Novos `services/record_identity/transitions.py` e helpers específicos no pacote.
- `apps/patients/{models,forms,validators,views,admin}.py`: delegação curta;
  `apps/patients/urls.py` somente para slash no argumento do lookup exato;
  `signals.py` para impedir reativação de linha persistida e desativação
  colateral do atual real; não reescrever outros fluxos de signals.
- `apps/patients/services/patient_identity.py`,
  `consolidation_plan.py`, `consolidation_prefill.py`,
  `patient_record_consolidation.py`.
- Nova migration posterior ao head para `change_kind`; não editar anteriores.
- `apps/patients/templates/patients/patient_form.html`,
  `record_number_form.html`, `patient_detail.html`,
  `partials/record_number_section.html`.
- Novos testes `test_record_transition_classification.py` e
  `test_record_numeric_entry.py` em `apps/patients/tests/`.
- Regressões em `test_patient_identity_record_numbers.py`,
  `test_record_tracking_models.py`, `test_record_tracking_views.py`,
  `test_forms.py`, `test_api_views.py`, `test_record_consolidation.py`,
  `test_consolidation_review.py`, `test_temporary_record_creation.py`,
  `test_temporary_record_prefix_protection.py` e
  `apps/events/tests/test_record_tracking_events.py`.
- Runbook de S1.

Fixtures que representam novas entradas humanas precisam de números válidos;
testes de legado alfanumérico permanecem usando criação/import confiável.
Não refatorar importadores, aplicar unicidade canônica final, alterar sync,
adicionar invalidação ou ampliar permissão nesta etapa.

## Failing-before plan

Testes RED para enum ausente, formulário aceitando barra/letras/só-zeros e
conflitos entre "0012345/6" e "123456". Cobrir "000123" válido, precedência TMP,
mensagem útil no modal e regularização, add genérico desabilitado e tentativa
de reativar histórico sem desativar o atual real. Acrescentar submissão direta,
metadata edit com barra e lookup ambíguo vs. duas linhas do mesmo titular.
Preservar testes de reserva histórica/soft delete; não os remover para passar.

## Implementation constraints

Validação de nova entrada é diferente de parsing legado. Não fortalecer
indiscriminadamente clean() de forma a impedir salvar metadados antigos.
Enum desconhecido não é opção de nova troca; legado somente por migration.
Escolha de correção não pode ser default nem acessível antes de S3.
Preservar a mensagem específica TMP- validando prefixo antes do formato novo.
Para estado de ModelForm/UUID, usar `_state.adding`, nunca truthiness de pk.
A criação admin genérica fica fechada; os fluxos gerenciados continuam ativos.
Edição de metadados deve manter created_by original, mesmo quando o form recebe
outro usuário; updated_by vem do servidor. Testar essa invariável no form de
edição, cujo save atual atribui created_by mesmo em instância persistida.
Unicidade do banco ainda é textual; não prometer proteção concorrente nova
antes de S4. Plano antigo não pode ser executado por coerção automática de key.

## Validation

### Requirement-to-evidence map

- R1 → `test_record_transition_classification`: inicial definitivo/TMP,
  regularização, atualização, migration com legado unknown e rollback de troca.
- R2 → `test_record_numeric_entry` e testes atuais de temporários: todas as
  portas servidor, só-zeros, TMP prioritário, mensagens e browser dev.
- R3 → `test_patient_identity_record_numbers` + `test_api_views`: reserva,
  URL com slash, um titular/várias linhas, 409 sem PHI e marcador sem titular.
- R4 → `test_record_consolidation` e regressões de temporários: destino interno
  confiável e plano antigo recusado, sem abrir bypass numérico ao usuário.
- R5 → testes de identidade/admin: add direto bloqueado, campos/atores não
  forjados e tentativa de reativar histórico deixa o atual real intacto.

### Focused validation

```bash
./scripts/test.sh \
  apps.patients.tests.test_record_transition_classification \
  apps.patients.tests.test_record_numeric_entry \
  apps.patients.tests.test_patient_identity_record_numbers \
  apps.patients.tests.test_api_views \
  apps.patients.tests.test_record_consolidation \
  apps.patients.tests.test_temporary_record_creation \
  apps.patients.tests.test_temporary_record_prefix_protection \
  apps.events.tests.test_record_tracking_events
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

Ler `.pi/skills/verify-eqmd/SKILL.md` e demonstrar em dev com pacientes sintéticos:
cadastro, modal rápido, formulário de troca e regularização exibem ajuda;
barra é rejeitada sem perder o atual; temporário regulariza. Evidência de
navegador real, sem contas/segredos clínicos em relatório.

## Acceptance criteria

- [ ] R1: classificação e legado unknown demonstrados sem inferência.
- [ ] R2: barra/letras/só-zeros rejeitados, erro TMP preservado e ajuda visível.
- [ ] R3: comparação canônica e lookup seguro sem reescrita demonstrados.
- [ ] R4: TMP/DUP confiáveis e consolidação preservados.
- [ ] R5: add genérico e forja de campos/reativação histórica são bloqueados.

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

Escrever `/tmp/sirhosp-slice-002-report.md` com status `READY_FOR_REVIEW` ou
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
`READY_FOR_REVIEW` and `REPORT_PATH=/tmp/sirhosp-slice-002-report.md`.
