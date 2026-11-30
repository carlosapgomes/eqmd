# S2 — Carga inicial da última liberação posterior à admissão

## Identity and objective

Change: `add-hgproxy-laboratory-sync`. Slice ID: `lab-002`.
Tasks: `../tasks.md`, seção 2. Dependência: S1 aceito.
Entregar transporte HTTP sintético → snapshot completo → uma liberação
selecionada → timeline, com contexto e handoff duráveis, sem comando periódico.

## Read first

- `AGENTS.md`, `PROJECT_CONTEXT.md`, `docs/workflows/coding-standards.md`.
- `../proposal.md`, `../design.md` D1–D4, D6 e D8.
- `../specs/laboratory-synchronization/spec.md`, próprio prompt S2.
- `apps/labresults/{README.md,models/,services/,tests/}` entregues por S1.
- `apps/patients/models.py`, `apps/patients/services/{patient_identity,temporary_record}.py`.
- Somente leitura externa:
  `/projects/dev/hgproxy/hgproxy/api/views.py`,
  `/projects/dev/hgproxy/hgproxy/laboratory/queries.py`,
  `/projects/dev/hgproxy/hgproxy/patients/census.py` e
  `/projects/dev/hgproxy/docs/openapi.json`.

## Requirements and planned evidence

- R1: seleção local somente Internado, validação de B/prontuário e colisão
  normalizada; `test_selection`, incluindo ausência do censo remoto.
- R2: cliente GET, chave em header, timeout, retry finito, sem redirect e
  validação de identidade/schema/cursor; test_client cobre 400 invalid_cursor
  → cursor_invalid sem retry, demais 400 distintos, e 503
  cursor_signing_unavailable global sem retry; nenhuma rede real.
- R3: snapshot inteiro, grupo máximo estritamente >B e todos os seus itens,
  sem histórico de grupos omitidos; `test_bootstrap` com grupo >page_size.
- R4: handoff só após última página, resultado+cursor atômicos, publicação
  concorrente não perdida; `test_bootstrap` verifica corte/falha tardia.
- R5: baseline vazio exige available e coverage.before>B; vazio com cobertura
  antiga/ausente/uninitialized permanece pendente. Testar readmissão seguida
  de primeira coleta com várias liberações: importar somente a mais recente.
  Havendo resultado elegível, metadata/censo remoto não o veta.
- R6: contexto alterado/discharge em voo cancela escrita; novo contexto
  conserva cards anteriores; `test_bootstrap` cobre status, B e prontuário.

## Allowed files and blast radius

- `apps/labresults/models/{__init__.py,sync.py}`.
- `apps/labresults/migrations/0002_laboratorysyncstate.py`.
- `apps/labresults/contracts.py`.
- `apps/labresults/services/{client.py,http_transport.py,selection.py,bootstrap.py,checkpoints.py}`.
- `apps/labresults/tests/{helpers.py,test_client.py,test_selection.py,test_bootstrap.py}`.
- `apps/labresults/README.md`, `config/settings.py`.
- `apps/labresults/services/releases.py`, somente compatibilidade da chamada
  inicial existente, sem antecipar aplicação incremental de correções.
- O próprio `slice-002-latest-release-bootstrap-prompt.md`, só checkboxes.

Arquivos de S1 são contexto read-only salvo os explicitados acima. Não alterar
patients/accounts, regras de prontuário, UI humana, dependências Python,
bundles, hgproxy ou cron. Não adicionar API de escrita ou consulta por nome.
Expansão da lista requer decisão, não refactor incidental.

## Failing-before plan

Testes RED com transporte injetado retornando snapshot de três liberações,
mais um item da última em página seguinte: serviço ausente ou seleção
incorreta não consegue produzir apenas o grupo completo correto. Segundo RED:
falha na última página não pode deixar card/checkpoint. Testes independentes
cobrem normalização com zeros e dois pacientes que colidem após normalização.

## Implementation constraints

Seguir política de engenharia do repositório e a menor mudança correta.
Requisições fora de transação; commit curto com locks locais e revalidação.
Não enviar admission_id remoto como filtro. Comparação é timestamp `>B`;
released_from do servidor é inclusivo e exige offset. Não interpretar cursor.
No cliente, não recusar feed terminal vazio com next_cursor igual ao enviado;
loops são falhas apenas enquanto houver continuação. Cobrir token repetido
válido e repetido com continuação em testes de contrato.
Obter aprovação de migração conforme workflow antes de criá-la/aplicá-la.
Serviços podem ser exercitados por testes; não introduzir comando temporário
nem consulta clínica real. README documenta seleção/contrato/bootstrap agora.

## Validation

Focused:

```bash
./scripts/test.sh \
  apps.labresults.tests.test_client \
  apps.labresults.tests.test_selection \
  apps.labresults.tests.test_bootstrap \
  apps.labresults.tests.test_presentation
```

Gates obrigatórios: AGENTS/coding standards, PostgreSQL real de testes,
lint/typecheck escopados e Markdown lint. Provar por teste de integração
snapshot fake → banco → GET autenticado da timeline/detalhe, não apenas
uma função de seleção mockada. Contrato HTTP deve ser testado no transporte,
sem chamar API real. Não há novo comportamento de clipboard neste slice.

## Acceptance criteria

- [ ] R1: origem da seleção é local e colisões/zeros são tratados com segurança.
- [ ] R2: auth/timeout/redirect/schema e códigos exatos de erro têm testes.
- [ ] R3: um grupo máximo completo é visível, nenhum histórico descartado salvo.
- [ ] R4: falha em qualquer página não deixa carga inicial parcial.
- [ ] R5: cobertura antiga mantém pendente; resultados não exigem censo remoto.
- [ ] R6: mudança de contexto em voo não associa dados ao episódio errado.

## Escalation and evidence report

Retornar `BLOCKED_NEEDS_DECISION` para schema remoto incompatível, associação
ambígua, nova decisão clínica, migração sem autorização ou expansão de arquivos.
Relatório `/tmp/sirhosp-slice-lab-002-report.md`: status, R→evidência, arquivos,
RED/GREEN, comandos/exit codes, integração, riscos e decisões necessárias.

## Worker handoff

Implementar somente S2 aprovado, usando artefatos e código aceito de S1.
Não atualizar `tasks.md`, contratos, commit, push, merge, archive ou começar S3.
Terminar com `READY_FOR_REVIEW` e
`REPORT_PATH=/tmp/sirhosp-slice-lab-002-report.md`, ou bloqueio fundamentado.
