# Architecture Decision Records

Registros de decisões arquiteturais importantes do projeto.

## ADRs ativas

- [ADR-0001 — Deterministic Development Quality Gates][adr-0001]
  — _Accepted (2026-08-29)_
- [ADR-0002 — Deploy application-level duplicate prevention with
  deferred database constraint][adr-0002]
  — _Accepted (2026-08-30)_
- [ADR-0003 — Manter cadastros duplicados separados, sem merge
  clínico][adr-0003]
  — _Accepted (2026-09-01)_
- [ADR-0004 — Correção delimitada de segurança da imagem produtiva][adr-0004]
  — _Accepted (2026-10-30)_
- [ADR-0005 — Migração de produção para o eon: etapa 1 declarativa
  e gated][adr-0005]
  — _Accepted (2026-10-31)_
- [ADR-0006 — Impressão 3-up do lote de exames via
  fill-crop-stack][adr-0006]
  — _Accepted (2026-11-07)_
- [ADR-0008 — Transporte do número hospitalar sem zeros à
  esquerda][adr-0008]
  — _Accepted (2026-12-08)_

[adr-0008]: ADR-0008-transport-without-leading-zeros.md
[adr-0006]: ADR-0006-exam-batch-fill-crop-stack-3up-printing.md
[adr-0005]: ADR-0005-migracao-producao-eon-etapa1.md
[adr-0004]: ADR-0004-bounded-production-image-security-remediation.md
[adr-0001]: ADR-0001-deterministic-development-quality-gates.md
[adr-0002]: ADR-0002-deploy-application-level-duplicate-prevention-with-deferred-database-constraint.md
[adr-0003]: ADR-0003-keep-duplicate-patients-separate-no-merge-tooling.md

## ADRs propostas

- [ADR-0007 — Identidade de prontuário e correção auditada de atribuições][adr-0007]
  — _Proposed_

[adr-0007]: ADR-0007-audited-patient-record-identity-corrections.md

## Como criar nova ADR

1. Execute `python3 adr_generator.py --title "Sua decisão"`.
2. Revise contexto, decisão, alternativas e consequências.
3. Commit da ADR junto do change relacionado.
