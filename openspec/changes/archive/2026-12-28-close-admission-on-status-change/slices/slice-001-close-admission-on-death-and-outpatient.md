# Slice 001: Fechar internação ativa ao declarar óbito ou definir ambulatorial

## Identity

- **Slice:** 001 — Fechar internação ativa ao declarar óbito ou definir
  ambulatorial
- **Change:** `close-admission-on-status-change`
- **Task:** `../tasks.md` -> S1

## Objective

Garantir que `DeclareDeathView`, `SetOutpatientView`,
`Patient.discharge_patient()` e `update_patient_admission_status` fechem
qualquer `PatientAdmission` ativa, limpem `bed`/`ward`/`current_admission_id`
e preservem `Patient.Status.DECEASED` em altas por óbito.

## Read first

- `AGENTS.md`
- `PROJECT_CONTEXT.md`
- `openspec/changes/close-admission-on-status-change/design.md` — D1, D2 e D3
- `apps/patients/models.py` — `Patient.discharge_patient` e
  `Patient.update_denormalized_fields`
- `apps/patients/signals.py` — `update_patient_admission_status`
- `apps/patients/views.py` — `DeclareDeathView` e `SetOutpatientView`
- `apps/patients/forms.py` — `DeclareDeathForm` e `SetOutpatientForm`
- `apps/patients/tests/test_status_changes.py`
- `apps/patients/tests/test_signals.py`
- `apps/patients/tests/test_business_logic.py`

## Requirements

- **R1** Em `Patient.discharge_patient()` e `update_patient_admission_status`,
  `discharge_type == PatientAdmission.DischargeType.DEATH` resulta em
  `patient.status == Patient.Status.DECEASED`; qualquer outro `DischargeType`
  resulta em `patient.status == Patient.Status.OUTPATIENT`.
- **R2** Em `Patient.update_denormalized_fields()`, um paciente com
  `status == Patient.Status.DECEASED` e sem internações ativas mantém
  `status == Patient.Status.DECEASED`.
- **R3** `DeclareDeathView` (em `transaction.atomic()`):
  - com internação ativa: delega para `patient.discharge_patient()` com
    `discharge_datetime=death_time`, `discharge_type=DischargeType.DEATH`,
    `user=request.user`, `discharge_diagnosis=reason`, encerrando a internação
    (`is_active=False`, `discharged_by=request.user`), mantendo
    `patient.status=DECEASED` e limpando `bed=""`, `ward=None`,
    `current_admission_id=None`;
  - sem internação ativa: atualiza `status=DECEASED`, `bed=""`, `ward=None`,
    `current_admission_id=None`, `updated_by=request.user`.
- **R4** `SetOutpatientView` (em `transaction.atomic()`):
  - com internação ativa: delega para `patient.discharge_patient()` com
    `discharge_datetime=timezone.now()`,
    `discharge_type=DischargeType.ADMINISTRATIVE`, `user=request.user`,
    `discharge_diagnosis=reason`, encerrando a internação (`is_active=False`,
    `discharged_by=request.user`), mantendo `patient.status=OUTPATIENT` e
    limpando `bed=""`, `ward=None`, `current_admission_id=None`;
  - sem internação ativa: atualiza `status=OUTPATIENT`, `bed=""`, `ward=None`,
    `current_admission_id=None`, `updated_by=request.user`.

## Requirement -> Evidence Matrix

<!-- markdownlint-disable MD013 -->

| Requirement | Primary evidence                                                                                                      | Secondary evidence                                                                |
| ----------- | --------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------- |
| R1          | Testes em `test_business_logic.py` e `test_signals.py` para `DischargeType.DEATH` e `DischargeType.MEDICAL`           | Verificação de `refresh_from_db()` no paciente e na internação                    |
| R2          | Teste em `test_business_logic.py` chamando `update_denormalized_fields()` em paciente `DECEASED` sem internação ativa | Verificação de que `OUTPATIENT`/`DISCHARGED` preservam comportamento atual        |
| R3          | Testes em `test_status_changes.py` para `DeclareDeathView` (com e sem internação ativa)                               | Checagem estrutural de `discharge_patient` e `ward = None` em `DeclareDeathView`  |
| R4          | Testes em `test_status_changes.py` para `SetOutpatientView` (com e sem internação ativa)                              | Checagem estrutural de `discharge_patient` e `ward = None` em `SetOutpatientView` |

<!-- markdownlint-enable MD013 -->

## Expected blast radius

```yaml
expected_files:
  - apps/patients/models.py
  - apps/patients/signals.py
  - apps/patients/views.py
  - apps/patients/tests/test_status_changes.py
  - apps/patients/tests/test_signals.py
  - apps/patients/tests/test_business_logic.py
out_of_scope:
  - apps/patients/migrations/
  - apps/patients/forms.py
  - apps/patients/templates/
  - apps/patients/management/commands/
```

Preserved behavior: `DischargePatientView`, `QuickDischargeView`,
`PatientDischargeView` (com tipos não-óbito), `EmergencyAdmissionView`,
`TransferPatientView` e `cancel_discharge` mantêm seus comportamentos atuais.

## Failing-before plan

- **Surface:** TDD (`./scripts/test.sh`)
- **Target:**
  `./scripts/test.sh apps.patients.tests.test_status_changes
apps.patients.tests.test_signals apps.patients.tests.test_business_logic`
- **Expected failure:** antes da implementação, os novos testes falham porque:
  1. `DeclareDeathView` e `SetOutpatientView` deixam `admission.is_active=True`,
     `patient.ward` preenchida e `patient.current_admission_id` preenchido;
  2. `discharge_patient` / `update_patient_admission_status` com
     `DischargeType.DEATH` gravam `OUTPATIENT` em vez de `DECEASED`;
  3. `update_denormalized_fields()` altera `DECEASED` para `OUTPATIENT`.

## Structural check

Aprovação exige que `rg -n "discharge_patient|current_admission_id|ward = None"
apps/patients/views.py` confirme que tanto `DeclareDeathView` quanto
`SetOutpatientView` delegam para `patient.discharge_patient(...)` quando há
internação ativa e limpam `ward` e `current_admission_id` no caminho sem
internação ativa. Falha se qualquer uma das duas views alterar apenas
`patient.status` e `patient.bed`.

## Implementation constraints

- Nenhuma migração de schema neste slice.
- Não alterar `DeclareDeathForm` ou `SetOutpatientForm` nem templates HTML.
- Seguir políticas globais de `AGENTS.md`.

## Validation

- **Focused:** `./scripts/test.sh apps.patients.tests.test_status_changes
apps.patients.tests.test_signals apps.patients.tests.test_business_logic`
- **Project gates:** conforme `AGENTS.md`.
- **Runtime / UI verification:** não aplicável (comportamento 100% coberto por
  testes de view, signal e modelo).

## Acceptance criteria

- [ ] **R1:** `discharge_patient()` e `update_patient_admission_status` com
      `DischargeType.DEATH` resultam em `DECEASED`; outros tipos resultam em
      `OUTPATIENT` (verde em `test_business_logic.py` e `test_signals.py`).
- [ ] **R2:** `update_denormalized_fields()` mantém `DECEASED` quando não há
      internação ativa (verde em `test_business_logic.py`).
- [ ] **R3:** `DeclareDeathView` fecha internação ativa com
      `DischargeType.DEATH` ou limpa `bed`/`ward`/`current_admission_id` quando
      não há internação ativa (verde em `test_status_changes.py`).
- [ ] **R4:** `SetOutpatientView` fecha internação ativa com
      `DischargeType.ADMINISTRATIVE` ou limpa `bed`/`ward`/`current_admission_id`
      quando não há internação ativa (verde em `test_status_changes.py`).
- [ ] Gates aplicáveis verdes e checagem estrutural aprovada.
- [ ] Resultado binário final: `READY_FOR_REVIEW` (toda evidência coletada) ou
      `BLOCKED_NEEDS_DECISION`.

## Escalation conditions

Parar e retornar `BLOCKED_NEEDS_DECISION` se houver contradição no contrato,
necessidade de alterar schema/formulário/template, ou expansão material de
escopo.
