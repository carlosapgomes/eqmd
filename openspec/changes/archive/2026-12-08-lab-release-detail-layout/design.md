# Design: lab-release-detail-layout

## D1 — Espelhar o esqueleto das páginas de detalhe clínicas

O template passa a seguir `dailynotes/dailynote_detail.html` (mesmo esqueleto
em `simplenotes`, `dischargereports`, `historyandphysicals`): `<nav
aria-label="breadcrumb">` com `Timeline do Paciente`
(`apps.patients:patient_events_timeline`, `patient_id=release.patient.id`) e
item ativo `<paciente> - <liberação>`; cabeçalho desktop (`d-none d-lg-flex`,
`h2` com ícone) e móvel (`d-lg-none`, `h3`, `mobile-action-buttons`) com as
ações copiar e Voltar; contexto do paciente pelo partial compartilhado
`components/_patient_context_summary.html` (ids de collapse distintos por
breakpoint, como nas demais páginas); metadados da liberação em cartão
(liberação, "Importado automaticamente pelo sistema", "Criado por: Sistema —
Laboratório", badge `Atualizado em…`); conteúdo em `card shadow-sm` com
`card-header bg-medical-light`. Título da página no padrão `<Título> -
<paciente>`.

## D2 — Uma só cópia do conteúdo

Diferente de `dailynote_detail.html`, que duplica o cartão de conteúdo por
breakpoint, o detalhe laboratorial renderiza valores atuais e histórico **uma
vez** (cartões responsivos). Só o cabeçalho e o contexto do paciente têm
variante desktop/móvel. O wrapper `div.container` dentro de `app_content` é
mantido porque o cenário `collapse` do harness localiza
`main .container .copy-content-btn`.

## D3 — Histórico em cartão colapsado, sem JavaScript

Cartão no fim da página; o `card-header` é um `<button type="button"
data-bs-toggle="collapse" data-bs-target="#lab-revision-history"
aria-expanded="false" aria-controls="lab-revision-history">` com o título
"Histórico de revisões observadas" e ícones `bi-chevron-down/up` trocados por
CSS via `[aria-expanded]` (o Bootstrap mantém o atributo), em
`{% block extra_css %}` escopado — mesma técnica do card colapsável da
timeline. O corpo é `<div class="collapse" id="lab-revision-history">`; o
miolo é o atual (grupos na ordem clínica, itens na posição atual, linhas com
revisão, nome/valor, publicação, importação, ator técnico e liberação). O
cartão aparece sempre: mesmo com uma única revisão por item carrega a
proveniência (publicação, importação, ator).

## D4 — Especificação

- MODIFIED "Consultable immutable revision history": valores atuais visíveis
  sem interação; histórico sob demanda, agrupado como os valores atuais; grupo
  único sem cabeçalhos nas duas seções.
- ADDED "Result detail follows the shared detail page layout": breadcrumb,
  retorno, contexto do paciente, metadados, ação de copiar no cabeçalho, sem
  ações de escrita e sem JavaScript de página.

## D5 — Harness em Chrome real

`body.innerText()` ignora conteúdo de `.collapse:not(.show)`
(`display: none`); por isso os cenários `initial`, `correction` e
`command` chamam `expandDetailHistory(page, check)` antes de ler o detalhe:
exige `aria-expanded="false"` e invisibilidade, clica no controle, espera
`.show`, exige `aria-expanded="true"` e visibilidade. O cenário `correction`
lê o texto antes de expandir para provar que valores atuais aparecem e linhas
de revisão não. O cenário `collapse` passa a ler cabeçalhos/itens atuais em
`#lab-current-results` (o corte anterior no `h2` "Histórico" deixa de
existir com os títulos em `card-title`). Testes Django
(`test_release_detail_layout.py`) provam a estrutura no HTML.

## D6 — Acessibilidade

Breadcrumb com `aria-label="breadcrumb"` e `aria-current="page"`; controle do
histórico com `aria-expanded`/`aria-controls`; um único `h1`; títulos de
seção em `h2`, grupos em `h3`, itens do histórico em `h4`.
