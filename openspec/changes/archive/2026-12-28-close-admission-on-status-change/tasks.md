# Tasks

## 1. Vertical Slices

- [x] S1 — Fechar `PatientAdmission` ativa em `DeclareDeathView` e
      `SetOutpatientView`, resolver `DECEASED` em altas com `DischargeType.DEATH`
      (`models.py`, `signals.py`, `views.py`) e preservar `DECEASED` em
      `update_denormalized_fields()`, com testes em `test_status_changes.py`,
      `test_signals.py` e `test_business_logic.py`.
      Contract: `slices/slice-001-close-admission-on-death-and-outpatient.md`
- [x] S2 — Criar o comando `close_orphan_admissions` (dry-run por padrão,
      `--apply --actor <username>`) para encerrar internações ativas órfãs de
      pacientes `OUTPATIENT` e `DECEASED` com idempotência e proteção de
      `INPATIENT`/`EMERGENCY`, com testes em `test_close_orphan_admissions.py`.
      Contract: `slices/slice-002-orphan-admission-audit-and-remediation.md`

## 2. Final Gate

- [x] F1 — Executar `./scripts/test.sh apps.patients apps.events`,
      `./scripts/lint-changed.sh` e
      `docker exec eqmd_dev python manage.py makemigrations --check --dry-run`
      após todos os slices para confirmar integração sem regressões.
