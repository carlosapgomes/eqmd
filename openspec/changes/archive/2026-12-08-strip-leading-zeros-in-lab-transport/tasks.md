# Tasks

## Execution contract

Estado de execução registrado nos checkboxes abaixo. Cada checkbox representa
uma unidade vertical completa, não uma camada isolada. Executar exatamente um
contrato aprovado, produzir evidência e parar. O worker não marca este arquivo,
não cria commit nem inicia deploy.

A aceitação de código não autoriza deploy em produção; o deploy é gate
operacional do owner (`deploy/eon/upgrade.sh`) com evidência no log do cron.

## 1. S1 — Transporte sem zeros à esquerda no cliente laboratorial

- [x] 1.1 Entregar S1 completo: `transport_record` em `ParsedRecordNumber`,
      cliente usando a forma de transporte na URL e na validação dos dois
      endpoints, `invalid_record` sem HTTP para só-zeros/não hospitalar,
      testes de parser/cliente/bootstrap/incremental/seleção e atualização das
      fixtures em `apps/labresults/tests/` (incluindo `browser_fixture.py`),
      runbook atualizado e verificação de `docs/adr/README.md` (já com ADR-0008).
      Verificar com `./scripts/test.sh apps.labresults apps.patients`
      e suíte completa. Produzir `/tmp/eqmd-slice-strip-zeros-report.md` e
      parar para revisão. Contract: [slice-001-transport-record.md][s1].

Entrada: change aprovada pelo owner (decisão registrada na ADR-0008).
Saída: código pronto para revisão independente; nenhuma execução em produção.

## Operational gates — owner only

- Commit/versionamento e release (ex.: v0.14.2) pelo owner.
- Deploy em produção via `deploy/eon/upgrade.sh` e confirmação na execução
  agendada seguinte: o paciente com registro `00…` sai de
  `patient_not_found`, seu contexto `bootstrap` passa a `ready` e a liberação
  mais recente é importada; `failed=0` e exit 0 voltam a ser alcançáveis.
- Nenhuma execução em produção é feita por esta change.

[s1]: slices/slice-001-transport-record.md
