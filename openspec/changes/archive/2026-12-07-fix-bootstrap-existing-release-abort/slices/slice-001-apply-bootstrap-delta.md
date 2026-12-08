# S1 — Importação inicial reconcilia release existente e aborto vira diagnosticável

## Identity

Change: `fix-bootstrap-existing-release-abort`. Tasks: `tasks.md`, grupo 1.
Slice único; não depende de outro slice desta change.

## Objective

Um contexto novo (edição de data de admissão ou correção de prontuário) cuja
liberação mais recente já existe localmente passa a aplicar o delta por item com
a semântica de revisão do caminho incremental, sem abortar o comando; conflitos
reais ficam como falha por paciente; o aborto global residual registra o tipo
da exceção; o resumo agregado continua fiel.

## Entry and exit boundary

Entrada: `materialize_release` levantando `ValueError` em payload divergente
(`apps/labresults/services/releases.py`), runner sem log no ramo
`unexpected_error` (`apps/labresults/services/runner.py`),
`test_conflicting_payload_rejected_in_s1` fixando o comportamento atual.

Saída: todos os casos de R1–R5 verificados em PostgreSQL, runbook atualizado,
suíte verde. Não concluir após alterar apenas `materialize_release`: a
contabilidade (R3) e o log (R4) fazem parte do mesmo comportamento observável
pelo operador. Nenhuma migration, nenhum acesso a produção, nenhum commit.

## Read first

- `AGENTS.md`, `PROJECT_CONTEXT.md`, `openspec/config.yaml` e
  `docs/workflows/coding-standards.md`.
- [proposal.md](../proposal.md) e [design.md](../design.md).
- Deltas em `specs/laboratory-synchronization/spec.md` e
  `specs/laboratory-results/spec.md`; specs canônicas em
  `openspec/specs/laboratory-synchronization/spec.md` ("Context changes do not
  cross patient episodes", "Failures remain explicit and recoverable") e
  `openspec/specs/laboratory-results/spec.md` ("Corrections update the original
  card").
- `docs/deployment/laboratory-sync.md` (seções "Exclusão mútua, logs e códigos
  de saída" e "Tratamento de falhas operacionais").

Código: `apps/labresults/services/releases.py` (`materialize_release`,
`materialize_release_with_stats`, `_apply_item_to_release`,
`decide_existing_revision`, `_touch_updated_release`),
`services/checkpoints.py` (`_persist_commit`, `commit_bootstrap_result`),
`services/bootstrap.py` (`bootstrap_patient_context`, `_apply_bootstrap_decision`),
`services/preview.py` (`_preview_bootstrap`, `_EphemeralPatientStore`),
`services/incremental.py` (padrão de `LabConcurrencyError`/`LabSyncError`),
`services/runner.py` (`run_laboratory_sync`, `_record_bootstrap_outcome`),
`contracts.py` (`LabRevisionConflictError`, `BootstrapOutcome`),
`apps/labresults/tests/helpers.py`, `test_models.py`, `test_bootstrap.py`,
`test_command.py`, `test_command_privacy.py`, `test_incremental.py`.

## Requirements

- R1 — Release existente e nova com reconciliação por item: remover o atalho
  `_existing_payload`/`_incoming_payload` e o `ValueError` de payload
  divergente; extrair protocolo/helper compartilhado de item normalizado e
  aplicar todos os itens pelo mesmo caminho por item em **ambos** os ramos
  (`created=True` e `created=False`). Manter `materialize_release(...) ->
LaboratoryRelease` estável e expor `materialize_release_with_stats(...) ->
tuple[LaboratoryRelease, PageApplyStats]`. `_touch_updated_release` roda uma
  vez em `not created` somente quando `outcome in ("created", "updated")`
  (`created_items + updated_items > 0`). Invalidar caches de timeline do
  paciente em `transaction.on_commit` sempre que `created` ou houver mutação
  (`created_items + updated_items > 0`), nunca em replay no-op. Release e card
  não são duplicados; instante de liberação e criação do card preservados.
  Evidência: testes em `test_models.py` substituindo
  `test_conflicting_payload_rejected_in_s1` (incluindo revisão fora de ordem
  sem marcar atualização), e um teste de bootstrap com contexto novo
  (fronteira alterada) sobre release importada pelo contexto anterior com +1
  item.
- R2 — Conflito real nunca aborta: envolver `_apply_bootstrap_decision` no
  `try ... except` de `bootstrap_patient_context` (`GLOBAL_ERRORS` re-levantado,
  `LabConcurrencyError` → `concurrency_conflict`, `LabSyncError` →
  `record_bootstrap_failure` + `BootstrapOutcome(status="failed",
reason_code=exc.code)`). Mesma revisão com outro conteúdo →
  `LabRevisionConflictError("revision_payload_conflict")`; resultado existente
  em outra release ou outro paciente (tanto em release existente quanto nova) →
  `immutable_association_conflict`; via `run_laboratory_sync` ambos viram falha
  por paciente (`failed`, razão estruturada), os demais pacientes seguem e o
  checkpoint fica preservado. Nenhum `ValueError` de payload divergente
  permanece em `materialize_release`.
  Evidência: testes de serviço e de comando cobrindo release existente e nova.
- R3 — Contabilidade fiel e paridade `--dry-run`: adicionar `created_releases`,
  `updated_releases`, `created_items`, `updated_items` (default `0`) em
  `BootstrapOutcome` (mantendo `imported_items=stats.created_items`).
  `_persist_commit` e `_preview_bootstrap` (simulando todos os itens via
  `_EphemeralPatientStore.apply_item` e retornando `failed` em `LabSyncError`)
  devolvem: `status="imported"` (release criada), `status="updated"` (release
  pré-existente alterada), `status="noop"` (replay idêntico sem mutação).
  `_record_bootstrap_outcome` acumula os quatro contadores e contabiliza
  `"noop"` em `report.skipped` e `report.reasons["noop"]`.
  Evidência: testes do comando (`test_command.py`) para os três casos e
  paridade `--dry-run` (+1 item, replay idêntico, conflito).
- R4 — Aborto global diagnosticável: no ramo `(DjangoDbError, OSError,
ValueError, TypeError)` de `run_laboratory_sync`, registrar no logger
  `apps.labresults` uma linha contendo `unexpected_error type=<nome da classe>`
  antes de `_abort`; sem mensagem, argumentos, traceback ou qualquer dado
  clínico; status `aborted`, saída não-zero e pacientes restantes não
  consultados permanecem. Evidência: teste com exceção injetada e
  `assertLogs`, e `test_command_privacy.py` garantindo ausência de conteúdo.
- R5 — Runbook: listar `revision_payload_conflict` e
  `immutable_association_conflict` como falhas por paciente; acrescentar
  procedimento para `status=aborted` + `unexpected_error` (localizar
  `unexpected_error type=` no log; pacientes após o ponto não consultados
  naquela execução; se persistir, abrir defeito) e a nota de que edição de data
  de admissão/correção de prontuário reexecuta a importação inicial.
  Evidência: `markdownlint-cli2` no arquivo.

## Expected blast radius

- `apps/labresults/contracts.py`: novos campos de contagem em `BootstrapOutcome`.
- `apps/labresults/services/releases.py`: helper compartilhado de item,
  `materialize_release_with_stats` e `materialize_release` mantendo tipo de
  retorno `LaboratoryRelease`.
- `apps/labresults/services/checkpoints.py`: `_persist_commit` chamando
  `materialize_release_with_stats` e preenchendo `status` e contadores.
- `apps/labresults/services/bootstrap.py`: tratamento de `LabConcurrencyError` e
  `LabSyncError` envolvendo `_apply_bootstrap_decision` em
  `bootstrap_patient_context`.
- `apps/labresults/services/preview.py`: `_preview_bootstrap` simulando itens via
  `_EphemeralPatientStore.apply_item` para paridade com `--dry-run`.
- `apps/labresults/services/runner.py`: uma linha de log em R4; ajuste de
  `_record_bootstrap_outcome` para R3.
- `apps/labresults/tests/test_models.py`, `test_bootstrap.py`,
  `test_command.py`, `test_command_privacy.py`, `test_incremental.py`
  (regressões) e `helpers.py` se precisar de fixture de contexto alterado.
- `docs/deployment/laboratory-sync.md`.

Não alterar seleção, identidade de prontuário, chave de
`LaboratorySyncState`, cliente HTTP, contratos do hgproxy, views, templates,
cron, env, migrations nem dados de produção.

## Verification

```bash
./scripts/test.sh apps.labresults
./scripts/test.sh
markdownlint-cli2 docs/deployment/laboratory-sync.md openspec/changes/fix-bootstrap-existing-release-abort/**/*.md
openspec validate fix-bootstrap-existing-release-abort --strict
```

Relatório do slice em `/tmp/eqmd-slice-fix-bootstrap-report.md`: arquivos
alterados (caminhos), testes adicionados, saída de verificação, decisões
tomadas dentro do escopo. Parar após concluir; não iniciar deploy.
