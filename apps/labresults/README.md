# Laboratório — resultados importados e bootstrap (S1–S2)

Superfície entregue até o slice S2 (`lab-002`): modelo de resultado agrupado
(tipo 4), autoria técnica, seleção local de pacientes internados, cliente
validado do hgproxy, estado de sincronização por contexto e bootstrap da
liberação mais recente estritamente posterior à admissão.

## O que existe (S1 + S2)

- **Identidade técnica (`services/actors.py`):** `Sistema — Laboratório`
  (`system-laboratory`), inativa, sem senha utilizável e sem privilégios;
  provisionada de forma idempotente por `ensure_laboratory_integration`.
- **Materialização (`services/releases.py`):**
  `materialize_release(patient, released_at, items)` cria um grupo por
  paciente + instante exato com os itens e a revisão observada inicial.
- **Apresentação e proteção (`views.py`, `presentation.py`, `permissions`):**
  card na timeline, detalhe autenticado (`/labresults/release/<uuid>/`), cópia
  integral sem truncamento, escrita/restauração humanas bloqueadas e fallback
  neutro para eventos tipo 4 legados.
- **Seleção local (`services/selection.py`):** seleciona exclusivamente
  pacientes não soft-deleted com `status=INPATIENT` no EquipeMed (sem
  dependência do censo remoto), exige admissão ativa única com instante
  `admission_datetime` (`B`) válido, normaliza separadores de apresentação
  (`" .-/\t\u00a0"`) preservando zeros à esquerda e recusa `TMP-`, não dígitos
  ou colisões normalizadas entre pacientes retidos sem reescrever prontuários.
- **Cliente HTTP (`services/http_transport.py`, `services/client.py`,
  `contracts.py`):** transporte GET via biblioteca padrão com `X-API-Key` em
  header, TLS validado por padrão (`HGPROXY_ALLOW_HTTP=false`), redirects
  desabilitados, timeout/retry finito apenas para falhas transitórias, mapeamento
  de `400 invalid_cursor` para `cursor_invalid` sem retry, distinção dos demais
  `400`, aborto global sem retry para `401` e `503 cursor_signing_unavailable`,
  validação de schema/identidade/cursor e aceitação de fim de feed vazio
  (`changes=[]`, `has_more=false`, `next_cursor == cursor`) sem falso loop.
- **Estado e bootstrap (`models/sync.py`, `services/checkpoints.py`,
  `services/bootstrap.py`):** `LaboratorySyncState` isola contexto
  `(integration, patient, eqmd_admission, admission_started_at,
normalized_record)`. O bootstrap consome o snapshot inteiro
  (`released_from=B`, sem `admission_id`), seleciona somente o grupo máximo
  estritamente `> B`, mantém bootstrap pendente se vazio sem `available` e
  `coverage.before > B`, revalida contexto sob lock e confirma grupo +
  `changes_cursor` atomicamente após a última página.

## Ainda não disponível (slices futuros)

- Consumo incremental de `/laboratory-changes`, aplicação de revisões/correções
  e testes de concorrência (S3).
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
  apps.labresults.tests.test_bootstrap
```

## Plano de divisão de arquivos (> 300 linhas)

- `contracts.py` (382 linhas): manter DTOs/erros em `contracts.py` e extrair
  decodificadores de payload para `services/schema.py` caso S3 amplie schemas.
- `tests/test_client.py` (363 linhas) e `tests/test_bootstrap.py` (446 linhas):
  extrair subconjuntos por domínio (`test_client_pagination.py`,
  `test_bootstrap_context.py`) em slices futuros se novos cenários forem
  adicionados.
