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
  - Card colapsável na timeline (layout agrupado): liberações com até `4`
    itens atuais renderizam `event.lab_groups` inline (idêntico ao detalhe);
    acima de `4` itens (`event.lab_collapsed=True`), a lista abre dentro de
    um Bootstrap Collapse fechado por padrão (`#lab-items-<event.pk>`,
    `aria-expanded` e `aria-controls` sem JavaScript adicional), exibindo
    `event.lab_summary` (`"N resultados · Rótulo1, Rótulo2"` na ordem
    clínica) e mantendo "Ver detalhes", "Copiar resultados" (com o texto
    completo em `data-content`, independente da expansão), badge
    `Atualizado em…`, escrita/restauração humanas bloqueadas e fallback
    neutro legado tipo 4 fora do collapse. No layout horizontal, o mesmo
    Collapse e as mesmas ações fora dele valem, mas o colapso é decidido por
    `CARD_HORIZONTAL_CHAR_LIMIT = 110`: a linha visível é um único
    `.lab-horizontal-text` com `white-space: pre-wrap` quando
    `len(event.lab_horizontal_text) <= 110`; acima disso,
    `event.lab_collapsed=True` e `event.lab_summary` é só a contagem
    (`"N resultados"`/`"1 resultado"`, sem rótulos de grupo nem `·`). No ramo
    horizontal colapsado, a partir de `992px` de largura o texto é sempre
    visível e o botão e o resumo ficam ocultos, somente por CSS
    (`lab-horizontal-collapse`, `lab-horizontal-toggle` e
    `lab-horizontal-summary`), sem JavaScript.
- **Nome curto da origem e layout horizontal (`contracts.py`,
  `models/releases.py`, `services/presentation.py`, `views.py`,
  `templates/labresults/release_detail.html`):**
  - `RemoteRevisionItem` aceita `exam_short_name` como campo opcional (`None`
    quando o hgproxy não o envia), fora da igualdade do dataclass;
    `LaboratoryResult` persiste a coluna nullable `exam_short_name`
    (`0004_laboratoryresult_exam_short_name.py`) somente na projeção atual;
    `LaboratoryResultRevision` não a armazena.
  - O nome curto é metadado de apresentação fornecido pela origem: não há
    tabela local de abreviações, nenhuma inferência no EquipeMed e nenhum
    backfill de linhas já importadas (que permanecem `NULL`). É congelado na
    escrita como a classificação: só é reescrito junto de
    `current_name`/`current_value` quando há atualização de conteúdo;
    reentrega idêntica com nome curto diferente é `unchanged`, sem erro,
    sem regravação e sem `last_content_update_at`.
  - Cada liberação usa exatamente um layout: **horizontal** quando tem ao
    menos um item atual e todos têm `exam_short_name` não nulo; caso
    contrário, **agrupado** (uma única linha com `NULL` degrada a liberação
    inteira, sem mistura). No layout horizontal os itens formam uma única
    sequência na ordem clínica compartilhada, sem títulos de grupo, cada um
    como `Rótulo: valor`, unidos por ponto-e-vírgula seguido de espaço e
    terminados por `;` — `result_label`
    usa o nome curto quando ele tem algum caractere não-espaço e, senão, o
    nome completo (`current_name`); um nome curto igual ao nome completo
    aparece com esse texto. Valores seguem verbatim, inclusive com quebra
    de linha, `;` e marcação.
  - O texto de cópia mantém o cabeçalho
    `Resultados laboratoriais — dd/mm/aaaa hh:mm` e, no layout horizontal,
    ganha a sequência de itens como segunda linha. `attach_lab_presentation`
    anexa `event.lab_horizontal` e `event.lab_horizontal_text` (a linha de
    itens, sem cabeçalho) e mantém `event.lab_copy_text` pelo mesmo
    renderizador; o botão de copiar entrega o texto do layout da liberação
    nos dois layouts. No card da timeline, o layout horizontal renderiza a
    linha em um único `.lab-horizontal-text` (`white-space: pre-wrap`), sem
    títulos de grupo nem lista, colapsado no Bootstrap Collapse existente
    somente quando a linha excede `CARD_HORIZONTAL_CHAR_LIMIT = 110`
    caracteres (110 visível, 111 colapsado), com resumo só com a contagem e,
    a partir de `992px`, o texto colapsado sempre visível com botão e resumo
    ocultos por CSS, sem JavaScript;
    o layout agrupado mantém o limite de `CARD_INLINE_ITEM_LIMIT = 4` itens
    e o resumo com os grupos. `release_detail` entrega
    `horizontal_layout`/`horizontal_text`: "Resultados atuais" mostra um
    único `.lab-horizontal-text` quando horizontal; o histórico de revisões
    permanece agrupado, com títulos quando há mais de um grupo e com os
    nomes completos.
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

O harness de browser (`scripts/tests/laboratory_browser.mjs`) roda cinco
cenários em Chrome real e banco efêmero exclusivo por run (`initial`,
`correction`, `command`, `collapse` e `horizontal`). Os quatro primeiros usam
liberações sem nome curto e provam o layout agrupado; o cenário `horizontal`
(`laboratory_browser/scenarios_horizontal.mjs`, estágio
`materialize-horizontal-releases` em `tests/browser_horizontal_fixture.py`)
materializa pelas vias reais de sync uma liberação curta (linha de até
110 caracteres, dentro de `CARD_HORIZONTAL_CHAR_LIMIT`) e uma longa — a
liberação-referência do owner, 17 itens com linha de ~172 caracteres, que
excede 110, colapsa em largura móvel e fica visível no desktop pela regra
CSS a partir de `992px` — ambas com `exam_short_name`, e confere no
card, no detalhe e na cópia os dois layouts, além de registrar a medição de
linhas da linha horizontal a 360×800 e 1280×800 em
`result.horizontal.measurements`.

## Plano de divisão de arquivos (> 300 linhas)

- `contracts.py` (265 linhas): mantém DTOs, erros, `JsonDict`, constantes,
  `HgproxyClientConfig` e `HttpResponse`; os decodificadores JSON (`_parse_*`,
  `_req_*`, `_opt_*`) e os parsers públicos foram extraídos para
  `services/schema.py` (234 linhas) na emenda E1 desta change, e contratos
  continuam reexportando `parse_snapshot_page`/`parse_feed_page` por wrappers
  com import local (sem import circular).
- `services/releases.py` (371 linhas), `services/checkpoints.py` (406 linhas)
  e `services/preview.py` (410 linhas): materialização inicial extraída para
  `services/materialization.py` (167 linhas); separar preview bootstrap vs
  incremental se novas responsabilidades surgirem.
- `tests/helpers.py` (444 linhas), `tests/browser_fixture.py` (450 linhas),
  `tests/test_presentation_grouping.py` (335 linhas),
  `tests/test_client.py` (363 linhas), `tests/test_bootstrap.py` (446 linhas),
  `tests/test_incremental.py` (448 linhas), `tests/test_revision_history.py`
  (432 linhas), `tests/test_command.py` (< 450 linhas) e
  `scripts/tests/laboratory_browser/scenarios.mjs` (412 linhas): `tests/browser_grouping_fixture.py`,
  `tests/browser_horizontal_fixture.py` (291 linhas) e
  `laboratory_browser/scenarios_collapse.mjs`,
  `laboratory_browser/scenarios_horizontal.mjs` (246 linhas) extraídos,
  respectivamente, em S2 do agrupamento e em S3 do formato horizontal; dividir por
  subdomínio (`tests/grouping_helpers.py`, `tests/test_card_collapse.py`,
  `test_command_dry_run.py`, `test_command_errors.py`) quando novos casos ou
  cenários forem incluídos.
- `scripts/tests/test_laboratory_browser_harness.mjs` (322 linhas): testes
  unitários do runtime do harness, da CLI e do oráculo
  `buildExpectedCopyText`; dividir por subdomínio (por exemplo,
  `test_laboratory_browser_runtime.mjs` para preflight/teardown e
  `test_laboratory_browser_oracle.mjs` para o oráculo) quando novos casos
  forem incluídos.
