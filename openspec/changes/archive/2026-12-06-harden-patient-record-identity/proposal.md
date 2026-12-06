# Proposal: Harden patient record identity

## Why

Cadastro, banco e sincronização usam comparações diferentes de prontuário:
a barra diferencia números no cadastro, mas não no sync. Além disso, o histórico
não distingue uma mudança legítima do hospital de uma atribuição errada, que
continua bloqueando o verdadeiro titular mesmo após a troca.

O owner confirmou que números hospitalares são numéricos, zeros à esquerda não
distinguem identidade e correções de atribuição devem ser exclusivas dele no
admin. Testes manuais encontraram um paciente pelo número antigo e atual, mas
outro somente pelo atual: preservar histórico legítimo, sem presumir que toda
busca antiga funciona. A coleta laboratorial ainda não foi ativada; houve apenas
dry-run. Não há saneamento de resultados importados autorizado nesta change.

## What Changes

- Classificar novas atribuições e trocas em campo de escolha único: inicial,
  regularização de temporário, atualização hospitalar ou correção de erro.
  Linhas legadas permanecem com classificação desconhecida, sem inferência.
- Permitir ao superusuário invalidar uma atribuição errada no Django admin,
  inclusive histórica, preservando número, paciente, responsável, data e motivo.
  Correção do atual exige substituição atômica. Não apagar linhas.
- Unificar identidade local: separadores legados e zeros à esquerda não
  diferenciam números hospitalares; somente atribuições não invalidadas
  reservam a identidade, incluindo histórico e pacientes soft-deletados.
- **BREAKING**: novos números hospitalares digitados aceitam somente dígitos
  ASCII, sem barra ou letras nem sequências só de zeros, com ajuda explícita
  em pt-BR e validação servidor; prefixo TMP mantém sua mensagem específica.
  Valores legados permanecem armazenados e consultáveis sem reescrita.
- Manter `TMP-` e `DUP-` como identificadores internos controlados;
  não tornar temporários numéricos nem consultá-los no hgproxy.
- Adicionar `audit_patient_record_numbers`, estritamente somente-leitura,
  para colisões retroativas, formatos inesperados e inconsistências de atual.
- Adaptar sync e revalidação para ignorar atribuições explicitamente
  invalidadas, nunca todo o histórico ou todo paciente excluído.
- Evoluir a unicidade PostgreSQL com preflight e rollout em duas etapas;
  nenhuma migração escolhe titulares ou corrige números automaticamente.

## Capabilities

### New Capabilities

Nenhuma; a auditoria e a retificação pertencem à identidade do paciente existente.

### Modified Capabilities

- `patients`: identidade canônica, novas entradas numéricas, classificação,
  invalidação administrativa auditada, auditoria retroativa e unicidade.
- `laboratory-synchronization`: colisões por atribuições válidas e revalidação,
  preservando contrato remoto, fronteira de internação e dry-run não mutante.

## Impact

- `apps/patients/`: serviços de identidade, models/migrations, forms/views,
  admin, histórico exibido, buscas e comandos de consolidação compatíveis.
- `apps/labresults/`: seleção local, colisões e testes de revalidação.
- PostgreSQL: metadados novos e unicidade parcial sobre identidade efetiva.
- Sem nova dependência, mudança no hgproxy, cron, env, deploy ou produção agora.
- Decisão proposta: [ADR-0007](../../../../docs/adr/ADR-0007-audited-patient-record-identity-corrections.md).

## Non-Goals

- Remover barras, zeros ou outros caracteres dos números já armazenados.
- Apagar/fundir pacientes ou ignorar soft delete como resolução de identidade.
- Consultar todos os aliases históricos para baixar exames.
- Ativar coleta, executar saneamento em produção ou instalar cron.
- Migrar exames entre pacientes, alterar suas revisões ou limpar checkpoints.
- Reescrever importadores legados ou conceder correção a staff não superusuário.

## Risk Assessment

**CRÍTICO / HIGH-ARCH**: autorização administrativa, persistência/migrações,
identidade usada em integração clínica, privacidade/auditoria, múltiplas
superfícies e rollback de decisões de dados. Exige ADR, TDD PostgreSQL,
revisão independente, teste de concorrência e gates operacionais do owner.
