# Laboratório — resultados importados, bootstrap, revisões e comando (S1–S4)

Superfície entregue até o slice S4 (`lab-004`): modelo de resultado agrupado
(tipo 4), autoria técnica, seleção local de pacientes internados, cliente
validado do hgproxy, bootstrap da liberação mais recente, consumo incremental de
`/laboratory-changes`, enriquecimento de grupos omitidos, aplicação atômica de
revisões no mesmo card, comando periódico `sync_lab_results`, simulação
`--dry-run`, advisory lock no PostgreSQL, exemplo de cron suspenso e runbook
operacional.

## O que existe (S1–S4)

- **Identidade técnica (`services/actors.py`):** `Sistema — Laboratório`
  (`system-laboratory`), inativa, sem senha utilizável e sem privilégios;
  provisionada apenas em execuções com escrita autorizada por
  `ensure_laboratory_integration` e consultada sem escrita via
  `get_laboratory_integration`.
- **Materialização e revisões (`services/materialization.py`,
  `services/releases.py`):** `materialize_release(patient, released_at, items)`
  e `materialize_release_with_stats(...)` vivem em `services/materialization.py`
  (reexportados por `services/releases.py`) para criar o grupo inicial, enquanto
  `apply_incremental_page_changes(...)` atualiza o mesmo card
  (`LaboratoryRelease`/`LaboratoryReleaseEvent`) em correções ou itens
  adicionais sem criar segundo evento nem alterar `created_at` ou
  `released_at`. Mudanças reais pós-criação registram `last_content_update_at`
  e invalidam caches do paciente apenas após `commit`; reentregas idênticas não
  alteram o carimbo. Regras puras de associação e revisão são compartilhadas
  por `decide_existing_revision` e `check_immutable_association`.
- **Classificação clínica opcional e apresentação agrupada (`contracts.py`,
  `models/releases.py`, `services/presentation.py`, `views.py`,
  `templates/labresults/release_detail.html`):**
  - `RemoteRevisionItem` aceita `exam_group`, `exam_group_label`,
    `exam_group_order` e `exam_item_order` como campos opcionais (`None`), fora
    da igualdade do dataclass. `LaboratoryResult` persiste as quatro colunas
    nullable na projeção atual (`0003_laboratoryresult_clinical_group.py`);
    `LaboratoryResultRevision` não armazena classificação.
  - Trade-off de classificação obsoleta: a classificação é metadado de
    apresentação fornecido pela origem (sem catálogo local e sem backfill) e
    só é reescrita junto de `current_name`/`current_value` em revisões com
    mudança de conteúdo. Reentrega idêntica reclassificada é `unchanged` (sem
    erro e sem `last_content_update_at`), aceitando-se eventual grupo antigo até
    nova revisão clínica (impacto puramente cosmético).
  - `presentation.py` expõe `CARD_INLINE_ITEM_LIMIT = 4`, `group_sort_key`,
    `group_items`, `render_result_lines` e `render_release_lines` como chave e
    renderizador únicos para `build_copy_text`, `attach_lab_presentation`
    (`event.lab_items`, `event.lab_groups`, `event.lab_collapsed`,
    `event.lab_summary`, `event.lab_copy_text`) e `release_detail` (`groups`,
    `copy_text`, botão "Copiar resultados").
  - Formato da cópia e detalhe: cabeçalho `Resultados laboratoriais — ...`,
    seções `[Grupo]` na ordem clínica com ausente/`NULL`/whitespace agrupado em
    `"Outros"` (`999`) por último, e cabeçalho de grupo suprimido quando há
    apenas um grupo. O detalhe segue o layout comum das páginas de detalhe
    (breadcrumb para a timeline, "Voltar", contexto do paciente, metadados da
    liberação, cartão "Resultados atuais"); o histórico de revisões fica em um
    cartão Bootstrap Collapse fechado por padrão (`#lab-revision-history`,
    sem JavaScript), seguindo o grupo/posição atuais sem atribuir grupo às
    revisões individuais.
  - Card colapsável na timeline: liberações com até `4` itens atuais
    renderizam `event.lab_groups` inline (idêntico ao detalhe); acima de `4`
    itens (`event.lab_collapsed=True`), a lista abre dentro de um Bootstrap
    Collapse fechado por padrão (`#lab-items-<event.pk>`, `aria-expanded` e
    `aria-controls` sem JavaScript adicional), exibindo `event.lab_summary`
    (`"N resultados · Rótulo1, Rótulo2"` na ordem clínica) e mantendo "Ver
    detalhes", "Copiar resultados" (com o texto completo agrupado em
    `data-content`, independente da expansão), badge `Atualizado em…`, escrita/
    restauração humanas bloqueadas e fallback neutro legado tipo 4 fora do
    collapse.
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

## Plano de divisão de arquivos (> 300 linhas)

- `contracts.py` (439 linhas): extrair decodificadores JSON (`_parse_*`) para
  `services/schema.py` em slice futuro caso novos contratos sejam adicionados.
- `services/releases.py` (371 linhas), `services/checkpoints.py` (406 linhas)
  e `services/preview.py` (410 linhas): materialização inicial extraída para
  `services/materialization.py` (167 linhas); separar preview bootstrap vs
  incremental se novas responsabilidades surgirem.
- `tests/helpers.py` (444 linhas), `tests/browser_fixture.py` (432 linhas),
  `tests/test_presentation_grouping.py` (335 linhas),
  `tests/test_client.py` (363 linhas), `tests/test_bootstrap.py` (446 linhas),
  `tests/test_incremental.py` (448 linhas), `tests/test_revision_history.py`
  (432 linhas), `tests/test_command.py` (< 450 linhas) e
  `scripts/tests/laboratory_browser/scenarios.mjs` (342 linhas): `tests/browser_grouping_fixture.py`
  e `laboratory_browser/scenarios_collapse.mjs` extraídos em S2; dividir por
  subdomínio (`tests/grouping_helpers.py`, `tests/test_card_collapse.py`,
  `test_command_dry_run.py`, `test_command_errors.py`) quando novos casos ou
  cenários forem incluídos.
