# Prompt S2 — Card colapsável na timeline

Você é o implementer de exatamente um slice da change
`add-lab-clinical-grouping-and-card-collapse`. Este prompt só autoriza trabalho
quando o operador solicitar expressamente a execução de S2 e S1 (`lab-005`)
estiver aceito; sua existência não autoriza implementar durante o
planejamento.

1. Comece com contexto fresh e leia `AGENTS.md`.
2. Leia proposal, design (D4, D6 e D7), specs e verification.md conforme o
   contrato. Browser usa banco efêmero; não migrar o dev compartilhado nem usar
   as jornadas/cleanup da skill de supervisão como prova laboratorial.
3. Leia integralmente `slice-002-card-collapse.md`, incluindo arquivos
   permitidos, failing-before plan, critérios de aceite e escalada.
4. Confirme pré-requisitos e autorizações; execute TDD apenas neste slice.
   Sem JavaScript novo, sem tocar `patient_timeline.html`, assets ou bundle.
5. Execute validações focadas e gates do contrato, registrando exit codes.
6. Escreva `/tmp/sirhosp-slice-lab-006-report.md` com R→evidência,
   RED/GREEN, arquivos, runtime, limitações e decisões pendentes.
7. Marque abaixo apenas itens comprovados. Não altere `tasks.md` ou contratos.
8. Pare: não comece outro slice, commit, push, merge ou archive.

## Checklist de execução

- [x] Contrato, pré-requisitos e autorizações compreendidos; S1 aceito.
- [x] Evidência RED reproduzível registrada antes da implementação.
- [x] Implementação mínima restrita aos arquivos permitidos.
- [x] Testes GREEN, lint/typecheck e Markdown lint aplicáveis executados.
- [x] Evidência de runtime requerida pelo contrato registrada (quatro cenários).
- [x] Relatório com R→evidência e comandos/exit codes entregue.
- [x] Nenhum trabalho fora de escopo ou início de outro slice.

Resultado: `READY_FOR_REVIEW` e
`REPORT_PATH=/tmp/sirhosp-slice-lab-006-report.md`, ou
`BLOCKED_NEEDS_DECISION` com motivo e evidência. Não declarar aceite se algum
gate obrigatório estiver bloqueado.
