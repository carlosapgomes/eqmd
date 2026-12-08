# ADR-0008: Transporte do número hospitalar sem zeros à esquerda

## Status

Accepted (2026-12-08) — decisão do owner após incidente em produção.

## Contexto

A identidade de prontuário do EquipeMed (ADR-0007) trata zeros à esquerda e
separadores como equivalentes: `00655951` e `655951` são a mesma identidade
`hospital:655951`. O design dessa ADR (D2, item 3) manteve, porém, o valor
numérico **enviado ao hgproxy com os zeros preservados**, porque na época não
havia prova do formato usado pelo sistema legado; deixou explícito que um
ajuste do formato remoto exigiria essa prova e outra decisão.

Em 2026-12-07, com a sincronização laboratorial ativa em produção, um
paciente internado cujo prontuário local é `00655951` passou a falhar em
todas as execuções com `patient_not_found`: o hgproxy o registra como
`655951`, com admissão atual e presença no censo. A API do hgproxy casa o
`record` do caminho por igualdade exata, e o cliente do EquipeMed valida a
resposta comparando o `record` recebido com o que pediu.

Evidência do contrato upstream, coletada em 2026-12-08 (somente leitura):

- 1.169 records no hgproxy, todos numéricos, comprimentos de 5 a 8 dígitos;
- **nenhum** record com zeros à esquerda;
- o owner confirmou que o sistema legado não usa zeros à esquerda;
- a correção administrativa de `00655951` para `655951` é recusada pelo
  EquipeMed, por design: é a mesma identidade, não uma correção.

Portanto a divergência nasce no EquipeMed, que envia uma forma que o legado
nunca produz.

## Decisão

1. O cliente laboratorial do EquipeMed envia ao hgproxy o número hospitalar
   **sem zeros à esquerda** (forma canônica de transporte), nos dois
   endpoints (`laboratory-results` e `laboratory-changes`), e valida a
   resposta contra essa mesma forma.
2. A forma de transporte é definida uma única vez no pacote de identidade
   (`record_identity/normalization.py`, campo `transport_record` de
   `ParsedRecordNumber`), ao lado de `remote_record`, que continua
   preservando os zeros para paridade e auditoria.
3. Nada mais muda: identidade local, constraint canônica, prontuários
   armazenados, seleção e a chave de contexto (`normalized_record` com
   zeros) permanecem como estão. Não há reset de contexto nem migration.
4. Prontuário composto só de zeros não é consultado: falha explícita por
   paciente com `invalid_record`, sem chamada HTTP.
5. Não há tentativa por alias nem retry com e sem zeros: uma única forma
   canônica, previsível e auditável.

## Alternativas Consideradas

1. **Corrigir somente o hgproxy** (normalizar o lookup por zeros): não
   resolve sozinho — a resposta traria `record: "655951"` para um pedido de
   `"00655951"` e o EquipeMed falharia o paciente com `record_mismatch`;
   exigiria mudança nos dois lados ou um eco artificial do valor pedido.
2. **Operação "reformatar" no admin** (mesma identidade, novo texto): só
   cosmética, cria superfície de administração para um caso único e não
   escala nem resolve outros registros legados com zeros.
3. **Manter como está** e tratar caso a caso: mantém o paciente sem exames
   indefinidamente e o cron com saída não-zero por falha evitável.

## Consequências

- Positivas:
  - Pacientes com registros legados contendo zeros passam a ser
    encontrados na primeira execução após o deploy.
  - Uma única definição de transporte, coerente com a identidade canônica.
  - Zero impacto nos 115 pacientes sem zeros: mesma chave de contexto,
    mesmos cursores, nenhum novo bootstrap.
  - Falha por paciente (`record_mismatch`) se algum record upstream, contra
    a evidência, carregar zeros — nunca aborto do lote.
- Negativas/Trade-offs:
  - A resposta do hgproxy deixa de ser aceita se reproduzir zeros: contrato
    mais estrito, documentado na spec e no runbook.
  - `remote_record` mantém nome e semântica antigos ("dígitos com zeros");
    renomear fica para uma limpeza futura, fora desta decisão.

### Riscos e Mitigações

- **Registro upstream com zeros**: improvável (0/1.169); seria visível como
  `record_mismatch` por paciente, sem aborto, e reversível por redeploy.
- **Cursores assinados vinculados ao record**: os contextos prontos nunca
  tiveram zeros no `record` consultado, e o único paciente com zeros está em
  `bootstrap` sem cursor; não há cursor a invalidar.
- **Dados locais divergentes do hospital**: continuam sendo tratados pelas
  regras de identidade e correção auditada da ADR-0007; esta ADR não reescreve
  valores armazenados.
