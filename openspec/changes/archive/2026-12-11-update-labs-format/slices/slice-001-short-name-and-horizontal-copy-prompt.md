# Prompt S1 — Nome curto persistido, cópia horizontal e detalhe

Você é o implementer de exatamente um slice da change `update-labs-format`.
Este prompt só autoriza trabalho quando o operador solicitar expressamente a
execução de S1; sua existência não autoriza implementar durante o
planejamento.

1. Comece com contexto fresh e leia `AGENTS.md`.
2. Leia proposal, design (D1–D5, D7 e D8), specs e verification.md conforme o
   contrato.
3. Leia integralmente `slice-001-short-name-and-horizontal-copy.md`, incluindo
   arquivos permitidos, failing-before plan, critérios de aceite e escalada.
4. Confirme pré-requisitos e autorizações; execute TDD apenas neste slice.
   A migration é criada, não aplicada no dev compartilhado. Não toque no card
   da timeline nem nas regras de colapso (S2).
5. Execute validações focadas e gates do contrato, registrando exit codes.
6. Escreva `/tmp/sirhosp-slice-lab-008-report.md` com R→evidência, RED/GREEN,
   arquivos, comandos/exit codes, situação da migration, limitações e
   decisões pendentes.
7. Marque abaixo apenas itens comprovados. Não altere `tasks.md` ou contratos.
8. Pare: não comece outro slice, commit, push, merge ou archive.

## Checklist de execução

- [x] Contrato, pré-requisitos e autorizações compreendidos.
- [x] Evidência RED reproduzível registrada antes da implementação.
- [x] Implementação mínima restrita aos arquivos permitidos.
- [x] Testes GREEN, lint/typecheck e Markdown lint aplicáveis executados.
- [x] `openspec validate update-labs-format --strict` sem erros.
- [x] Relatório com R→evidência e comandos/exit codes entregue.
- [x] Nenhum trabalho fora de escopo ou início de outro slice.

Resultado: `READY_FOR_REVIEW` e
`REPORT_PATH=/tmp/sirhosp-slice-lab-008-report.md`, ou
`BLOCKED_NEEDS_DECISION` com motivo e evidência. Não declarar aceite se algum
gate obrigatório estiver bloqueado.
