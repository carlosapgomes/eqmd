# Changelog

All notable changes to this project are documented in this file.
The format is based on Keep a Changelog, and the project adheres to
Semantic Versioning.

## [Unreleased]

## [0.17.0] - 2026-12-13

### Added — pré-preenchimento do relatório de alta pela última evolução

- Serviço `apps/dischargereports/services/evolution_prefill.py`
  (`build_evolution_prefill`): busca a última evolução publicada e ativa
  (`DailyNote`, excluindo rascunhos humanos, rascunhos de bot e registros
  soft-deleted) para pré-preencher `problems_and_diagnosis`
  (`### Lista de Problemas`), `exams_list` (`### Exames`) e
  `inpatient_medical_history` (conteúdo residual, incluindo `### Conduta`) na
  criação de relatório de alta (`DischargeReportCreateView`), removendo os
  cabeçalhos extraídos e normalizando itens sem marcador com `"- "`.
- Banner informativo no formulário de criação (`dischargereport_create.html`)
  exibindo data e hora local (`DD/MM/AAAA HH:MM`) da evolução usada como
  origem e lembrando a revisão clínica antes de salvar; a duplicação de
  relatórios e reenvios POST com erro de validação permanecem inalterados.
- `split_note_sections()` em
  `apps/patients/services/ward_map_note_sections.py` recebe parâmetros
  opcionais `markers` e `strip_marker_heading`, preservando integralmente o
  comportamento da exportação XLSX do mapa de enfermaria.
- Change OpenSpec `prefill-discharge-report-from-evolution` arquivada e spec
  canônica `discharge-report-prefill` sincronizada (`7c03257`).

### Changed — limpeza de texto, Markdown no detalhe e tooling

- `clean_text_field()` (`apps/dischargereports/utils.py`) preserva quebras de
  linha simples antes de marcadores de lista (`-`, `*`, `+`, `•`, `\d+[.)]`)
  e ao redor de cabeçalhos Markdown (`#`–`######`), mantendo o desdobramento
  de quebras no meio de parágrafos de prosa.
- Detalhe do relatório de alta (`dischargereport_detail.html`) renderiza os
  sete campos clínicos com o filtro compartilhado `|markdown` dentro de
  `.markdown-content` (com sanitização HTML), substituindo `|linebreaks`.
- Tooling de desenvolvimento: adição de `scripts/lint-changed.sh` para checks
  do Ruff nos arquivos Python alterados, atualização de `.markdownlint.json` e
  `AGENTS.md` (`097c66f`), e atualização dos skills/configuração do OpenSpec
  (`8b4a4ab`).

### Fixed — autoria de alta hospitalar (`discharged_by`)

- Migration aditiva `patients.0009_patientadmission_discharged_by`: adiciona
  `discharged_by` (`ForeignKey` nullable, `ON DELETE PROTECT`) em
  `PatientAdmission`, preenchida em `Patient.discharge_patient()`,
  `PatientAdmission.update_discharge_info()` e no
  `PatientAdmissionAdmin.save_model()` na transição para alta, e limpa em
  `cancel_discharge()` ou quando `discharge_datetime` é removido.
- Sinal `create_admission_discharge_events` (`apps/patients/signals.py`)
  passa a atribuir `DischargeEvent.created_by` a `discharged_by or updated_by`
  (em vez de `created_by` da internação) e restaura um `DischargeEvent`
  soft-deleted no lugar ao registrar nova alta após cancelamento, sem alterar
  eventos legados.
- Endpoints `PatientAdmissionsAPIView` e `AdmissionDetailAPIView` expõem
  `discharged_by` (nome completo ou username; `null` em registros legados sem
  autoria) com `select_related("discharged_by")`.

## [0.16.0] - 2026-12-11

### Added — apresentação horizontal dos resultados laboratoriais

- Campo opcional `exam_short_name` no contrato com o hgproxy, lido em cada
  resultado e gravado só na projeção atual (`LaboratoryResult`), fora da
  identidade e da detecção de conflito; migration `labresults.0004`
  (`varchar(500)`, nullable). Payload sem o campo continua válido e não há
  dependência de ordem de deploy.
- Layout horizontal para liberações cujos itens todos trazem nome curto: o
  texto de "Copiar resultados" vira uma única linha `Rótulo: valor;` seguido
  de espaço, na ordem clínica compartilhada, com o cabeçalho inalterado e sem
  títulos de grupo; item sem abreviação aparece com o nome completo;
  liberação com algum item sem nome curto permanece no layout agrupado.
- "Resultados atuais" do detalhe segue o layout da liberação; o histórico de
  revisões continua agrupado, com títulos e nomes completos.

### Changed — card da timeline e estrutura do contrato

- Card horizontal sem títulos de grupo, colapsado acima de 110 caracteres
  (limite calibrado em Chrome real a 360 px) com resumo só da contagem; a
  partir de 992 px o texto fechado é sempre visível e o botão fica oculto,
  só por CSS. O layout agrupado não muda.
- Decodificadores JSON de `apps/labresults/contracts.py` extraídos para
  `apps/labresults/services/schema.py`, com reexportação dos parsers
  públicos; nenhum importador mudou.
- Harness de browser ganha o cenário `horizontal`, em 360 px e 1280 px.

## [0.15.1] - 2026-12-08

### Changed — deploy

- `deploy/eon/upgrade.sh` aplica a migration gated **antes** do `up -d`
  (com a imagem nova, enquanto o container antigo ainda atende). Na v0.15.0
  a ordem inversa deixou o código novo atendendo contra o schema antigo por
  36 s (dois HTTP 500 em timelines). Seguro pelo schema forward-only da
  stack; migrações não aditivas continuam no runbook dedicado. Runbook
  atualizado com a justificativa.

### Fixed

- Detalhe de resultados laboratoriais passa a seguir o layout comum das
  páginas de detalhe (breadcrumb para a timeline do paciente, "Voltar",
  contexto do paciente, metadados da liberação) e mantém "Copiar resultados";
  o histórico de revisões observadas fica em um cartão colapsado, fechado por
  padrão (`#lab-revision-history`), sem JavaScript novo. Change
  `lab-release-detail-layout` arquivada e spec canônica sincronizada.

## [0.15.0] - 2026-12-08

### Added — agrupamento clínico e card colapsável dos resultados laboratoriais

- Cliente hgproxy aceita como opcionais `exam_group`, `exam_group_label`,
  `exam_group_order` e `exam_item_order` em cada resultado
  (`RemoteRevisionItem`), fora da igualdade do dataclass; payload antigo
  continua válido e não há dependência de ordem de deploy em relação ao
  hgproxy.
- Migration `labresults.0003`: quatro colunas nullable em `LaboratoryResult`
  (`exam_group`, `exam_group_label`, `exam_group_order`,
  `exam_item_order`); a classificação vive só na projeção atual, nunca em
  revisões nem na detecção de conflito (`decide_existing_revision`);
  reentrega reclassificada é `unchanged`, sem "Atualizado em…".
- Apresentação unificada em `services/presentation.py`: uma chave de
  ordenação `(exam_group_order, exam_item_order, current_name,
external_result_id)` e um renderizador para card, cópia e detalhe; item sem
  classificação vira "Outros" por último; nenhum catálogo local.
- Texto de "Copiar resultados" agrupado com cabeçalhos `[Grupo]` (suprimidos
  quando há um só grupo); tela de detalhe agrupada nas mesmas seções para
  valores atuais e histórico, com botão de copiar idêntico ao do card.
- Card da timeline colapsado por padrão acima de quatro itens, com resumo
  (`N resultados · grupos`), Bootstrap Collapse e `aria-expanded`; ações e
  badge permanecem fora do collapse; sem JavaScript novo.
- Materialização inicial extraída de `services/releases.py` para
  `services/materialization.py`; harness de browser ganha o cenário
  `collapse`.
- Change `add-lab-clinical-grouping-and-card-collapse` arquivada; spec
  `laboratory-results` com dois requisitos adicionados e dois modificados.

### Fixed — transporte do número hospitalar sem zeros à esquerda

- `ParsedRecordNumber.transport_record`: dígitos hospitalares sem zeros à
  esquerda (`None` para só-zeros e identificadores internos);
  `remote_record` e `identity_key` preservados.
- `HgproxyLaboratoryClient` usa a forma de transporte na URL e na validação
  dos dois endpoints: paciente com registro `00…` deixa de falhar com
  `patient_not_found`; prontuário só de zeros ou não hospitalar falha por
  paciente com `invalid_record`, sem chamada HTTP; resposta ecoando zeros
  vira `record_mismatch`; sem retry por alias.
- Chave de contexto (`normalized_record`) e `LaboratorySyncState` seguem
  com os zeros: sem reset de contexto, novo bootstrap ou migration. Decisão
  registrada na ADR-0008; runbook atualizado com as falhas por paciente.
- `apps/labresults/tests/test_client.py` importa `urllib.request`
  explicitamente (dois erros pré-existentes de mypy removidos).
- Change `strip-leading-zeros-in-lab-transport` arquivada com `review.md`;
  spec `laboratory-synchronization` sincronizada (um requisito modificado).

### Changed — documentação e compatibilidade com o hgproxy

- [Release Evidence Pack da v0.15.0](docs/releases/2026-12-08_v0.15.0.md).
  Uma migration aditiva (`labresults.0003`); rollback é o redeploy do digest
  anterior, sem reverter schema. O agrupamento só passa a exibir cabeçalhos
  quando o hgproxy entregar a classificação clínica; até lá os itens aparecem
  sem grupo, ordenados por nome como antes, e o collapse do card já vale.
- Evidência de produção consolidada no Evidence Pack: implantação no eon em
  2026-12-08 (execução `20261208T173633Z`), rodada laboratorial das 18:30
  com `failed=0`/`exit=0` e o paciente `00…` em `ready`; o incidente da
  janela de 36 s entre `up -d` e migrate está registrado e motivou a ordem
  nova do `upgrade.sh` (ver Unreleased).

## [0.14.1] - 2026-12-07

### Fixed — importação inicial sobre release já existente

- `sync_lab_results` não aborta mais o lote quando a importação inicial de um
  contexto novo (edição de data de admissão ou correção de prontuário de um
  paciente internado) reencontra uma liberação já importada que recebeu itens
  adicionais: o delta é aplicado por item com a semântica de revisão do
  caminho incremental (`materialize_release`), sem duplicar release ou card e
  sem alterar o instante de liberação nem a criação do card.
- Conflitos reais (mesma revisão com outro conteúdo; resultado pertencente a
  outra release) passam a ser falha por paciente (`revision_payload_conflict`,
  `immutable_association_conflict`) em vez de `ValueError` com aborto global.
- Aborto global por exceção local inesperada continua existindo como rede de
  segurança, mas registra `unexpected_error type=<classe>` no log sanitizado,
  sem mensagem, traceback ou conteúdo clínico.
- Resumo agregado fiel: `created_releases`/`created_items` apenas para release
  nova; `updated_releases`/`updated_items` para release pré-existente alterada;
  replay idêntico não altera contadores nem o indicador de atualização do card;
  `--dry-run` produz as mesmas contagens da execução real.
- Incidente de produção que motivou a correção: execução agendada de
  2026-12-07 abortou em 106 de 116 pacientes por `unexpected_error` após uma
  correção de horário de admissão; detalhes no Evidence Pack.

### Changed — documentação

- Change `fix-bootstrap-existing-release-abort` arquivada; specs de
  sincronização laboratorial e de resultados laboratoriais sincronizadas.
- Runbook `docs/deployment/laboratory-sync.md`: novos códigos de motivo e
  procedimento para `status=aborted` com `unexpected_error`.
- [Release Evidence Pack da v0.14.1](docs/releases/2026-12-07_v0.14.1.md).
  Sem migration; rollback é o redeploy do digest da v0.14.0.

## [0.14.0] - 2026-12-06

### Added — unicidade canônica de prontuários no PostgreSQL

- Migration `patients.0008` para a constraint funcional parcial canônica:
  separadores legados e zeros à esquerda não criam identidades diferentes;
  atribuições invalidadas não reservam o número e identificadores internos
  permanecem em namespaces distintos.
- Preflight sem mutações, com locks nas tabelas de pacientes e atribuições,
  `lock_timeout` de cinco segundos e troca atômica do índice. Colisões ou
  caches inconsistentes abortam a migration sem reparo automático.
- Proteção contra atribuições concorrentes por ORM e operações bulk,
  preservando números originais, eventos e decisões de invalidação.

### Changed — documentação e ativação

- Change `harden-patient-record-identity` concluída e arquivada; specs de
  pacientes e sincronização laboratorial sincronizadas.
- Runbook distingue rollout S4, rollback de aplicação e reversão de schema;
  exige backup verificado, manutenção e drenagem de escritores.
- [Release Evidence Pack da v0.14.0](docs/releases/2026-12-06_v0.14.0.md).
  Publicação e aplicação em produção ainda pendentes nesta preparação.
  Esta release não ativa ingestão laboratorial nem cron.

## [0.13.1] - 2026-12-06

### Added — preparação para saneamento auditado

- Destino TMP gerado pelo servidor na correção administrativa exclusiva
  do superusuário, com motivo obrigatório e transação auditada.
- Referências históricas Firebase comprovadas por formato e procedência
  classificadas como inventário informativo, sem apagar valores originais
  nem ocultar colisões ou inconsistências independentes.

## [0.13.0] - 2026-12-05

### Added — identidade e correções auditadas de prontuários

- Auditoria retrospectiva somente leitura, comparação canônica compartilhada,
  classificação das trocas e entradas manuais somente com dígitos ASCII,
  incluindo bloqueio de números compostos apenas por zeros.
- Invalidação administrativa exclusiva do superusuário e correção atômica
  do número atual, preservando atribuições, eventos e histórico clínico.
- Migrations `patients.0006` e `patients.0007`, com unicidade textual parcial
  sobre atribuições não invalidadas e guarda reversa das decisões registradas.
  A unicidade canônica final fica para a v0.14.0.
- Conexão privada da aplicação à rede de integração do hgproxy, sem expor
  a API publicamente nem ativar coleta ou agendamento.

## [0.12.0] - 2026-11-30

### Added — sincronização de resultados laboratoriais (hgproxy)

- **App `labresults`: sincronização de resultados laboratoriais
  do hgproxy para internados no EquipeMed** (change
  `add-hgproxy-laboratory-sync`, slices S1–S4; `525e8aa`,
  `9fe26e3`, `c3b9cb3`; docs/archive `2a951b0`, `d149a34`,
  merge `430356e`):
  - Evento especializado de resultado (reusa o tipo existente 4),
    agrupando itens por paciente e instante exato de liberação:
    card, detalhe, histórico de correções e botão de copiar o
    conteúdo completo.
  - Importações atribuídas à identidade técnica `Sistema —
Laboratório` (sem login, profissão clínica ou privilégios
    administrativos); resultados importados são somente leitura
    nas interfaces humanas.
  - Seleção exclusiva de pacientes ativos com status
    `Internado` no EquipeMed, independentemente do censo e do
    episódio interno do hgproxy.
  - Bootstrap por contexto de internação/prontuário: a primeira
    carga importa somente a liberação mais recente
    estritamente posterior à admissão no EquipeMed (snapshot
    vazio coberto somente até a admissão mantém a carga
    pendente); catch-up incremental das novidades posteriores ao
    corte, com paginação, retomada e deduplicação persistente
    (`LaboratorySyncState`).
  - Correção ou item adicional na mesma liberação atualiza o
    mesmo card, preservando valores anteriores no detalhe
    (`LaboratoryResultRevision`) e indicando atualização.
  - Comando Django `sync_lab_results` para cadência ~3h, com
    `--dry-run` (simulação sem escrita) e `--patient`, exclusão
    mútua por advisory lock de sessão PostgreSQL e falhas
    sanitizadas. **Cron entregue suspenso**: o example
    `deploy/cron/laboratory-results.cron.example` mantém a linha
    comentada (`# LAB_SYNC_JOB`) — instalação/ativação são
    etapas manuais posteriores conforme
    `docs/deployment/laboratory-sync.md`.
  - Proteção operacional: o sync exige `LAB_RESULTS_SYNC_ENABLED`
    (padrão `false`) e as variáveis privadas do hgproxy
    (`HGPROXY_BASE_URL`, `HGPROXY_API_KEY`, `HGPROXY_ALLOW_HTTP`,
    timeouts/tentativas/limites de página) definidas apenas no
    env-file do container — nada roda até habilitar.
  - **Duas migrações aditivas** (app novo, apenas tabelas novas):
    `labresults/0001_initial` e `labresults/0002_laboratorysyncstate`
    — models `LaboratoryIntegration`, `LaboratoryRelease`,
    `LaboratoryResult`, `LaboratoryResultRevision`,
    `LaboratorySyncState`.

### Docs — deploy

- `docs/deployment/laboratory-sync.md` — runbook operacional:
  pré-requisitos (env privado, conectividade, origem única de
  agendamento), validação com `--dry-run`, primeira execução
  autorizada, ativação e rollback; sem SLA de completude
  (coleta na origem ~4h + polling local ~3h).

## [0.11.0] - 2026-11-28

### Added — dica de uso da exportação do mapa

- **Popover de ajuda ao lado da ação de exportação do mapa**
  (`52022f3`; merge `2a16d98`): botão de popover ensina os
  marcadores de seção das notas — `### Lista de problemas`,
  `### Exames` e `### Conduta` viram colunas próprias — com as
  quatro regras em que os times tropeçam (exatamente três `#` e
  um espaço; complemento do título e dois-pontos opcionais;
  blocos `Exames` repetidos somam; nota sem marcadores fica
  íntegra em `Evolução`). O botão é `type=button` com
  `data-bs-toggle`, de modo que o overlay de carregamento nunca
  o mascara; renderiza ao lado do estado habilitado e
  desabilitado da exportação e nunca no parcial tree-only.
  `base.html` passa a inicializar popovers junto ao init de
  tooltips existente (nenhum uso prévio de popover no projeto).
  Teste de contrato importa os `MARKERS` do divisor e falha se o
  texto da dica divergir do parser.

### Fixed — legibilidade da dica e botões de template

- **Legibilidade da dica de exportação** (`0ee04fa`; merge
  `ac8d5c3`): os três marcadores passam a aparecer em linhas
  monoespaçadas separadas dentro de um painel claro, com as
  regras explicadas em bullets curtos; testes de regressão para
  o layout dos marcadores e a lista de regras.

- **Diálogo Templates do formulário de evolução utilizável**
  (`fb3b9df`; merge `a2f0b59`): o botão `Templates` usava a
  classe inexistente `btn-outline-medical-primary` e renderizava
  como texto puro ao lado do rótulo do campo; passa a usar a
  variante existente `btn-medical-primary`. O modal de conteúdo
  de exemplo é reescrito como acordeão Bootstrap: recolhido por
  padrão, um modelo aberto por vez, botão `Inserir` mantido no
  cabeçalho; o markdown-fonte é exibido verbatim em `<pre>`, de
  modo que quebras e linhas em branco ficam visíveis antes de
  inserir (o preview anterior colapsava toda nova linha —
  `truncatewords` antes de `linebreaksbr` — e escondia o
  conteúdo completo de modelos com menos de 150 caracteres).
  Testes de renderização do modal.

- **Classe de botão médico-outline existente em todos os
  templates** (`f8ac81d`): 37 botões em 23 templates referenciavam
  `btn-outline-medical-primary`, classe definida em lugar
  nenhum (o stylesheet define `btn-medical-outline-primary`),
  caindo no `.btn` sem estilo do Bootstrap e renderizando como
  texto puro. Token substituído em todos os templates afetados:
  páginas de erro (403/404), páginas de conta (signup,
  confirmação de e-mail, reset de senha), termos/sobre, timeline
  do paciente e eventos recentes, formulários de evolução/H&P/
  nota simples, formulários de mídia e views do mapa.

## [0.10.0] - 2026-11-28

### Added — seções de notas na exportação do mapa de enfermaria

- **Divisor de seções das notas de evolução** (change
  `add-ward-map-note-sections`, slice 1; `efbb980`): novo serviço
  puro `ward_map_note_sections.py` (sem Django, models ou I/O)
  divide o markdown bruto de uma nota em seções de marcador —
  `Lista de Problemas`, `Exames`, `Conduta` — e o texto residual,
  usando a regra de casamento por prefixo de linha aprovada:
  headings níveis 1–3 com até 3 espaços à esquerda, tolerando
  qualificadores após o marcador (`### Conduta discutida com
preceptoria:`), dois-pontos finais, caixa mista e níveis
  legados `####`/`#####`; `###Marker` sem espaço (não-heading em
  CommonMark) e linhas `###` indentadas ou dentro de fenced code
  blocks nunca casam. Casamento estrito nas três strings exatas
  — variantes de redação permanecem no residual (perda de
  cobertura medida e aceita). Blocos `### Exames` repetidos
  concatenam em ordem de documento; sem nenhum marcador, o
  residual é igual à entrada byte-a-byte (CRLF e espaços
  finais incluídos). Cobertura: +267 linhas de testes.

- **Colunas de seção no workbook do mapa** (slice 2;
  `d292265`): o conjunto de colunas do XLSX passa a `Leito`,
  `Identificação`, `Médico/Interno`, `Lista de Problemas`,
  `Evolução`, `Exames` e `Conduta`, nessa ordem, com larguras
  fixas novas; `Evolução` carrega o texto residual (tudo que não
  é seção de marcador). O restante da exportação permanece
  inalterado: queries, gates de permissão, recusa 409, nome de
  arquivo, títulos de aba, botão e segurança de texto de
  célula. +128 linhas de testes de exportação com seções.

### Docs — formalização retroativa da change anterior

- **Change `exam-batch-per-exam-justification` arquivada**
  (`2da6499`; já entregue em produção na v0.9.0): artefatos
  OpenSpec versionados retroativamente (proposal, design,
  slice, tasks e delta de spec) e spec `pdf-forms` atualizada,
  formalizando o contrato da justificativa por exame que havia
  sido aplicada como commit direto; pendência registrada no
  evidence pack da v0.9.0 resolvida.

## [0.9.0] - 2026-11-20

### Added — justificativa individual por exame no lote

- **Justificativa opcional por exame no lote de exames**
  (change OpenSpec `exam-batch-per-exam-justification`, aplicada
  como commit direto `1ea5cdd`; merge `59d7233`): o formulário
  de lote de exames ganha campo opcional de justificativa por
  linha (input de linha única) ao lado da justificativa
  compartilhada existente. O blur do campo compartilhado copia o
  valor apenas para os campos por-exame não editados manualmente
  (flag `data-dirty` com delegação de eventos em `#exam-rows`);
  novas linhas nascem pré-preenchidas com o valor compartilhado;
  o servidor mantém fallback para a justificativa compartilhada
  quando o campo individual vem vazio. Linha não-usada cujo
  espelho permaneceu intacto é ignorada (não conta como edição);
  o espelho multilinha é normalizado no servidor, e a
  justificativa compartilhada é persistida verbatim. Sem
  migração de banco; coberto por +140 linhas de testes em
  `apps/pdf_forms/tests/test_exam_batch.py`.

## [0.8.0] - 2026-11-19

### Added — exportação XLSX do mapa de enfermaria

- **Exportação XLSX do mapa de enfermagem** (change
  `add-ward-map-xlsx-export`; `a4ed537`, `81e9a0b`, `f31164f`,
  `c35f977`): novo serviço `ward_map_export.py` transforma as
  linhas já resolvidas do mapa em um workbook XLSX — uma aba
  por enfermaria sobrevivente, colunas fixas `Leito`,
  `Identificação`, `Médico/Interno`, `Evolução` e `Conduta` com
  larguras fixas aprovadas. O endpoint de exportação reusa a
  resolução completa de contexto da view do mapa, de modo que o
  download é exatamente o resultado atual de busca/filtro, e
  responde como attachment (a página permanece em
  `/patients/map`). Botão `Exportar xlsx` acima dos resultados e
  fora do formulário de filtro, desabilitado somente quando o
  resultado filtrado não tem pacientes; os anchors de exportação
  são marcados como download para não disparar o overlay global
  de navegação (`c35f977`). Apenas a evolução publicada mais
  recente é exportada (rascunhos e notas excluídas fora;
  autor/conteúdo em branco quando o paciente não tem nota
  publicada).

### Added — cópia fragmentada no card da evolução

- **Diálogo de cópia fragmentada no card da evolução** (change
  `add-dailynote-card-copy-dialog`; `621ceff`): o botão de
  copiar do card da DailyNote ganha fluxo próprio via hook
  `copy-dailynote-btn` servido por novos módulos webpack.
  Conteúdo até 4.000 caracteres copia direto como hoje (sem
  diálogo); acima disso abre diálogo Bootstrap 5 com
  "Copiar tudo" e botões numerados `P1..P4`. A divisão é
  client-side em fronteiras de parágrafo, alvo de ~3.900
  caracteres por parte com teto de 4.000 e no máximo 4 botões;
  cada botão exibe sua contagem de caracteres e mantém indicador
  de copiado enquanto o diálogo está aberto. Quando as quatro
  partes não cobrem o conteúdo todo, o diálogo mostra aviso
  explícito com total e caracteres cobertos (a capacidade de
  16.000 caracteres do hospital é citada quando excedida) — o
  conteúdo nunca é truncado em silêncio. Helpers de clipboard
  compartilhados com o fluxo genérico de cards (`showToast` e
  `showClipboardFeedback` movidos verbatim de
  `assets/index.js` para `assets/js/clipboard-utils.js`;
  `copyTextToClipboard(text)` derivado do corpo do
  `copyToClipboard(button)` existente), com o fluxo genérico
  preservado. O algoritmo de divisão é coberto por harness Node
  automatizado dentro da suíte Django (precedente
  `page_navigation_loading_harness.cjs`) e o bundle webpack foi
  reconstruído (`static/main-bundle.js`).

### Docs — specs OpenSpec (novas capacidades)

- Specs **novas** (`dailynote-card-copy`, `patient-map-export`)
  formalizam os dois contratos; dois changes arquivados em
  `openspec/changes/archive/2026-11-19-*`.

## [0.7.0] - 2026-11-18

### Added — descoberta e classificação de modelos de laudo

- **Classificação opcional de modelos de laudo por tags do catálogo**
  (change `add-report-template-tag-discovery`; `9f73b44`):
  editores autorizados podem associar zero ou mais tags **existentes**
  do catálogo ao criar/editar um modelo de laudo — novo campo
  `ReportTemplate.tags` (M2M para `patients.AllowedTag`, migration
  `reports/0004_reporttemplate_tags`, trilha de histórico
  `simple-history` preservada). O formulário nunca cria tags novas;
  propriedade, exceções administrativas de edição e visibilidade
  público/privado permanecem inalteradas; templates existentes
  ficam sem tags até classificação autorizada (predicados ativos
  excluem modelos não classificados; limpar filtros os restaura).
  Auditoria técnica da associação fica na camada de dados, sem nova
  tela de histórico.

- **Filtragem por tags e busca dinâmica no catálogo e no seletor**
  (change `add-report-template-tag-discovery`; `9c7c65d`,
  `bb71267`): `/reports/templates/` e o seletor de modelos usado
  na criação do laudo do paciente ganham filtragem por tags e
  busca por nome, reutilizando da lista/mapa de pacientes as
  preferências salvas de especialidade, o fallback principal, os
  modos ANY/ALL e a semântica explícita de limpar/reaplicar;
  metadados de tags restritas seguem ocultos independentemente do
  acesso ao modelo.

### Changed — UX de filtros de tags (pacientes e modelos)

- **Política explícita de filtros unificada** (change
  `improve-tag-filter-discovery-ux`; `ea546d7`, `7a3f6d8`,
  `31bfe44`, `37c1172`): separa o predicado aplicado, os controles
  em edição (rascunho) e a preferência de especialidade
  persistida, sinalizando quando diferem. O predicado só é
  aplicado pela ação explícita **Aplicar filtros** — digitar
  nome, alterar seleção de tags/modo ou alternar alas vazias não
  atualiza resultados implicitamente. Remoção de badge,
  limpar/reaplicar e paginação são atalhos deliberados sobre o
  último estado aplicado, nunca commitando edições pendentes
  não relacionadas. Rótulos distinguem coleção genuinamente
  vazia de coleção esvaziada pelo filtro ativo.

- **Barras de ação únicas na lista e no mapa de pacientes**
  (changes `simplify-patient-list-filter-actions` e
  `simplify-patient-map-filter-actions`; `0f8532c`, `6fd95d6`):
  uma única barra de ação por página — Aplicar filtros, Limpar
  todos os filtros (clear-all verdadeiro) e restauração do
  padrão de tags da especialidade com escopo nomeado; links
  duplicados de limpar/restaurar removidos; resumos aplicados
  tornam-se informativos, inclusive em estados vazios filtrados;
  o mapa preserva busca, ala e visão de enfermaria vazia
  aplicadas ao restaurar tags, um Apply vazio suprime
  explicitamente os defaults automáticos e o texto diferencia
  ala vazia de ala sem pacientes correspondentes (página cheia e
  fragmento AJAX).

- **Editor de tags do modelo com chips pesquisáveis** (change
  `improve-report-template-tag-editor-ux`; `0a2a560`): criação e
  edição de modelo trocam o `select multiple` nativo
  (Ctrl/Cmd-click) por seleção pesquisável local nas tags
  autorizadas ao editor, com chips selecionados e botão de
  remoção nomeado em cada chip (inclusive o último); as edições
  de tags ficam pendentes até Criar/Salvar Modelo, preservando
  nome, markdown, switches e demais valores não salvos; contrato
  POST, links protegidos, regras de propriedade e fallback
  nativo sem JS mantidos.

- **Catálogo de modelos: barra única e overlay só em navegação
  real** (change `simplify-report-template-filter-actions`;
  `0a2a560`, `198071d`): `/reports/templates/` recebe a barra
  alinhada à esquerda com o mesmo vocabulário da lista de
  pacientes; Limpar todos remove nome/tags/opções e suprime
  defaults no reload; Restaurar recupera nome e tags/modo
  aplicados descartando rascunhos; essas duas ações reconstróem
  os controles via navegação GET completa, enquanto Apply e
  paginação mantêm o transporte AJAX; o overlay global de
  carregamento passa a distinguir navegação real de interações
  AJAX canceladas — exatamente um overlay, sem o bloqueio de
  15 s anterior; URLs legadas de query preservadas.

### Fixed — renderização dos filtros de tags

- **Assets versionados e cartões de filtro responsivos** (change
  `fix-tag-filter-rendering`; `94fd66a`): URLs com versão de
  conteúdo para o stylesheet e scripts compartilhados de filtro
  impedem que JavaScript legado em cache oculte o novo contêiner
  de resultados no primeiro carregamento; resultados ancorados
  diretamente abaixo do campo de busca, linhas de filtro
  responsivas e espaçosas com área de ação separada; comentários
  inline Django multilinha inválidos substituídos por blocos.

### Docs — specs OpenSpec

- Specs **nova** (`page-navigation-feedback`) e **atualizadas**
  (`patient-tag-filtering`, `reports`) formalizam o contrato de
  filtragem por tags, a política explícita de aplicação e o
  feedback de navegação; sete changes arquivados em
  `openspec/changes/archive/2026-11-1*`.

## [0.6.0] - 2026-11-12

### Added — patient profile clinical safety

- **Ação de status Emergência oculta do perfil do paciente**
  (change `hide-emergency-status-action`; `7ea7972`): o botão
  `Emergência` da seção "Status & Gerenciamento de Internação"
  apenas trocava a flag de status — sem criar `PatientAdmission`,
  descartava o motivo digitado (campo `reason` do formulário
  ignorado pela view) e permitia estados inconsistentes (paciente
  internado com admissão ativa marcado "Em Emergência"). Os fluxos
  `Internar` (admissão formal com tipo "Emergência") e
  `Transferir Internamente` cobrem a mesma necessidade. A
  transição `EMERGENCY` sai da template tag
  `available_status_actions` (única superfície de UI onde era
  renderizada) e o modal órfão `emergency_admissionModal` do
  partial `admission_section.html` é removido; o backend (view,
  URL, formulário, signals) permanece intacto e testado,
  permitindo reativação futura. Nova spec `patient-status-actions`
  em `openspec/specs/`; testes da template tag ajustados ao novo
  contrato (emergência não oferecida para nenhum status).

- **Exclusão clínica de paciente restrita ao admin Django** (change
  `restrict-patient-delete-to-admin`; `b1e15ca`): o botão
  `Excluir` do perfil/lista devolvia `405 Method Not Allowed`
  (a view só implementava `post()`, mas as entradas eram links
  GET) e um `POST` forjado com `deletion_reason` por médico
  soft-deletava qualquer paciente. Agora `PatientDeleteView`
  exige superuser — `403` para autenticados não-superuser
  (incluindo médicos com `patients.delete_patient`), espelhando o
  `PatientRestoreView` já existente; os anchors `Excluir` saem de
  `patient_detail.html` e `patient_list.html` (sem atalho clínico,
  nem para superuser) e o template órfão
  `patient_confirm_delete.html` é removido. O bulk action do
  Django admin permanece o caminho suportado de exclusão. Nova
  spec `patient-delete` em `openspec/specs/`; +13 testes focados
  (403 médico/staff, soft-delete e reason vazio para superuser,
  GET 405/redirects, HTML sem controle `Excluir` preservando
  timeline/edição).

### Changed — deploy docs

- **Plano de upgrade do PostgreSQL 15 para 18** (`c528187`): novo
  `docs/deployment/postgres-18-upgrade-plan.md` com dry-run
  completo (dump de 1,6 GB, restore em PG 18.6 efêmero,
  `migrate --check`, suíte integral aprovada no 18.6). Conclusão:
  upgrade viável, exigindo um ajuste de código quando executado
  (a migration `drugtemplates/0007` quebra ao rodar do zero no PG
  18, avaliador de funções SQL mais estrito) e com risco
  operacional principal no novo `PGDATA` da imagem oficial 18.
  Apenas documentação — produção permanece no PostgreSQL 15 nesta
  release.

## [0.5.1] - 2026-11-08

### Fixed — deploy upgrade script

- **Upgrade por tag aceita grafias com/sem prefixo `v`**
  (`37fea62`): o CI (`docker/metadata-action type=semver`)
  publica tags sem o `v` (ex: `0.5.0`), mas `upgrade.sh`/runbook
  esperavam `vX.Y.Z` — nenhuma imagem com `v` existia no GHCR e o
  upgrade por tag morria em silêncio (`2>/dev/null` + pipefail +
  `set -e` encerravam o script na atribuição do digest, antes do
  `fail()` e do trap ERR). O script agora tenta a grafia recebida
  e também a sem `v` (fallback), com `|| true` no pipeline para o
  `fail()` reportar a mensagem; o workflow passa a publicar também
  a grafia `v{{version}}` (mantém a sem prefixo por
  compatibilidade); runbook documenta as duas grafias aceitas.

### Fixed — landing page copy

- **Textos da landing page sem alegações de segurança não
  verificáveis** (`775bd15`): remove "Segurança Total",
  "criptografia" e "auditoria completa"; substitui por
  "Controle de acesso", "Histórico de alterações" e "Suporte
  direto" com descrições factuais (autenticação, permissões por
  perfil, rastreabilidade). Descrição do PWA/manifest e meta
  `description` passam a "acompanhamento de pacientes".
  Cobertura: 5 testes de copy (`assertContains`/`assertNotContains`
  para os textos novos e as alegações removidas).

### Changed — docs

- **Guia de migração de domínio** (`27c299e`): branding atualizado
  e formatação revisada (sem mudanças de código ou comportamento).

## [0.5.0] - 2026-11-07

### Added — student draft supervision

- **Supervisão de rascunhos de estudante** (change
  `add-student-draft-supervision`; S1 `6052532`, S2–S7 `4fe836a`
  atômicas por design D13): estudantes criam rascunhos supervisionados
  em todo o app — timeline humana com badge/idade/tinta e filtro de
  rascunhos, PDF detail legível com negação de output, finalização de
  alta bloqueada para rascunho pendente, rollout end-to-end para
  SimpleNote/DailyNote/H&P (incl. negação de PDF/impressão), rascunhos
  de mídia com limpeza de arquivo em hard delete, receita com
  finalização ortogonal ao status, consentimento sem arquivos e
  imutabilidade inclusiva de rascunhos, round trip de update de PDF
  (hospital + APAC) e verificação de ativação com permissões exatas,
  auditoria e dry-run de rollback. Núcleo de permissão draft-aware
  (can_edit/can_delete_event sem limite de 24h para rascunhos
  humanos, regra pós-final de quatro casos, backstop em
  `Event.save()`).

### Added — SUS exam request batch (chequinho)

- **Solicitação de exames em lote** (change
  `exam-request-batch-chequinho`; S1 `098e99f`, S2 `4a9e724`,
  S3 `602d675`, docs/ADR `5e3f67f`, UX `cb62cca`): página dedicada
  com campos compartilhados (motivo/data/médico com auto-fill atual)
  e formset dinâmico de 1–12 exames criando uma
  `PDFFormSubmission` por exame em transação, todas com o mesmo
  `batch_id`; supervisão com paridade APAC (rascunho/definitivo);
  download do lote compondo até **3 vias por folha A4** com linha de
  corte tracejada (`ceil(N/3)` páginas); ações de lote na timeline e
  no detalhe com ícone bi-stack padronizado. Guia de fluxo e ADR de
  impressão 3-up documentados.

### Added — timeline attribution and copy

- **Atribuição de criador/aprovador nos cards** (`0aa7057`, change
  `add-approval-attribution-display`): rodapé do card renderiza
  `created_by` (+profissão) com checagem coerente; metadados de
  aprovação passam a ser exibidos.
- **Copiar conteúdo do relatório de alta** (`97aeac0`):
  `DischargeReport.get_copy_text()` exporta texto puro (cabeçalho de
  especialidade, datas de internação/alta com permanência, 7 seções
  rotuladas na ordem do PDF, seções vazias omitidas) com botão de
  clipboard no card da timeline e no detalhe.

### Security — protected media serving

- **Mídia protegida por autenticação** (change
  `serve-protected-media`, `c106916`): produção (`DEBUG=False`) não
  tinha rota `/media/` enquanto o nginx faz proxy para o Django —
  todo `FileField.url` cru retornava 404. Superfícies agora são
  servidas por views autenticadas: preview de template PDF
  (`template/<uuid>/preview/`), anexos de termo de consentimento
  assinado (`attachments/<uuid>/serve/`, `events.view_event` +
  acesso ao paciente) e previews admin de mídia via
  `get_thumbnail_url()` do FilePond com reparo mínimo de refs
  obsoletas.

### Added — deploy and verification tooling

- **Upgrade de produção EON** (`26efbd1`): script `upgrade.sh`
  (tags resolvidas para digests, backup primeiro, migrate com gate,
  health check estrito) + runbook de upgrade.
- **Skill de verificação no navegador** (`93a733f`): harness
  Playwright + Chrome do sistema (`verify-eqmd`) que dirige a stack
  dev real para provar comportamento UI/UX ponta a ponta
  (rascunhos de estudante, aprovação médica, chequinho, alta/APAC).

### Changed — housekeeping

- `.gitignore`: ignora `.pi/subagents/` e versiona config do MCP
  chrome-devtools (`915635f`).

## [0.4.1] - 2026-11-03

### Changed — legal content

- **Termos de uso atualizados** (`6dae3cb`): revisão completa do
  texto exibido na página de termos de uso (sem mudanças de código
  ou de comportamento).

## [0.4.0] - 2026-11-03

### Fixed — test suite stability

- **Suíte de testes 100% verde** (change
  `isolate-sample-specialty-seed-from-tests`): a migração de dados
  de especialidades amostrais (accounts 0005) passa a semear
  somente quando `EQMD_SEED_SAMPLE_SPECIALTIES` é verdadeiro
  (padrão `True`; bancos já migrados intactos) e o
  `config/test_settings.py` desativa o seed — os 74 erros
  pré-existentes por colisão de chave única desaparecem, a suíte
  completa (3378 testes) passa e o job full-suite do CI é
  desbloqueado. Canário cobre as 30 abreviações do bootstrap.

### Added — document duplication across the timeline

- **Duplicação de documentos** (changes `extend-document-duplication`,
  `duplicate-discharge-report`, `duplicate-consent-form`):
  - **Relatório**: botão duplicar no card da timeline abre formulário
    pré-preenchido (título e conteúdo, data de hoje); a cópia é
    independente e editável na própria janela de 24h.
  - **Receita**: botão duplicar também no card da timeline (antes só
    no detalhe) — POST cria rascunho pré-preenchido e abre a edição.
  - **Relatório de alta**: a cópia nasce rascunho (mesmo a partir de
    final expirado); salvar como definitivo carimba finalização
    apenas na cópia; a fonte permanece intacta.
  - **Termo de consentimento**: o texto congelado do original abre
    editável com a data do documento auto-substituída pela atual
    (`dd/mm/aaaa`, substituição única); template do original fixo
    como proveniência (aceita inativo); sem anexos e sem referência
    cruzada.
  - Testes de regressão POST para os três apps de texto e namespaces
    de URL curtos (`dailynotes:`, `simplenotes:`,
    `historyandphysicals:`).

### Added — specialty team tag governance

- **Governança de tags por equipe de especialidade** (change
  `add-specialty-team-tag-governance`): membership com ciclo de vida
  auditado, catálogo governado, atribuições de tags de paciente com
  política e auditoria, leitores privacy-safe, página de tags do
  líder responsável, filtro multi-tag com busca na lista de
  pacientes, preferências de filtro por especialidade e paridade de
  filtro no mapa de enfermaria. Tags existentes são preservadas e
  classificadas como públicas ou customizadas, sem inferência de
  equipe. Migrações: accounts 0006–0008, events
  0006–0007 (com backfill), patients 0004–0005.

### Changed — discharge report hardening

- **Relatório de alta endurecido** (change
  `harden-discharge-report-collaborative-draft`): predicado
  colaborativo único (model, view e timeline), guardrails de
  identidade clínica em rascunhos colaborativos e janela de correção
  de 24h ancorada na finalização (legado: `created_at`). Migração:
  dischargereports 0003.

### Changed — tag selector and PWA

- Resultados compactos e acessíveis no seletor de tags
  (`role="list"` explícito).
- Título da home-screen desacoplado do ambiente via
  `PWA_SHORT_NAME`/`PWA_NAME`.

### Security — production image and infra hardening

- **Imagem de produção** (change `harden-production-image-security`):
  contexto de build seguro, base Brotli corrigida, floors de
  dependências (Django/DRF/certifi/Pillow) e qualificação final da
  imagem.
- **Infraestrutura**: artefatos de deploy parametrizados, detalhes de
  infra removidos dos artefatos, infra-guard (pre-commit + CI),
  política de segurança publicada e scan de imagem CI com uploads
  SARIF reparados.

### Added — EON migration stage 1

- **Migração EON** (change `eon-migration`): artefatos stage-1
  (compose, IPAM, ambiente sintético), papéis/init/restore do PostgreSQL
  15, cron UTC com locks, runbook de cutover com rollback e checklist
  de aceitação, ensaio e2e com timings, spec publicada e ADR-0005 e
  atualizações phase-D (alias Caddy, cron Bahia, variáveis do site).

## [0.3.2] - 2026-10-12

### Added — prescription duplication

- **Receita: duplicar para nova receita**
  (change `2026-10-12-duplicate-outpatient-prescription`):
  - Botão "Duplicar" na receita (rascunho ou finalizada) cria uma
    cópia como novo rascunho do mesmo paciente — instruções e itens
    copiados como linhas independentes, data local de hoje, autor é
    quem duplicou — e abre a edição da cópia para ajustes.
  - Itens copiados sem `source_template`: duplicar nunca infla
    `DrugTemplate.usage_count`. Requer `events.add_event` + acesso ao
    paciente; ação somente POST; sem migração.

## [0.3.1] - 2026-09-20

Backfill: tag `v0.3.1` (`5e44785`) publicada sem entrada de changelog.

### Changed — release pipeline

- Publicação de imagens versionadas (CI build-and-push).

## [0.3.0] - 2026-09-20

Backfill: tag `v0.3.0` (`f384e92`) publicada sem entrada de changelog.

### Fixed — PDF headers

- Cabeçalhos PDF compartilhados passaram a acomodar nomes longos de
  paciente.

## [0.2.1] - 2026-10-12

### Fixed — collaborative discharge drafts

- **Relatório de alta: rascunho colaborativo**
  (change `2026-10-12-fix-discharge-report-collaborative-draft`):
  - Qualquer médico/residente autenticado com acesso ao paciente pode
    editar e re-salvar como rascunho um relatório criado por outro
    usuário, sem limite de tempo; qualquer um deles pode finalizar
    (`Salvar Definitivo`).
  - Corrige duas causas: o helper de exibição comparava `user.profession`
    (inexistente no usuário) com constantes string, e a regra de edição
    exigia ser o criador ou ter `events.change_event`.
  - Relatórios finalizados mantêm a regra de 24h (somente criador);
    exclusão e criação inalteradas; não-médicos seguem bloqueados.
  - Cobertura: edição/finalização por segundo médico (inclui residente),
    rascunho com mais de 24h, negação a não-médicos, janela de finalizado.

## [0.2.0] - 2026-09-01

Release focada em integridade de identificação do paciente, registro
temporário e estabilidade operacional. Intervalo: `v0.1.0` (2026-01-01)
a `2dee5f5` (2026-09-01), 247 commits.

### Added

- **Registro temporário de paciente**
  (change `add-temporary-record-registration`):
  - Cadastro de paciente sem número definitivo: o sistema gera um número
    `TMP-XXXXXXXX` transacional e único, com motivo obrigatório registrado
    na trilha de auditoria.
  - Prefixo `TMP-` reservado: as quatro portas de escrita manual de número
    (criação, troca registrada, troca rápida e porta gerenciada) recusam
    valores digitados com o prefixo.
  - Banner de regularização no detalhe do paciente com formulário para o
    fluxo existente de troca rápida; o histórico de números é preservado.
  - Dashboard staff-only (`/patients/temporary-records/`) com pendências,
    idade em dias e agregado por criador.
- **Prevenção de duplicatas e integridade de identidade**
  (change `harden-patient-identity-and-duplicate-prevention`, ADR-0002):
  - Revisão de duplicatas por nome e data de nascimento no cadastro.
  - Conflitos fortes por CPF/CNS com evidência persistida.
  - Reserva de número de prontuário vitalícia em nível de aplicação.
  - Constraint PostgreSQL única vitalícia
    (`unique_patient_record_number_lifetime`).
  - Bloqueio de números placeholder em todas as portas de escrita
    (change `block-placeholder-record-numbers`).
  - Ferramenta auditorada de consolidação de colisões históricas, com
    runbook e relatório (changes `consolidate-historical-record-number-
collisions` e `split-consolidation-service-module`).
- **Termos de consentimento** (change `add-consent-forms`): templates de
  termo com versionamento, fluxo de evento, PDF, anexos (fotos e zip),
  exclusão e evento de timeline.
- **App de relatórios** (change `add-reports-app`): documentos clínicos a
  partir de templates com placeholders (inclui data da internação atual).
- **Pipeline de renderização markdown compartilhado**: dialeto
  `easymd_v1`, parser/IR e renderer HTML, adotado por relatórios e notas
  diárias (changes `unify-markdown-rendering-pipeline`).
- **Notas diárias e alta**: PDF compacto com idade no evento e internação
  ativa; PDF de alta com resultado final aprimorado e exclusão.
- **Formulários PDF**: duplicação configurável de formulários, campo de
  hora, auto-preenchimento por especialidade e busca dinâmica de
  procedimentos/medicamentos; card de timeline com ação de duplicata.
- **Timeline**: card de mudanças de perfil do paciente via signals e
  filtros em offcanvas.
- **Integrações**: mapeamento de ala no firebase-sync e correções de sync
  em produção; provisionamento Matrix e OIDC refinados.
- **Infra/DevOps**: script `upgrade-rootless.sh` com dry-run, backup e
  rollback automático; ambiente de desenvolvimento em Docker com container
  sandbox para o agente; Dockerfile configurável para matrix-synapse.

### Changed

- Ambiente de desenvolvimento restaurado e travado
  (changes `restore-green-development-quality-gates`,
  `stabilize-test-suite-lifecycle-gates`, `fix-date-boundary-suite-
flakiness`, ADR-0001): suíte determinística (2.780 testes, 25 skips
  conhecidos), gates `ruff`/`mypy`/`typecheck` fail-closed e CI bloqueante
  com suíte completa.
- Política de duplicatas: pacientes duplicados permanecem separados, sem
  ferramenta de merge clínico (ADR-0003).
- Especificações OpenSpec tornadas o cânone do sistema: 11 changes
  arquivados e specs vivas alinhadas à realidade.
- Número de prontuário inicial exigido na criação (posteriormente
  flexibilizado pelo fluxo temporário).

### Fixed — detalhe laboratorial

- Preservação de ala/leito na edição de paciente
  (change `fix-patient-update-location-preservation`).
- Sincronização de leito na transferência com internação ativa.
- Escopo de dia e âncoras de data independentes do fuso horário
  (flakiness de fronteira de data).
- Função SQL `unaccent` indisponível ao restaurar o banco (drugtemplates).
- Modais de edição de admissão restaurados no detalhe do paciente.
- Spinners e alinhamento nas buscas de medicamentos e pesquisas.
- Erros de startup de log e de sync de ala no firebase-sync.
- Abreviações de especialidades e tags de template quebrados no avatar.

### Security

- Estado temporário derivado do prefixo do número (sem coluna sensível
  nova); zero migrações no release do registro temporário.
- Dashboard de pendências restrito a `is_staff`; resposta 403 sem renderizar
  qualquer dado de paciente para não staff.

## [0.1.0] - 2026-01-01

Baseline inicial de produção: aplicações core (patients, dailynotes,
pdf-forms, reports, matrix, accounts) com pipeline de build em GHCR.
