# Runbook — Upgrade/atualização da produção no eon

Público e sem segredos: caminhos vêm de `EQMD_APP_DIR`; a versão real
instalada vive no servidor (ver registro privado de implantação).

## Quando usar

Publicar uma nova versão da imagem (novo digest do GHCR gerado pelo CI
após merge em `main`). Nunca build local; nunca tag mutável.

## Pré-requisitos

1. Novo digest confirmado no GHCR (workflow verde; scan `infra-guard` ok).
2. Janela combinada (crons usam `flock -n`: toleram a recriação de
   segundos sem execução dupla; jobs que caírem na janela simplesmente
   rodam na próxima passagem).
3. Acesso ao servidor de implantação com Docker.

## Execução

O script versionado é **`deploy/eon/upgrade.sh`**. Instale-o no diretório
de implantação (o runbook assume `$EQMD_APP_DIR/upgrade.sh`):

```bash
install -m 700 deploy/eon/upgrade.sh "${EQMD_APP_DIR:?}/upgrade.sh"
```

> **Atenção:** o `upgrade.sh` na raiz do repositório é o legado da
> implantação antiga (rootless, com fallback de build local e migrate
> automático). **Não o use no eon.**

```bash
export EQMD_APP_DIR=<diretorio-de-implantacao>
"$EQMD_APP_DIR/upgrade.sh" v0.4.1            # tag (recomendado no dia a dia)
"$EQMD_APP_DIR/upgrade.sh" sha256:<digest>   # digest absoluto
# ou: ... --yes                              # sem confirmações (evite)
```

Tags são **resolvidas para digest** antes de qualquer mudança (a
resolução aparece no gate e fica registrada em `tag-resolved.txt`);
o compose sempre recebe o **digest imutável**, nunca a tag mutável.
O script aceita a grafia com ou sem `v` (`v0.5.0` ou `0.5.0`): o CI
publica ambas a partir da adição de `v{{version}}` ao workflow — as
imagens anteriores a `v0.5.0` só existem sem o prefixo.

O script executa, em ordem: lock exclusivo por implantação → checagem
de coerência dos digests (todos os serviços iguais) → preflight
(estado+disco+compose anterior salvo) → **backup fresco obrigatório**
(db `-Fc` + mídia, com sha256 e teste de não-vazio; aborta se falhar) →
troca do digest no compose (gate + verificação de cobertura total) →
`pull` → **migrate gated** (mostra `--plan`; só aplica com confirmação;
no-op é o esperado em releases de rotina; roda **antes** do `up -d`, com a
imagem nova, enquanto o container antigo ainda atende) → `up -d` →
`collectstatic` (profile ops) → health gate **estrito** (`docker inspect`
`Health.Status == healthy` + `/health/` = OK, com aborto ao esgotar
tentativas). Em qualquer falha, o script imprime o caminho de rollback
(com restore de estáticos) e o backup fica em `staging/upgrades/<ts>/`.

**Por que o migrate roda antes do `up -d`:** na ordem inversa, o código
novo atende requisições contra o schema antigo entre o `up -d` e o
migrate. Na v0.15.0 (2026-12-08) isso rendeu dois HTTP 500 em timelines
numa janela de 36 s, até a migration aditiva ser aplicada. Migrar primeiro
é seguro porque o schema desta stack é _forward-only_ — o rollback abaixo
já exige que o app antigo tolere o schema novo. Migrações não aditivas
(constraint, renomeação, dados) não passam por este passo: usam o runbook
dedicado, com manutenção e drenagem de escritores
(`docs/workflows/patient-record-identity-runbook.md`). Confira o plano e
responda o gate do migrate em seguida: cada segundo entre o migrate e o
`up -d` é app antigo com schema novo, tolerado, mas sem motivo para alongar.

Evidências por execução em `<EQMD_APP_DIR>/staging/upgrades/<ts>/`
(ps antes/depois, backup+hashes, compose novo, logs, plano de migrate).

## Pós-upgrade (checklist rápido)

- Login manual na conta do operador;
- dashboard e mapa populando (crons `*/5` seguem normais);
- `journalctl -u cron` sem erros novos em jobs eqmd;
- vizinhas inalteradas (nada do upgrade as toca).

## Rollback

1. Reverter o digest no compose (comando impresso ao final do upgrade
   — e em toda falha, via trap) e `up -d` (recria com a imagem anterior;
   se a falha ocorreu antes do `up -d`, nada é recriado).
2. **Recompor estáticos da versão anterior**: `--profile ops run --rm
init` (o `collectstatic --clear` do upgrade deixou assets novos no
   volume; sem este passo o app antigo serviria com estáticos novos).
3. Validar login e `/health/`.
4. Schema é **forward-only**: rollback curto de app com schema novo é
   tolerado; restaurar backup do banco é procedimento dedicado
   (ver `cutover/rollback.md`), jamais automático.

## Política

- Uma mudança por upgrade (imagem OU compose OR infra), nunca misturar.
- Upgrade não altera env, redes, Caddy ou cron — mudanças nesses pontos
  têm runbooks próprios.
