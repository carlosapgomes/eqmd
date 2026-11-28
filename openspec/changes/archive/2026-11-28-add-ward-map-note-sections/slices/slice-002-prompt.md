# Slice 002 Prompt — Colunas de seção no workbook

Implemente **somente** a slice WMNS-S2 da change
`add-ward-map-note-sections`, já aceita a WMNS-S1. Comece com contexto
zero e leia os arquivos na ordem indicada.

## Pre-read obrigatório

1. `AGENTS.md`
2. `docs/workflows/coding-standards.md`
3. `openspec/changes/add-ward-map-note-sections/proposal.md`
4. `openspec/changes/add-ward-map-note-sections/design.md`
5. `openspec/changes/add-ward-map-note-sections/specs/patient-map-export/spec.md`
6. `openspec/changes/add-ward-map-note-sections/slices/slice-002-workbook-section-columns.md`
7. `apps/patients/services/ward_map_note_sections.py` e seus testes
   (WMNS-S1, aceita)
8. `apps/patients/services/ward_map_export.py`
9. `apps/patients/tests/test_ward_map_export.py`

## Objetivo

O workbook passa a ter as sete colunas na ordem e larguras aprovadas —
`Leito`, `Identificação`, `Médico/Interno`, `Lista de Problemas`,
`Evolução`, `Exames`, `Conduta` (12/48/32/40/56/40/40) — com as células
de seção alimentadas pelo splitter aceito e o residual em `Evolução`.

## Arquivos permitidos

- `apps/patients/services/ward_map_export.py`
- `apps/patients/tests/test_ward_map_export.py`
- `apps/patients/tests/test_ward_map_export_sections.py` (novo)

Nenhum outro arquivo pode ser criado ou alterado nesta slice. Se o
splitter da WMNS-S1 apresentar lacuna em integração, PARE e reporte
`BLOCKED_NEEDS_DECISION` — não edite o módulo da WMNS-S1.

## TDD obrigatório

Escreva/ajuste os testes antes da implementação (RED antes de GREEN):

1. Atualize primeiro as asserções de cabeçalho/larguras (RED contra as
   cinco colunas atuais).
2. Pino o cenário-ouro da divisão antes de tocar `_write_patient_row`.

Cobertura exigida:

- em `test_ward_map_export.py` (apenas trocas in-place, sem crescimento
  líquido e sem apagar cenário): constantes de cabeçalho/larguras; índices
  de coluna usados pelos helpers de evolução/texto-literal/truncação
  (hoje coluna 4) e loops de cinco colunas viram os equivalentes de sete;
- no módulo novo `test_ward_map_export_sections.py`: cenário-ouro com
  round-trip (`load_workbook`) — nota com os três marcadores + preâmbulo
  → células de seção com as linhas de heading incluídas (N4) e residual
  em `Evolução`;
- segurança de célula extraída: corpo de seção começando com `=` (a
  célula começa com o heading, por N4) + caractere XML-ilegal → texto
  literal, sem o caractere, não-fórmula (round-trip); o teste existente
  sem marcador com `=` inicial continua cobrindo célula que começa com
  `=` (com índice atualizado);
- truncagem em 32.767 da célula `Exames` concatenada de múltiplos
  blocos;
- comportamento-preservação sem marcador: célula `Evolução` igual ao
  resultado pré-mudança para a mesma nota (após sanitização e cap
  existentes);
- paciente sem nota publicada → autor e as quatro células derivadas de
  nota em branco;
- invariantes de seleção re-fixados: nota mais recente publicada vence,
  rascunhos excluídos, desempate determinístico.

## Regras de implementação

- `test_ward_map_export.py` está no limite rígido de 450 linhas:
  **apenas trocas in-place de constantes e índices**, sem crescimento
  líquido e sem apagar ou enfraquecer cenário; os cenários novos de
  integração vão para o módulo novo
  `apps/patients/tests/test_ward_map_export_sections.py`.
- `ward_map_export.py` permanece abaixo de 450 linhas; a chamada do
  splitter substitui o repasse direto do conteúdo (sem duplicar lógica de
  parsing).
- Nenhuma mudança em queries, títulos de aba, filename, estilos, view,
  URL ou template.

## Verificação obrigatória

```bash
./scripts/test.sh apps.patients.tests.test_ward_map_export \
  apps.patients.tests.test_ward_map_note_sections \
  apps.patients.tests.test_ward_map_export_sections
./scripts/test.sh apps.patients
```

O orquestrador fornece o container dedicado via `EQMD_DOCKER_SERVICE`
quando o `eqmd_dev` compartilhado não servir este checkout. Ao final, o
orquestrador dispara a suíte completa; mantenha o log com `tee`. Rode
também os gates escopados do AGENTS.md (ruff check/format, typecheck).

## Critérios de aceite

- Todos os testes passam (RED → GREEN comprovado).
- Nenhum arquivo fora da lista permitida foi alterado.
- `test_ward_map_export.py` continua dentro do limite de 450 linhas, sem
  cenário apagado ou enfraquecido.

## Handoff da slice

Ao terminar, escreva
`/tmp/eqmd-ward-map-note-sections/WMNS-S2-report.md` com
`READY_FOR_REVIEW` ou `BLOCKED_NEEDS_DECISION`, mapeamento
requisito-evidência, arquivos alterados, prova RED/GREEN e comandos com
status de saída. Reporte e **pare** — não inicie outra slice.

## Guardrails

- Nunca execute comandos destrutivos (`rm -rf`, `git reset --hard`, drops
  de banco) sem aprovação explícita.
- Use `./scripts/test.sh` para verificação (com `EQMD_DOCKER_SERVICE`
  quando aplicável).
- Sem commits de Git; sem gerar cache compartilhado.
- Se faltar informação, PARE e pergunte (BLOCKED_NEEDS_DECISION).
