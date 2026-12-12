# S2 — Card horizontal na timeline

## Identity and objective

Change: `update-labs-format`. Slice ID: `lab-009`. Tasks: `../tasks.md`, seção 2.
Dependências: S1 (`lab-008`) aceito.

Alinhar o card da timeline ao layout da liberação: no layout horizontal, uma
linha compacta sem títulos de grupo, colapsada apenas quando a linha excede o
limite de caracteres, com resumo reduzido à contagem; no layout agrupado, o
comportamento atual (limite de quatro itens e resumo com os grupos) permanece.

## Read first

- `AGENTS.md`, `PROJECT_CONTEXT.md`, `docs/workflows/coding-standards.md`.
- `../proposal.md`, `../design.md` (D3, D5, D6 e D9), `../verification.md`.
- `../specs/laboratory-results/spec.md` e o próprio prompt S2.
- Relatório S1 (`/tmp/sirhosp-slice-lab-008-report.md`), se disponível.
- `apps/labresults/services/presentation.py` (estado após S1),
  `apps/events/templates/events/partials/{event_card_base,event_card_labresult}.html`,
  `apps/events/views.py` (bloco `event_data`, somente leitura).
- `apps/labresults/tests/{test_horizontal_presentation,test_presentation_grouping,
test_presentation}.py`.

## Requirements and planned evidence

- R1: `CARD_HORIZONTAL_CHAR_LIMIT = 110` em `presentation.py` (emenda E3;
  era 180). Em
  `attach_lab_presentation`, com `event.lab_horizontal` verdadeiro,
  `event.lab_collapsed` é `len(event.lab_horizontal_text) > limite` e
  `event.lab_summary` é só a contagem (`"17 resultados"`, `"1 resultado"`);
  sem `lab_horizontal`, valem `CARD_INLINE_ITEM_LIMIT` e o resumo atual com os
  rótulos dos grupos; nenhuma consulta adicional; fronteira exata: 110
  caracteres aberto, 111 colapsado. Evidência: `test_card_horizontal.py`.
- R2: em `event_card_labresult.html`, com `event.lab_horizontal`, o card
  renderiza `<p class="lab-horizontal-text">` com `white-space: pre-wrap`
  contendo `event.lab_horizontal_text`, sem `h4` e sem `ul`; quando
  `event.lab_collapsed`, esse parágrafo fica dentro do Bootstrap Collapse
  existente (`#lab-items-{{ event.pk }}`, controle com `aria-expanded="false"`
  e `aria-controls`, rótulos "Ver resultados"/"Ocultar resultados");
  "Ver detalhes", "Copiar resultados" (`data-content` completo) e o badge
  "Atualizado em…" ficam fora do collapse; sem JavaScript novo; o ramo agrupado
  não muda. Evidência: `test_card_horizontal.py` e suíte de `apps.events`.
- R5 (emenda E3, colapso responsivo): no ramo horizontal colapsado, o
  contêiner leva `lab-horizontal-collapse`, o botão `lab-horizontal-toggle` e o
  resumo `lab-horizontal-summary`; `{% block extra_css %}` ganha, sem
  JavaScript, a regra abaixo. O ramo agrupado não recebe essas classes nem a
  regra. Evidência: `test_card_horizontal.py` (classes presentes no card
  horizontal colapsado, ausentes no agrupado colapsado; regra presente no
  `<style>` do card); a prova por largura real é do S3 (`../verification.md`).

  ```css
  @media (min-width: 992px) {
    .lab-horizontal-collapse.collapse:not(.show) {
      display: block;
    }
    .lab-horizontal-toggle,
    .lab-horizontal-summary {
      display: none;
    }
  }
  ```

- R3: `test_card_horizontal.py` cobre: horizontal até o limite (linha visível,
  sem controle de expansão, sem `h4`/`ul`, texto igual à linha esperada);
  horizontal acima do limite (controle `aria-expanded="false"`,
  `aria-controls`, contêiner `#lab-items-<pk>` presente com a linha, resumo
  `"N resultados"` sem `"·"`, `data-content` completo); fronteira 110/111;
  conteúdo hostil escapado no HTML e verbatim no `data-content`; travas
  `CARD_HORIZONTAL_CHAR_LIMIT == 110`; orçamento de três consultas.
  `test_presentation_grouping.py` e `test_presentation.py` verdes sem
  alteração de asserção. Em `test_horizontal_presentation.py`, a exceção
  prevista na lista de arquivos volta a valer para a emenda: a referência de 17
  itens (172 caracteres) fica acima do limite, portanto `lab_collapsed=True` e
  `lab_summary == "17 resultados"`; nenhuma outra asserção muda.
- R4: README do app descreve o card nos dois layouts, o limite de 110
  caracteres e a regra responsiva; `markdownlint-cli2` limpo; `openspec
validate update-labs-format --strict` verde.

## Allowed files and blast radius

Novos arquivos permitidos:

- `apps/labresults/tests/test_card_horizontal.py`.

Integrações permitidas:

- `apps/events/templates/events/partials/event_card_labresult.html` (inclusive
  `{% block extra_css %}` com `<style>` escopado, se necessário).
- `apps/labresults/services/presentation.py` (constante, `lab_collapsed`,
  `lab_summary`; nenhuma mudança em `render_*`, `group_items`,
  `uses_horizontal_layout`, `result_label`).
- `apps/labresults/tests/test_horizontal_presentation.py`, somente se alguma
  asserção escrita em S1 tiver fixado `lab_collapsed`/`lab_summary` no layout
  horizontal (S1 não deve tê-lo feito).
- `apps/labresults/README.md`.
- O próprio `slice-002-horizontal-card-prompt.md`, checkboxes.

Fora de escopo (não tocar): `patient_timeline.html`, `event_card_base.html`,
`assets/`, `static/`, `webpack.config.js`, `package.json`; `apps/events/views.py`;
`views.py`, modelos, migration, `release_detail.html`; qualquer `services/*`
além de `presentation.py`; handler `.copy-content-btn`; harness
(`scripts/tests/**`, S3).

## Failing-before plan

RED: `test_card_horizontal.py` falha por `ImportError` ao importar
`CARD_HORIZONTAL_CHAR_LIMIT`, porque o card de uma liberação horizontal exibe
`h4`/`ul` em vez de `.lab-horizontal-text`, e porque o resumo de uma liberação
horizontal longa contém `"·"`. Guardar saídas antes de implementar. Para a
emenda E3: a trava `CARD_HORIZONTAL_CHAR_LIMIT == 110` falha (valor atual 180),
a fronteira 110/111 falha e as classes `lab-horizontal-*` não existem no
card.

## Implementation constraints

TDD; menor mudança correta. Lógica no serviço, template só renderiza. Sem
JavaScript novo: usar o Collapse do `bootstrap.min.js` já carregado por
`templates/base.html`. Não persistir estado de expansão. Não alterar texto de
cópia, agrupamento, ordenação nem a regra do layout agrupado entregues antes.
Manter o fallback legado tipo 4 inalterado. Funções de produção definidas ou
modificadas ≤ 25 linhas neste slice, conferidas por contagem AST no relatório
(`end_lineno - lineno + 1`); métodos de teste seguem os limites padrão do
projeto. `presentation.py` abaixo de 300 linhas. Sem `Any` novo sem
justificativa.

Ambiente de execução: o container `eqmd_dev` monta outro checkout
(`/projects/dev/eqmd`, branch `main`) em `/app`. Não use `./scripts/test.sh`,
`./scripts/typecheck.sh` nem grave em `/app`. Execute testes, `ruff` e `mypy`
pelo helper de snapshot indicado no brief (`slice-run.sh` abaixo), que renova
em `/tmp` do container uma cópia deste worktree e executa lá.

## Validation

Focused:

```bash
slice-run.sh test \
  apps.labresults.tests.test_card_horizontal \
  apps.labresults.tests.test_horizontal_presentation \
  apps.labresults.tests.test_presentation_grouping \
  apps.labresults.tests.test_presentation \
  apps.events
slice-run.sh mypy apps/labresults/services/presentation.py
slice-run.sh ruff check apps/labresults/services/presentation.py
slice-run.sh ruff format --check \
  apps/labresults/services/presentation.py \
  apps/labresults/tests/test_card_horizontal.py
openspec validate update-labs-format --strict
```

Gates obrigatórios: AGENTS e coding standards; `slice-run.sh test
apps.labresults apps.events`; `ruff format --check` em todo arquivo Python
alterado (o CI o exige para arquivos alterados; arquivo que já não estava
formatado no HEAD é formatado por inteiro); `markdownlint-cli2` nos `.md`
tocados. O `mypy` de `apps/labresults` termina com um erro pré-existente em
`tests/test_presentation_grouping.py:276`, fora do slice; erro adicional é
bloqueio. Sem
evidência de runtime neste slice: a verificação em browser é S3
(`../verification.md`). Não usar dados reais.

## Acceptance criteria

- [ ] R1: limite de caracteres, `lab_collapsed` e resumo só com a contagem no
      layout horizontal; regra agrupada inalterada; sem query extra.
- [ ] R2: card com a linha horizontal, Collapse, `aria-expanded`/`aria-controls`,
      ações e badge fora, sem JavaScript novo.
- [ ] R3: testes do card verdes, incluindo a fronteira 110/111 e o escape;
      suítes existentes verdes sem alteração de asserção, salvo a exceção
      prevista.
- [ ] R4: README atualizado; Markdown lint e `openspec validate` limpos.
- [ ] R5: classes `lab-horizontal-*` e regra CSS a partir de 992 px, sem
      JavaScript e só no ramo horizontal.

## Escalation and evidence report

Retornar `BLOCKED_NEEDS_DECISION` se houver contradição entre proposal, design
e spec; necessidade de JavaScript novo, de alterar `patient_timeline.html`,
assets/bundle, `apps/events/views.py` ou arquivo fora da lista; se o Collapse
não estiver disponível no template base; ou se um teste existente precisar
mudar de asserção. Relatório `/tmp/sirhosp-slice-lab-009-report.md`: status,
R→evidência, arquivos, RED/GREEN, comandos/exit codes, limitações e decisões
pendentes.

## Worker handoff

Implementar somente S2 após autorização e S1 aceito. Reconstruir contexto
pelas referências, seguir AGENTS, produzir evidências e parar. Não atualizar
`tasks.md`, outros slices, commit, push, merge ou archive. Ao concluir,
retornar `READY_FOR_REVIEW` e
`REPORT_PATH=/tmp/sirhosp-slice-lab-009-report.md`; se algum gate obrigatório
estiver bloqueado, retornar o bloqueio com evidência.
