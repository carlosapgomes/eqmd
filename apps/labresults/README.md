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
- **Materialização e revisões (`services/releases.py`):**
  `materialize_release(patient, released_at, items)` cria o grupo inicial e
  `apply_incremental_page_changes(...)` atualiza o mesmo card
  (`LaboratoryRelease`/`LaboratoryReleaseEvent`) em correções ou itens
  adicionais sem criar segundo evento nem alterar `created_at` ou
  `released_at`. Mudanças reais pós-criação registram `last_content_update_at`
  e invalidam caches do paciente apenas após `commit`; reentregas idênticas não
  alteram o carimbo. Regras puras de associação e revisão são compartilhadas
  por `decide_existing_revision` e `check_immutable_association`.
- **Apresentação e proteção (`views.py`, `presentation.py`, `permissions`):**
  card na timeline com badge `Atualizado em…` quando aplicável, detalhe
  autenticado (`/labresults/release/<uuid>/`) distinguindo valores atuais e
  revisões anteriores, cópia integral apenas do estado atual sem truncamento,
  escrita/restauração humanas bloqueadas e fallback neutro legado tipo 4.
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

- `contracts.py` (412 linhas): extrair decodificadores JSON (`_parse_*`) para
  `services/schema.py` em slice futuro caso novos contratos sejam adicionados.
- `services/releases.py` (421 linhas), `services/checkpoints.py` (378 linhas)
  e `services/preview.py` (364 linhas): separar persistência inicial
  (`materialize_release`) da aplicação de revisões (`services/revisions.py`) e
  separar preview bootstrap vs incremental se novas responsabilidades surgirem.
- `tests/helpers.py` (418 linhas), `tests/browser_fixture.py` (401 linhas),
  `tests/test_client.py` (363 linhas), `tests/test_bootstrap.py` (446 linhas),
  `tests/test_incremental.py` (448 linhas), `tests/test_revision_history.py`
  (432 linhas), `tests/test_command.py` (< 450 linhas) e
  `scripts/tests/laboratory_browser/scenarios.mjs` (308 linhas): dividir por
  subdomínio (`test_command_dry_run.py`, `test_command_errors.py`, cenários de
  browser por arquivo) se novos casos forem incluídos.
