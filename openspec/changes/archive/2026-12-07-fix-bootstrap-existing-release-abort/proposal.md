# Proposal: Fix initial-import abort over an existing release

## Why

Na primeira semana de operação real do `sync_lab_results` em produção
(v0.14.0, cron ativo em 2026-12-07) uma execução agendada terminou com
`status=aborted` depois de processar 106 de 116 pacientes selecionados. O
resumo sanitizado mostrava apenas `unexpected_error:1`; oito pacientes
deixaram de ser consultados naquela execução e o log não continha a exceção,
porque o runner captura `ValueError`/`TypeError`/`OSError`/`DjangoDbError` e
os converte em aborto global sem registrar a classe ou a mensagem.

A cadeia causal, reconstruída com consultas somente-leitura em produção:

1. O horário de admissão de um paciente internado foi corrigido no sistema
   (10:13 → 13:00). Isso é uma operação clínica legítima e recorrente.
2. `admission_started_at` faz parte da chave de `LaboratorySyncState`. O
   contexto antigo (`ready`, com cursor incremental) ficou órfão e um
   **bootstrap novo** foi criado para o mesmo paciente — comportamento
   especificado em "Context changes do not cross patient episodes".
3. O bootstrap novo selecionou a liberação mais recente após a nova
   fronteira: a **mesma liberação que o contexto antigo já havia importado**
   (20 resultados, inclusive o card de timeline).
4. Entre a primeira importação e o bootstrap novo, o hgproxy publicou
   **mais um resultado naquele mesmo grupo de liberação** (21 itens no
   snapshot). Esse é o cenário "Additional item in an existing release", que
   o caminho incremental trata normalmente.
5. `materialize_release` (caminho de escrita do bootstrap), ao encontrar a
   release já existente com payload diferente, executa
   `raise ValueError("Conflicting payload for an existing release; revision
application is not part of S1")` — uma limitação do slice S1 que ficou
   para trás quando o S3 implementou revisões no caminho incremental.
6. O runner classifica esse `ValueError` como `unexpected_error` e **aborta o
   lote inteiro** (fail-closed, por design), sem registrar a exceção.

O efeito é **determinístico**: enquanto o paciente permanecer internado, toda
execução seguinte aborta no mesmo ponto, e todos os pacientes selecionados
depois dele ficam sem atualizar — no incidente, 8 pacientes, com o número
crescendo a cada rodada do hgproxy. O `dry-run` não reproduz porque não
exercita a escrita, e o `status=aborted` mascara o monitoramento: o operador
vê apenas `failed=4 unexpected_error:1` sem como diagnosticar.

Classe do gatilho: **qualquer edição de data de admissão ou correção de
prontuário em um paciente com exames importados**, desde que o grupo de
liberação tenha recebido ao menos um item depois da primeira importação.
Postgres e API do hgproxy não registraram erro na janela; os dados do paciente
estão íntegros; o transporte está coberto (`LabTransientError`, com retry).

O que este fix resolve:

- Um contexto novo que reentrega uma release já existente passa a **aplicar o
  delta por item**, com a mesma semântica de revisão do caminho incremental,
  em vez de abortar o comando.
- Conflitos reais (mesmo identificador externo com conteúdo divergente na
  mesma revisão; resultado que pertence a outra release) passam a ser falha
  **por paciente** (`LabRevisionConflictError`), nunca aborto do lote.
- Um aborto global por exceção local inesperada continua existindo como rede
  de segurança, mas fica **diagnosticável**: o tipo da exceção é registrado
  no log sanitizado.

## What Changes

- `materialize_release`: quando a release já existe e o payload difere,
  aplicar cada item pelo caminho por item já existente (`_apply_item_to_release`):
  criar resultados ausentes, validar associação imutável dos existentes e
  aplicar a decisão de revisão. Redelivery idêntica continua sendo no-op sem
  tocar o indicador de atualização do card.
- Substituir o `ValueError` de payload divergente por reconciliação por item,
  levantando `LabRevisionConflictError` (`revision_payload_conflict` ou
  `immutable_association_conflict`) apenas em conflitos reais, tratado como
  falha por paciente em `bootstrap_patient_context`.
- Alinhar `--dry-run` (`services/preview.py`) com a mesma reconciliação por
  item e detecção de conflitos da importação inicial.
- `run_laboratory_sync`: registrar `unexpected_error` com o **tipo** da exceção
  (`type(exc).__name__`), sem mensagem, valores, prontuários ou cursores.
- Testes PostgreSQL em `apps/labresults/tests`: contexto novo sobre release
  existente com item adicional; mesma revisão com conteúdo divergente; item
  pertencente a outra release; replay idêntico sem indicador de atualização;
  runner registra o tipo na abort.
- Runbook `docs/deployment/laboratory-sync.md`: novos códigos de motivo e
  procedimento para `status=aborted` com `unexpected_error`.

## Capabilities

### New Capabilities

Nenhuma. O comportamento já é exigido por "Context changes do not cross
patient episodes" e "Corrections update the original card"; o fix alinha a
implementação à especificação.

### Modified Capabilities

- `laboratory-synchronization`: reconciliação por item quando o contexto novo
  reentrega uma release existente; aborto global por exceção local inesperada
  reportado com o tipo da exceção.
- `laboratory-results`: item adicional entregue pela importação inicial de um
  contexto novo atualiza o card existente, sem duplicar card nem release.

## Impact

- `apps/labresults/services/releases.py` (`materialize_release`),
  `apps/labresults/services/checkpoints.py` (`_persist_commit`),
  `apps/labresults/services/bootstrap.py` (`bootstrap_patient_context`),
  `apps/labresults/services/preview.py` (`_preview_bootstrap`),
  `apps/labresults/services/runner.py` (contabilidade e log do aborto) e
  `apps/labresults/contracts.py` (`BootstrapOutcome`).
- Testes em `apps/labresults/tests/` (`test_models.py`, `test_bootstrap.py`,
  `test_command.py`, `test_command_privacy.py`).
- `docs/deployment/laboratory-sync.md` e `docs/deployment/` relacionados.
- Sem migration, sem mudança de schema, contrato do hgproxy, env, cron,
  seleção de pacientes, identidade de prontuário ou interface humana.
- Sem reparo retroativo de dados: o contexto órfão permanece como histórico; o
  bootstrap pendente conclui na primeira execução após o deploy.

## Non-Goals

- Reescrever a chave de contexto ou reaproveitar o cursor do contexto antigo
  (decisão de design anterior: nova fronteira = nova importação inicial).
- Importar releases intermediárias anteriores à liberação mais recente.
- Criar mecanismo de reconciliação entre contextos, merge de estados ou
  limpeza de `LaboratorySyncState` órfãos.
- Rebaixar abortos globais de autenticação/configuração/cursores para falha
  por paciente.
- Trabalho no hgproxy (agrupamento de liberações, coleta).
- Deploy em produção: gate operacional separado, feito pelo owner.

## Risk Assessment

**PROFISSIONAL**: altera a semântica de escrita da importação inicial de dados
clínicos (resultados laboratoriais e cards de timeline), sem schema, autenticação
ou contrato externo. Exige TDD em PostgreSQL, revisão independente do slice e
deploy com evidência no log de produção. Rollback é o redeploy da versão
anterior: os itens aplicados pelo fix são idempotentes e legíveis por ambas as
versões. ADR não é necessária: nenhuma decisão arquitetural muda; a decisão
de aplicar revisões já foi tomada no S3 e está registrada na spec.
