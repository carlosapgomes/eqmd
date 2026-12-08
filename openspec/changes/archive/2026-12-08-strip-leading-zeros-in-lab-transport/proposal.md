# Proposal: Strip leading zeros in laboratory transport

## Why

A identidade de prontuário trata `00655951` e `655951` como o mesmo número
(`hospital:655951`), mas o cliente laboratorial envia ao hgproxy o valor
**com zeros à esquerda**, e a API do hgproxy casa o `record` do caminho por
igualdade exata. Com a sincronização ativa em produção, um paciente internado
cujo registro local é `00655951` falha em **toda** execução com
`patient_not_found`, embora o hgproxy o tenha como `655951`, com admissão
atual e presença no censo diário.

A evidência do contrato upstream foi colhida em 2026-12-08 (somente leitura):
1.169 records no hgproxy, todos numéricos de 5 a 8 dígitos, **nenhum** com
zeros à esquerda; o owner confirmou que o sistema legado não usa zeros. A
correção administrativa `00655951 → 655951` é recusada pelo próprio EquipeMed
por ser a mesma identidade — por design. A divergência nasce no EquipeMed,
que envia uma forma que o legado nunca produz.

O design da ADR-0007 manteve os zeros no transporte por falta de prova do
formato remoto e deixou explícito que ajustá-lo exigiria essa prova e outra
decisão. Esta change registra a decisão ([ADR-0008]) e a implementa.

## What Changes

- `ParsedRecordNumber` ganha `transport_record`: dígitos hospitalares **sem
  zeros à esquerda**; `None` para identificadores internos/legados e para
  sequência só de zeros. `remote_record` (com zeros) permanece para paridade
  e auditoria.
- O cliente laboratorial (`HgproxyLaboratoryClient`) passa a montar as URLs de
  `laboratory-results` e `laboratory-changes` e a validar a resposta com o
  `transport_record`. Prontuário só de zeros ou não hospitalar falha por
  paciente com `invalid_record`, sem chamada HTTP.
- Nada mais muda: `normalized_record` (chave de contexto) continua com zeros,
  então não há reset de contexto, novo bootstrap nem migration; identidade,
  constraint canônica, admin e valores armazenados ficam intactos.
- Testes: parser/paridade Python, cliente (URL, validação, `record_mismatch`,
  `invalid_record`), bootstrap/incremental com registro `00…` (pede sem
  zeros, guarda com zeros), regressão de seleção.
- Runbook da sincronização: forma de transporte, `record_mismatch` e
  `invalid_record`; ADR-0008 no índice.

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities

- `laboratory-synchronization`: a requisição à API usa o número sem zeros à
  esquerda; identidade local e registro armazenado permanecem inalterados;
  prontuário só de zeros não é consultado.

## Impact

- `apps/patients/services/record_identity/normalization.py` (campo novo em
  `ParsedRecordNumber`), `apps/labresults/services/client.py`
  (`_require_record` → forma de transporte), testes de pacientes e
  labresults, `docs/deployment/laboratory-sync.md`, `docs/adr/`.
- Sem migration, mudança de schema, env, cron, contrato do hgproxy, views,
  templates, seleção ou chave de `LaboratorySyncState`.
- Impacto em produção: o paciente com registro `00…` é encontrado na primeira
  execução após o deploy; os demais não mudam de comportamento.

## Non-Goals

- Mudar o hgproxy (lookup tolerante pode virar issue separada lá).
- Reescrever, reformatar ou renomear registros armazenados; criar operação
  administrativa de "reformatar".
- Alterar `remote_record`, a expressão SQL de paridade ou a constraint.
- Retry por alias (com e sem zeros) ou qualquer tentativa múltipla.
- Alterar a chave de contexto ou reaproveitar cursores.

## Risk Assessment

**PROFISSIONAL**: muda o formato enviado a um sistema externo (dados clínicos
em trânsito), sem schema, autenticação ou contrato novo. Mitigações: evidência
de contrato (0/1.169), falha por paciente (`record_mismatch`) no pior caso,
zero reset de contexto, reversível por redeploy. Exige ADR (supersede o item 3
do D2 da ADR-0007), TDD em PostgreSQL, revisão independente e deploy com
evidência no log.

[ADR-0008]: ../../../docs/adr/ADR-0008-transport-without-leading-zeros.md
