# Laboratório e Exames (`pol-v1`) — resultados, revisões e sync

Superfície entregue até o ciclo `pol-v1` (`adapt-hgproxy-pol-v1-exam-sync`):
modelo de liberação agrupada por categoria (tipo 4 único,
`Event.EXAM_RESULT_EVENT = 4`), autoria técnica, seleção local de pacientes
internados, cliente HTTP validado para `pol-v1` com filtros opcionais de
categoria e modalidade, bootstrap enxuto por categoria, consumo incremental de
`/laboratory-changes`, enriquecimento restrito a `laboratory`, reconciliação por
`content_hash` e refinamento de `released_at` em `revision + 1`, apresentação
híbrida e por subtipo, comando periódico `sync_lab_results`, comando explícito
`reset_lab_sync_cursors --confirm`, simulação `--dry-run`, advisory lock no
PostgreSQL, exemplo de cron suspenso e runbook de cutover Opção B.

## Arquitetura `pol-v1` e compatibilidade `natural-v1`

- **Contratos e decoder (`contracts.py`, `services/schema.py`,
  `services/client.py`):**
  - `RemoteRevisionItem` e `RemoteAnalyte` representam o contrato atômico
    `pol-v1` (`identity_mode`, `source_key`, `solicitation_id`, `item_seq`,
    `category` em `{laboratory, imaging, pathology, other}`, `modality` em
    `{usg, ct, xray, mri, echo}`, `service_unit`, `material`, `status`,
    `origin`, `order_date`, `received_at`, `released_at_precision` em
    `{minute, date}`, `analytes[]`, `report_text`, `diagnostic_impression`,
    `notes`, `reported_by`, `content_hash`).
  - `services/schema.py` valida `order_date`, `content_hash` (64 hex) e
    enumerações fechadas; registros legados `natural-v1` continuam aceitos por
    `_parse_natural_v1_item` para compatibilidade histórica.
  - `HgproxyLaboratoryClient` aceita filtros opcionais `category` e `modality`
    em `/laboratory-results`.
- **Persistência e agrupamento por categoria (`models/releases.py`,
  `models/revisions.py`, `migrations/0005_pol_v1_models.py`):**
  - `LaboratoryRelease` usa `group_key` único por `(integration, patient,
group_key)` via `compute_group_key(category, released_at,
external_result_id)`: `lab:<utc_iso>` para `laboratory` (e `natural-v1`) e
    `item:<uuid>` para `imaging`, `pathology` e `other`, evitando colisões de
    timestamp entre categorias sem criar novos `Event.event_type`.
  - `LaboratoryResult` mantém `identity_mode="natural-v1"` para linhas
    históricas e armazena os campos `pol-v1` (`analytes`, `report_text`,
    `diagnostic_impression`, `notes`, `reported_by`, `content_hash`, etc.).
  - `LaboratoryResultRevision` persiste `content_hash` e `payload_snapshot`
    imutável para revisões `pol-v1`.
- **Identidade técnica (`services/actors.py`):** `Sistema — Laboratório`
  (`system-laboratory`), inativa, sem senha utilizável e sem privilégios;
  provisionada apenas em execuções com escrita autorizada por
  `ensure_laboratory_integration` e consultada sem escrita via
  `get_laboratory_integration`.
- **Reconciliação, bootstrap por categoria e enriquecimento
  (`services/materialization.py`, `services/releases.py`,
  `services/bootstrap.py`, `services/enrichment.py`, `services/preview.py`):**
  - `decide_existing_revision` compara `content_hash` em itens `pol-v1`
    (detectando `revision_payload_conflict` e atualizações reais vs.
    `unchanged`) e preserva a comparação `(name, value, published_at)` para
    `natural-v1`.
  - `check_immutable_association` mantém `patient` imutável e permite
    refinamento de `released_at`/`released_at_precision` em `revision + 1`:
    exames individuais atualizam o card/evento no lugar; itens `laboratory`
    reagrupam para o `group_key` de destino (atualizando no lugar quando único
    ou soft-deletando o evento esvaziado).
  - `services/bootstrap.py` mantém o bootstrap enxuto ("daqui para frente")
    por categoria: importa o grupo `laboratory` mais recente e, se presentes
    após a admissão, o exame mais recente de `imaging`, `pathology` e `other`.
  - `services/enrichment.py` consulta `/laboratory-results?category=laboratory`
    apenas para itens `created` com `category == "laboratory"`.
  - `services/preview.py` simula em memória indexada por `group_key` sem
    persistir estado, eventos ou caches.
- **Apresentação híbrida e por subtipo (`services/presentation.py`,
  `views.py`, `event_card_labresult.html`, `release_detail.html`):**
  - **Legado `natural-v1`:** mantém inalterados os modos agrupado e horizontal
    anteriores (`Resultados laboratoriais — ...`, `CARD_INLINE_ITEM_LIMIT = 4`,
    `CARD_HORIZONTAL_CHAR_LIMIT = 110`).
  - **`pol-v1` `laboratory` (híbrido):** `render_pol_horizontal_line` ordena
    `analytes[]` pela sequência clínica fechada de 9 grupos (`hemograma`,
    `leucograma`, `coagulograma`, `eletrolitos`, `funcao_renal`,
    `perfil_hepatico`, `gasometria`, `bioquimica_outros`, `outros`) e `order`,
    anexando `unit` apenas quando não nulo. Exames com `analytes == []`
    renderizam `report_text` escapado em `<pre>` abaixo da linha horizontal,
    junto de `notes`. O detalhe exibe o resumo horizontal no topo,
    detalhamento por exame (metadados, tabela de analitos com referência,
    `report_text` colapsável) e histórico de revisões (`payload_snapshot`)
    colapsado por padrão.
  - **`pol-v1` `imaging`, `pathology` e `other`:** card e detalhe exibem
    cabeçalho de subtipo (`Bioimagem — <MODALIDADE>`, `Anatomia Patológica`,
    `Outros`), badge de modalidade (em `imaging`), `exam_name`, `reported_by`
    (omitido quando `None`), `diagnostic_impression` em destaque, `notes` e
    `report_text` completo em Bootstrap 5.3 Collapse (sem JavaScript próprio).
  - **Precisão `date`:** `released_at_precision == "date"` formata datas como
    `DD/MM/YYYY` sem `00:00` no card, na cópia e no detalhe.
  - **Paridade de cópia:** `build_copy_text` e `attach_lab_presentation` usam o
    mesmo renderizador `render_release_lines` para card e página de detalhe.
- **Reset de cursores para cutover (`management/commands/reset_lab_sync_cursors.py`):**
  - `reset_lab_sync_cursors --confirm [--patient UUID]` retorna
    `LaboratorySyncState` à fase `BOOTSTRAP`, limpa `changes_cursor`,
    incrementa `generation` e registra `last_attempt_status="cutover_reset"`
    sem apagar dados clínicos (`LaboratoryRelease*`, `LaboratoryResult*`).
  - Execuções globais (sem `--patient`) adquirem `IntegrationAdvisoryLock`;
    sem `--confirm`, o comando recusa mutações. Em runtime, HTTP 400
    `invalid_cursor` continua falhando como `cursor_invalid` sem auto-reset.
- **Seleção local (`services/selection.py`):** seleciona exclusivamente
  pacientes não soft-deleted com `status=INPATIENT` no EquipeMed (sem
  dependência do censo remoto), exige admissão ativa única (`B` válido),
  normaliza separadores (`" .-/\t\u00a0"`) preservando zeros à esquerda e
  recusa `TMP-`, não dígitos ou colisões normalizadas entre pacientes retidos.
- **Cliente HTTP (`services/http_transport.py`, `services/client.py`,
  `contracts.py`):** GET autenticado por `X-API-Key`, TLS validado
  (`HGPROXY_ALLOW_HTTP=false`), sem redirects, suporte a janela
  `[released_from, released_before)`, mapeamento de `400 invalid_cursor` para
  `cursor_invalid` sem retry, aborto global sem retry para `401` e
  `503 cursor_signing_unavailable`, e término vazio com `has_more=false` e
  `next_cursor == cursor` tratado como no-op.
- **Bootstrap e checkpoints (`models/sync.py`, `services/checkpoints.py`,
  `services/bootstrap.py`):** `LaboratorySyncState` isola contexto
  `(integration, patient, eqmd_admission, admission_started_at,
normalized_record)` com `generation` otimista e revalidação sob lock.
- **Consumo incremental e enriquecimento (`services/incremental.py`,
  `services/enrichment.py`):** consome todas as páginas de `/laboratory-changes`
  com transação atômica por página (resultados + revisões + card + cursor).
- **Comando periódico, lock, simulação e relatório
  (`management/commands/sync_lab_results.py`, `services/runner.py`,
  `services/locking.py`, `services/preview.py`, `services/reporting.py`):**
  - `sync_lab_results [--dry-run] [--patient UUID]` executa sem interação nem
    autoria humana, mantendo `LAB_RESULTS_SYNC_ENABLED=false` por padrão.
  - `--dry-run` usa estado efêmero em memória para páginas sucessivas e
    mesmas validações sem criar ator, estado, eventos, revisões, histórico ou
    invalidar caches.
  - `IntegrationAdvisoryLock` usa `pg_try_advisory_lock`/`pg_advisory_unlock`
    na mesma conexão PostgreSQL dedicada até `finally`; concorrência retorna
    `already_running` com saída `0` e perda de conexão aborta sem continuar
    destravado.
  - Runbook e cron suspenso por padrão em `docs/deployment/laboratory-sync.md` e
    `deploy/cron/laboratory-results.cron.example`.

## Erros estruturados e retomada

- `cursor_invalid`: HTTP `400 invalid_cursor`; preserva checkpoint e exige
  investigação operacional (sem reset silencioso de cursor).
- `cursor_signing_unavailable`: HTTP `503`; aborta execução globalmente sem
  retentativa por paciente, preservando páginas já confirmadas.
- `revision_payload_conflict` / `immutable_association_conflict`: rollback da
  página pendente preservando páginas anteriores e último cursor durável.
- `state_generation_conflict` / `state_cursor_conflict`: disputa concorrente
  detectada sob lock; o consumidor preterido descarta sem duplicar.
- `lock_connection_lost`: perda de conexão do advisory lock aborta
  imediatamente sem continuar desbloqueado.

## Executar testes e gates

```bash
./scripts/test.sh apps.labresults
node --test scripts/tests/test_laboratory_cron.mjs
node --test scripts/tests/test_laboratory_browser_harness.mjs
```

O harness de browser (`scripts/tests/laboratory_browser.mjs`) roda seis
cenários em Chrome real e banco efêmero exclusivo por run (`initial`,
`correction`, `command`, `collapse`, `horizontal` e `pol-v1`). Os cinco
primeiros preservam a regressão do formato `natural-v1` (agrupado,
colapsável e horizontal); o cenário `pol-v1`
(`laboratory_browser/scenarios_pol_v1.mjs`, estágio `materialize-pol-v1` em
`tests/browser_pol_v1_fixture.py`, despachado por `tests/browser_fixture.py`)
materializa por bootstrap e sync incremental uma liberação híbrida `laboratory`
com precisão `date` (analitos ordenados nos grupos clínicos + exame com
`analytes == []` e fallback `report_text`), um exame `imaging`
(`modality="ct"`, `diagnostic_impression`, `reported_by`, `report_text`
colapsável) e atualizações `revision + 1` com `content_hash` e refinamento de
`released_at`, conferindo card, detalhe, histórico e paridade de cópia.

## Plano de divisão de arquivos (> 300 linhas)

- `contracts.py` (313 linhas) e `services/schema.py` (328 linhas): `contracts.py`
  mantém DTOs, erros, `JsonDict`, constantes e `HgproxyClientConfig`, enquanto
  decodificadores e validação `pol-v1`/`natural-v1` vivem em `services/schema.py`.
- `services/client.py` (312 linhas), `services/materialization.py` (366 linhas),
  `services/checkpoints.py` (422 linhas), `services/preview.py` (594 linhas),
  `services/presentation.py` (785 linhas) e `services/releases.py` (867 linhas):
  extrair renderização `pol-v1` vs. `natural-v1` de `services/presentation.py`,
  reagrupamento/revisão `pol-v1` de `services/releases.py` e simulação por
  categoria de `services/preview.py` para módulos dedicados no próximo ciclo de
  refatoração.
- `tests/helpers.py` (573 linhas), `tests/browser_fixture.py` (450 linhas),
  `tests/browser_pol_v1_fixture.py` (416 linhas),
  `tests/test_horizontal_presentation.py` (302 linhas),
  `tests/test_presentation_grouping.py` (335 linhas),
  `tests/test_concurrency.py` (392 linhas), `tests/test_card_horizontal.py`
  (429 linhas), `tests/test_release_detail_layout.py` (463 linhas),
  `tests/test_presentation.py` (575 linhas), `tests/test_revision_history.py`
  (614 linhas), `tests/test_models.py` (651 linhas), `tests/test_client.py`
  (695 linhas), `tests/test_bootstrap.py` (786 linhas),
  `tests/test_incremental.py` (837 linhas) e `tests/test_command.py`
  (1120 linhas): `tests/browser_grouping_fixture.py` (235 linhas),
  `tests/browser_horizontal_fixture.py` (295 linhas) e
  `tests/browser_pol_v1_fixture.py` (416 linhas) mantêm os cenários de browser
  desacoplados por subdomínio; dividir suítes, `helpers.py` por categoria
  (`pol-v1` vs. `natural-v1`) e extrair os builders de payload de
  `browser_pol_v1_fixture.py` quando novos casos forem adicionados.
- `scripts/tests/laboratory_browser/scenarios_pol_v1.mjs` (320 linhas),
  `scripts/tests/laboratory_browser/runtime.mjs` (329 linhas),
  `scripts/tests/laboratory_browser/scenarios.mjs` (412 linhas) e
  `scripts/tests/test_laboratory_browser_harness.mjs` (427 linhas):
  `scenarios_collapse.mjs` (132 linhas), `scenarios_horizontal.mjs` (246 linhas)
  e `scenarios_pol_v1.mjs` (320 linhas) já isolam cada cenário; extrair helpers
  de verificação de card/detalhe de `scenarios_pol_v1.mjs` e dividir
  `test_laboratory_browser_harness.mjs` por subdomínio
  (`test_laboratory_browser_runtime.mjs` e `test_laboratory_browser_oracle.mjs`)
  quando novos casos forem incluídos.
