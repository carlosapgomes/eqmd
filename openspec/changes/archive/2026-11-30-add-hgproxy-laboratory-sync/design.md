# Design: add-hgproxy-laboratory-sync

## Context

Ver motivação e escopo em `proposal.md`. O tipo 4 existe em
`apps/events/models.py`, mas não há subclasse laboratorial, CRUD ou card
especializado. Um Event bruto desse tipo não resolve `get_absolute_url()`.

As consultas de timeline usam `select_subclasses()` e ordenam por `created_at`.
O clipboard genérico em `assets/index.js` aceita `.copy-content-btn` com
`data-content`; o fluxo especial de evoluções usa outro seletor.

O hgproxy expõe snapshot consistente e feed incremental por prontuário,
com cursor assinado, UUID do resultado e revisão. GET não inicia coleta.
Seu código atual libera coleta real, embora partes do README estejam
antigas; sincronização é opt-in e o intervalo laboratorial padrão é 4h.
Configuração produtiva e capacidade não foram medidas nesta investigação.

Fontes locais: `apps/events/{models,views,admin}.py`,
`apps/core/permissions/utils.py`, `apps/patients/models.py`,
`apps/events/templates/events/partials/event_card_base.html`.
Fontes externas somente leitura: `/projects/dev/hgproxy/hgproxy/urls.py`,
`api/views.py`, `laboratory/{queries,cursors,publication}.py`,
`patients/census.py`, `settings.py` e `connectors/source_system/verification.py`
(os caminhos após o primeiro são relativos ao pacote `hgproxy`).

## Goals / Non-Goals

Entregar um consumidor de leitura retomável, com proveniência e histórico,
sem reutilizar credenciais/autoria de um profissional. Não mudar semântica
clínica dos demais eventos, contratos de botauth, cadastro de pacientes,
ordenação global da timeline ou código do hgproxy.

## Decisions

### D1 — Domínio isolado, reutilizando Event

Criar `apps.labresults`; não acrescentar modelos ao já extenso
`apps/events/models.py`. Separar modelos em pacote `models/` e serviços em
`services/`, mantendo limites de arquivo/função do repositório. Alterações
nos arquivos legados grandes serão apenas pontos de integração; o plano de
contenção é manter toda lógica nova no app, não refatorar o legado em massa.

Persistência aditiva planejada:

- **LaboratoryIntegration:** namespace estável `hgproxy` e FK PROTECT da
  identidade técnica; não armazenar API key no banco.
- **LaboratoryRelease:** grupo com FK de integração, paciente e `released_at`
  canônico; UNIQUE(integration, patient, released_at).
- **LaboratoryReleaseEvent:** subclasse Event, tipo 4, OneToOne PROTECT para
  LaboratoryRelease; paciente e event_datetime devem coincidir com o grupo.
- **LaboratoryResult:** UUID externo, integração, grupo e revisão atual;
  UNIQUE(integration, external_result_id).
- **LaboratoryResultRevision:** payload textual imutável de cada revisão
  observada, instante de importação e ator; UNIQUE(result, revision).
- **LaboratorySyncState:** contexto local, fase bootstrap/ready, cursor,
  geração e metadados sanitizados de tentativa; UNIQUE(integration, patient,
  eqmd_admission, admission_started_at, normalized_record).

A chave única de grupo fica na tabela LaboratoryRelease, não na subclasse:
Django não permite constraint local de herança multi-tabela referenciando
`patient` herdado. Criar grupo, evento, itens e revisões atomicamente, validando
concordância de paciente, integração e instante. Criar estado ausente sob lock
do paciente, para dois bootstraps não criarem contextos concorrentes.

O estado identifica paciente, UUID da internação EquipeMed, cópia da data/hora
inicial e prontuário normalizado. Contextos anteriores são retidos, nunca
reatribuídos. Grupo não inclui UUID de internação da origem: ele é metadado,
não chave de correlação. Não guardar respostas brutas, demografia ou campos
clínicos fora do necessário. Revisões guardam nome/valor/liberação e
proveniência, não dados inventados para campos ausentes.

### D2 — Identidade técnica sem ampliar acesso clínico

Provisionar idempotentemente `system-laboratory`, nome de exibição
`Sistema — Laboratório`, `is_active=False`, senha inutilizável,
`is_staff=False`, `is_superuser=False`, `profession_type=None`, sem grupos,
permissões ou vínculos de equipe. A linha LaboratoryIntegration comprova
que a identidade foi provisionada para esta integração. Se o nome já existir
sem esse vínculo, falhar: nunca adotar, desativar ou alterar usuário comum.
Se uma identidade vinculada ganhar login/privilégios, falhar até correção
operacional, sem remover silenciosamente direitos.

`created_by`, `updated_by`, `_history_user` e revisões apontam explicitamente
para essa identidade. Importação é definitiva, não rascunho, e não recebe
carimbo fictício de aprovação médica. Contas inativas sem acesso clínico não
exigem mudar as exceções de identidade profissional do app accounts.

Preferido a autor nulo (quebraria FK e atribuição) e a bot delegado
(atribuiria autoria humana e exigiria outro ciclo de promoção).

### D3 — Seleção e limite temporal locais

Selecionar Patient não soft-deleted com `status=Patient.Status.INPATIENT`.
Não incluir EMERGENCY. Nunca selecionar pacientes pelo diretório do hgproxy,
nem vetar consulta por `is_current_inpatient`, elegibilidade, censo defasado
ou UUID de internação remota diferente. Resultado persistido remoto pode
ser utilizado mesmo que a origem não possa mais coletar o paciente.

Resolver admissão atual com o helper local; B é
`PatientAdmission.admission_datetime`, timezone-aware. “Posterior à data de
internação” significa estritamente `released_at > B`, não meia-noite do dia
civil. Não usar admissão remota, data de criação ou data atual como fallback.
Ausência/ambiguidade de admissão é erro de cadastro explicitamente reportado,
não motivo para importar histórico sem limite. Prontuário inválido também
é reportado, sem pesquisa aproximada. São exceções de validação, não novos
filtros de concordância com o hgproxy.

Normalizar somente os separadores aceitos pelo contrato remoto (espaços,
ponto, hífen, barra, TAB e NBSP), preservando zeros. Recusar letras/TMP,
comprimento fora de 1..50 dígitos e colisão após normalização entre pacientes
locais retidos: `12-34` e `1234` não podem encaminhar resultados a duas pessoas.
Não reescrever prontuários locais. Revalidar status, admissão, B e prontuário
antes de cada commit; mudança concorrente cancela a escrita daquele contexto.

Nova internação, alteração de B ou prontuário inicia novo bootstrap. Eventos
antigos permanecem; a restrição de grupo evita duplicar a mesma liberação.
No mesmo contexto, retorno ao status Internado retoma o cursor preservado.

### D4 — Bootstrap consistente, somente a liberação mais recente

Usar GET `/api/v1/patients/{record}/laboratory-results` com
`released_from=B` (inclusivo no servidor) e comparar estritamente `> B`
localmente. Não enviar `admission_id`. Fixar tamanho de página no snapshot;
seguir todos os `next_cursor` até null, mantendo filtros compatíveis.

Selecionar o maior R elegível no corte H, conservando todos os itens de R,
mesmo distribuídos em várias páginas. Descartar valores das liberações mais
antigas sem criar eventos/revisões para elas. A seleção é no snapshot inteiro,
não “primeira página” nem “um exame mais recente”.

Somente após a última página: em uma transação local curta, revalidar contexto,
provisionar/validar ator, aplicar grupo selecionado e salvar `changes_cursor`
como cursor incremental. Não decodificar nem sintetizar cursores. Falha,
prazo/limite de páginas ou payload inválido deixa bootstrap pendente e sem
card/cursor parcial. Armazenar em memória apenas o grupo máximo, não todo o
histórico descartado; validar a travessia completa antes do commit.

Sem resultado elegível, concluir baseline vazio somente se
`data_state=available` e `coverage.before > B`. Se a cobertura terminar em B
ou antes, ainda pertencer ao episódio antigo, estiver ausente ou for
uninitialized, manter bootstrap pendente, sem adotar changes_cursor; repetir
snapshot na próxima execução. Assim, a primeira coleta da readmissão ainda
seleciona somente a última liberação, mesmo que traga várias de uma vez.
404 também não conclui bootstrap. Limite ausente/inválido não é presumido.

Essa comparação de cobertura vale somente para concluir baseline vazio, não
para selecionar pacientes ou vetar resultados existentes. Havendo resultado
elegível, importar o grupo máximo independentemente de censo, episódio,
elegibilidade, metadata uninitialized ou defasagem da origem.

### D5 — Incremental e semântica de revisões

Consumir `/laboratory-changes` com o cursor salvo e `page_size` fixo, até
`has_more=false`; não filtrar por hora da última execução. O limite B continua
valendo. Cada página aceita tem uma transação curta contendo resultados,
revisões, atualização dos cards e novo cursor, inclusive quando vazia ou
contendo apenas registros descartados pela política. No fim de feed sem
novidades, `changes=[]`, `has_more=false` e `next_cursor` igual ao enviado
são resposta normal: concluir como no-op, sem retry ou falso carimbo de
atualização. A detecção de loop fica restrita à continuação: feed com
`has_more=true` ou snapshot com `next_cursor` não nulo devem avançar para
cursor ainda não visitado naquela travessia. Não manter lista de cursores
visitados entre execuções nem recusar um término vazio só por repetir token.

- `created` elegível: inserir item no grupo de R ou criar grupo, inclusive
  liberações descobertas tardiamente com data anterior à última exibida.
- `updated`: atualizar grupo já importado, conservar UUID do card e registrar
  revisão anterior. Correção de uma liberação deliberadamente omitida no
  bootstrap não cria card retroativo por si só; o cursor avança normalmente.
- Se um `created` tornar relevante uma liberação antes omitida, buscar um
  snapshot filtrado exatamente para esse R (`released_from=R`,
  `released_before=R+1 microsegundo`) e percorrer todas as páginas para incluir
  seus demais itens. O cursor incremental continua sendo o da página do feed,
  não o `changes_cursor` desse enriquecimento. O corte de enriquecimento pode
  estar adiante do feed: aplicar apenas revisões crescentes e aceitar reentrega
  posterior sem regressão. Falha de enriquecimento impede commit da página.
- Itens adicionais de um grupo existente usam o mesmo card. Atualização real
  após sua criação marca `last_content_update_at` com o instante local da
  aplicação; criação inicial de vários itens no mesmo lote não simula correção.
  Reentrega idêntica não muda esse carimbo.
- Revisão já persistida idêntica é no-op. Mesma identidade/revisão com payload
  conflitante, troca de paciente ou instante imutável divergente é erro de
  contrato: rollback da página, sem “último vence”. Revisão inferior obtida
  pelo feed após enriquecimento nunca rebaixa o estado atual; revisões
  observadas podem ser retidas como histórico de origem, não nova alteração
  clínica local. Não prometer recuperar revisões anteriores ao snapshot.

Alternativa rejeitada: comparar somente datas/valores, que perde correções e
repete exames. Cursor é por recurso/prontuário; contexto local delimita a
política de carga, sem presumir que o feed é filtrado por internação.

### D6 — Transações, exclusão mútua e retomada

Chamadas HTTP ficam fora de transações/locks de linhas. Ao aplicar página,
travar estado, paciente e admissão local, comparar geração/cursor esperados e
revalidar D3.
Conflito de geração força descarte/refetch; UNIQUEs impedem duplicar grupos,
itens e revisões. Falha na página N preserva páginas anteriores confirmadas;
retentativa começa no último cursor durável. Invalidade de um item bloqueia
sua página, não causa descarte silencioso.

O comando usa advisory lock PostgreSQL de sessão com chave constante da
integração, tentativa não bloqueante, mantido na mesma conexão até finally.
Encerramento/conexão perdida libera o lock; perda da conexão aborta a execução,
sem reconectar silenciosamente e continuar sem lock. O lock protege crons de
hosts distintos; validações transacionais continuam protegendo serviços.

Mapear HTTP 400 com `error.code=invalid_cursor` da origem para motivo local
`cursor_invalid`: falha daquele paciente, sem retry, reset ou bootstrap
silencioso. Não comparar o código de fio com o nome local, nem classificar
outros 400 (`invalid_parameter`, `unknown_parameter`) como cursor inválido.
Runbook orienta recuperar a chave de assinatura na origem ou abrir recuperação
supervisionada específica. Reiniciar do zero ou apagar checkpoints não faz
parte deste change.

HTTP 503 com `error.code=cursor_signing_unavailable` é indisponibilidade de
configuração da origem: abortar globalmente sem retry nem multiplicar pedidos
pelos demais pacientes. Preservar dados/checkpoints, inclusive páginas já
confirmadas; nova execução poderá tentar novamente após reparo operacional.

### D7 — UI de leitura, cópia e auditoria

Card especializado mostra liberação em fuso de exibição do projeto,
`Importado automaticamente pelo sistema`, nome técnico, itens completos e
`Atualizado em…` somente quando aplicável. Timestamp canônico compara instantes
UTC, sem arredondar/truncar precisão. Não inferir coleta nem mostrar colunas
vazias de unidade/referência/material.

Definir `event_datetime=R`; manter `created_at`/UUID originais nas correções.
Não mudar a ordenação global por `created_at`: data clínica exibida e posição
de importação são conceitos distintos. Não gerar outro evento para correção.

Botão `Copiar resultados` usa `.copy-content-btn`, texto simples completo e
feedback existente; nada de HTML, resumo ou limite de 4.000 caracteres. Texto:
`Resultados laboratoriais — DD/MM/AAAA HH:mm` seguido de uma linha
`<nome>: <valor>` por item, ordem estável por nome e UUID como desempate.
Se precisão futura incluir segundos/fração, preservá-los no cabeçalho, não
confundir grupos distintos. Valores qualitativos/comparadores e quebras de
linha são preservados. Não copiar revisões antigas junto com valores atuais.
Autoescape obrigatório em HTML/atributos; não usar `safe` para conteúdo remoto.

Detalhe autenticado com autorização de paciente apresenta estado atual e
histórico imutável das revisões observadas, valores anteriores, fonte,
liberação e instantes de publicação/importação. Não expor cursores/API keys.
Preferir prefetch de itens/revisões atuais na timeline, sem consulta por
card/item; teste com um e vários cards deve demonstrar custo de queries
limitado, sem crescimento linear. Invalidar apenas caches de contagens,
filtros e autores daquele paciente após commit de uma mudança real;
rollback, no-op e preview não invalidam caches. Essa invalidação atua apenas
no backend de cache disponível: `LocMemCache` é por processo e o comando não
invalida a memória dos workers web. Documentar no runbook caches de 60–300s:
opções, autores e contagens por tipo podem atrasar até 300s; contagens gerais
usam 60s. A listagem dos cards não tem esse cache. Não introduzir Redis nem
mudar o backend neste change.

Event tipo 4 legado sem LaboratoryReleaseEvent usa uma apresentação neutra,
com descrição escapada e sem chamar get_absolute_url/get_edit_url do modelo
base. Não exibir links quebrados, itens inventados ou falsa autoria técnica.
Cobrir esse caso sem migrar/reinterpretar dados legados automaticamente.

Não criar forms/endpoints de escrita. `can_edit_event`/`can_delete_event`
recusam tipo 4, inclusive para dono/superusuário no fluxo humano. Proteger
criação/alteração/exclusão e ações genéricas de EventAdmin para tipo 4,
incluindo explicitamente a rota `restore_event` e a ação `restore_selected`.
Uma restauração humana também é alteração proibida do estado de exclusão;
bloquear requisições diretas e lotes mistos sem restaurar resultados protegidos.
Admin próprio, se registrado, é somente leitura. Serviços internos de sync
continuam podendo atualizar o materializado; acesso SQL direto não é uma
interface humana suportada. Não ampliar permissões de outros eventos.

### D8 — Cliente e operação

Cliente HTTP injetável usando biblioteca padrão, GET e `X-API-Key` em header,
TLS validado, sem redirects ou requisições a URLs vindas do payload. Construir
rotas conhecidas sobre base URL validada; cursor vai como parâmetro codificado.
HTTP privado sem TLS só mediante opção operacional explícita para rede
isolada; segredos nunca em CLI, arquivo versionado ou diagnóstico de exceção.

Configuração: `LAB_RESULTS_SYNC_ENABLED` (false), `HGPROXY_BASE_URL`,
`HGPROXY_API_KEY`, `HGPROXY_ALLOW_HTTP` (false),
`LAB_RESULTS_HTTP_TIMEOUT_SECONDS` (10), `LAB_RESULTS_HTTP_ATTEMPTS` (3),
`LAB_RESULTS_MAX_PAGES_PER_PATIENT` (1000). Validar limites positivos;
retry com backoff limitado somente para timeout/conexão/5xx transitório,
nunca 4xx, schema inválido ou `503 cursor_signing_unavailable` (D6).
Detectar loop somente durante continuação, conforme D5; término vazio com
cursor idêntico é sucesso normal. O teto de páginas só interrompe quando
restar continuação, não quando a última página permitida já encerra o recurso.

Comando `sync_lab_results [--dry-run] [--patient UUID]`; padrão percorre todos
os internados. `--patient` restringe diagnóstico, nunca inclui não internado.
Simulação usa o mesmo plano/validações/HTTP e estado efêmero para páginas
sucessivas, mas não cria ator, estado, eventos, revisões, histórico ou caches.
Não é garantia de ingestão futura; origem pode mudar. Desabilitado não acessa
origem nem escreve. Segredo/configuração inválidos ou 401 abortam globalmente.
Erros de paciente preservam seus dados e permitem os demais; terminar não-zero
se houver falhas. Concorrente recusado retorna status `already_running`
sem escrita e exit 0. Sucesso/no-op/desabilitado/dry-run sem falhas: exit 0.

Sumário sanitizado com contagens de selecionados, consultados, criados,
atualizados, ignorados e falhos; motivos estruturados, sem nomes, prontuários,
valores, URLs completas, corpos, chaves ou cursores. Diagnóstico individual
usa UUID local somente em console explicitamente solicitado por `--patient`.
Erro de cadastro é falha, não sucesso vazio. Distinguir nunca coletado,
consulta vazia disponível e falha remota, sem prometer completude.

Cron separado de exemplo, suspenso por padrão, `0 */3 * * *`, execução sem TTY
no container correto e uma única origem habilitada. Runbook inclui env privado,
conectividade, timezone, ensaio sintético, aprovação para primeira escrita,
logs, exit status e desativação. Não instalar cron/alterar rede automaticamente.

### D9 — Browser em banco efêmero, sem alterar o dev compartilhado

O solicitante aprovou prova de browser isolada, não migrações no banco dev
compartilhado. O contrato executável fica em `verification.md`: harness próprio
com Django StaticLiveServerTestCase em PostgreSQL exclusivo do ensaio e Chrome
real via Playwright Core. Não reutilizar jornadas/scaffold/cleanup de
`verify-eqmd`, que não cobrem laboratório nem suas FKs PROTECT.

S1 entrega o harness mínimo e cenário inicial; S3 o amplia para correção e S4
para o comando com transporte sintético. Allowlist inclui arquivos do harness
e dependência Node de teste, sem mudar assets, runtime Python ou skill existente.
Preflight verifica hashes do código realmente servido e isolamento do banco;
qualquer impossibilidade é bloqueio explícito, não autorização para migrar dev.

## Risks / Trade-offs

- Identificação natural remota pode confundir itens de mesmo nome/instante:
  confiar no contrato estável do hgproxy, nunca deduplicar pelo valor.
- Normalização mais forte que a unicidade local: preflight D3 evita associação
  ambígua, sem modificar os números.
- Correções antigas fora da janela e resultados após saída do censo podem
  faltar: usuário mantém acesso ao hospital; não bloquear dados existentes nem
  apresentar importação como prova de cobertura integral.
- Latência soma coleta remota (padrão 4h) e cron local (3h), mais fila/falhas:
  documentar, não prometer SLA de 3h.
- Retenção de revisões cresce: índices nas chaves/relacionamentos; sem expurgo
  automático de dados clínicos neste escopo.
- Bootstrap/enriquecimento podem exceder orçamento: falhar sem commit parcial
  daquela unidade e permitir ajuste operacional explícito; nunca truncar.

## Migration Plan

1. Criar migrações de schema aditivas no novo app e validar em PostgreSQL de
   testes. Sem backfill de pacientes/resultados e sem usuário por data migration.
2. Aprovação separada para aplicar migrações em ambientes persistentes.
3. Provar UI em banco efêmero conforme `verification.md`, sem migrar o dev
   compartilhado; implantação posterior mantém sync desligada até seu aceite.
4. Configurar acesso/segredo privados, executar dry-run autorizado e conferir
   seleção/contagens sem dados clínicos em evidência.
5. Aprovar primeira execução com escrita e só então habilitar cron único.
6. Rollback: suspender cron, desligar sync e reverter apenas código compatível
   com schema aditivo, preservando eventos/revisões/checkpoints e usuário.
   Não fazer reverse migration com exclusão nem apagar resultados. Antes de
   voltar a versão sem a subclasse, avaliar renderização de eventos tipo 4;
   preferir manter versão leitora e desabilitar apenas a ingestão.

## Deferrable operational inputs

URL privada, rede aprovada, API key, volume real, timezone do host cron e
cadência efetiva do hgproxy serão fornecidos pelo operador antes da ativação.
Não mudam política de seleção, modelo de autoria ou contrato de sincronização.
