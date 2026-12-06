# Resposta à revisão independente do plano

## Status

Planejamento revisado após parecer `CHANGES_REQUESTED` de 2026-12-01.
Sem implementação, deploy, migrations executadas ou decisões sobre pacientes.
A revisão original é preservada; esta resposta não equivale a aprovação pelo
reviewer nem marca tasks como concluídas.

## Decisão adicional do owner

Rejeitar novas entradas manuais de prontuário compostas somente por zeros.
Aceitar zeros iniciais quando existir ao menos um dígito de 1 a 9.
Parser conserva números legados só de zeros para auditoria; não reescrevê-los
nem invalidá-los automaticamente. Achados em claims já invalidadas são
inventário, não novo bloqueio por formatação preservada.

## Tratamento dos achados

### F1 — Admin genérico e reativação

Aceito. D5, delta patients e S2/S3 fecham add genérico para todos os usuários,
listam campos protegidos e exigem que edição/POST/signal não reativem linha
histórica ou desativem o atual real como efeito colateral. Campos de autoria
são definidos pelo servidor, não pelo POST. Operações customizadas continuam
nas portas gerenciadas com autorização específica.

### F2 — Soft delete

Parcialmente aceito; premissa de `_base_manager` corrigida.

Introspecção somente-leitura no container dev confirmou:

- `type(Patient._base_manager).__name__ == "Manager"`;
- `Patient._meta.base_manager_name is None`;
- queryset do base manager não contém filtro de soft delete;
- `type(Patient._default_manager).__name__ == "SoftDeleteManager"`.

Não houve consulta de linhas clínicas nem escrita nessa verificação.
Logo, não é correto concluir que todo acesso FK ao paciente excluído falha
pelo base manager. Não alterar managers globais por essa premissa.

A falha comprovada permanece: o signal de cache usa `Patient.objects`, que
exclui soft-deletados. D5/S3 exigem `patient_id` com `Patient.all_objects` e
testes admin GET/POST, FK recarregada, str, evento e cache, sem depender de
relações pré-carregadas. select_related não é tratado como correção do manager.

### F3 — Specs, mensagem TMP e sequências só de zeros

Aceito, incluindo a decisão explícita do owner acima. Delta modifica o
requisito canônico de placeholders para distinguir validação-base confiável
da entrada hospitalar manual. D4/S2 exigem mensagem reservada TMP antes do
erro genérico, rejeitam só-zeros e preservam `000123` como válido.

### F4 — Whitespace e caixa

Aceito. D2 fixa exatamente espaço ASCII, tab, CR, LF e NBSP para trim externo
de prefixos/chave interna, com strip explícito/BTRIM de dois argumentos.
TMP, DUP e marcador voided são reconhecidos sem distinção de caixa.
Parsing numérico legado mantém seus separadores atuais, sem tornar CR/LF
um novo separador de número remoto. S1 exige matriz de paridade correspondente.

### F5 — Lock e rollback

Aceito quanto ao objetivo; estratégia de lock ajustada.

D7/S4 exigem ACCESS EXCLUSIVE prévio em patient e depois atribuições, na
mesma transação do preflight/DDL, com timeout finito e janela para drenar
escritores. Não promover SHARE durante DDL nem deixar cache fora do lock.
SQL arbitrário em ordem incompatível pode causar aborto por deadlock:
testar falha integral segura, não prometer que locks eliminem todo deadlock.

S3 adiciona guarda reversa como última operação forward, de modo que execute
antes de qualquer remoção backward e recuse perder decisões já gravadas.
Rollback de código compatível com schema preservado continua sendo o preferido.

### F6 — Mensagens, edição invalidada e UUID

Aceito. D4/S2 exigem erros específicos na troca rápida/regularização e uso de
`_state.adding`. D5/S3 bloqueiam edição ordinária GET/POST de linha invalidada
com HTTP 403 e retiram o link editar; admin mantém a linha read-only, inclusive
para motivo e vigência, sem ocultar seu valor original.

### F7 — Release intermediária

Aceito quanto à separação das revisões; referência operacional corrigida.

O eon usa `deploy/eon/upgrade.sh` e `deploy/eon/upgrade-runbook.md`, com backup
e migrate gated. O script rootless citado no parecer é legado dessa produção;
não alterar scripts nem basear o rollout atual nele.

D7, Migration Plan, tasks e S3/S4 exigem primeira release da main contendo
S1–S3 sem S4. S4 permanece fora de main até implantação, saneamento/auditoria e
autorização do owner. Não usar o gate para pular uma migration S4 já embarcada
na primeira imagem. Nenhuma dessas operações está autorizada ao implementador.

### F8 — Robustez e escopo

Incorporado. Check SQL recusa motivo vazio após whitespace definido; seleção
não usa cache como fallback sem linha atual válida/coerente; lookup distingue
um titular com várias linhas de múltiplos titulares e rejeita marcadores
voided como aliases. Manutenção da consolidação continua mínima, sem criar
nova superfície interativa paralela ao admin.

## Próxima revisão

Revisar os artefatos atualizados, não somente esta resposta. Confirmar se
D2/D4/D5/D7/D8 e os quatro slices eliminam os bloqueios, incluindo limites da
etapa intermediária. Código futuro ainda deve provar os requisitos em TDD e
PostgreSQL; nenhuma garantia de runtime foi declarada implementada.
