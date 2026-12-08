# S1 — Transporte sem zeros à esquerda no cliente laboratorial

## Identity

Change: `strip-leading-zeros-in-lab-transport`. Tasks: `tasks.md`, grupo 1.
Slice único; não depende de outro slice desta change.

## Objective

O cliente laboratorial passa a enviar ao hgproxy o número hospitalar sem
zeros à esquerda e a validar a resposta contra essa forma, com uma única
definição no parser de identidade; nada além do cliente muda de comportamento
(chave de contexto, valores armazenados, identidade e admin intactos).

## Entry and exit boundary

Entrada: `_require_record` devolvendo a própria string com zeros;
`ParsedRecordNumber` sem forma de transporte; `test_client.py` fixando o
caminho `/patients/00123/…`.

Saída: R1–R5 verificados em PostgreSQL, runbook e índice de ADR atualizados,
suíte verde. Não concluir só trocando a fixture do cliente: os casos explícitos
de `record_mismatch`, `invalid_record` e da chave de contexto com zeros são
parte do comportamento observável. Nenhuma migration, nenhum acesso a
produção, nenhum commit.

## Read first

- `AGENTS.md`, `PROJECT_CONTEXT.md`, `openspec/config.yaml` e
  `docs/workflows/coding-standards.md`.
- [proposal.md](../proposal.md), [design.md](../design.md) e
  `docs/adr/ADR-0008-transport-without-leading-zeros.md`.
- Delta em `specs/laboratory-synchronization/spec.md`; spec canônica em
  `openspec/specs/laboratory-synchronization/spec.md` ("Safe record matching
  and local admission boundary").
- `docs/deployment/laboratory-sync.md` (seções "Exclusão mútua, logs e códigos
  de saída" e "Tratamento de falhas operacionais").

Código: `apps/patients/services/record_identity/normalization.py`
(`ParsedRecordNumber`, `parse_record_number`), `apps/labresults/services/client.py`
(`_require_record`, `fetch_laboratory_snapshot_page`,
`fetch_laboratory_changes_page`, `RECORD_RE`), `apps/labresults/contracts.py`
(`_parse_meta`, `_parse_item`, `LabRequestContractError`),
`apps/labresults/services/selection.py` (`normalize_medical_record`),
`apps/labresults/tests/{test_client,test_bootstrap,test_incremental,test_selection,helpers}.py`,
`apps/patients/tests/test_record_identity_normalization.py`.

## Requirements

- R1 — `ParsedRecordNumber.transport_record`: número hospitalar → dígitos sem
  zeros à esquerda; `TMP-`/`DUP-`/`::voided::`/legado não numérico/só zeros →
  `None`. `remote_record` inalterado. Paridade: para número não nulo,
  `transport_record == remote_record.lstrip("0")` e
  `identity_key == f"hospital:{transport_record}"`. Evidência: testes do
  parser com `0012345/6`, `000123`, `123456`, `0000`, internos e marcadores.
- R2 — Cliente: `fetch_laboratory_snapshot_page` e `fetch_laboratory_changes_page`
  chamam a API em `/api/v1/patients/{transport_record}/…` e validam a
  resposta contra essa forma; `_require_record` mantém a guarda
  `isinstance(record, str)` e `RECORD_RE.fullmatch(record)` antes de consultar
  `parse_record_number(record).transport_record`; resposta com `record` igual à
  forma pedida é aceita; resposta ecoando zeros (`"00123"`) →
  `LabSchemaError("record_mismatch")` sem escrita; `"000"` ou `"TMP-1"` →
  `LabRequestContractError("invalid_record")` **sem nenhuma chamada** ao
  transporte; nenhum retry por alias. Evidência: `test_client.py` com
  transporte falso capturando o caminho.
- R3 — Chave de contexto preservada: um paciente admitido com
  `current_record_number="00655951"` produz `SelectedPatientContext.normalized_record`
  `"00655951"`; bootstrap e incremental pedem `655951` ao hgproxy; a linha de
  `LaboratorySyncState` guarda `normalized_record="00655951"`. Evidência:
  testes em `test_bootstrap.py`/`test_incremental.py` com registro `00…`
  e o teste existente de seleção (`"00-45.67"` → `"004567"`) continua verde.
- R4 — Sem regressão de identidade: `find_colliding_normalized_records`,
  `validate_patient_context`, constraint e `remote_record`/expressão SQL
  não mudam; `test_record_identity_normalization.py` e `test_selection.py`
  verdes. Evidência: suíte de `apps.patients` e `apps.labresults`.
- R5 — Documentação: runbook com a forma de transporte, `record_mismatch` e
  `invalid_record` como falhas por paciente; verificar que `docs/adr/README.md`
  já lista a ADR-0008 em "ADRs ativas" (Accepted, 2026-12-08). Evidência:
  `markdownlint-cli2` sem erros.

## Expected blast radius

- `apps/patients/services/record_identity/normalization.py`: campo
  `transport_record: str | None = None` em `ParsedRecordNumber` e seu
  preenchimento (`stripped or None`) em `parse_record_number`; nada mais.
- `apps/labresults/services/client.py`: `_require_record` mantendo
  `isinstance(record, str)` + `RECORD_RE.fullmatch(record)` e delegando para
  `parse_record_number(record).transport_record`; nenhuma mudança nos
  iteradores, retries ou decoding.
- `apps/labresults/tests/test_client.py` (fixture `"00123"` → `"123"` e casos
  novos), `test_bootstrap.py`, `test_incremental.py`, `test_command.py`,
  `test_command_privacy.py`, `test_concurrency.py`, `test_lock.py`,
  `test_revision_history.py`, `browser_fixture.py` e `helpers.py` (se precisar
  de fixture com registro `00…`).
- `apps/patients/tests/test_record_identity_normalization.py`.
- `docs/deployment/laboratory-sync.md` (e verificação de `docs/adr/README.md`).

Não alterar `selection.py`, `contracts.py`, `remote_record`,
`record_remote_record_expression`, migrations, `LaboratorySyncState`, views,
templates, cron, env nem dados de produção.

## Verification

```bash
./scripts/test.sh apps.labresults apps.patients
./scripts/test.sh
markdownlint-cli2 docs/deployment/laboratory-sync.md docs/adr/README.md "openspec/changes/strip-leading-zeros-in-lab-transport/**/*.md"
openspec validate strip-leading-zeros-in-lab-transport --strict
```

Relatório do slice em `/tmp/eqmd-slice-strip-zeros-report.md`: arquivos
alterados (caminhos), testes adicionados, saída de verificação, decisões
dentro do escopo. Parar após concluir; não iniciar deploy.
