# Design: add-lab-clinical-grouping-and-card-collapse

## Contexto

- Três ordenações independentes hoje: `attach_lab_presentation`
  (`order_by("current_name", "external_result_id")`), `release_detail`
  (mesmo `order_by` duplicado) e `build_copy_text` (`sorted` em Python,
  reconsulta o banco). Dois construtores de texto de cópia: o inline em
  `attach_lab_presentation` (usado pelo card) e `build_copy_text` (usado só
  pelos testes como oráculo). A tela de detalhe não tem botão de copiar.
- O hgproxy computa a classificação **em leitura**, a partir de `exam_name`,
  por um catálogo em código (`catalog.py`). Não persiste, não gera revisão nem
  evento `updated` quando o catálogo muda. Portanto `exam_group` é um rótulo
  derivado e mutável, não um fato clínico imutável como `exam_name`,
  `value_text` e `published_at`.
- O parser do EquipeMed (`contracts.py::_parse_item`) só lê chaves conhecidas;
  campos extras são ignorados. Não há `JSONField` em `apps/labresults`.
- `bootstrap.min.js` (todos os plugins) é carregado globalmente por
  `templates/base.html:78`; o Collapse já é usado em `patient_timeline.html`
  (`#mobile-filters`). O handler `.copy-content-btn` é delegado em
  `document` e lê `data-content` do botão — independe da visibilidade dos
  itens.

## Decisões

### D1 — Campos opcionais na fronteira, fora da identidade do item

`RemoteRevisionItem` ganha `exam_group`, `exam_group_label`,
`exam_group_order` e `exam_item_order`, todos `None` por padrão, lidos por
`_opt_str` e por um novo `_opt_int(minimum=0)`, e declarados com
`field(compare=False, default=None)`. Consequências: payload sem os campos
(hgproxy anterior) parseia como hoje; a igualdade do dataclass usada em
`conflicting_duplicate_in_snapshot` (`bootstrap.py`, `enrichment.py`) não
passa a depender da classificação.

### D2 — Classificação somente na projeção atual

As quatro colunas vivem em `LaboratoryResult` (nullable), junto de
`current_name`/`current_value`. `LaboratoryResultRevision` não muda.
Regras de ciclo de vida:

- Escritas na criação do item e reescritas **somente** junto com
  `current_name`/`current_value` quando `update_current=True`.
- `decide_existing_revision` mantém o tuple `(name, value, published_at)`.
  Mesma revisão reentregue com classificação diferente é `unchanged`: sem erro,
  sem rollback de página, sem `last_content_update_at`.

Motivo: uma reclassificação do catálogo na origem não pode paralisar a
sincronização (`revision_payload_conflict` rolaria back a página a cada tick),
nem congelar em auditoria imutável "o que o classificador pensou no dia da
importação".

### D3 — Nenhum catálogo local

O EquipeMed nunca calcula grupo, ordem ou rótulo. Ausente/`NULL` vira "Outros"
(`999`) **apenas na apresentação**, nunca por backfill inventado. Duplicar o
catálogo (NFKD, casefold, aliases `ttpa`/`kptt`) seria uma terceira fonte de
verdade, contrariando o objetivo da change da origem.

### D4 — Um módulo de apresentação, uma chave, um renderizador

Em `services/presentation.py`:

- `UNCLASSIFIED_LABEL = "Outros"` e `UNCLASSIFIED_ORDER = 999`; `ItemGroup(label,
items)` representa cada seção ordenada.
- `group_sort_key(result)` → `(999 if go is None else go, 999 if io is None
else io, current_name, str(external_result_id))`, tratando
  `exam_group_label` `None`/vazio/whitespace como `"Outros"` com ordem `999`.
  Ordenação em Python em todas as superfícies; o `order_by` do queryset passa a
  ser apenas a ordem estável de pré-carregamento.
- `group_items(items)` → lista ordenada por `(effective_order, effective_label)`
  de `ItemGroup(label, items)`; ausente e `999` real fundem-se em uma única
  seção `"Outros"`.
- `render_result_lines(items)` → `[label]` quando há mais de um grupo, depois
  `Nome: Valor` por item. `render_release_lines(items, released_at)` prefixa
  `copy_header`.
- `build_copy_text(release)` e `attach_lab_presentation` consomem o mesmo
  renderizador (o bloco inline duplicado é removido); `attach_lab_presentation`
  também anexa `event.lab_groups` (de `group_items(event.lab_items)`) para o
  card renderizar grupos em S2 sem reagrupar; `release_detail` recebe `groups`
  de `group_items` e `copy_text` do mesmo renderizador.

Orçamento de consultas preservado (`test_timeline_queries_bounded_not_per_card`
fixa ≤3): o agrupamento é puro, sobre itens já pré-carregados.

### D5 — Formato do texto de cópia

Cabeçalho de grupo entre colchetes, em linha própria, sem linhas em branco;
suprimido quando a liberação tem um único grupo. Colchetes porque um
`value_text` multiline pode conter uma linha solta igual a um rótulo
(`test_multiline_value_preserved_visually_and_escap`); só linhas com
`[...]` são cabeçalhos. O rótulo chega verbatim da origem. Exemplo:

    Resultados laboratoriais — 05/12/2026 07:30
    [Hemograma]
    Hemácias: 4,52
    Hemoglobina: 12,3
    [Eletrólitos]
    Sódio: 138
    [Outros]
    PCR: 3,2

### D6 — Card colapsável com limite

- `CARD_INLINE_ITEM_LIMIT = 4` em `presentation.py`. Até 4 itens: lista
  inline como hoje. Acima: Bootstrap Collapse fechado por padrão.
- Estado fechado mostra `lab_summary` (`"14 resultados · Hemograma,
Eletrólitos, Função Renal"`, rótulos únicos na ordem clínica) e o botão de
  alternância com `aria-expanded="false"`, `aria-controls` apontando para
  `#lab-items-<event.pk>`; rótulo "Ver resultados" / "Ocultar resultados".
- "Ver detalhes", "Copiar resultados" (`data-content` com o texto completo
  agrupado) e o badge "Atualizado em…" ficam **fora** do collapse.
- `event.lab_collapsed` e `event.lab_summary` são calculados em
  `attach_lab_presentation`; o template só decide renderização.
- Sem JavaScript próprio; `patient_timeline.html`, `assets/` e bundle não
  mudam. O estado não persiste entre re-renderizações (fechado é o padrão).

### D7 — Alternativas avaliadas

<!-- markdownlint-disable MD013 -->

| Alternativa                              | Motivo da rejeição                                                                                                                     |
| ---------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| `<details>/<summary>`                    | Funciona sem JS, mas é inconsistente com o Collapse já usado na timeline, sem animação e mais difícil de estilizar no padrão Bootstrap |
| Modal/popover                            | Duplica a tela de detalhe, exige marcação em `extra_html`, mais pesado                                                                 |
| Resumo + link para detalhe, sem expandir | Esconde dado atrás de navegação; o contrato S1 mostra os itens no card                                                                 |
| Colapsar sempre                          | Adiciona clique e mais espaço vertical que os próprios itens no caso comum de 2–3 exames                                               |
| Catálogo espelhado localmente            | Terceira fonte de verdade; drift de normalização/aliases                                                                               |

<!-- markdownlint-enable MD013 -->

### D8 — Migration aditiva, sem backfill

`0003_laboratoryresult_clinical_group.py` adiciona `exam_group`
(CharField 50), `exam_group_label` (CharField 100), `exam_group_order` e
`exam_item_order` (PositiveIntegerField), todos `null=True, blank=True`. Sem
índice
(a ordenação é em memória por liberação). Sem data migration. Criar o arquivo
está no escopo; aplicar no dev compartilhado exige aprovação explícita.

## Riscos e trade-offs

- **Classificação obsoleta:** se o catálogo da origem mudar, linhas já
  importadas mantêm o grupo antigo até ganhar nova revisão com mudança de
  conteúdo. Aceito e documentado: o impacto é cosmético (ordem/agrupamento),
  nunca clínico nem de sincronização.
- **Bundle/harness:** a fixture do harness tem 3 itens, portanto permanece
  inline após o collapse; os cenários existentes não mudam de visibilidade.
  `innerText` de conteúdo em `display:none` ainda inclui o texto, logo os
  cenários antigos não provam visibilidade — o cenário `collapse` afirma
  `aria-expanded` e visibilidade explicitamente.
- **Limites de arquivo:** ver plano abaixo; `releases.py` cruza 450 com a
  mudança e **exige** a extração descrita.

## Plano de divisão de arquivos

<!-- markdownlint-disable MD013 -->

| Arquivo                                          | Hoje | Ação                                                                                                                                                                                                                                          |
| ------------------------------------------------ | ---- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `services/releases.py`                           | 438  | Extrair `_MaterializedItem`, `_normalize_single_item`, `_normalize_items`, `bootstrap_mutation_status`, `materialize_release_with_stats`, `materialize_release` para `services/materialization.py`; `releases.py` reexporta os nomes públicos |
| `contracts.py`                                   | 416  | Fica abaixo de 450 com a mudança; plano de extrair `_parse_*` para `services/schema.py` permanece no README                                                                                                                                   |
| `tests/helpers.py`                               | 437  | `**extra` em `make_items`, `make_revision_payload` e `make_feed_change`; novos builders, se necessários, em `tests/grouping_helpers.py`                                                                                                       |
| `tests/test_presentation.py`                     | 287  | Não crescer além de 300; casos novos em `tests/test_presentation_grouping.py`                                                                                                                                                                 |
| `tests/browser_fixture.py`                       | 408  | Só despacha o estágio novo; builders/estágio em `tests/browser_grouping_fixture.py`                                                                                                                                                           |
| `scripts/tests/laboratory_browser/scenarios.mjs` | 308  | Exporta `openAuthenticatedTimeline`; cenário novo em `scenarios_collapse.mjs`                                                                                                                                                                 |

<!-- markdownlint-enable MD013 -->

## Migration Plan

1. S1 cria a migration e roda a suíte no banco de teste (`./scripts/test.sh`
   aplica migrations no banco de teste; `--keepdb` aplica as pendentes).
2. Aplicar no dev compartilhado só após aprovação do operador, separada da
   revisão do slice.
3. Rollback: reverter a migration remove apenas as quatro colunas; nenhuma
   outra tabela depende delas.
