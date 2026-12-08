# Revisão independente — S1 (strip-leading-zeros-in-lab-transport)

Registro consolidado da revisão da implementação do S1, em 2026-12-08, a
partir do transcript da conversa de orquestração
(`~/.gemini/antigravity-cli/conversations/68e59499-ac34-4540-962d-d60df196443f.db`,
steps 106–111) e do relatório do worker
(`/tmp/eqmd-slice-strip-zeros-report.md`).

## Escopo revisado

Diff do S1 entregue pelo worker Hydrogen
`d18e6046-cfa5-46b2-84b1-5d4f46bc9ee1` contra os requisitos R1–R5 de
`slices/slice-001-transport-record.md` e o blast radius declarado.

## Linha do tempo (2026-12-08, horário local)

<!-- markdownlint-disable MD013 -->

| Hora        | Evento                                                                                                                                          |
| ----------- | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| 07:05       | Owner solicita revisão do plano (correção do problema e efeitos colaterais não antecipados); ajustes incorporados a design/tasks/slice às 07:27 |
| 07:25       | Owner autoriza: corrigir a change, delegar o S1 a um worker Hydrogen e revisar a implementação                                                  |
| 07:29–07:51 | Worker implementa; relatório do slice às 07:49                                                                                                  |
| 07:51–07:56 | Revisão da implementação pelo orquestrador, com reexecução independente dos gates                                                               |

<!-- markdownlint-enable MD013 -->

## Verificações executadas na revisão

- `./scripts/test.sh apps.labresults apps.patients`: `Ran 1340 tests` — `OK`
  (reexecutado pelo revisor, 5m5s, exit 0). O worker havia reportado também
  a suíte completa: `Ran 4569 tests` — `OK (skipped=60)`.
- `docker exec eqmd_dev ruff check` nos arquivos Python alterados e em
  `apps/labresults/tests/`: `All checks passed!`.
- `markdownlint-cli2` em `docs/deployment/laboratory-sync.md`,
  `docs/adr/README.md` e nos `.md` da change (7 arquivos): 0 erros.
- `openspec validate strip-leading-zeros-in-lab-transport --strict`:
  change válida.

## Veredito

**Aprovado sem ressalvas** pelo revisor. O diff respeitou o blast radius do
slice: nenhuma alteração em `selection.py`, `contracts.py`,
`expressions.py`, migrations, models, views ou nos checkboxes de
`tasks.md`; nenhum `git commit` pelo worker.

Itens confirmados (R1–R5):

- R1: `transport_record: str | None = None` em `ParsedRecordNumber`,
  preenchido com `stripped or None` para número hospitalar; `None` para
  só-zeros, `TMP-`/`DUP-`/`::voided::` e legado; `remote_record` e
  `identity_key` inalterados; paridade coberta por
  `test_transport_record_parity_with_remote_and_identity_key`.
- R2: `_require_record` mantém `isinstance(record, str)` e
  `RECORD_RE.fullmatch(record)`, resolve `transport_record` e levanta
  `LabRequestContractError("invalid_record")` quando `None`, antes de
  qualquer chamada HTTP (`"000"`, `"0000"`, `"TMP-1"` → zero chamadas);
  resposta ecoando zeros (`"00123"`) → `LabSchemaError("record_mismatch")`
  sem escrita; sem retry por alias.
- R3: `current_record_number="00655951"` → consulta
  `/api/v1/patients/655951/...`; `SelectedPatientContext.normalized_record`
  e `LaboratorySyncState.normalized_record` permanecem `"00655951"`.
- R4: sem regressão de identidade (`apps.patients` e `apps.labresults`
  verdes; `selection.py`, constraint e `remote_record` intactos).
- R5: runbook com a forma de transporte e com `record_mismatch` e
  `invalid_record` como falhas por paciente; `docs/adr/README.md` lista a
  ADR-0008 como Accepted (2026-12-08).

## Ressalvas registradas na consolidação

1. **Grau de independência.** O revisor é o orquestrador da delegação
   (agente distinto do worker, com reexecução real dos gates), não um
   revisor "fresh" sem contexto como em changes anteriores. Aceito pelo
   owner ao autorizar o arquivamento.
2. **Typecheck não foi executado na revisão.** `./scripts/typecheck.sh`
   acusa 2 erros pré-existentes em `apps/labresults/tests/test_client.py`
   (`urllib.request` sem import; mesmo padrão já presente no HEAD
   anterior). Não introduzidos por esta change; correção opcional, fora do
   slice.
3. **Notas pós-revisão.** Os hunks desta change em
   `apps/labresults/tests/browser_fixture.py` (`BROWSER_TRANSPORT_RECORD`)
   entraram no commit `5c1e518` da change
   `add-lab-clinical-grouping-and-card-collapse`; o `client.py`
   correspondente fecha a consistência no commit desta change.
