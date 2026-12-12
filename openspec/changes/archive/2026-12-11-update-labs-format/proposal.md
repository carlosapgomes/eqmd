# Proposal: update-labs-format

## Why

Cada liberação de resultados laboratoriais importada é apresentada como lista
vertical: no card da timeline, no detalhe e no texto de "Copiar resultados", um
item por linha (`Nome: Valor`) sob títulos `[Grupo]`. Com ~13,5 exames por
liberação na origem (mediana 13, máximo 27), o card ocupa muita altura na
timeline e o texto copiado fica longo para colar numa evolução.

O hgproxy passou a entregar `exam_short_name` em cada resultado de
`/laboratory-results` e `/laboratory-changes` (change
`short-laboratory-exam-labels`, commits `c4b3fd4` e `7eb77f4`): a abreviação
convencional (`Hb`, `Ht`, `Leuco`, `Plq`, `Na`, `K`, `Ur`, `Cr`...) quando o
rótulo normalizado está na convenção, e o próprio `exam_name` quando não está.
O campo é obrigatório no contrato publicado, nunca é nulo, é derivado em leitura
e não gera revisão nem evento no feed quando a tabela muda. O EquipeMed hoje
ignora a chave (o parser só lê chaves conhecidas) e não possui tabela de
abreviações.

O owner pediu o formato que a equipe já usa nas evoluções: uma linha
horizontal, ordenada por grupo e por item, sem títulos de grupo, com o nome
curto — por exemplo
`Hb: 11,8; Ht: 35,4; Leuco: 12660; Plq: 123 mil; Ur: 47; Cr: 0,9;`.

## What Changes

- **Contrato aditivo e opcional:** `RemoteRevisionItem` expõe `exam_short_name`
  como opcional (`None` quando ausente), fora da igualdade do dataclass; payload
  antigo do hgproxy continua válido, sem dependência de ordem de deploy.
- **Persistência somente na projeção atual:** `LaboratoryResult` ganha a coluna
  nullable `exam_short_name`; `LaboratoryResultRevision` não muda; o nome curto
  não entra em `decide_existing_revision` nem dispara "Atualizado em…".
- **Layout por liberação:** uma liberação usa o layout **horizontal** quando
  todos os seus itens atuais têm `exam_short_name` não nulo; caso contrário
  mantém o layout **agrupado** atual. Item cujo nome curto é igual ao nome (a
  origem não abrevia) aparece com esse texto na linha horizontal.
- **Texto de cópia horizontal:** cabeçalho inalterado
  (`Resultados laboratoriais — dd/mm/aaaa hh:mm`) e uma única linha de itens
  `Rótulo: valor;` seguido de espaço, na ordem clínica compartilhada, terminada
  em `;`, sem títulos de grupo. Valores continuam verbatim, inclusive com
  quebra de linha.
- **Card da timeline:** no layout horizontal, uma linha compacta sem títulos de
  grupo, colapsada apenas quando a linha excede um limite de caracteres (proxy
  de quatro linhas renderizadas em tela estreita); o resumo colapsado passa a
  mostrar só a contagem. No layout agrupado, nada muda.
- **Detalhe:** "Resultados atuais" segue o layout da liberação; "Histórico de
  revisões observadas" permanece agrupado, com títulos e nomes completos.
- **Harness de browser:** `buildExpectedCopyText` replica os dois layouts; novo
  cenário `horizontal` em módulo próprio, com medição de linhas a 360 px.

## Out of Scope

- Tabela de abreviações local ou qualquer inferência de nome curto no EquipeMed.
- Cobertura da tabela do hgproxy (`HEMÁCIAS`, `FÓSFORO`, TGO, TGP...): fica com
  a origem; aqui o item aparece com o nome completo.
- Backfill de `exam_short_name` em linhas já importadas: permanecem `NULL` e
  seguem no layout agrupado. Um comando de backfill pode vir em change própria.
- Unidade, referência ou material (continuam não inventadas).
- Ordenação do feed/snapshot, cursores, sync, comando, cron.
- Mudanças em `assets/`, no bundle webpack, em `patient_timeline.html` ou no
  handler genérico `.copy-content-btn`.
- Cabeçalho do texto de cópia (mantido) e tooltip com nome completo por item
  (o nome completo continua no histórico de revisões do detalhe).
- CHANGELOG e notas de release.

## Capabilities

### Modified Capabilities

- `laboratory-results`: nome curto como metadado de apresentação fornecido
  pela origem, layout horizontal com degradação para o layout agrupado, cópia,
  detalhe e card colapsável por limite de caracteres.

## Impact

- Código: `apps/labresults/contracts.py`, `views.py`,
  `services/{presentation,releases,checkpoints}.py`,
  `services/materialization.py`, `models/releases.py`,
  `migrations/0004_laboratoryresult_exam_short_name.py`,
  `templates/labresults/release_detail.html`,
  `apps/events/templates/events/partials/event_card_labresult.html`, testes
  (`test_short_name_contract.py`, `test_horizontal_presentation.py`,
  `test_card_horizontal.py`, `browser_horizontal_fixture.py` novos) e harness
  (`scripts/tests/laboratory_browser.mjs`,
  `laboratory_browser/{scenarios,scenarios_horizontal}.mjs`,
  `test_laboratory_browser_harness.mjs`).
- Banco: uma migration aditiva com uma coluna nullable em `labresults_result`;
  aplicação no dev compartilhado exige aprovação.
- Compatibilidade hgproxy: nenhuma dependência de ordem de deploy. Sem o
  campo, tudo permanece no layout agrupado.
- Rollback: redeploy da versão anterior; a coluna nullable pode permanecer.

## Nível de risco

PROFISSIONAL (FEATURE), com 2 pontos nos critérios ESAA: dados persistidos
(uma migration aditiva e nullable) e mais de cinco arquivos alterados. Sem
mudança de autenticação, de API pública do EquipeMed, de segurança, de
performance crítica ou de obrigação regulatória; rollback é um redeploy.
Ajuste de contexto: sistema clínico (+1), sem dado pessoal novo. `design.md` é
obrigatório neste nível e está presente; ADR não é obrigatória. O script da
skill `classify-change-risk` responde CRÍTICO por contagem de palavra-chave
("migration"); prevalecem os critérios manuais, registrados aqui.
