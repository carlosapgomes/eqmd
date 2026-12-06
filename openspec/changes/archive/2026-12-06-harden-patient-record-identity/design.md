# Design: Harden patient record identity

## Context

Ver [proposal.md](proposal.md). Base atual:

- `patient_identity.py`: reserva `Lower(Trim(record_number))` por linha,
  sem remover barra; a migration `patients.0003` impõe essa mesma chave.
- `selection.py`: remove separadores, preserva zeros no transporte e conta
  donos distintos no histórico e no cache atual, inclusive soft-deletados.
- `update_current_record_number()`: troca atômica, mas motivo é texto livre.
- Admin bloqueia edição do número e exclusão; paciente e estado da atribuição
  ainda precisam de proteção contra bypass da nova operação.
- Consolidação excepcional já usa `::voided::`; não confundir marcadores
  anulados com números hospitalares. `TMP-` e `DUP-` também são internos.
- `RecordNumberChangeEvent` referencia a atribuição e copia campos de domínio.
  Invalidar não deve apagar ou reescrever eventos clínicos antigos.

Decisão arquitetural: [ADR-0007](../../../../docs/adr/ADR-0007-audited-patient-record-identity-corrections.md).

## Goals / Non-Goals

Entregar correção explícita de identidade sem tornar formatação uma troca
clínica. Preservar valores armazenados, APIs de resultados, exclusões lógicas,
fronteira temporal, autoria e histórico de eventos. Non-goals completos no
proposal. Esta preparação não executa implementação nem migrações.

## Decisions

### D1. Duas dimensões: classificação da transição e validade da atribuição

Adicionar a `PatientRecordNumber`:

- `change_kind`: escolha única `legacy_unknown`, `initial`,
  `temporary_regularization`, `hospital_update`, `error_correction`.
- `invalidated_at`, `invalidated_by`, `invalidation_reason`: uma decisão
  de invalidação, coerente e imutável pelas telas ordinárias.

A classificação pertence à linha criada pela transição; a invalidação pertence
à linha cuja alegação de titularidade estava errada. Uma não substitui a outra.
Migração marca linhas existentes `legacy_unknown`; não interpreta justificativas,
datas ou números antigos para deduzir a causa. Novas criações recebem `initial`.
Regularização é derivada da origem `TMP-`; troca ordinária de número hospitalar
recebe `hospital_update`. Correção exige escolha explícita e justificativa.

Não criar duas flags booleanas nem registrar erro na linha errada. Não permitir
editar `change_kind` depois para transformar retroativamente uma troca em erro.
Não adicionar mecanismo de desfazer invalidação nesta change; reversões de
decisões clínicas exigem novo procedimento aprovado.

### D2. Identidade local compartilhada, sem reformatar o armazenamento

Novo pacote coeso `apps/patients/services/record_identity/` para parsing,
expressões SQL, auditoria, transições e correção. Arquivos legados grandes
delegam; não recebem outra camada de regras inline. Cada novo módulo respeita
os limites de `docs/workflows/coding-standards.md`.

Contrato de parsing legado:

1. Para reconhecimento de prefixos e chave interna, remover somente whitespace
   externo do conjunto explícito `" \t\r\n\u00a0"`: Python usa `strip` com esse
   argumento e PostgreSQL usa `BTRIM` com os mesmos cinco caracteres, não
   `str.strip()` irrestrito nem `TRIM()` de um argumento. Reconhecer `TMP-`,
   `DUP-` e a presença de `::voided::` sem distinção de caixa, antes de extrair
   qualquer dígito. Não alterar o valor bruto armazenado.
2. Para número hospitalar legado, partir do valor bruto e remover apenas os
   separadores já aceitos pelo sync, sem ampliar aceitação de CR/LF numérico:
   espaço, ponto, hífen, barra, tab e NBSP; exigir 1..50 dígitos ASCII.
3. `remote_record` conserva esses dígitos e seus zeros, como o cliente atual.
4. `identity_key` hospitalar usa prefixo de namespace e os dígitos sem zeros
   iniciais, com fallback textual `0` para uma sequência só de zeros.
5. Identificadores internos ou legados não numéricos mantêm reserva por outro
   namespace mais lowercase do valor aparado pelo conjunto do item 1. Usar a
   mesma semântica no SQL; nunca extrair dígitos de letras ou marcadores para
   produzir número remoto. Formato legado desconhecido é auditado.

Exemplo local: `0012345/6` e `123456` reservam `hospital:123456`.
O formato só de zeros é preservado pelo parser como caso legado auditável,
com chave `hospital:0`, mas constitui achado acionável e é proibido nas novas
entradas manuais (D4), por decisão explícita do owner após a revisão.
Não reescrever nem invalidar o legado automaticamente; não inventar cálculo de
dígito verificador nem tamanho hospitalar fixo.

A mesma função semântica alimenta busca de conflitos, discovery, auditoria,
seleção e expressão funcional PostgreSQL. Testar paridade Python/SQL com uma
matriz de números, separadores, zeros, internos e marcadores, incluindo tab,
CR, LF e NBSP externos em internos/legados desconhecidos, CR/LF numérico inválido
e marcadores com caixa mista. Versão serializada da expressão fica nas novas
migrations; nunca editar `0003` já aplicada.

**Identidade não é transporte**: esta change não muda o valor numérico enviado
ao hgproxy nem a comparação de `record` na resposta. Não remove zeros de
`SelectedPatientContext.normalized_record`, estados ou cursores existentes.
Futuro ajuste do formato remoto exige prova do contrato upstream e outra
decisão; não introduzir tentativa por vários aliases nem retry por zeros.

### D3. Reserva de atribuições válidas

Uma linha invalidada não reserva identidade. Toda outra linha histórica
legítima ou desconhecida continua reservando, mesmo de paciente excluído.
Marcadores de anulação antigos são internos não consultáveis; não reconstruir
seu número original como alegação válida.

Reserva global segue por linha, inclusive repetição no mesmo paciente:
não reativar histórico legítimo criando outra linha. Para o sync, a colisão
continua significando mais de um UUID de paciente para a identidade hospitalar.
A auditoria distingue duplicação de linhas do mesmo paciente de colisão entre
pacientes; ambas bloqueiam unicidade final se estiverem não invalidadas.

Incluir caches atuais não vazios na auditoria e detecção conservadora: cache
sem atribuição correspondente ou divergente nunca libera identidade por engano.
A solução de um cache inconsistente é decisão/saneamento separado, não um
`update()` escondido no comando de auditoria. Após correção administrativa,
atribuição atual e cache devem concordar, incluindo pacientes soft-deletados.
O sync nunca deve cair de uma linha invalidada para um cache antigo.

### D4. Novas entradas hospitalares: somente dígitos

Após aparar somente whitespace externo do conjunto D2, aceitar somente
`[0-9]{3,50}` contendo ao menos um dígito de `1` a `9`. Rejeitar `000`, `0000`
e qualquer sequência só de zeros; `000123` continua válido. A mensagem explica
que o prontuário não pode conter apenas zeros. Preservar limites dos campos
humanos; não exigir tamanho fixo nem converter para inteiro. Rejeitar barra,
separadores internos, letras, notação científica e dígitos Unicode não ASCII;
não limpar entrada inválida em silêncio.

Preservar a precedência da mensagem específica de prefixo reservado `TMP-`:
executar `validate_permanent_record_number` antes da rejeição genérica de
formato numérico, em todas as portas manuais. O validador-base de legado e
consolidação continua rejeitando placeholders sem letra/dígito; o delta da spec
explicita que isso não autoriza letras nas novas entradas hospitalares.

Ajuda em cadastro, troca normal, troca rápida, regularização e substituição admin:

> Informe somente os números do prontuário, incluindo o último dígito.
> Não use a barra exibida pelo sistema do hospital.
> Ex.: 1234567/8 → 12345678.

Usar input texto com `inputmode="numeric"` e ajuda acessível; não `type=number`.
Validar também em serviço de troca e admin, não apenas JavaScript. A view de
troca rápida e a regularização devem mostrar as mensagens reais de validação,
inclusive orientação sobre barra, e não apenas “Dados inválidos”. Edição de
metadados de linha não invalidada sem mudar o número legado não deve exigir
recadastrá-lo. Distinguir criação/edição por `instance._state.adding`, nunca
pela presença de PK, pois UUID já existe em instância nova.

`TMP-` continua gerado pelo servidor. `DUP-` mantém uso em procedimento
interno confiável, nunca por número hospitalar digitado. Adaptar a porta
confiável de consolidação para não passar pelo validador manual como bypass
genérico. Importadores históricos permanecem fora do refactor; a constraint
final protege reserva canônica, não inventa migração de seus dados brutos.

O lookup exato deve reconhecer equivalência numérica com barra/zeros, sem
mutar dados nem resolver ambiguidade escolhendo a primeira linha. Manter a URL
nomeada atual e aceitar barra no argumento de caminho; testar URL resolvida,
não apenas chamada direta à view. Resposta sem titular válido mantém HTTP 200
com `found=false`; múltiplos pacientes válidos retornam HTTP 409 com
`found=false` e `error=record_collision`, sem lista de pacientes. Respostas
positivas mantêm o shape atual e a indicação de histórico quando aplicável.
Duas linhas equivalentes do mesmo UUID representam um só titular: HTTP 200,
priorizando a atual; repetição de linhas ainda bloqueia a constraint final.
Consulta por marcador `::voided::`, em qualquer caixa, retorna `found=false`.
Atribuição invalidada não é alias exato; continua visível no histórico/admin.
Busca parcial textual geral não é reimplementada nesta change.

### D5. Correção exclusiva no admin

Autorização: usuário ativo, autenticado e `is_superuser`, tanto no endpoint
admin quanto no serviço mutante. `is_staff` e permissões model comuns não
bastam. Representa o owner sem hardcode de username. Não criar rota clínica
comum, action de exclusão nem correção em massa automática.

Duas operações explícitas com confirmação, CSRF e motivo obrigatório:

- Invalidar uma atribuição histórica errada, sem alterar o atual.
- Corrigir atribuição atual, criando substituta e invalidando a antiga na
  mesma transação. Número substituto hospitalar obedece D4. Para cadastro
  duplicado retido, permitir destino interno `DUP-` gerado pelo servidor
  mediante decisão explícita, preservando o cadastro e todo conteúdo clínico.

Correção histórica não exige criar outra atribuição atual. Não invalidar
automaticamente todas as linhas equivalentes: mostrar outras alegações
remanescentes para decisão individual do owner. Um duplicado pode exigir
corrigir o atual e invalidar outras linhas históricas dele.

Bloquear paciente e atribuições afetadas em ordem estável; revalidar estado
no POST de confirmação. Repetição de invalidação não sobrescreve sua primeira
autoria/data/motivo. Conflito no destino ou falha de auditoria reverte tudo.
Não deixar atual invalidado nem dois atuais; escrever o cache por acesso que
inclua soft-deletados, pois o manager padrão não os atualiza.

No runtime Django verificado, `Patient._base_manager` é `Manager` sem filtro;
`_default_manager` é `SoftDeleteManager`. Não presumir erro de FK nem alterar
managers globais por esse motivo. O defeito comprovado é o signal de cache
usar `Patient.objects`: ele deve atualizar por `patient_id` usando
`Patient.all_objects`. Testar GET/POST admin, FK após `refresh_from_db()`,
`str(assignment)`, evento e cache para soft-deletado sem depender apenas de
uma relação previamente carregada. `select_related("patient")` no queryset
admin/serviço é apropriado, mas não substitui a correção do signal.

Desabilitar a criação genérica de `PatientRecordNumberAdmin` para todos os
usuários (`has_add_permission=False`). Criação de atribuições usa somente as
portas gerenciadas; a substituição da operação customizada continua disponível.
Na edição genérica, congelar `patient`, `record_number`, `is_current`,
`previous_record_number`, `change_kind`, `created_by`, `updated_by`, timestamps
e campos de invalidação. Testar POST direto mesmo com add/change permission.
O signal `validate_record_number_change` não pode reativar linha histórica
persistida ou invalidada, nem desativar o atual real como efeito colateral de
uma tentativa de reativação. Testar também instância antiga com estado obsoleto.

Depois de invalidada, a linha é somente-leitura também para motivo original e
data de vigência. Bloquear GET/POST da edição ordinária com HTTP 403 e retirar
o link editar do card; não depender apenas do template. A edição genérica do
admin não pode modificar a linha invalidada, nem mesmo como superusuário.
Operações ordinárias não aceitam `error_correction` injetado no POST. A gravação
de invalidação e seu `LogEntry` admin pertencem à mesma transação; ator e horário
são do servidor. Não substituir `change_reason` original pela justificativa.

Histórico do paciente e card de troca mostram classificação e badge
“Atribuição invalidada por erro”, preservando conteúdo/evento original.
Não criar novo tipo de evento clínico nem contornar janela de edição de eventos.

### D6. Comando retroativo estritamente somente-leitura

`audit_patient_record_numbers` compara o banco com D2/D3 e apresenta:

- grupos canônicos e linhas envolvidas, com distinção de pacientes;
- formatos legados inesperados, sequências só de zeros como achado acionável
  e separadores existentes como inventário informativo, sem confundi-los;
- caches divergentes, atuais múltiplos/ausentes quando cache não vazio,
  ou atual invalidado;
- contagens separadas de `TMP-`, `DUP-`, anulados e invalidados.

Barra legada sozinha não é erro nem gate para remoção: é inventário informativo.
Formatos inesperados e só-zeros são acionáveis apenas em claims não invalidadas;
em linhas já invalidadas, são inventário histórico, sem reabrir a decisão nem
impedir audit limpo por seu valor bruto preservado. Por padrão, somente
agregados, sem nomes, UUIDs, números, CPF/CNS. Detalhes
somente com `--show-records`; nomes somente com `--show-patients`, opção privada
que implica detalhes. Não produzir arquivos automaticamente nem logs com PHI.

Executar snapshot consistente de leitura, sem HTTP, criação de usuários,
estados, eventos, auditorias, caches ou locks de aplicação. Exit 0 sem achados
acionáveis; exit 1 com colisões, formatos inesperados ou inconsistências;
falha operacional é erro de comando distinto. Não oferecer `--execute` nem
esqueleto com decisões automáticas. Comando funciona no primeiro slice sem
novas colunas, e é ampliado quando metadados passam a existir.

### D7. Banco e ativação em duas etapas

Manter `unique_current_record_per_patient`. Na etapa administrativa:

- adicionar metadados D1 e checks de coerência da invalidação;
- exigir que linha invalidada não seja atual e que os três campos da decisão
  estejam todos preenchidos ou todos ausentes; motivo deve ser não vazio após
  aparar whitespace D2, também no check SQL, não somente no formulário;
- substituir a unicidade antiga por equivalente `Lower(Trim(record_number))`
  condicionada a `invalidated_at IS NULL`, de forma atômica. Isso permite
  liberar o número exato sem reescrever a linha antiga.

Na etapa final, substituir essa reserva textual pela constraint funcional
única da `identity_key` D2, também condicionada à não invalidação. Ela protege
ORM direto/bulk e concorrência, inclusive variantes com barra e zeros.
Parser SQL é expressão imutável; não usar campo canônico editável que ORM direto
possa deixar desatualizado. Manter o mesmo nome conhecido de constraint ou
adaptar explicitamente a tradução de violações nas portas gerenciadas.

Preflight somente-leitura imediatamente antes da criação, na mesma transação
atômica que a troca de índice. Antes de qualquer consulta de preflight, adquirir
`ACCESS EXCLUSIVE` em `patients_patient` e `patients_patientrecordnumber`,
nessa ordem fixa, com timeout finito: bloquear também a tabela de cache evita
escritas que não toquem atribuições. Não começar com `SHARE` nas atribuições
para depois promover o lock durante DDL. Manter os locks até commit/rollback.
Preparar janela de manutenção e drenar escritores antes da migration; caso um
escritor externo use ordem incompatível e haja timeout/deadlock, abortar toda
a migration sem alterações parciais, nunca prosseguir sem lock nem fazer retry
cego. Testar concorrência e falha segura, sem prometer ausência universal de
deadlock em SQL arbitrário fora da ordem gerenciada.

Abort agregado em colisões de linhas não invalidadas ou cache incompatível com
a atribuição atual. Não exigir remover barras legadas; não escolher titular
nem corrigir dados. Na migration S3, a última operação forward deve instalar
uma guarda reversa, executada primeiro no rollback: recusar reversão se houver
qualquer `invalidated_at` preenchido, antes de remover campos ou constraints.
Testar a guarda com estado histórico da migration e preservação integral dos
dados; reverter dados clínicos não é função dessa migration.

S1 é auditoria; S2 introduz trocas classificadas/validação; S3 permite corrigir
e integra o sync. **Uma versão operacional até S3 deve estar disponível ao
owner antes da ativação S4 se houver conflitos legados.** Até S4 o banco ainda
não fecha corrida entre variantes canônicas: manter ingestão desligada,
restringir alterações de identidade durante saneamento e não declarar rollout
concluído. A versão S4 só segue após audit e decisões do owner.

No eon o script vigente é `deploy/eon/upgrade.sh`, conforme seu runbook, com
backup e migration gated. `upgrade-rootless.sh` e o documento de release que
aponta a ele são legado para essa implantação. Não alterar scripts de deploy
nesta change nem depender de pular a migration final no gate para sanear.
Publicar primeiro uma tag `v*` da revisão S1–S3 pertencente a `main`, sem a
migration S4. S4 permanece fora de `main` e da imagem intermediária até o owner
confirmar release S3 implantada, saneamento e auditoria sem achados acionáveis.
Só então autorizar S4 e publicar a segunda release com seu gate de migration;
não deixar os quatro slices entrarem no mesmo primeiro deploy.

Não usar `--fake`, remover constraint fora de migration ou executar migrations
destrutivas para vencer preflight. Nomes de novas migrations partem do head
real no início de cada slice, sem editar migrations históricas.

### D8. Integração de sync e contrato preservado

Reutilizar D2/D3 na seleção e em `validate_patient_context()`, portanto na
revalidação imediatamente antes de commit. Resolver a atribuição atual válida
explicitamente: não usar fallback de `get_current_record_number()` para cache
quando falta linha atual com cache preenchido, a linha é invalidada ou diverge
do cache. Reportar contexto inválido e não consultar a API. Testar esses casos
e invalidação/troca durante HTTP: contexto inválido impede commit, sem avançar
checkpoint.

Consultar apenas o atual válido; não percorrer aliases históricos. Preservar
metadados remotos, admissão local, release estritamente posterior, bootstrap,
revisões e idempotência. Não resetar estado por invalidação histórica alheia
que não altera o contexto válido selecionado.

## Risks / Trade-offs

- Decisão clínica errada do owner → confirmação individual e trilha preservada.
- Novas equivalências revelam legado → auditoria antes de constraint e gates.
- Rollout em duas etapas custa coordenação → versões/gates explícitos, sem
  deploy automático do head final sobre legado sujo.
- Temporário/duplicado parece número remoto após limpeza → classificar prefixos
  e marcadores antes de remover separadores.
- Histórico só tem texto livre → `legacy_unknown`, nenhuma inferência em massa.
- Novo validador quebra fixtures legadas → usar fixtures de import confiável
  para legado; novos fluxos humanos devem usar dígitos, sem enfraquecer testes.
- Expressões SQL/Python divergem → matriz de paridade e concorrência PostgreSQL.
- Audit tem dados sensíveis sob flags → saída privada e sem persistência default.

## Migration Plan and Rollback

1. Implementação TDD de um slice por vez; aprovação separada para aplicar
   migrations em banco persistente. Test runner pode usar migrations em testes.
2. Em cópia restaurada, ensaiar S1; owner revisa achados fora do repositório.
3. Integrar e publicar S1–S3 em uma primeira release tagueada da `main`, sem S4.
   No eon, seguir `deploy/eon/upgrade-runbook.md` e `deploy/eon/upgrade.sh`, com
   backup e aprovação de migrations aditivas/reserva parcial; ingestão e cron
   seguem off. Nenhum agente integra S4 antes de autorização após saneamento.
4. Owner corrige apenas atribuições comprovadamente erradas no admin; repete
   auditoria. Cache órfão/formato desconhecido exige decisão, não correção pelo
   auditor. Se necessário, interromper rollout e planejar saneamento separado.
5. Com identidades estáveis, auditoria sem achados acionáveis e aprovação do
   owner, autorizar integração S4 em `main` e segunda release. Migration
   revalida sob os locks D7 e instala unicidade sem reescrever números.
6. Rodar novo dry-run autorizado; primeira escrita e cron são decisões futuras,
   não ações do implementador.

Rollback preferido: código compatível com schema/metadados novos, ingestão
desligada, preservar invalidações e auditorias. Voltar à unicidade textual
parcial é possível com preflight; a guarda reversa S3 impede perda de decisões
já gravadas. Reintroduzir reserva incondicional antiga pode falhar se um número
já foi legitimamente reassociado. Não apagar metadados,
revalidar atribuições automaticamente nem restaurar backup clínico sem decisão
explícita do owner. Se exames com escrita forem encontrados no ensaio, parar:
esta change não autoriza reconciliação de resultados.
