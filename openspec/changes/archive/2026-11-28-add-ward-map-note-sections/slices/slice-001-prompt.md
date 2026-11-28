# Slice 001 Prompt — Splitter de seções da evolução

Implemente **somente** a slice WMNS-S1 da change
`add-ward-map-note-sections`. Comece com contexto zero e leia os arquivos
na ordem indicada.

## Pre-read obrigatório

1. `AGENTS.md`
2. `docs/workflows/coding-standards.md`
3. `openspec/changes/add-ward-map-note-sections/proposal.md`
4. `openspec/changes/add-ward-map-note-sections/design.md`
5. `openspec/changes/add-ward-map-note-sections/specs/patient-map-export/spec.md`
6. `openspec/changes/add-ward-map-note-sections/slices/slice-001-note-sections-splitter.md`
7. `apps/patients/services/ward_map_export.py` (precedente de segurança de
   célula; não modifique)

## Objetivo

Criar o módulo puro `ward_map_note_sections.py` que divide o markdown
cru de uma evolução em: seções de marcador (`lista de problemas`,
`exames`, `conduta`) e o texto residual, conforme as decisões N1–N8.

API pública:

```python
@dataclass(frozen=True)
class NoteSections:
    lista_de_problemas: str = ""
    exames: str = ""
    conduta: str = ""
    evolucao: str = ""

def split_note_sections(content: str) -> NoteSections
```

## Arquivos permitidos

- `apps/patients/services/ward_map_note_sections.py` (novo)
- `apps/patients/tests/test_ward_map_note_sections.py` (novo)

Nenhum outro arquivo pode ser criado ou alterado nesta slice. Não toque
em views, URLs, templates ou no `ward_map_export.py`.

## TDD obrigatório

Escreva os testes antes da implementação. Cobertura mínima exigida pelo
contrato da slice:

- heading de marcador: `###` + espaço, prefixo case-insensitive, `:`
  opcional, qualificadores aceitos (ex.: `### Exames complementares:`,
  `### CONDUTA DISCUTIDA COM PRECEPTORIA:`);
- fronteira de palavra após o marcador: fim de linha, espaço ou `:`
  (`### Condutas …` NÃO casa);
- seção termina no próximo heading de nível 1–3; `####`+ permanece dentro
  da seção; linha `###` vazia e headings nível 1–2 também fecham seção;
- blocos de código cercados: regra de fence do spec — abertura (3+
  backticks OU 3+ tildes, mesmo caractere, ≤3 espaços de indentação,
  resto da linha sem backticks para cerca de backtick), fechamento
  (mesmo caractere, comprimento ≥ abertura, só espaços/tabs depois),
  caractere diferente ou mais curto NÃO fecha, cerca não fechada corre
  até o fim; cerca aberta com uma seção de marcador ABERTA pertence à
  seção (linhas tipo heading incluídas; a seção termina no próximo
  heading fora da cerca), cerca aberta fora de qualquer seção deixa o
  conteúdo no residual; testes para linha de
  3 backticks dentro de cerca de 4 backticks, dentro de cerca de tilde,
  cerca não fechada, info string e cerca dentro de uma seção aberta;
- `###Exames` sem espaço e heading indentado com 4+ espaços nunca casam;
- a linha de heading permanece como primeira linha da célula da seção
  (decisão N4);
- as linhas em branco das bordas do corpo da seção são aparadas — corpo
  vazio ou só-whitespace mantém apenas a linha de heading;
- seções repetidas do mesmo marcador concatenam na ordem do documento,
  cada uma aparada nas bordas, unidas por exatamente uma linha em branco;
- residual preserva o texto original; apenas as linhas em branco das
  costuras de remoção são consumidas; strip das bordas do residual apenas
  quando pelo menos uma seção foi extraída;
- **garantia verbatim (autoritativa)**: sem marcador casado — incluindo
  entrada vazia e só-whitespace — `evolucao` devolve a string de entrada
  exatamente igual (byte a byte, incluindo `\r\n` e espaços finais) e os
  três campos de marcador ficam vazios; não existe caso especial de
  entrada vazia;
- CRLF tolerado na detecção de heading e de cerca (`### Conduta\r\n`
  casa).

## Regras de implementação

- Módulo puro: sem imports de models, sem queries, sem I/O — apenas `re`,
  `dataclass` e typing.
- Constantes nomeadas para os marcadores; funções com no máximo 25 linhas;
  arquivos dentro do orçamento de linhas (450 rígido / 300 alvo).
- Determinístico: nada além das regras documentadas.

## Verificação obrigatória

```bash
./scripts/test.sh apps.patients.tests.test_ward_map_note_sections
```

O orquestrador fornece o container dedicado via `EQMD_DOCKER_SERVICE`
quando o `eqmd_dev` compartilhado não servir este checkout. Rode também
os gates escopados do AGENTS.md (ruff check/format, typecheck).

## Critérios de aceite

- Todos os testes da slice passam (RED → GREEN comprovado).
- Nenhum arquivo fora da lista permitida foi alterado.
- A garantia verbatim está testada byte a byte.

## Handoff da slice

Ao terminar, escreva
`/tmp/eqmd-ward-map-note-sections/WMNS-S1-report.md` com
`READY_FOR_REVIEW` ou `BLOCKED_NEEDS_DECISION`, mapeamento
requisito-evidência, arquivos alterados, prova RED/GREEN e comandos com
status de saída. Reporte e **pare** — não inicie a próxima slice.

## Guardrails

- Nunca execute comandos destrutivos (`rm -rf`, `git reset --hard`, drops
  de banco) sem aprovação explícita.
- Use `./scripts/test.sh` para verificação (com `EQMD_DOCKER_SERVICE`
  quando aplicável).
- Sem commits de Git; sem gerar cache compartilhado.
- Se faltar informação, PARE e pergunte (BLOCKED_NEEDS_DECISION).
