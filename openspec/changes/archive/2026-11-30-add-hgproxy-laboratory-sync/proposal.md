# Proposal: add-hgproxy-laboratory-sync

## Why

A equipe precisa consultar resultados laboratoriais dos pacientes internados
sem transcrevê-los manualmente. O hgproxy já publica resultados e revisões por
prontuário; falta um consumidor confiável e um evento laboratorial no EquipeMed.

## What Changes

- Criar o evento especializado de resultado, reutilizando o tipo existente 4.
- Agrupar os itens por paciente e instante exato de liberação, com card,
  detalhe, histórico de correções e botão para copiar o conteúdo completo.
- Atribuir importações à identidade técnica `Sistema — Laboratório`, sem
  login, profissão clínica ou privilégios administrativos.
- Selecionar exclusivamente pacientes ativos com status `Internado` no
  EquipeMed, independentemente do censo e do episódio interno do hgproxy.
- Na primeira carga de cada contexto de internação/prontuário, importar somente
  a liberação mais recente estritamente posterior à admissão no EquipeMed.
  Snapshot vazio ainda coberto somente até a admissão mantém a carga pendente.
- Consumir incrementalmente todas as novidades posteriores ao corte dessa
  carga, com paginação, retomada e deduplicação persistente.
- Atualizar o mesmo card quando houver correção ou item adicional na mesma
  liberação, preservando valores anteriores no detalhe e indicando atualização.
- Disponibilizar comando Django para cron aproximadamente a cada três horas,
  com simulação sem escrita, exclusão mútua e falhas sanitizadas.
- Manter resultados importados somente para leitura nas interfaces humanas.

## Capabilities

### New Capabilities

- `laboratory-results`: representação agrupada de resultados importados,
  autoria técnica, consulta, cópia e histórico de alterações.
- `laboratory-synchronization`: seleção local dos pacientes, bootstrap,
  consumo incremental do hgproxy e operação segura por comando periódico.

### Modified Capabilities

Nenhuma. A criação de pacientes, o cadastro de profissionais, a cópia de
outros cards e o contrato histórico da migração eon permanecem inalterados.

## Impact

- Novo app `apps.labresults`, modelos/migrações aditivas, serviços, views de
  leitura, testes e comando `sync_lab_results`.
- Integração mínima em settings, URLs, dispatch da timeline, permissões e
  proteção do admin genérico de eventos.
- Reutilização do clipboard genérico existente, sem alterar o diálogo de cópia
  de evoluções e sem introduzir dependência Python externa para HTTP.
- Harness de browser próprio com dependência Node de teste Playwright Core;
  banco PostgreSQL efêmero e código verificado, sem migrar o dev compartilhado.
- Novo exemplo de cron e runbook próprios; não modificar a lista histórica
  dos cinco jobs da migração eon nem ativar agendamentos automaticamente.
- hgproxy consumido apenas por GET autenticado; nenhum arquivo ou contrato
  daquele projeto será modificado.
- Sem chamadas reais, migrações executadas ou implantação nesta etapa de
  planejamento. Aplicação de migrações e ativação produtiva exigem aprovação.

## Non-Goals

- CRUD manual, aprovação humana de importações ou delegação via botauth.
- Interpretar clinicamente valores, calcular alertas ou inventar unidade,
  referência, material ou identificador de coleta.
- Garantir completude/atualidade da origem, coletar diretamente no hospital
  ou implementar reconciliação automática de pacientes e internações.
- Reordenar globalmente a timeline, enviar notificações ou reparar cursores
  inválidos automaticamente.

## Status

Planejamento para revisão; nenhuma tarefa de implementação foi executada.
As decisões funcionais foram confirmadas pelo solicitante nesta conversa.
Contratos de borda e salvaguardas técnicas estão explicitados no design e specs.
Revisão v2 incorpora F-001–F-006 do relatório independente e a confirmação do
solicitante para browser efêmero e bootstrap pendente com cobertura antiga.
Isso não constitui aprovação independente da revisão v2 ou implementação.
