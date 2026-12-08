# Design: Strip leading zeros in laboratory transport

## Context

Ver [proposal.md](proposal.md) e [ADR-0008]. Base atual:

- `apps/patients/services/record_identity/normalization.py`:
  `parse_record_number` devolve `ParsedRecordNumber` com `identity_key`
  (`hospital:<dígitos sem zeros>`), `remote_record` (dígitos **com** zeros),
  `is_all_zero`, `has_separator`. `remote_record` só é consumido por testes
  de paridade e pela expressão SQL `record_remote_record_expression`; nenhum
  cliente HTTP o usa.
- `apps/labresults/services/selection.py`: `normalize_medical_record` remove
  separadores e **preserva zeros**; o resultado vira
  `SelectedPatientContext.normalized_record`, chave de `LaboratorySyncState`
  junto com paciente, admissão e `admission_started_at`.
- `apps/labresults/services/client.py`: `_require_record` valida
  `^[0-9]{1,50}$` e devolve a própria string; `fetch_laboratory_snapshot_page`
  e `fetch_laboratory_changes_page` montam
  `/api/v1/patients/{record}/…` com `quote(safe_record)` e validam a
  resposta com `parse_*_page(payload, safe_record)`; `contracts._parse_meta`
  e `_parse_item` comparam `record != expected_record` →
  `LabSchemaError("record_mismatch")`.
- `bootstrap.py`, `incremental.py`, `enrichment.py` e `preview.py` chamam o
  cliente sempre com `context.normalized_record`.
- Testes: `test_client.py` usa `record="00123"` como fixture e afirma o caminho
  `/api/v1/patients/00123/…`; `test_selection.py` afirma `normalized_record`
  `"004567"` (zeros preservados na chave); `test_record_identity_normalization.py`
  afirma `remote_record == "000123"`.

## Goals / Non-Goals

Uma única definição da forma de transporte, coerente com a identidade canônica
e com a evidência do upstream; o cliente usa essa forma na URL e na validação;
nenhuma outra camada muda de comportamento. Non-goals completos no proposal.

## Decisions

### D1. `transport_record` no parser, ao lado de `remote_record`

`ParsedRecordNumber` ganha `transport_record: str | None = None` (default `None`
para preservar compatibilidade com construtores posicionais nos casos não
hospitalares): para número hospitalar, os dígitos sem zeros à esquerda
(`stripped or None`); `None` para `TMP-`, `DUP-`, `::voided::`, legado não
numérico e para sequência só de zeros (`is_all_zero`). `remote_record` não muda
(paridade SQL e auditoria continuam com zeros). Não se deriva a forma de
transporte a partir de `identity_key` (que carrega prefixo e fallback `"0"`).

### D2. Cliente usa a forma de transporte nos dois endpoints

`_require_record(record)` mantém a guarda de entrada `isinstance(record, str)`
e `RECORD_RE.fullmatch(record)` (para não afrouxar silenciosamente o contrato
do cliente aceitando separadores) e então resolve
`parse_record_number(record).transport_record`; se for `None` (ex.: só zeros),
levanta `LabRequestContractError("invalid_record")` **antes** de qualquer
chamada HTTP. `safe_record` segue para a URL (`quote`) e para `expected_record`
nas duas funções de fetch; os iteradores não mudam. Erro de contrato do request
já é tratado por paciente pelo runner (`failed`, código na razão).

### D3. Nada além do cliente muda

`SelectedPatientContext.normalized_record` continua com zeros e continua
sendo a chave de estado e o valor armazenado em `LaboratorySyncState`.
Consequências: nenhum contexto pronto é reiniciado, nenhum cursor é
invalidado, nenhum novo bootstrap para os 115 pacientes sem zeros; o único
paciente com zeros está em `bootstrap` sem cursor. Seleção, colisões,
constraint canônica, admin, história e valores armazenados ficam intactos.
Não há migration.

### D4. Validação da resposta contra a forma de transporte

A igualdade exata `record == expected_record` permanece, agora contra a
forma sem zeros. Uma resposta que ecoe zeros (`"00123"`) falha o paciente com
`record_mismatch`, sem aborto do lote. Isso documenta o contrato: o upstream
responde na forma canônica do censo.

### D5. Sem alias nem retry

Uma única forma é enviada. Não tentar com zeros se a forma sem zeros falhar
(D2 da ADR-0007 já proibia "retry por zeros"; continua valendo).

### D6. Documentação

- Runbook `docs/deployment/laboratory-sync.md`: forma de transporte sem
  zeros, `record_mismatch` (resposta com forma diferente da pedida) e
  `invalid_record` (só zeros ou não hospitalar) como falhas por paciente.
- Índice `docs/adr/README.md`: verificar que a ADR-0008 já consta em
  "ADRs ativas" (nenhuma edição adicional necessária se já estiver atualizada).
- ADR-0007 permanece **Proposed**; esta ADR supersede apenas o item 3 do seu
  D2 ("`remote_record` conserva esses dígitos e seus zeros, como o cliente
  atual") — nota de esclarecimento na ADR-0007 não é necessária: a ADR-0008
  registra a superposição.

## Risks / Trade-offs

- **Record upstream com zeros** (contra a evidência de 0/1.169): vira
  `record_mismatch` por paciente, visível no resumo, sem aborto; reversível
  por redeploy. Não há retry automático.
- **Cursores assinados**: nenhum contexto pronto consultou com zeros; o
  paciente com zeros não tem cursor. Sem invalidação.
- **Blast radius nos testes e fixture de browser**: toda a suíte de
  `apps/labresults/tests/` que simula payloads do hgproxy com `"00..."`
  (`test_client.py`, `test_bootstrap.py`, `test_incremental.py`,
  `test_command.py`, `test_command_privacy.py`, `test_concurrency.py`,
  `test_lock.py`, `test_revision_history.py`) e também `browser_fixture.py`
  (que não é coletado por `./scripts/test.sh` e quebraria silenciosamente no
  rehearsal de browser) precisam ser atualizados para responder sem zeros,
  mantendo casos explícitos de registro local `00…`, `record_mismatch` e
  `invalid_record` para evitar falso verde.
- **Prontuário só de zeros (`"0000"`) com `selection.py` intacto**: manter
  `selection.py` sem alterações faz com que um paciente internado com
  prontuário só de zeros passe pela seleção, crie uma linha
  `LaboratorySyncState` em fase `bootstrap` com `last_error_code="invalid_record"`
  e incremente `report.queried` antes de falhar em `_require_record` sem
  nenhuma chamada HTTP. Efeito colateral menor aceito para preservar o escopo
  sem tocar em `selection.py`.
- **Nome `remote_record`** fica como legado ("dígitos com zeros"); renomear
  é limpeza futura fora do escopo.

## Verification

- TDD PostgreSQL: `test_record_identity_normalization.py` (campo e paridade),
  `test_client.py` (URL, validação, `record_mismatch`, `invalid_record` sem
  HTTP), `test_bootstrap.py`/`test_incremental.py` (contexto `00…` pede sem
  zeros e guarda com zeros), `test_selection.py` (zeros preservados na chave).
- `./scripts/test.sh apps.labresults apps.patients`, suíte completa, ruff,
  mypy, markdownlint, `openspec validate --strict`.
- Evidência pós-deploy: na primeira execução agendada, o paciente com
  registro `00…` deixa de constar em `patient_not_found`, seu contexto
  `bootstrap` passa a `ready` e a liberação mais recente é importada;
  `failed=0` e exit 0 voltam a ser alcançáveis.

## Migration Plan and Rollback

Sem schema. Deploy pelo `deploy/eon/upgrade.sh` habitual (gate do owner).
Rollback: redeploy do digest anterior; nenhum dado aplicado depende da forma
de transporte (resultados e revisões são linhas ordinárias). O paciente com
zeros volta a falhar com `patient_not_found` até novo deploy.
