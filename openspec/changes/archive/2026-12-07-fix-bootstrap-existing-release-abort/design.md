# Design: Fix initial-import abort over an existing release

## Context

Ver [proposal.md](proposal.md). Base atual em `apps/labresults/`:

- `services/runner.py` — `_run_context` decide por paciente: estado ausente ou
  em `bootstrap` → `bootstrap_patient_context`; senão → incremental.
  `run_laboratory_sync` aborta globalmente em `LabSyncError` que escape para o
  runner (`_abort(report, exc.code)`) e converte
  `(DjangoDbError, OSError, ValueError, TypeError)` em
  `_abort(report, "unexpected_error")`, sem registrar a exceção. O tratamento
  por paciente de `LabSyncError` fica em `bootstrap_patient_context` (que hoje
  envolve apenas `_traverse_snapshot`, deixando `_apply_bootstrap_decision`
  descoberto) e em `sync_patient_context_incremental`.
- `services/preview.py` — `_preview_bootstrap` hoje retorna
  `BootstrapOutcome(status="imported", ..., imported_items=0)` assim que
  `store.has_release(max_released_at)` é verdadeiro, sem simular os itens nem
  detectar conflitos.
- `services/checkpoints.py` — `load_sync_state`/`ensure_bootstrap_state`
  chaveiam `LaboratorySyncState` por `(integration, patient,
eqmd_admission_id, admission_started_at, normalized_record)`. Qualquer edição
  da data de admissão ou correção de prontuário cria um contexto novo.
  `_persist_commit` chama `materialize_release` e conta
  `imported_items=len(selected_items)`.
- `services/bootstrap.py` — `_MaxGroupAccumulator` mantém somente o grupo de
  liberação mais recente estritamente após a fronteira; não sabe se esse grupo
  já existe localmente.
- `services/releases.py`:
  - Caminho incremental: `apply_incremental_page_changes` →
    `_apply_single_feed_change` → `_apply_item_to_release`, que para resultado
    existente valida associação imutável (`check_immutable_association`) e
    aplica `decide_existing_revision`; para resultado ausente cria resultado e
    revisão. `_touch_updated_release` só roda quando algo mudou.
  - Caminho inicial: `materialize_release` faz `get_or_create` da release e,
    se ela já existe com payload diferente, executa
    `raise ValueError("Conflicting payload ... not part of S1")`. A mensagem
    data do S1; o S3 implementou revisões somente no caminho incremental.
- `tests/test_models.py::test_conflicting_payload_rejected_in_s1` fixa o
  `ValueError` atual e precisa ser substituído pela semântica desta change.
- `docs/deployment/laboratory-sync.md` lista códigos de saída e razões, mas
  não tem procedimento para `status=aborted` com `unexpected_error`.

Fatos do incidente (2026-12-07, execução das 18:30 America/Bahia), sem dados
clínicos: 116 selecionados, 106 consultados, `unexpected_error:1`; o paciente
na posição 107 tinha duas linhas de estado (`ready` para a fronteira antiga e
`bootstrap` recém-criada), uma liberação local com 20 resultados e um snapshot
de 21 itens para o mesmo instante de liberação; a diferença entre os payloads
era exatamente um identificador externo. Postgres e API do hgproxy sem erro.

## Goals / Non-Goals

Tornar a importação inicial de um contexto novo idempotente e reconciliável
com o que já existe, preservando a semântica de revisão já especificada; fazer
o aborto global residual ser diagnosticável. Non-goals completos no proposal;
em especial: não reaproveitar o cursor do contexto antigo, não importar
releases intermediárias, não reparar dados em produção.

## Decisions

### D1. Contexto novo reconcilia a release existente por item

Quando `materialize_release_with_stats` (e o wrapper compatível
`materialize_release(...) -> LaboratoryRelease`, preservado para os ~30
chamadores existentes em testes) processa uma release:

1. Remover o atalho `_existing_payload`/`_incoming_payload` (que gera N+1
   queries e falha quando a release local já tem múltiplas revisões) e o
   `ValueError` de payload divergente.
2. Extrair um protocolo/helper compartilhado de item normalizado para que o
   caminho de `Sequence[Mapping[str, Any]]` e `_apply_item_to_release`
   (`RemoteRevisionItem`) reutilizem exatamente a mesma lógica de validação de
   associação imutável e aplicação de revisão sem incompatibilidade de tipos.
3. Aplicar todos os itens pelo mesmo caminho por item **tanto em `created=True`
   quanto em `created=False`**, garantindo que `immutable_association_conflict`
   seja capturado mesmo quando a release acabou de ser criada (evitando
   `IntegrityError` do PostgreSQL).
4. Em `not created`: `_touch_updated_release` roda uma única vez ao final
   **somente** quando `(created_items + updated_items) > 0` (ou seja,
   `outcome in ("created", "updated")`, idêntico a
   `apply_incremental_page_changes`; uma revisão fora de ordem ou com mesmo
   nome/valor retorna `outcome="unchanged"` e não marca o card como atualizado).
5. `transaction.on_commit(lambda: _invalidate_patient_timeline_caches(patient_pk))`
   roda sempre que `created or created_items > 0 or updated_items > 0` (nunca em
   replay idêntico/no-op).

Não criar um segundo caminho de revisão. Não comparar payloads parciais para
decidir "criar ou atualizar": a decisão é por item, como no incremental. A
release nunca é duplicada (`get_or_create` por `(integration, patient,
released_at)`), o card de timeline nunca é recriado, e o instante de liberação
e a data de criação do card permanecem.

### D2. Conflito real é falha por paciente, nunca `ValueError`

- Mesmo identificador externo com conteúdo diferente na **mesma revisão** →
  `decide_existing_revision` já levanta `LabRevisionConflictError`
  (`revision_payload_conflict`).
- Resultado existente em outra release (outro `released_at`) ou noutro
  paciente → `check_immutable_association` já levanta
  `LabRevisionConflictError` (`immutable_association_conflict`).
- Nenhuma dessas situações aborta o lote: `bootstrap_patient_context` deve
  envolver `_apply_bootstrap_decision` no mesmo bloco `try ... except`:
  re-levantar `GLOBAL_ERRORS`, retornar
  `BootstrapOutcome(status="concurrency_conflict", ...)` em `LabConcurrencyError`
  (como em `incremental.py`) e chamar `record_bootstrap_failure` + retornar
  `BootstrapOutcome(status="failed", reason_code=exc.code)` em `LabSyncError`
  (cobrindo `revision_payload_conflict` e `immutable_association_conflict`),
  preservando o checkpoint. O `ValueError` de payload divergente deixa de
  existir. As validações de forma de `_normalize_items` (mapeamento,
  identificador duplicado, revisão inválida, `published_at` ingênuo) continuam
  sendo erro de programação/contrato: seguem abortando o lote, agora com o tipo
  registrado (D3).

### D3. Aborto global permanece e registra o tipo da exceção

Em `run_laboratory_sync`, o ramo `(DjangoDbError, OSError, ValueError,
TypeError)` passa a registrar, no logger `apps.labresults`,
`"sync_lab_results aborted: unexpected_error type=<nome da classe>"` antes de
`_abort`. Somente o nome da classe: sem mensagem, argumentos, traceback,
valores, prontuários, URLs ou cursores. O comportamento de saída (não-zero,
status `aborted`, pacientes restantes não consultados) não muda: exceção local
inesperada continua sendo fail-closed por decisão anterior, e a spec exige
contagens e razões sem conteúdo clínico.

### D4. Contabilidade agregada fiel e paridade com `--dry-run`

Hoje `_record_bootstrap_outcome` soma `created_releases += 1` sempre que
`imported_items > 0`. Com D1, a release pode pré-existir.
`materialize_release_with_stats` devolve `(release, PageApplyStats)` e
`BootstrapOutcome` passa a carregar `created_releases`, `updated_releases`,
`created_items`, `updated_items` (mantendo `imported_items=stats.created_items`
por compatibilidade). `_persist_commit` e `_preview_bootstrap` (via
`_EphemeralPatientStore.apply_item`) produzem exatamente os mesmos status e
contadores:

- release criada com itens → `status="imported"`, `created_releases=1`,
  `created_items=n`;
- release pré-existente alterada (`created_items + updated_items > 0`) →
  `status="updated"`, `updated_releases=1`, `created_items=n_new`,
  `updated_items=n_upd`;
- release pré-existente idêntica/no-op → `status="noop"`, todos os contadores
  de mutação em `0`, contabilizada em `report.skipped` e `report.reasons["noop"]`.

Em `--dry-run`, `_preview_bootstrap` simula todos os itens via
`_EphemeralPatientStore.apply_item` tanto para release nova quanto pré-existente,
retornando `status="failed"` em `LabSyncError`. Sem isso, o resumo diria
"created_releases=1, created_items=21" para um item novo ou o `--dry-run`
divergiria da execução real, confundindo o monitoramento.

### D5. Runbook e observabilidade

- Listar `revision_payload_conflict` e `immutable_association_conflict` como
  falhas por paciente (não-zero, sem aborto), e o procedimento para
  `status=aborted` + `unexpected_error`: localizar a linha
  `unexpected_error type=` no log, os pacientes após a posição interrompida não
  foram consultados naquela execução e serão cobertos na seguinte se a causa não
  persistir; se persistir, é defeito a abrir.
- Registrar que edição de data de admissão ou correção de prontuário em
  paciente internado cria um contexto novo e **reexecuta a importação inicial**
  (comportamento especificado), agora sem risco de aborto.

### D6. Sem reparo retroativo

Nenhum dado de produção é alterado por esta change. A linha `ready` do contexto
antigo permanece como histórico; a linha `bootstrap` do contexto novo conclui
na primeira execução após o deploy, aplicando o item pendente. Não há
migration.

## Risks / Trade-offs

- **Aplicar delta no bootstrap duplicaria lógica?** Não: reutiliza
  `_apply_item_to_release` e `decide_existing_revision`. O bootstrap continua
  sem enriquecer grupos omitidos (política de "latest eligible release").
- **Custo de consultas**: uma consulta por item (até 500 por paciente no teto
  atual de páginas), igual ao incremental; irrelevante para 3 execuções/dia.
- **Contagem errada** é o risco principal de regressão: coberta por testes de
  resumo (`test_command_*`) para os três casos de D4.
- **Conflito real mal classificado como "delta"**: impossível por construção —
  mesma revisão com outro conteúdo levanta `revision_payload_conflict` antes de
  qualquer escrita; a transação do bootstrap garante que nada parcial fica.
- **Má interpretação do novo log**: o tipo da exceção não identifica o
  paciente; diagnóstico de paciente específico continua sendo procedimento
  restrito (`--patient <UUID>`), sem entrar no log.

## Verification

- TDD PostgreSQL: casos de D1, D2 e D4 em `test_models.py`,
  `test_bootstrap.py` e `test_command_*`; D3 em teste de runner capturando o
  log com `assertLogs`.
- `./scripts/test.sh apps.labresults` e suíte completa antes do deploy.
- Evidência pós-deploy: a execução agendada seguinte termina sem `aborted`; o
  paciente afetado passa a ter a linha `bootstrap` em `ready` e a release com
  21 resultados, sem novo card; o resumo da execução mostra
  `updated_releases`/`created_items` coerentes com D4.

## Migration Plan and Rollback

Sem schema. Deploy pelo `deploy/eon/upgrade.sh` habitual (gate operacional do
owner). Rollback: redeploy da versão anterior; os resultados aplicados são
linhas ordinárias de `LaboratoryResult`/`LaboratoryResultRevision` e cards
existentes, lidos igualmente pela versão anterior, que volta a abortar no
mesmo paciente se a condição persistir.
