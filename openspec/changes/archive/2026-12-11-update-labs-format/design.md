# Design: update-labs-format

## Contexto

- **Cadeia dos dados.** `contracts.py::_build_remote_item` →
  `checkpoints.py::_to_release_items` →
  `materialization.py::_MaterializedItem` → `releases.py`
  (`_create_result_with_revision`, `_update_result_projection`) → projeção
  `LaboratoryResult` → `services/presentation.py` → três superfícies: card
  (`attach_lab_presentation`, consumido por `apps/events/views.py`), detalhe
  (`views.py::release_detail`) e o atributo `data-content` do botão "Copiar
  resultados".
- **A ordem pedida já existe.** `group_items` e `group_sort_key` ordenam por
  `(exam_group_order, exam_item_order, current_name, external_result_id)`, com
  ausente/`NULL` em "Outros" (`999`) no fim. Card, detalhe e cópia já consomem
  o mesmo renderizador (`render_release_lines`), com orçamento de três
  consultas por timeline (`test_presentation`, `test_presentation_grouping`).
- **Semântica do campo na origem.** `exam_short_name` é derivado em leitura por
  `catalog.short_exam_name(exam_name)`; fora da convenção devolve o próprio
  `exam_name`, byte a byte. Nunca é nulo nem vazio. A tabela tem 20 abreviações
  para 25 rótulos. Medidos no catálogo vigente contra uma liberação-tipo do
  owner, 17 dos 19 rótulos ficam curtos; `HEMÁCIAS` e `FÓSFORO` ficam com o
  nome completo. Atualizações da tabela não geram revisão nem evento no feed.
- **Metadados são congelados na escrita.** O EquipeMed só relê o snapshot no
  bootstrap (uma vez por contexto) e no enriquecimento de liberações novas.
  Reentrega da mesma revisão é `unchanged` e não regrava a classificação
  (spec "Reclassification is not a conflict").
- **Limite atual do card.** `CARD_INLINE_ITEM_LIMIT = 4`: acima de quatro
  itens a lista entra em Bootstrap Collapse fechado, com resumo
  `"N resultados · Grupos"`. O Collapse e o handler `.copy-content-btn` já vêm
  de `templates/base.html`, sem JavaScript próprio.
- **Vocabulário.** "Inline" já significa "não colapsado" em
  `CARD_INLINE_ITEM_LIMIT`. Para não ambiguar, os layouts são nomeados
  **horizontal** (novo) e **agrupado** (atual).

## Decisões

### D1 — Campo opcional na fronteira, fora da identidade do item

`RemoteRevisionItem` ganha `exam_short_name: str | None`, lido por `_opt_str`
e declarado com `field(compare=False, default=None)`. Payload sem o campo
(hgproxy anterior) parseia como hoje; tipo inválido levanta
`LabSchemaError("invalid_schema")`, como nos demais campos opcionais; a
igualdade usada em `conflicting_duplicate_in_snapshot` não passa a depender do
nome curto.

### D2 — Nome curto somente na projeção atual

`LaboratoryResult.exam_short_name` é `CharField(max_length=500, null=True,
blank=True)`. O `max_length` é o mesmo de `current_name` porque o fallback da
origem é o próprio nome. O valor é repassado por `_to_release_items`,
`_MaterializedItem`, `_RevisionItem`, `_create_result_with_revision` e
`_update_result_projection`. `LaboratoryResultRevision` não muda.

Ciclo de vida idêntico ao da classificação: escrita na criação; reescrita
somente junto de `current_name`/`current_value` quando `update_current`;
reentrega idêntica com nome curto diferente é `unchanged`, sem erro e sem
`last_content_update_at`. `preview.py` não muda (o dry-run não persiste
metadados de apresentação).

### D3 — "Disponível" é decisão de contrato, avaliada por liberação

`uses_horizontal_layout(items)` é `True` somente quando há ao menos um item e
**todos** têm `exam_short_name is not None`. `NULL` significa "a origem não
forneceu": hgproxy anterior ou linha importada antes desta change.

`result_label(result)` devolve `exam_short_name` quando ele tem algum caractere
que não seja espaço; caso contrário devolve `current_name`.

Três leituras de "disponível" foram avaliadas:

<!-- markdownlint-disable MD013 -->

| Leitura                                                | Resultado                                                                                                                                                   |
| ------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Por item: horizontal só para itens abreviados          | `exam_short_name == exam_name` é ambíguo entre "sem abreviação" e "já é sigla" (RDW, VCM, HCM, TP, TTPa, PCR); produziria layouts mistos na mesma liberação |
| Por liberação: só se todos tiverem abreviação          | Hemácias está em quase todo hemograma; praticamente nenhuma liberação ficaria horizontal                                                                    |
| **Por contrato (adotada): `NULL` degrada a liberação** | Item sem abreviação aparece com o nome completo dentro da linha; uma liberação nunca mistura os dois layouts                                                |

<!-- markdownlint-enable MD013 -->

### D4 — Um renderizador, dois layouts

`render_release_lines(items, released_at)` mantém a assinatura e passa a
despachar pelo layout: horizontal → `[copy_header(released_at),
render_horizontal_line(itens ordenados)]`; agrupado → inalterado. Nos dois
layouts a ordem vem de `group_items` achatada.

Funções puras novas em `presentation.py`: `uses_horizontal_layout`,
`result_label` e `render_horizontal_line`.

`attach_lab_presentation` anexa `event.lab_horizontal` (bool) e
`event.lab_horizontal_text` (a linha de itens, sem cabeçalho) e os limpa em
`_clear_lab_event`; `lab_copy_text` continua saindo do mesmo renderizador.
`release_detail` recebe `horizontal_layout` e `horizontal_text` no contexto.
Template só renderiza.

### D5 — Formato horizontal do texto de cópia

<!-- markdownlint-disable MD013 -->

```text
Resultados laboratoriais — 08/12/2026 18:40
HEMÁCIAS: 3,35; Hb: 9,8; Ht: 30,1; VCM: 90; HCM: 29,2; CHCM: 32,5; RDW: 12,1; Plq: 230; Leuco: 7.940; Na: 136; K: 4,4; Ca: 8,7; Mg: 2,1; FÓSFORO: 3,2; Ur: 43; Cr: 1,3; BT: 0,3; BD: 0,1; BI: 0,2;
```

<!-- markdownlint-enable MD013 -->

- Linha 1: cabeçalho atual, inclusive a regra de segundos/microssegundos.
- Linha 2: `f"{rótulo}: {valor}"` por item, unidos por `"; "`, terminados por
  `";"` (decisão do owner).
- Sem títulos de grupo. Valores verbatim: quebra de linha, `;`, `<`, aspas.
- A ambiguidade inerente ao formato plano (valor contendo `"; "` ou quebra de
  linha) é aceita; o formato agrupado tem a mesma ambiguidade com `": "`.
- Liberação sem itens: layout agrupado, só cabeçalho, como hoje.
- `build_copy_text`, card e detalhe continuam produzindo o mesmo texto.

### D6 — Card: linha compacta e colapso por tamanho

- No layout horizontal o card renderiza `<p class="lab-horizontal-text">` com
  `event.lab_horizontal_text` e `white-space: pre-wrap` (preserva quebra de
  linha em valores e permite a quebra natural da linha).
- `CARD_HORIZONTAL_CHAR_LIMIT = 180` (valor inicial). No layout horizontal,
  `event.lab_collapsed` é `len(lab_horizontal_text) > limite`. É um proxy de
  quatro linhas em tela estreita (da ordem de 40 a 45 caracteres por linha a
  360 px); em desktop a mesma linha ocupa cerca de duas, então quase nada
  colapsa.
- Resumo colapsado no layout horizontal: só a contagem (`"17 resultados"`).
  No agrupado: inalterado (`"N resultados · Grupos"`), com
  `CARD_INLINE_ITEM_LIMIT = 4`.
- "Ver detalhes", "Copiar resultados" e o badge "Atualizado em…" continuam
  fora do collapse; sem JavaScript novo.
- O limite é confirmado em Chrome real a 360 px em S3 (`verification.md`):
  a liberação-referência do owner (17 itens, ~165 caracteres) deve ocupar até
  quatro linhas e uma linha longa (~350 caracteres) deve ocupar cinco ou
  mais. Contradição → `BLOCKED_NEEDS_DECISION` com as medidas; não há
  ajuste silencioso da constante.

### D7 — Detalhe

- "Resultados atuais": com `horizontal_layout`, um
  `<p class="lab-horizontal-text">` com `horizontal_text`, sem títulos de
  grupo; caso contrário, inalterado.
- "Histórico de revisões observadas": inalterado. Continua agrupado por grupo
  (títulos quando há mais de um), com nomes completos e a mesma ordem. É a
  superfície onde o nome completo segue legível quando a abreviação não
  bastar.
- O botão de copiar e seu `data-content` carregam o mesmo texto do card.

### D8 — Migration aditiva, sem backfill

`0004_laboratoryresult_exam_short_name.py` adiciona `exam_short_name`
(`CharField(max_length=500, null=True, blank=True)`). Sem índice (não participa
de filtro nem ordenação) e sem data migration. Criar o arquivo está no escopo;
aplicar no dev compartilhado exige aprovação explícita.

### D9 — Rollout e compatibilidade

- Sem dependência de ordem de deploy: hgproxy sem o campo → `NULL` → layout
  agrupado.
- Para o layout horizontal aparecer, o hgproxy em produção precisa servir
  `exam_short_name` (commit `7eb77f4` ou posterior) antes das liberações que
  se quer no formato novo. O que já foi importado não muda.
- Durante a transição, a timeline de um paciente internado mistura liberações
  antigas (agrupadas) e novas (horizontais) até a alta.
- Release de patch, sem etapa especial de deploy.

## Alternativas avaliadas

<!-- markdownlint-disable MD013 -->

| Alternativa                                       | Motivo da rejeição                                                                                                                                             |
| ------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Tabela de abreviações local, derivada em leitura  | Retroativa e sem migration, mas segunda fonte de verdade (NFKD, caixa, aliases); contraria a spec "No local clinical catalog" e o objetivo da change da origem |
| Medir linhas no navegador com JavaScript          | Exato por viewport, mas adiciona JS a um card cujo contrato é sem JavaScript próprio; o proxy por caracteres resolve a tela estreita com evidência de browser  |
| `line-clamp` mostrando as primeiras quatro linhas | O Bootstrap Collapse alterna `.collapse`/`.show` no alvo (esconde tudo); manteria dois mecanismos de colapso                                                   |
| Tooltip com nome completo por item                | Nome completo continua no histórico do detalhe; adiado até necessidade real                                                                                    |
| Cabeçalho `Lab (dd/mm):`                          | A spec exige data e hora; a timeline separa liberações por minuto. Cabeçalho mantido                                                                           |
| Backfill nesta change                             | Requer reler a origem por paciente; escopo e risco separados. Linhas antigas seguem legíveis no layout agrupado                                                |
| Reaproveitar `CARD_INLINE_ITEM_LIMIT`             | "Inline" já significa "não colapsado"; constante nova evita ambiguidade                                                                                        |

<!-- markdownlint-enable MD013 -->

## Riscos e trade-offs

- **Nome curto obsoleto:** correções na tabela da origem não alcançam linhas
  já gravadas; só com nova revisão de conteúdo ou backfill futuro. O impacto é
  cosmético (rótulo mais longo), nunca clínico nem de sincronização.
- **Timeline mista na transição:** aceito; some com as internações vigentes.
- **Cobertura da tabela:** `HEMÁCIAS`, `FÓSFORO`, TGO, TGP etc. ficam com o
  nome completo até a origem adicioná-los.
- **Proxy de linhas:** validado em S3 a 360 px; contradição escala para o
  owner em vez de ajuste silencioso.
- **Ambiguidade do formato plano:** aceita; valores seguem verbatim.
- **Mobile:** linha de 13 a 27 itens ocupa várias linhas em tela estreita e
  não há tooltip no toque; o nome completo fica no histórico do detalhe.

## Plano de divisão de arquivos

<!-- markdownlint-disable MD013 -->

| Arquivo                                                           | Hoje | Ação                                                                                                                               |
| ----------------------------------------------------------------- | ---- | ---------------------------------------------------------------------------------------------------------------------------------- |
| `apps/labresults/contracts.py`                                    | 439  | +2 linhas (~441). A extração de `_parse_*` prevista no README não é disparada por um único campo; qualquer campo adicional a exige |
| `apps/labresults/services/presentation.py`                        | 192  | Fica em ~240, abaixo de 300                                                                                                        |
| `apps/labresults/services/checkpoints.py`                         | 406  | +1 linha                                                                                                                           |
| `apps/labresults/services/releases.py`                            | 374  | ~+10 linhas                                                                                                                        |
| `apps/labresults/services/materialization.py`                     | 167  | ~+6 linhas                                                                                                                         |
| `apps/labresults/templates/labresults/release_detail.html`        | 179  | ~+12 linhas                                                                                                                        |
| `apps/events/templates/events/partials/event_card_labresult.html` | 90   | ~+25 linhas                                                                                                                        |
| `apps/labresults/tests/test_presentation.py`                      | 288  | Não cresce: casos novos em `test_horizontal_presentation.py` e `test_card_horizontal.py`                                           |
| `apps/labresults/tests/test_presentation_grouping.py`             | 335  | Sem alteração: continua oráculo do layout agrupado                                                                                 |
| `apps/labresults/tests/helpers.py`                                | 444  | Sem alteração: `exam_short_name` entra por `**extra`                                                                               |
| `apps/labresults/tests/browser_fixture.py`                        | 432  | Só despacha o estágio novo; estágio em `browser_horizontal_fixture.py`                                                             |
| `scripts/tests/laboratory_browser/scenarios.mjs`                  | 383  | `buildExpectedCopyText` com ~+10; cenário novo em `scenarios_horizontal.mjs`                                                       |

<!-- markdownlint-enable MD013 -->

## Migration Plan

1. S1 cria a migration; `./scripts/test.sh` aplica migrations no banco de
   teste (`--keepdb` aplica as pendentes).
2. Aplicar no dev compartilhado só após aprovação do operador, separada da
   revisão do slice.
3. Rollback: reverter a migration remove apenas a coluna nullable; nenhuma
   outra tabela depende dela.

## Emendas durante a execução

### E1 — Extração dos decodificadores JSON de `contracts.py` (2026-12-11)

A execução do S1 mostrou que o plano de divisão acima estava errado para
`contracts.py`. Para manter `_build_remote_item` em até 25 linhas após o campo
novo, a correção da revisão 1 levou o arquivo a 465 linhas; uma versão mais
compacta dos helpers ficaria perto de 458, ainda acima de 450. As duas regras
não cabem juntas nesse arquivo sem tirar código dele, e o README do app já
previa extrair os decodificadores JSON "caso novos contratos sejam
adicionados" — o que esta change fez.

Decisão do owner (D3): executar a extração dentro do S1, com uma rodada extra
de correção e revisão autorizada além do limite de duas.

- `apps/labresults/services/schema.py` passa a conter os decodificadores
  privados (`_req_*`, `_opt_*`, `_parse_dt`, `_as_dict`, `_parse_meta`,
  `_build_*`, `_parse_item`, `_parse_feed_change`) e os parsers públicos
  (`parse_snapshot_page`, `parse_feed_page`).
- `contracts.py` mantém DTOs, erros, `JsonDict`, constantes,
  `HgproxyClientConfig` e `HttpResponse`, e continua exportando os dois
  parsers públicos. `schema.py` importa os DTOs e os erros de `contracts.py`;
  para não criar import circular, `contracts.py` só referencia `schema.py`
  depois das definições dos DTOs (import ao fim do módulo ou wrapper com
  import local), sem `# noqa` novo sem justificativa.
- Nenhum importador muda: os 29 arquivos que importam
  `apps.labresults.contracts` só usam nomes públicos.
- Sem mudança de comportamento, de ordem de validação, de mensagem ou de
  código de erro. Funções movidas sem alteração de conteúdo não contam como
  modificadas para a regra de 25 linhas.
- A linha de `contracts.py` no plano de divisão acima fica superada por esta
  emenda.

### E2 — Escopo da regra de 25 linhas (2026-12-11)

A revisão 3 aplicou ao pé da letra a restrição do contrato de S1 ("Funções ≤ 25
linhas neste slice") a seis métodos de teste novos, com 26 a 30 linhas. O
owner decidiu (D4) que a regra vale para funções de produção definidas ou
modificadas pelo slice: é a leitura das revisões 1 e 2, a do slice anterior do
agrupamento, aceito com a mesma cláusula e métodos de teste de 32 e 40 linhas,
e os métodos ficam abaixo do limite recomendado do projeto (40 linhas). Os
contratos de S1, S2 e S3 passam a dizer "funções de produção".

### E3 — Limite calibrado em browser e colapso responsivo (2026-12-11)

A medição real do S3 (Chrome, viewport de 360 px) mostrou cerca de 29
caracteres por linha no card: a liberação-referência do owner (17 itens, 172
caracteres) ocupa 6 linhas, e uma linha de 367 caracteres ocupa 12; a 1280
px, 2 e 3 linhas. O proxy de 180 caracteres nunca poderia valer "quatro
linhas a 360 px", e a liberação-referência fica aberta (limite ≥ 172) ou
colapsada (limite < 172) sem intermediário.

Decisão do owner (D5, opção 2b): o limite passa a `CARD_HORIZONTAL_CHAR_LIMIT
= 110` (quatro linhas a 360 px com margem), e o card ganha uma regra CSS, sem
JavaScript e só para o layout horizontal: a partir de 992 px de largura o texto
horizontal fechado é sempre mostrado, e o botão de expandir e o resumo ficam
ocultos. Resultado: a liberação-referência colapsa no celular (6 linhas, acima
da regra) e fica aberta no desktop (2 linhas). O limite continua sendo do
servidor; a regra CSS só decide a apresentação por largura.

- Ganchos de classe no ramo horizontal colapsado do card:
  `lab-horizontal-collapse` no contêiner, `lab-horizontal-toggle` no botão e
  `lab-horizontal-summary` no resumo; regra em `{% block extra_css %}` com
  `@media (min-width: 992px)`. O ramo agrupado não muda.
- O S2 é reaberto para a correção (constante, testes, CSS do card, README), com
  uma rodada de revisão dentro do seu orçamento; o S3 continua depois, com
  fixtures proporcionais ao limite e critério reescrito em `verification.md`.
- As afirmações de D6 sobre 180 caracteres e "cerca de 45 caracteres por
  linha" ficam superadas por esta emenda.
