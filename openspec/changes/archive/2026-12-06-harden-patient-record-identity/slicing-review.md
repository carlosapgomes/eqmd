# Revisão de slices — OpenSpec Vertical Change Writer

## Resultado

**CONFIRMED_WITH_CONTRACT_IMPROVEMENTS**: manter quatro slices sequenciais.
Não foram alterados escopo, specs, design, ADR ou decisões clínicas. Nenhum
código foi implementado e nenhuma tarefa de implementação foi concluída.

A revisão seguiu o skill `openspec-vertical-change-writer`: reconstrução de
contexto por AGENTS, PROJECT_CONTEXT, config OpenSpec, proposal, deltas, design,
tasks, contratos existentes e pontos de integração do código atual.

## Por que quatro, não mais

### S1 — Auditoria de ponta a ponta

Entrega um comando útil ao owner com a comparação pretendida e sem mutação.
Parser, expressão e relatório não são fatias horizontais independentes: juntos
permitem demonstrar o achado no banco sem interferir nos fluxos existentes.
Não antecipar schema ou consumidores de S2/S3.

### S2 — Novas gravações coerentes

Classificação, validação, proteção do admin/signal e comparação dos conflitos
atingem as mesmas portas de identidade. Entregar somente o form numérico
permitiria bypass no admin; entregar apenas a coluna não produz transição
observável; separar lookup de sua nova comparação criaria critérios divergentes.
Manter uma unidade funcional, com regressões de temporários e consolidação.

S2 é maior que S1, mas o critério não é contagem rígida de arquivos. Os arquivos
brownfield devem receber delegação curta, não refactor amplo. O contrato agora
mostra quais testes provam cada requisito, inclusive preservação de created_by
na edição de metadados, cuja implementação atual sobrescreve o autor original.

### S3 — Retificação efetiva, não apenas um marcador

Uma invalidação precisa funcionar no admin, persistir decisão/auditoria e mudar
os consumidores de titularidade de forma coerente. Separar por banco, serviço,
UI e sync deixaria estados incompletos: o número poderia estar liberado na
reserva e continuar bloqueado no sync/lookup, ou uma UI poderia anunciar decisão
sem proteção e trilha atômica.

Histórico e atual são variantes do mesmo fluxo de retificação; sua distinção
permanece explícita em requisitos e testes, sem inferir identidade ou invalidar
outras linhas automaticamente. É a unidade com maior risco: o reviewer deve
exigir todas as provas, não aprovar por existir endpoint ou migration.

### S4 — Garantia final com gate humano

Entrega proteção verificável em PostgreSQL contra duplicação canônica por
concorrência/ORM, com preflight e rollback seguros. Não é uma fatia de banco
sem valor: encerra a limitação concorrente explicitamente assumida na revisão
intermediária. Deve permanecer separada para o owner corrigir os dados antes
de sua integração e ativação.

## Dependências e fronteiras

1. S1 autorizado → auditoria independente de novos campos.
2. S1 aceito → S2 entrega gravações classificadas e protegidas.
3. S2 aceito → S3 entrega retificação completa e consumidores coerentes.
4. S3 aceito **não** autoriza S4 automaticamente.
5. Owner implanta S1–S3, saneia, aprova auditoria e autoriza S4 separadamente.
6. Só então S4 pode começar; release final e migrations persistentes continuam
   sendo operações próprias do owner, não do worker.

Não há paralelismo de escrita ou dispatch de agentes neste planejamento.

## Melhorias realizadas nos contratos

- Adicionadas fronteiras explícitas de entrada/saída a cada slice.
- Incluído `openspec/config.yaml` no pre-read dos quatro contratos.
- Mapeados R1..Rn aos testes/evidências, incluindo negativos, rollback e runtime.
- Reforçado que S2 não termina com só forms/admin e S3 não termina com só schema,
  serviço ou UI: a unidade deve estar funcional e verificável de ponta a ponta.
- Explicitado que criação admin nova de S3 não é antecipada em S2, sem retirar
  a exceção confiável de consolidação já existente.
- S4 exige confirmação humana antes de editar código, não apenas antes do deploy.
- Lista de arquivos tratada como blast radius esperado: expansão precisa ser
  justificada e aprovada antes de alteração, respeitando AGENTS.
- Tasks passaram a ter uma unidade executável por slice, evitando interpretar
  subtarefas de parser/schema/UI como entregas autônomas aprováveis.

## Cobertura de decisões

- D1: S2 cobre classificação; S3 cobre validade e correção sem misturar as duas.
- D2: S1 prova chave/parser/SQL; S2/S3 integram; S4 impõe a garantia no banco.
- D3: S1 audita; S2 reserva/lookup; S3 exclui só invalidados; S4 protege por linha.
- D4: S2 fecha portas humanas, mantém diagnóstico TMP e rejeita só-zeros.
- D5: S2 protege edição ordinária; S3 entrega operações owner-only completas.
- D6: S1 entrega CLI read-only; S3 amplia para metadados efetivamente existentes.
- D7: S3 permite saneamento e protege rollback; S4 ativa unicidade após gate.
- D8: S3 integra seleção/revalidação/dry-run; S4 roda as regressões de integração.

## Verificação de prontidão do plano

- Cada contrato contém identidade, objetivo, pre-read, requisitos e blast radius.
- Cada requisito tem evidência planejada e critério de aceitação correspondente.
- Todos exigem failing-before, validação focada, gates do projeto e relatório.
- Todos exigem stop e proíbem implementação de outro slice, commits ou deploy.
- Nenhum worker recebe autorização para editar tasks ou decidir identidade real.
- Specs/design não foram replanejados por conveniência de fatiamento.

Esta revisão não substitui a revisão independente de segurança/arquitetura nem
as evidências RED/GREEN futuras. Se a execução revelar nova decisão ou expansão
material, o worker para com BLOCKED_NEEDS_DECISION; não divide o contrato ou
inventa infraestrutura para contornar o bloqueio silenciosamente.
