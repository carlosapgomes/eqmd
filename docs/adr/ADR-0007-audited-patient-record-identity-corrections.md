# ADR-0007: Identidade de prontuário e correção auditada de atribuições

## Status

Proposed — vinculada à change `harden-patient-record-identity`.
Não representa implantação nem autorização de saneamento em produção.

## Contexto

A reserva atual compara caixa/espaços; o sync remove separadores. Uma atribuição
errada permanece reservada mesmo após trocar o número, pois não se distingue de
renumeração legítima. O owner confirmou números hospitalares numéricos, zeros
não significativos e correção exclusivamente dele no admin. Testes manuais
mostraram que número antigo pode continuar identificando a mesma pessoa.

Ver [proposal][proposal] e [design][design]. A ADR-0003 continua vigente:
cadastros duplicados não serão fundidos nem apagados. Esta decisão propõe
evoluir a reserva da ADR-0002 apenas para excluir alegações explicitamente
invalidadas e unificar a identidade comparada.

## Decisão

- Classificar transições com enum, separadamente da invalidação da atribuição.
- Preservar número original; invalidar erro com ator, instante e justificativa.
- Somente superusuário ativo no admin pode corrigir; trocar o atual exige
  substituição atômica, inclusive destino interno gerado para duplicado retido.
- Reservar toda atribuição não invalidada, histórica ou de paciente excluído.
- Comparar números hospitalares ignorando separadores legados e zeros iniciais;
  internos permanecem em namespace distinto.
- Aceitar somente dígitos ASCII, contendo ao menos um não zero, nas novas
  entradas hospitalares manuais; preservar temporários/duplicados controlados
  e a mensagem específica do prefixo TMP antes do erro numérico genérico.
- Auditar legado em comando somente-leitura; nenhuma escolha automática.
- Evoluir unicidade PostgreSQL por etapas, sem reescrever barras do legado.
  Primeira release S1–S3 sem S4; nova integração S4 somente após saneamento
  aprovado pelo owner. No eon seguir o upgrade.sh vigente, não rootless legado.
- Bloquear criação genérica/reativação histórica no admin e edição comum de
  linha invalidada. Preservar decisões com guarda contra rollback destrutivo.
- Preservar formato numérico remoto e checkpoints; não ativar ingestão/cron.

### Esclarecimento de implementação (S4)

- `patients.0007` instala os metadados/checks de invalidação e a reserva
  parcial textual; `patients.0008` substitui essa reserva pela expressão
  canônica compartilhada, mantendo o nome conhecido da constraint e a
  condição `invalidated_at IS NULL`. A expressão protege ORM direto,
  bulk e SQL de variantes com zeros iniciais ou separadores legados.
- A migração final adquire `ACCESS EXCLUSIVE` em `patients_patient` e
  depois em `patients_patientrecordnumber`, antes do preflight agregado,
  com timeout finito; preflight e troca de índice são atômicos e um
  timeout/deadlock/conflito aborta sem schema parcial. Escritores devem
  ser drenados antes da janela; a ingestão e o cron permanecem off.
- A release `0.13.1` implantada é a etapa intermediária S1-S3. S4 é uma
  segunda release tagueada, após saneamento e autorização explícita do
  owner, com backup e migrate gated no `deploy/eon/upgrade.sh` vigente.
- Rollback compatível restaura a reserva parcial textual; a guarda
  reversa S3 impede remover invalidações já gravadas. Nenhuma decisão é
  revalidada ou apagada e a reserva incondicional antiga não retorna.
- Este esclarecimento registra a implementação; o status Proposed, a
  política e qualquer autorização de saneamento ou implantação não mudam.

## Alternativas Consideradas

1. **Ignorar histórico e pacientes excluídos no sync**:
   simplifica desbloqueio, mas descarta alegações legítimas sem decisão clínica.
   Rejeitada.
2. **Apagar linhas ou sobrescrever número incorreto no admin**:
   barato, mas perde a trilha da alegação original. Rejeitada.
3. **Duas flags booleanas de motivo**:
   combinações inconsistentes e não resolvem invalidação de uma linha histórica.
   Preferido enum mais metadados de validade.
4. **Normalizar todos os números armazenados agora**:
   melhora apresentação, mas introduz saneamento e conflitos desnecessários.
   Adiada explicitamente pelo owner.
5. **Tornar temporários numéricos**:
   reduz separação visual e pode sobrepor o namespace hospitalar. Rejeitada.

## Consequências

### Positivas

- Formatação deixa de criar identidades locais diferentes.
- Erro pode ser retificado sem destruir evidência ou liberar histórico legítimo.
- Owner pode agir pelo admin sem shell ou merge clínico.
- Auditoria permite ensaiar rollout antes da primeira coleta com escrita.

### Negativas/Trade-offs

- Novo estado de validade e autorização precisam de proteção em todas as portas.
- Constraint ampliada pode revelar conflitos antes invisíveis.
- Rollout em duas etapas e rollback compatível demandam coordenação do owner.

### Riscos e Mitigações

- Corrigir pessoa errada: confirmação individual, justificativa e auditoria.
- SQL/Python divergentes: testes de paridade e concorrência PostgreSQL.
- Perder formato histórico: armazenamento original não é normalizado.
- Reverter decisões silenciosamente: rollback preserva invalidações; nenhuma
  revalidação automática ou exclusão de metadados.
- Expor PHI: agregados por padrão, detalhes explícitos apenas em console privado.

[proposal]: ../../openspec/changes/archive/2026-12-06-harden-patient-record-identity/proposal.md
[design]: ../../openspec/changes/archive/2026-12-06-harden-patient-record-identity/design.md
