# Slice 002: Comando de auditoria e saneamento de internações órfãs

## Identity

- **Slice:** 002 — Comando de auditoria e saneamento de internações órfãs
- **Change:** `close-admission-on-status-change`
- **Task:** `../tasks.md` -> S2

## Objective

Criar o comando `close_orphan_admissions` (dry-run por padrão, `--apply`
exigindo `--actor <username>`) para encerrar com segurança e idempotência as
internações ativas pertencentes a pacientes com status `OUTPATIENT (1)` ou
`DECEASED (6)`.

## Read first

- `AGENTS.md`
- `PROJECT_CONTEXT.md`
- `openspec/changes/close-admission-on-status-change/design.md` — D4
- `apps/patients/models.py` — `Patient.discharge_patient` e `PatientAdmission`
- `apps/patients/management/commands/audit_patient_record_numbers.py` —
  referência de CLI somente leitura
- `apps/patients/management/commands/refresh_patient_data.py` — referência de
  `--dry-run`
- `apps/events/models.py` — `StatusChangeEvent`

## Requirements

- **R1** Execução padrão (sem `--apply`) opera em dry-run estritamente
  somente leitura: exibe contagens agregadas por status (`OUTPATIENT` e
  `DECEASED`) e lista/resumo das internações órfãs encontradas, sem gravar em
  `PatientAdmission`, `Patient` ou `DischargeEvent`.
- **R2** `--apply` sem `--actor <username>`, ou com username inexistente, falha
  com `CommandError` e não realiza nenhuma escrita no banco.
- **R3** `--apply --actor <username>` encerra, em `transaction.atomic()` por
  paciente:
  - internações ativas de pacientes `DECEASED` com `discharge_type=DEATH`,
    preservando `patient.status == DECEASED`;
  - internações ativas de pacientes `OUTPATIENT` com
    `discharge_type=ADMINISTRATIVE`, preservando
    `patient.status == OUTPATIENT`;
  - `discharge_datetime` resolvido do `StatusChangeEvent` mais recente com
    `new_status == patient.status` e `event_datetime >= admission_datetime`,
    com fallback para `max(patient.updated_at, admission_datetime)`;
  - `discharged_by = actor` e limpeza de `bed`, `ward` e
    `current_admission_id`.
- **R4** Pacientes `INPATIENT (2)` e `EMERGENCY (3)` nunca são alterados, e
  uma segunda execução do comando (dry-run ou `--apply`) reporta zero
  internações órfãs e não executa novas escritas.

## Requirement -> Evidence Matrix

<!-- markdownlint-disable MD013 -->

| Requirement | Primary evidence                                                                                                                                          | Secondary evidence                                                                                                  |
| ----------- | --------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| R1          | Teste em `test_close_orphan_admissions.py` executando `call_command("close_orphan_admissions")`                                                           | Asserção de `is_active=True` inalterado e 0 `DischargeEvent` criados                                                |
| R2          | Testes em `test_close_orphan_admissions.py` para `--apply` sem `--actor` e com `--actor` inválido                                                         | Asserção de `CommandError` e ausência de mutação                                                                    |
| R3          | Testes em `test_close_orphan_admissions.py` para pacientes `DECEASED` e `OUTPATIENT` com e sem `StatusChangeEvent` (incluindo evento anterior à admissão) | Asserção de `discharge_datetime >= admission_datetime`, `discharged_by == actor`, status preservado e campos limpos |
| R4          | Teste em `test_close_orphan_admissions.py` com paciente `INPATIENT` e `EMERGENCY` + reexecução idempotente                                                | Asserção de `INPATIENT`/`EMERGENCY` intactos e 0 novas escritas na segunda execução                                 |

<!-- markdownlint-enable MD013 -->

## Expected blast radius

```yaml
expected_files:
  - apps/patients/management/commands/close_orphan_admissions.py
  - apps/patients/tests/test_close_orphan_admissions.py
out_of_scope:
  - apps/patients/models.py
  - apps/patients/signals.py
  - apps/patients/views.py
  - apps/patients/migrations/
  - apps/patients/templates/
```

Preserved behavior: `refresh_patient_data`, `audit_patient_record_numbers` e
todos os demais comandos existentes permanecem inalterados.

## Failing-before plan

- **Surface:** TDD (`./scripts/test.sh`)
- **Target:** `./scripts/test.sh apps.patients.tests.test_close_orphan_admissions`
- **Expected failure:** `CommandError: Unknown command: 'close_orphan_admissions'`
  antes da criação do comando.

## Structural check

Aprovação exige que `close_orphan_admissions.py` reutilize
`patient.discharge_patient(...)` (confirmado por
`rg -n "discharge_patient" apps/patients/management/commands/close_orphan_admissions.py`)
e não execute `.delete()` ou SQL raw de escrita.

## Implementation constraints

- Não executar o comando em produção automaticamente (nem em migrations).
- Depende da conclusão de S1 para que `discharge_patient(..., DEATH)` preserve
  `DECEASED`.
- Seguir políticas globais de `AGENTS.md`.

## Validation

- **Focused:** `./scripts/test.sh apps.patients.tests.test_close_orphan_admissions`
- **Project gates:** conforme `AGENTS.md`.
- **Runtime / UI verification:** não aplicável (comando CLI coberto por testes
  com `call_command`).

## Acceptance criteria

- [ ] **R1:** Execução padrão não altera nenhum registro no banco e reporta as
      contagens de órfãos por status.
- [ ] **R2:** `--apply` sem `--actor` válido levanta `CommandError` sem mutar
      dados.
- [ ] **R3:** `--apply --actor <username>` encerra órfãos de `DECEASED` e
      `OUTPATIENT` com `discharge_type` correto, `discharge_datetime >= admission_datetime`,
      `discharged_by = actor`, status preservado e campos limpos.
- [ ] **R4:** Pacientes `INPATIENT`/`EMERGENCY` não são alterados e reexecução
      é idempotente (0 órfãos restantes).
- [ ] Gates aplicáveis verdes e checagem estrutural aprovada.
- [ ] Resultado binário final: `READY_FOR_REVIEW` (toda evidência coletada) ou
      `BLOCKED_NEEDS_DECISION`.

## Escalation conditions

Parar e retornar `BLOCKED_NEEDS_DECISION` se houver contradição no contrato,
regra de escolha de timestamp incompatível com `discharge_after_admission`, ou
expansão material de escopo.
