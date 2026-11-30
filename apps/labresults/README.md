# Laboratório — resultados importados, bootstrap e revisões (S1–S3)

Superfície entregue até o slice S3 (`lab-003`): modelo de resultado agrupado
(tipo 4), autoria técnica, seleção local de pacientes internados, cliente
validado do hgproxy, bootstrap da liberação mais recente, consumo incremental de
`/laboratory-changes`, enriquecimento de grupos omitidos e aplicação atômica de
revisões no mesmo card.

## O que existe (S1 + S2 + S3)

- **Identidade técnica (`services/actors.py`):** `Sistema — Laboratório`
  (`system-laboratory`), inativa, sem senha utilizável e sem privilégios;
  provisionada de forma idempotente por `ensure_laboratory_integration`.
- **Materialização e revisões (`services/releases.py`):**
  `materialize_release(patient, released_at, items)` cria o grupo inicial e
  `apply_incremental_page_changes(...)` atualiza o mesmo card
  (`LaboratoryRelease`/`LaboratoryReleaseEvent`) em correções ou itens
  adicionais sem criar segundo evento nem alterar `created_at` ou
  `released_at`. Mudanças reais pós-criação registram `last_content_update_at`
  e invalidam caches do paciente apenas após `commit`; reentregas idênticas não
  alteram o carimbo.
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
  Liberações descobertas tardiamente (`> B`) são importadas; `updated` isolado
  de grupo omitido no bootstrap não cria card retroativo; `created` de grupo
  omitido busca snapshot completo em `[R, R+1us)` mantendo o cursor do feed;
  enriquecimento adiantado não sofre downgrade ao receber revisão inferior;
  conflitos de payload na mesma `(result, revision)` ou alteração de
  paciente/`released_at` falham com rollback integral da página.

## Erros estruturados e retomada

- `cursor_invalid`: HTTP `400 invalid_cursor`; preserva checkpoint e exige
  investigação operacional (sem reset silencioso de cursor).
- `cursor_signing_unavailable`: HTTP `503`; aborta execução globalmente sem
  retentativa por paciente, preservando páginas já confirmadas.
- `revision_payload_conflict` / `immutable_association_conflict`: rollback da
  página pendente preservando páginas anteriores e último cursor durável.
- `state_generation_conflict` / `state_cursor_conflict`: disputa concorrente
  detectada sob lock; o consumidor preterido descarta sem duplicar.

## Ainda não disponível (slice futuro S4)

- Comando periódico `sync_lab_results`, exclusão mútua por advisory lock e
  exemplo de cron/runbook (S4).
- A sincronização permanece desligada por padrão (`LAB_RESULTS_SYNC_ENABLED=false`).

## Executar testes e gates

```bash
./scripts/test.sh apps.labresults.tests.test_models \
  apps.labresults.tests.test_presentation \
  apps.labresults.tests.test_permissions \
  apps.labresults.tests.test_client \
  apps.labresults.tests.test_selection \
  apps.labresults.tests.test_bootstrap \
  apps.labresults.tests.test_incremental \
  apps.labresults.tests.test_revision_history \
  apps.labresults.tests.test_concurrency
```

## Plano de divisão de arquivos (> 300 linhas)

- `contracts.py` (412 linhas): extrair decodificadores JSON (`_parse_*`) para
  `services/schema.py` em slice futuro caso novos contratos sejam adicionados.
- `services/releases.py` (387 linhas) e `services/checkpoints.py` (371 linhas):
  separar persistência inicial (`materialize_release`) da aplicação de
  revisões (`services/revisions.py`) e separar checkpoints bootstrap vs
  incrementais se S4 ampliar responsabilidades.
- `tests/helpers.py` (351 linhas), `tests/browser_fixture.py` (313 linhas),
  `tests/test_client.py` (363 linhas), `tests/test_bootstrap.py` (446 linhas),
  `tests/test_incremental.py` (448 linhas) e `tests/test_revision_history.py`
  (432 linhas): dividir por subdomínio (`test_incremental_enrichment.py`,
  `test_revision_conflicts.py`, builders de feed vs snapshot) se novos casos
  forem incluídos.
