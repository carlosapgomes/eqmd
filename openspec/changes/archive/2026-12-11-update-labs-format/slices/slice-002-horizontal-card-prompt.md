# Prompt S2 — Card horizontal na timeline

Você é o implementer de exatamente um slice da change `update-labs-format`.
Este prompt só autoriza trabalho quando o operador solicitar expressamente a
execução de S2 e S1 (`lab-008`) estiver aceito; sua existência não autoriza
implementar durante o planejamento.

1. Comece com contexto fresh e leia `AGENTS.md`.
2. Leia proposal, design (D3, D5, D6 e D9), specs e verification.md conforme o
   contrato.
3. Leia integralmente `slice-002-horizontal-card.md`, incluindo arquivos
   permitidos, failing-before plan, critérios de aceite e escalada.
4. Confirme pré-requisitos e autorizações; execute TDD apenas neste slice.
   Sem JavaScript novo, sem tocar `patient_timeline.html`, assets ou bundle,
   e sem alterar o texto de cópia ou o layout agrupado.
5. Execute validações focadas e gates do contrato, registrando exit codes.
6. Escreva `/tmp/sirhosp-slice-lab-009-report.md` com R→evidência, RED/GREEN,
   arquivos, comandos/exit codes, limitações e decisões pendentes.
7. Marque abaixo apenas itens comprovados. Não altere `tasks.md` ou contratos.
8. Pare: não comece outro slice, commit, push, merge ou archive.

## Checklist de execução

- [x] Contrato, pré-requisitos e autorizações compreendidos; S1 aceito.
- [x] Evidência RED reproduzível registrada antes da implementação.
- [x] Implementação mínima restrita aos arquivos permitidos.
- [x] Testes GREEN, lint/typecheck e Markdown lint aplicáveis executados.
- [x] `openspec validate update-labs-format --strict` sem erros.
- [x] Relatório com R→evidência e comandos/exit codes entregue.
- [x] Nenhum trabalho fora de escopo ou início de outro slice.

Resultado: `READY_FOR_REVIEW` e
`REPORT_PATH=/tmp/sirhosp-slice-lab-009-report.md`, ou
`BLOCKED_NEEDS_DECISION` com motivo e evidência. Não declarar aceite se algum
gate obrigatório estiver bloqueado.
