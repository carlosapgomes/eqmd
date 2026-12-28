# Sincronização Laboratorial (`sync_lab_results`) — Runbook Operacional

Este guia descreve a configuração segura, validação pré-ativação, operação
periódica e rollback da sincronização laboratorial entre o **hgproxy** e o
**EquipeMed** (`apps.labresults`).

## Limite de responsabilidade e ausência de garantia de completude

- O comando `sync_lab_results` realiza apenas consultas periódicas (`GET`) ao
  hgproxy para pacientes com status local exatamente `Internado`.
- **Coleta na origem vs. polling local:** o hgproxy coleta resultados no
  hospital em cadência própria (padrão de referência `4h`), enquanto o cron do
  EquipeMed consulta o hgproxy a cada `3h` (`0 */3 * * *`). A latência total
  combina coleta remota, agendamento local, filas e eventuais falhas
  transitórias; portanto, **não há SLA de 3 horas nem garantia de completude**.
- Consultas vazias disponíveis ou dados marcados como `stale` preservam os
  registros já importados sem afirmar que todos os exames hospitalares foram
  coletados. O sistema hospitalar continua sendo a fonte primária de consulta.

## Pré-requisitos antes da primeira ativação

1. **Migrações aditivas aplicadas (com aprovação separada):** confirmar que as
   migrações de `apps.labresults` (incluindo `0005_pol_v1_models`) foram
   aplicadas no ambiente alvo. Não criar nem alterar o usuário técnico
   `system-laboratory` manualmente.
2. **Variáveis de ambiente privadas (sem segredos em CLI, Git ou cron):**
   definir apenas no arquivo privado de ambiente do container (`--env-file`):
   - `LAB_RESULTS_SYNC_ENABLED=false` (manter `false` até concluir a validação)
   - `HGPROXY_BASE_URL=https://...`
   - `HGPROXY_API_KEY=...` (nunca registrar em logs, cron ou repositório)
   - `HGPROXY_ALLOW_HTTP=false` (alterar para `true` apenas com rede privada
     isolada explicitamente aprovada)
   - `LAB_RESULTS_HTTP_TIMEOUT_SECONDS=10`
   - `LAB_RESULTS_HTTP_ATTEMPTS=3`
   - `LAB_RESULTS_MAX_PAGES_PER_PATIENT=1000`
3. **Conectividade e fuso horário:** validar a partir do container `eqmd` que
   `HGPROXY_BASE_URL` está acessível e conferir `timedatectl` no host e `TZ` no
   container antes de habilitar o cron.
4. **Origem única de agendamento:** habilitar o cron em **apenas um host**
   autorizado.

## Ensaio sintético, dry-run e aprovação da primeira escrita

1. **Simulação sem escrita (`--dry-run`):** após configurar o ambiente privado e
   habilitar temporariamente `LAB_RESULTS_SYNC_ENABLED=true` apenas para o
   ensaio (ou via aprovação operacional explícita), executar sem TTY (`exec -T`):

   ```bash
   docker compose -f <EQMD_APP_DIR>/docker-compose.yml \
     --env-file <EQMD_APP_DIR>/.env.prod \
     exec -T eqmd python manage.py sync_lab_results --dry-run
   ```

   Conferir apenas contagens agregadas (`selected`, `queried`,
   `created_releases`, `updated_releases`, `skipped`, `failed`, `reasons`),
   sem dados clínicos, prontuários ou cursores.

2. **Aprovação da primeira execução com escrita:** após validar o `--dry-run`,
   executar uma vez `python manage.py sync_lab_results` sem `--dry-run` (com
   `exec -T`) mediante aprovação operacional explícita.
3. **Ativação do cron separado (suspenso por padrão):** somente após o aceite
   da primeira execução real, copiar
   `deploy/cron/laboratory-results.cron.example` e remover o prefixo suspenso
   `# LAB_SYNC_JOB` (mais o espaço seguinte) da única linha `0 */3 * * *`,
   mantendo `exec -T` (sem TTY) e `--env-file` privado. Não alterar os cinco
   jobs históricos da migração `eon`.

## Cutover coordenado para `pol-v1` (Opção B)

O `hgproxy` substitui `natural-v1` por `pol-v1` _in-place_ em `/api/v1/`
(`/laboratory-results` e `/laboratory-changes`), sem janela paralela em
`/api/v2/`. Registros históricos `natural-v1` permanecem legíveis no EquipeMed
(`identity_mode="natural-v1"`), enquanto a sincronização passa a exigir o
cutover coordenado abaixo:

1. **Pausar cron:** suspender imediatamente o agendamento de `sync_lab_results`
   (recolocar `# LAB_SYNC_JOB` ou remover o arquivo em `/etc/cron.d/`) e
   confirmar que nenhuma execução está ativa.
2. **Backup dos dois bancos de dados:** executar backup completo do banco do
   `hgproxy` e do banco PostgreSQL do EquipeMed (`eqmd_postgres`) antes de
   qualquer deploy ou migração.
3. **Deploy e migração do `hgproxy`:** implantar a versão `pol-v1` do
   `hgproxy` e aplicar suas migrações.
4. **Deploy e migração do `eqmd`:** implantar a versão `pol-v1` do EquipeMed e
   aplicar as migrações de schema (sem excluir registros históricos).
5. **Reset explícito de cursores (`reset_lab_sync_cursors --confirm`):**
   executar o comando único de cutover sem TTY (`exec -T`) para retornar
   `LaboratorySyncState` à fase `bootstrap`, limpar `changes_cursor` e
   incrementar `generation`, preservando integralmente todos os registros
   clínicos existentes (`LaboratoryRelease`, `LaboratoryReleaseEvent`,
   `LaboratoryResult` e `LaboratoryResultRevision`):

   ```bash
   docker compose -f <EQMD_APP_DIR>/docker-compose.yml \
     --env-file <EQMD_APP_DIR>/.env.prod \
     exec -T eqmd python manage.py reset_lab_sync_cursors --confirm
   ```

   Sem `--confirm`, o comando falha sem alterar linhas. Para diagnóstico ou
   cutover pontual, pode-se restringir com `--patient <UUID>`; na execução
   global, o comando adquire o `IntegrationAdvisoryLock` para impedir corrida
   com o worker de sincronização.

6. **Execução manual de `sync_lab_results` e validação:** rodar
   `sync_lab_results --dry-run` e, em seguida, `sync_lab_results` manual (com
   `exec -T`), confirmando ausência de erros de schema, `cursor_invalid` ou
   `cursor_signing_unavailable` e validando a importação por categoria
   (`laboratory`, `imaging`, `pathology`, `other`).
7. **Retomar cron:** reabilitar a linha `0 */3 * * *` em `/etc/cron.d/` apenas
   após validar a execução manual.

## Comportamento de cache (`LocMemCache` por processo)

- O EquipeMed utiliza `django.core.cache.backends.locmem.LocMemCache` como
  backend padrão. Como o `LocMemCache` é **isolado por processo**, a execução
  CLI (`sync_lab_results`) invalida apenas o cache do processo do comando e
  **não** invalida a memória dos processos web (`gunicorn`/workers).
- Impacto visível para usuários após nova importação ou correção:
  - **Listagem dos cards na timeline:** **não** usa essas chaves de
    `LocMemCache`; novos cards e valores atualizados aparecem imediatamente ao
    recarregar a timeline.
  - **Opções de filtro (`timeline_filters_<id>`), autores disponíveis
    (`event_creators_<id>`) e contagens por tipo (`event_type_counts_<id>`):**
    podem atrasar até **300 segundos** (5 minutos) nos workers web.
  - **Contagens gerais de eventos (`event_counts_<id>`):** podem atrasar até
    **60 segundos** (1 minuto) nos workers web.

## Exclusão mútua, logs e códigos de saída

- **Exclusão mútua:** o comando adquire um advisory lock de sessão no
  PostgreSQL (`pg_try_advisory_lock`) não bloqueante na mesma conexão até o
  bloco `finally`. Se outro processo já detiver o lock, retorna status
  `already_running` com código de saída `0` e sem chamadas HTTP ao hgproxy.
  Perda da conexão de lock aborta a execução imediatamente com saída não-zero,
  sem reconectar nem continuar sem lock.
- **Códigos de saída:**
  - `0`: execução concluída sem falhas, `no-op`, `disabled`, `already_running`
    ou `--dry-run` sem erros.
  - Diferente de `0`: falhas de seleção/cadastro (`missing_admission`,
    `temporary_record`, `record_collision`, `invalid_record`), erros por
    paciente (`cursor_invalid`, `invalid_record`, `record_mismatch`, falhas
    transitórias esgotadas, conflitos de revisão `revision_payload_conflict` e
    `immutable_association_conflict`) ou aborto global (`unauthorized`,
    `cursor_signing_unavailable`, configuração inválida, perda de lock,
    `unexpected_error`).
- **Logs sanitizados:** registram somente contagens agregadas e códigos de
  motivo estruturados (`never_collected`, `pending_coverage`, `empty_ready`,
  `noop`, `cursor_invalid`, etc.). Nomes, prontuários, valores de exames, URLs
  completas, corpos de resposta, API keys e cursores nunca são emitidos.
- **Diagnóstico restrito:** `--patient <UUID>` restringe a execução e imprime o
  UUID local apenas no console, mantendo a exclusão de não-internados.

## Tratamento de falhas operacionais

- **`cursor_invalid` (HTTP 400 `invalid_cursor`):** preservam-se o checkpoint e
  os dados do paciente sem reset automático nem novo bootstrap silencioso.
  Investigar e recuperar a chave de assinatura de cursores no hgproxy ou usar
  explicitamente `reset_lab_sync_cursors --confirm [--patient <UUID>]` em
  procedimento supervisionado.
- **`cursor_signing_unavailable` (HTTP 503):** indica indisponibilidade de
  configuração de assinatura no hgproxy. O comando aborta globalmente sem
  retentativa nem multiplicação de chamadas aos demais pacientes, preservando
  páginas já confirmadas; reexecutar após correção no hgproxy.
- **Conflitos por paciente (`revision_payload_conflict`,
  `immutable_association_conflict`):** falham apenas o paciente afetado
  (código de saída diferente de `0`, sem aborto global), preservando dados
  locais e checkpoint enquanto os demais pacientes prosseguem. Ocorrem quando
  o hgproxy reentrega a mesma revisão com conteúdo divergente ou tenta
  associar um identificador externo existente a outra liberação ou paciente;
  exigem análise da divergência na origem ou diagnóstico restrito com
  `--patient <UUID>`.
- **`status=aborted` com `abort_reason=unexpected_error`:** indica exceção
  local inesperada durante o processamento; o comando interrompe o lote em modo
  _fail-closed_ com saída diferente de `0`. Localizar a linha
  `unexpected_error type=` no log do serviço para identificar a classe da
  exceção (sem dados clínicos). Os pacientes após a posição interrompida não
  foram consultados naquela execução e serão cobertos na execução seguinte se a
  causa tiver sido transitória; se o aborto persistir entre execuções, abrir
  defeito com o resumo sanitizado e o tipo registrado no log.
- **Edição de data de admissão ou correção de prontuário em paciente
  internado:** cria um novo contexto de sincronização (`LaboratorySyncState`)
  e reexecuta a importação inicial a partir da nova fronteira. Quando a
  liberação mais recente já existe localmente, o sistema a reconcilia item a
  item com segurança (aplicando novos itens ou revisões sem duplicar cards nem
  abortar o lote).
- **Forma de transporte do prontuário:** nas consultas ao hgproxy
  (`laboratory-results` e `laboratory-changes`), o cliente envia o número
  hospitalar **sem zeros à esquerda** (ex.: um registro local `00655951` é
  consultado como `655951`) e valida a resposta contra essa mesma forma, sem
  tentativas por alias nem reescrita do prontuário armazenado ou da chave de
  `LaboratorySyncState`.
- **`record_mismatch`:** falha apenas o paciente afetado (código de saída
  diferente de `0`, sem aborto global e sem escrita) quando o hgproxy retorna
  um `record` divergente da forma sem zeros solicitada — inclusive se ecoar
  zeros à esquerda. Verificar o cadastro do paciente no hgproxy e na origem
  hospitalar.
- **`invalid_record`:** falha apenas o paciente afetado (código de saída
  diferente de `0`, sem aborto global e sem chamada HTTP ao hgproxy) quando o
  prontuário atual não é um número hospitalar válido na seleção ou consiste
  apenas em zeros (ex.: `0000`). Corrigir o prontuário no EquipeMed antes da
  execução seguinte.

## Rollback seguro (sem exclusão de dados)

1. Suspender imediatamente o cron (recolocar `# LAB_SYNC_JOB` ou remover o
   arquivo em `/etc/cron.d/`).
2. Definir `LAB_RESULTS_SYNC_ENABLED=false` no arquivo privado de ambiente e
   recarregar apenas se necessário.
3. **Rollback assimétrico (`pol-v1`):** reverter apenas o `eqmd` após a
   gravação de linhas `pol-v1` quebra a renderização das novas linhas
   (`analytes`, `category`, `payload_snapshot`) e mantém incompatibilidade com
   o contrato `pol-v1` servido pelo `hgproxy`. Preferir _forward-fix_; caso o
   rollback completo seja inevitável, pausar o cron, desabilitar a
   sincronização e restaurar os backups pareados pré-cutover de **ambos** os
   bancos (`hgproxy` e `eqmd`) em conjunto.
4. **Nunca** executar reverse migration destrutiva nem excluir registros de
   `LaboratoryRelease`, `LaboratoryReleaseEvent`, `LaboratoryResult`,
   `LaboratoryResultRevision`, `LaboratorySyncState` ou o usuário técnico
   `system-laboratory`. Caso seja necessário reverter código em janela
   compatível, manter versão que suporte o schema aditivo e a interface de
   leitura habilitada.
