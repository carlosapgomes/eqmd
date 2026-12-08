# Tasks

## Execution contract

Estado de execução registrado nos checkboxes abaixo. Cada checkbox representa
uma unidade vertical completa, não uma camada isolada. Executar exatamente um
contrato aprovado, produzir evidência e parar. O worker não marca este arquivo,
não cria commit nem inicia deploy.

A aceitação de código não autoriza deploy em produção; o deploy é gate
operacional do owner (`deploy/eon/upgrade.sh`) com evidência no log do cron.

## 1. S1 — Importação inicial reconcilia release existente e aborto vira diagnosticável

- [x] 1.1 Entregar S1 completo: `materialize_release` reconciliando por item
      sobre release existente e nova (delta aplicado, replay idêntico sem escrita,
      conflito real como `LabRevisionConflictError` por paciente), contabilidade
      agregada fiel (`created_*` vs `updated_*` e paridade `--dry-run` em
      `services/preview.py`), log sanitizado do tipo da exceção no aborto global,
      runbook atualizado e testes PostgreSQL cobrindo R1–R5. Verificar com
      `./scripts/test.sh apps.labresults` e suíte completa.
      Produzir `/tmp/eqmd-slice-fix-bootstrap-report.md` e parar para revisão.
      Contract: [slice-001-apply-bootstrap-delta.md][s1].

Entrada: change aprovada, v0.14.0 em produção exibindo o defeito.
Saída: código pronto para revisão independente; nenhuma execução em produção.

Aceito em 2026-12-07 pelo owner. Evidências: relatório
`/tmp/eqmd-slice-fix-bootstrap-report.md` (143 testes de `apps.labresults`,
suíte completa com 4563 testes e 60 skipped, ruff, mypy, markdownlint e
OpenSpec estrito); revalidação independente antes do archive com
`./scripts/test.sh apps.labresults` → 143 testes, OK. Commit do owner:
`42877eb`.

## Operational gates — owner only

- Commit/versionamento: feito pelo owner (`42877eb`); release (ex.: v0.14.1)
  e deploy via `deploy/eon/upgrade.sh` pendentes até decisão explícita.
- Confirmação em produção na execução agendada seguinte ao deploy:
  `status=completed_with_errors` (sem `aborted`), linha `bootstrap` do paciente
  afetado em `ready`, release com o item adicional e sem novo card, resumo com
  `updated_releases`/`created_items` coerentes.
- Aprovar o slice não significa implantar; nenhuma execução em produção foi
  feita por esta change.

[s1]: slices/slice-001-apply-bootstrap-delta.md
