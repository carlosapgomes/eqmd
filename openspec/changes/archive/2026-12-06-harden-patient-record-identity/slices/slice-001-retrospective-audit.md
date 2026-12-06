# S1 — Auditoria retroativa somente-leitura

## Identity

Change: `harden-patient-record-identity`. Tasks: `tasks.md`, grupo 1.
Sem dependência de outro slice; não adicionar schema nem alterar fluxos humanos.

## Objective

Permitir ao owner conhecer colisões e inconsistências pelas novas regras sem
escrever dados, consultar o hospital ou escolher titulares.

## Entry and exit boundary

Entrada: código atual sem novas colunas, com S1 autorizado para execução.
Saída: comando e chave compartilhada verificáveis em banco legado, sem tocar
cadastro, admin, sync, schema ou dados brutos. O relatório inclui limites do
estado auditado; não afirma que constraints ou correção já foram entregues.
S2 só começa depois da aceitação independente desta unidade completa.

## Read first

- `AGENTS.md`, `PROJECT_CONTEXT.md`, `openspec/config.yaml` e
  `docs/workflows/coding-standards.md`.
- [proposal.md](../proposal.md).
- [design.md](../design.md).
- Deltas em `specs/patients/spec.md` e `specs/laboratory-synchronization/spec.md`
  relativos à raiz desta change; specs canônicas correspondentes.
- `docs/adr/ADR-0007-audited-patient-record-identity-corrections.md`.

Ler especificamente design D2/D3/D6 e:
`apps/patients/services/patient_identity.py`,
`apps/patients/services/temporary_record.py`,
`apps/patients/models.py`, `apps/labresults/services/selection.py`,
`apps/patients/migrations/0003_patient_record_number_lifetime_unique.py`.

## Requirements

- R1 — Parser distingue números hospitalares, internos e marcadores antes da
  limpeza; identidade ignora zeros/separadores, remoto conserva zeros.
  Whitespace externo de internos usa o conjunto D2, não strip/TRIM genéricos;
  prefixos e `::voided::` são case-insensitive. Evidência: matriz unitária +
  anotação SQL equivalente com tab/CR/LF/NBSP, caixa mista e CR/LF numérico.
- R2 — Comando audita todos os donos retidos, linhas repetidas e cache atual,
  separando simples formatação de erro acionável. Evidência: fixtures sintéticas
  com dois pacientes, mesmo paciente repetido, soft delete, cache órfão e
  só-zeros legados (achado acionável, sem reescrever nem invalidar).
- R3 — Agregados default; flags privadas/status conforme D6, sem HTTP ou writes.
  Evidência: testes de saída, snapshot de tabelas/caches e mocks de transporte.
- R4 — Runbook explica execução somente-leitura e não promete corrigir achados.
  Evidência: comando em banco de teste e exemplos sintéticos revisados.

## Expected blast radius

Criar:

- `apps/patients/services/record_identity/__init__.py`.
- `apps/patients/services/record_identity/normalization.py`.
- `apps/patients/services/record_identity/expressions.py`.
- `apps/patients/services/record_identity/audit.py`.
- `apps/patients/management/commands/audit_patient_record_numbers.py`.
- `apps/patients/tests/test_record_identity_normalization.py`.
- `apps/patients/tests/test_record_identity_audit.py`.
- `docs/workflows/patient-record-identity-runbook.md`.

Nenhum arquivo de aplicação existente precisa mudar neste slice. Não adicionar
colunas, gates de deploy, gerador novo ou mecanismo mutante de reparo.
A detecção de invalidação explícita será integrada em S3.

## Failing-before plan

Adicionar testes que importam parser e invocam o novo comando; demonstrar RED
por módulos/comando ausentes. Depois testar paridade em PostgreSQL, não apenas
duplicar expectativas de duas funções Python. Banco de teste é isolado, nunca
apontado ao eon ou à cópia clínica persistente.

## Implementation constraints

Somente serviço de leitura e transporte CLI; não chamar save, update, delete,
signals, criação de integração ou invalidação de cache. Snapshot consistente.
Constantes de separadores e prefixos não devem divergir do contrato D2.
Não trocar comparadores existentes antecipadamente em S1.

## Validation

### Requirement-to-evidence map

- R1 → `test_record_identity_normalization`: casos positivos/negativos e
  anotação SQL real; igualdade entre duas funções Python não é evidência SQL.
- R2 → `test_record_identity_audit`: colisões por linha/pessoa e cache divergente;
  inventário de barras não falha, só-zeros não invalidados falham.
- R3 → mesmo módulo: flags, exit status, captura de saída, tabelas/caches antes
  e depois e nenhuma chamada HTTP; cobrir também a execução com achados.
- R4 → runbook: exemplos sintéticos correspondem às opções testadas do comando.

### Focused validation

```bash
./scripts/test.sh \
  apps.patients.tests.test_record_identity_normalization \
  apps.patients.tests.test_record_identity_audit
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

Execução do comando somente contra fixtures sintéticas do banco de teste, com
saída agregada e detalhada verificadas pelos testes; nenhuma consulta real ao
hospital nem necessidade de navegador neste slice.

## Acceptance criteria

- [ ] R1: paridade SQL/Python, whitespace explícito e caixa mista demonstrados.
- [ ] R2: colisões, cache e inventário de barra demonstrados sem reescrita.
- [ ] R3: privacidade, exit status e não mutação demonstrados.
- [ ] R4: runbook com exemplos sintéticos e gates de autorização explícitos.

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

Escrever `/tmp/sirhosp-slice-001-report.md` com status `READY_FOR_REVIEW` ou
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
`READY_FOR_REVIEW` and `REPORT_PATH=/tmp/sirhosp-slice-001-report.md`.
