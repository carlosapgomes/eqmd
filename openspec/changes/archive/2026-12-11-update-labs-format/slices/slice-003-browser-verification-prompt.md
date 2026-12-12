# Prompt S3 — Verificação em browser do formato horizontal

Você é o implementer de exatamente um slice da change `update-labs-format`.
Este prompt só autoriza trabalho quando o operador solicitar expressamente a
execução de S3 e S1 (`lab-008`) e S2 (`lab-009`) estiverem aceitos; sua
existência não autoriza implementar durante o planejamento.

1. Comece com contexto fresh e leia `AGENTS.md`.
2. Leia proposal, design (D3, D5 e D6), specs e `verification.md` desta change,
   além das regras de isolamento em
   `openspec/changes/archive/2026-11-30-add-hgproxy-laboratory-sync/verification.md`.
   Browser usa banco efêmero; não migrar o dev compartilhado nem usar as
   jornadas/cleanup da skill de supervisão como prova laboratorial.
3. Leia integralmente `slice-003-browser-verification.md`, incluindo arquivos
   permitidos, failing-before plan, critérios de aceite e escalada.
4. Confirme pré-requisitos e autorizações; escreva primeiro os testes do
   oráculo em JavaScript e só depois altere `buildExpectedCopyText`.
5. Execute os cinco cenários, um run-id por cenário, e registre as medidas de
   linhas. Se o critério a 360 px falhar, pare com `BLOCKED_NEEDS_DECISION`:
   não ajuste a constante, a spec nem os testes por conta própria.
6. Escreva `/tmp/sirhosp-slice-lab-010-report.md` com R→evidência, RED/GREEN,
   arquivos, comandos/exit codes, run-ids, banco, medidas, screenshots,
   teardown, limitações e decisões pendentes.
7. Marque abaixo apenas itens comprovados. Não altere `tasks.md` ou contratos.
8. Pare: não comece outro slice, commit, push, merge ou archive.

## Checklist de execução

- [x] Contrato, pré-requisitos e autorizações compreendidos; S1 e S2 aceitos.
- [x] Evidência RED reproduzível registrada antes da implementação.
- [x] Implementação mínima restrita aos arquivos permitidos.
- [x] Testes GREEN do harness e Markdown lint aplicáveis executados.
- [x] Evidência de runtime requerida pelo contrato registrada (cinco cenários).
- [x] Medidas de linhas registradas e critério avaliado.
- [x] Relatório com R→evidência e comandos/exit codes entregue.
- [x] Nenhum trabalho fora de escopo ou início de outro slice.

Resultado: `READY_FOR_REVIEW` e
`REPORT_PATH=/tmp/sirhosp-slice-lab-010-report.md`, ou
`BLOCKED_NEEDS_DECISION` com motivo e evidência. Não declarar aceite se algum
gate obrigatório estiver bloqueado.
