# Browser verification — banco efêmero e código verificado

## Decisão e escopo

O solicitante escolheu browser em ambiente/banco efêmero de testes após F-002.
Não autoriza migrar, reiniciar ou apontar o dev compartilhado para outro
checkout. Este documento define o harness a implementar em S1 e ampliar em
S3/S4; ele não existe ainda e não foi executado durante o planejamento.

Não usar jornadas j1–j6, scaffold ou cleanup da skill `verify-eqmd`. Elas
validam outro fluxo e sua limpeza não conhece os modelos laboratoriais.
A prova exigida continua sendo browser real contra Django, não renderização
estática de template nem client HTTP apresentado como evidência de clipboard.

## Arquivos e responsabilidades do harness

- `scripts/tests/laboratory_browser.mjs`: entrada CLI fina no host; valida
  argumentos e coordena runtime/cenário, sem acumular suas implementações.
- `scripts/tests/laboratory_browser/runtime.mjs`: preflight, manifesto/snapshot,
  processo Django, handshake, túnel loopback e teardown por ownership.
- `scripts/tests/laboratory_browser/scenarios.mjs`: login e asserções Playwright,
  clipboard/screenshots dos cenários entregues pelo slice atual. S1 implementa
  apenas initial; S3 adiciona correction e S4 adiciona command.
- `apps/labresults/tests/browser_settings.py`: extensão das configurações de
  testes, sem acesso à origem real, com arquivos/cache próprios do run.
- `apps/labresults/tests/browser_fixture.py`: StaticLiveServerTestCase,
  PostgreSQL exclusivo do ensaio e fixtures sintéticas. O nome não começa
  com test\_, portanto não obriga Chrome na suíte Django normal.
- `apps/labresults/tests/browser_tunnel.py`: encaminhamento TCP restrito ao
  loopback/porta do live server, via stdin/stdout de docker exec, sem HTTP
  arbitrário, acesso à rede externa ou alteração de portas do container.
- `package.json` e `package-lock.json`: Playwright Core 1.65.0 como dependência
  exclusiva de desenvolvimento, usando Chrome já instalado. Não baixar browser
  nem adicionar Python packages, imagem ou serviço Compose para essa prova.

Todos os comandos Python usam `docker exec eqmd_dev`, inclusive os auxiliares.
O driver Node usa módulos nativos e Playwright Core; não depende de Node
instalado no container Python. Cada helper deve respeitar os limites de tamanho
já existentes; não construir framework genérico de ambientes ou de testes.
A divisão acima trata preventivamente F-007: preferir cada arquivo até 300
linhas; se cruzar esse patamar, registrar plano de divisão no relatório do
slice e respeitar sempre o limite rígido de 450. Não criar módulos para
cenários futuros. Os comandos públicos continuam usando a mesma entrada CLI;
testes do harness cobrem também os módulos extraídos. S3/S4 ampliam cenários,
sem redesenhar runtime, isolamento ou lifecycle aceitos em S1.

## Preflight obrigatório e fail-closed

1. Confirmar execução do slice autorizada e dependências aceitas. Instalação
   local de dependências Node segue autorização normal do projeto; nenhuma
   instalação global ou download de Chrome automático.
2. Escolher run-id único e raiz `/tmp/eqmd-lab-browser/<run-id>/`, fora do Git.
   Registrar identidade do container, hashes e nome exato do banco de ensaio
   antes de criar fixtures. Não registrar segredos ou ambiente completo.
3. Comparar o código servido com o worktree atual. Não confiar somente em HEAD:
   incluir hashes dos arquivos novos/alterados, templates e bundle utilizado.
   O mount `/app` pode ser outro checkout.
4. Para não depender desse mount, o driver prepara snapshot temporário do
   código deste worktree dentro de `/tmp/eqmd-lab-browser/<run-id>/` no
   `eqmd_dev`, via docker cp/stream. O manifesto inclui código/templates/static
   necessários e os novos arquivos permitidos no slice. Excluir `.git`,
   `.env*`, credenciais, media de pacientes, venv e node_modules; recusar links
   que escapem da raiz ou incluam arquivos privados. Não copiar banco nem
   fixtures clínicas existentes.
5. Rodar Python com workdir e PYTHONPATH desse snapshot, e conferir seus hashes
   antes do teste. Divergência é bloqueio, nunca prova de outro checkout.
6. O banco deve ter nome exclusivo `test_lab_browser_<run-id-sem-hifens>`,
   diferente de qualquer banco dev/prod e de testes concorrentes. Não reutilizar
   banco existente, --keepdb ou --reuse-db. Fixture confirma o nome real da
   conexão antes de inserir qualquer dado.
7. Configurar somente serviços locais de teste, transporte hgproxy fake,
   email/files/cache isolados e sem jobs reais. Nenhuma API key real é usada.
8. O operador autoriza explicitamente o ciclo desse banco pelo flag
   --allow-owned-test-db: criação, migrations do runner e teardown normal.
   Isso não autoriza manage.py migrate no dev, SQL DROP/TRUNCATE manual,
   volumes, restart de containers ou alterações de rede. Sem esse aceite ou
   sem infraestrutura, retornar BLOCKED_NEEDS_DECISION antes de preparar o run.

## Execução definida

Depois de implementar o harness no slice correspondente, executar:

```bash
node scripts/tests/laboratory_browser.mjs \
  --scenario initial --run-id <UUID> --allow-owned-test-db
```

S3 acrescenta `--scenario correction`; S4 acrescenta `--scenario command`.
Não implementar cenários futuros em S1. Além dos gates Django normais, estes
comandos serão gates focados explícitos nos slices correspondentes.

O driver inicia, no snapshot temporário e pelo container, o teste explícito
`apps.labresults.tests.browser_fixture.LaboratoryBrowserFixture` com settings
`apps.labresults.tests.browser_settings`, --noinput e nome de banco exclusivo.
Não chama scripts/test.sh com --keepdb para esse ensaio; a suíte normal
continua usando o script oficial separadamente.

StaticLiveServerTestCase serve o app real e seus static files na porta livre
selecionada pelo Django. Um handshake estruturado entre driver e fixture
informa porta, run-id, banco e hashes verificados. A fixture permanece viva
até conclusão/aborto, com timeout finito. Estágios de correção/comando são
acionados pelo driver via canal privado stdin/stdout de testes, não por
endpoint novo de escrita na aplicação.

O driver expõe somente `127.0.0.1:<porta-livre>` no host. Cada conexão é
encaminhada ao loopback/porta comprovados do live server por docker exec e
browser_tunnel.py, mantendo Host/cookies/CSRF compatíveis com essa origem de
teste. Nenhuma porta Docker é publicada/reconfigurada e o servidor dev na
porta 8000 não é tocado. O destino do túnel é fixado pelo handshake, não pelo
browser, URL remota ou dados do hgproxy.

Playwright Core abre Chrome real existente contra esse localhost. Há login
real de usuário clínico sintético, navegação para timeline/detalhe e interação
com o clipboard; sem force_login disfarçado de jornada de login. Conceder
permissão de clipboard apenas ao origin de teste. Capturar screenshot,
assertions e resultado do clipboard; simular falha do clipboard no próprio
contexto isolado do browser, sem mudar código da aplicação.

## Cenários obrigatórios por slice

### S1 — initial

Criar paciente e identidade técnica somente no banco do ensaio. Materializar
uma liberação sintética com vários itens, texto >4.000 caracteres e caracteres
que exigem escape. Provar um card, atribuição técnica, ausência de aprovação
humana/ações de escrita, detalhe/histórico inicial, cópia integral e feedback
de sucesso/falha. Caso legado tipo 4 bruto deve renderizar sem link quebrado,
sem inventar fonte/itens. A fixture não depende de sync state, ainda inexistente.

### S3 — correction

Após observar o card inicial, driver solicita à fixture aplicar revisão nova
pelo serviço interno com transporte fake. Browser recarrega e comprova mesmo
UUID/card, valor atual, indicação de atualização, valor anterior no detalhe e
cópia somente do estado atual. Reentrega mantém IDs e carimbo de atualização.
Fixtures de seleção/concorrência permanecem em testes Django próprios.

### S4 — command

Fixture executa call_command(sync_lab_results) com cliente hgproxy fake,
sem segredo real, depois bootstrap/incremental/correção. Browser comprova
resultado no mesmo app/banco. Dry-run é verificado também por snapshots de
estado nos testes de comando; não usar uma mudança visual como prova única
de ausência de escrita. O fake não pode substituir o serviço de persistência,
as permissões ou o template por implementações de teste.

## Teardown e ownership

O runner Django encerra o live server e descarta exclusivamente o banco de
ensaios criado para esse run. O descarte normal do banco efêmero é o mecanismo
de isolamento; não chamar a limpeza ORM da skill em tabelas com PROTECT.
Nenhuma linha do banco compartilhado é criada, apagada ou restaurada.

Driver fecha Chrome e túnel em finally e solicita término/aborto da fixture
para permitir o teardown, inclusive após falha de assertions. Remoção de
arquivos temporários é restrita ao manifesto exato de ownership do run; não
varrer prefixos, remover diretórios do projeto ou executar rm -rf.

Se um crash impedir teardown, registrar container/processo e banco exatos
restantes, sem credenciais, e pedir recuperação autorizada. Nunca executar
DROP manual ou apagar outro run como fallback. PROTECT não justifica mudar
on_delete de modelos clínicos para facilitar limpeza de testes.

## Evidência e critérios de aceite

Relatório do slice inclui comando/exit code, run-id, banco isolado, hashes
host/container, assertions do browser, screenshots e confirmação de teardown.
Evidências ficam na raiz externa do run. Nenhum dado clínico real, senha,
API key ou cursor aparece em logs, prints de ambiente ou artefatos.

Cenário que não abre browser real, não confirma isolamento/código ou não
encerra com segurança é bloqueado, não READY_FOR_REVIEW. Falha de dependência,
Chrome, Docker, túnel ou PostgreSQL requer diagnóstico explícito; não migrar
ou usar silenciosamente o dev compartilhado para obter um resultado verde.
