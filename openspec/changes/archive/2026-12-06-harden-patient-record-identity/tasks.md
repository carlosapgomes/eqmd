# Tasks

## Execution contract

Estado de execução registrado nos checkboxes abaixo. Cada checkbox representa
uma unidade vertical completa, não uma camada isolada.
Executar exatamente um contrato aprovado, produzir evidência e parar. O worker
não marca este arquivo, não cria commit nem inicia automaticamente o seguinte.

A aceitação de código permite revisar a próxima unidade, mas não autoriza
migrations persistentes, deploy ou decisões clínicas. S4 tem também um gate
operacional explícito, independente da aceitação técnica de S3.

Revisão da decomposição: [slicing-review.md](slicing-review.md).

## 1. S1 — Auditoria retroativa somente-leitura

- [x] 1.1 Entregar S1 completo: chave/parser e expressão equivalentes, comando
      read-only privado, status e runbook; verificar R1–R4 pela matriz Python/SQL,
      fixtures de achados, não mutação e validação focada do contrato. Produzir
      `/tmp/sirhosp-slice-001-report.md` e parar para revisão independente.
      Contract: [slice-001-retrospective-audit.md][s1].

Entrada: autorização para S1, sem novos campos no banco.
Saída: auditoria utilizável sem mudar gravação, sync ou dados armazenados.

Aceito em 2026-12-01 após duas rodadas: `OK with notes`, sem P0/P1 pendente.
Evidências e relatório real (alias genérico preservado por pertencer a outra
change): `/tmp/eqmd-slice001-loop.IIHrcslM/reports/review-2.md` e `fix-1.md`
na mesma pasta. Suíte final: 4.452 testes, 60 skipped; gates passaram.
P2 adiado: detalhes privados de colisão não exibem todos os valores brutos
originais prometidos pelo runbook. Sem commit, deploy ou avanço para S2.

## 2. S2 — Trocas classificadas e novas entradas somente numéricas

- [x] 2.1 Entregar S2 completo: classificação, números manuais com dígito não
      zero, erro TMP prioritário, mensagens úteis, admin genérico fechado,
      histórico não reativável e conflitos/lookup canônicos. Verificar R1–R5
      pelos testes de fluxo/autorizações, migration de classificação,
      regressões e navegador do contrato. Produzir
      `/tmp/sirhosp-slice-002-report.md` e parar para revisão.
      Contract: [slice-002-classified-numeric-entry.md][s2].

Entrada: S1 aceito. Saída: portas humanas coerentes e classificação observável.
Não inclui invalidação ou unicidade canônica concorrente no banco.

## 3. S3 — Correção exclusiva no admin e identidade efetiva no sync

- [x] 3.1 Entregar S3 completo: admin histórico/atual com auditoria atômica,
      destino DUP controlado, checks/reserva parcial e guarda reversa,
      proteção de linha invalidada e consumidores coerentes. Verificar R1–R7
      pelos testes de admin/CSRF, rollback, soft delete, lookup/audit/sync,
      revalidação concorrente, dry-run e navegador do contrato. Produzir
      `/tmp/sirhosp-slice-003-report.md` com limite provisório de
      concorrência e parar para revisão independente.
      Contract: [slice-003-admin-invalidation.md][s3].

Entrada: S2 aceito. Saída: revisão operacional candidata S1–S3, sem migration
final. Aprovar o slice não significa implantar ou sanear produção.

## 4. S4 — Unicidade canônica PostgreSQL e gate final

- [x] 4.1 Após o gate humano, entregar S4 completo: preflight/locks e constraint
      funcional parcial, sem reformatar números; verificar R1–R6 por paridade,
      índice real, migração suja/limpa, timeout, ORM/bulk e corrida de duas conexões,
      regressões e suite completa. Finalizar runbook de duas releases e rollback.
      Produzir `/tmp/sirhosp-slice-004-report.md` e parar sem executar rollout.
      Contract: [slice-004-canonical-constraint.md][s4].

**Gate obrigatório antes de iniciar:** S3 aceito e confirmação explícita do owner
sobre primeira release S1–S3 implantada, saneamento/auditoria aprovados e
permissão para S4. Sem confirmação, retornar `BLOCKED_NEEDS_DECISION` antes de
editar código. S4 não entra em main nem na primeira imagem intermediária.
O eon usa `deploy/eon/upgrade.sh` e seu runbook, não upgrade-rootless.

## Operational gates — owner only

Fora das tarefas do implementador, dependentes de autorização separada:

- publicar/implantar a primeira release da main contendo S1–S3, sem S4;
- aplicar migrations em banco persistente, com backup e gate do runbook eon;
- decidir/executar correções clínicas reais e registrar auditoria privada;
- confirmar saneamento/auditoria e então autorizar integração/publicação S4;
- autorizar eventual dry-run em produção; escrita e cron permanecem separados.

Não acessar produção para tentar satisfazer um gate pendente por conta própria.
Runbook/evidências privadas não devem anexar nomes/números reais ao repositório.
Todos os gates operacionais continuam pendentes até decisão explícita do owner.

[s1]: slices/slice-001-retrospective-audit.md
[s2]: slices/slice-002-classified-numeric-entry.md
[s3]: slices/slice-003-admin-invalidation.md
[s4]: slices/slice-004-canonical-constraint.md
