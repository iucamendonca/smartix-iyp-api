# SmartIX IYP API — v0.5

Serviço de consulta ao Internet Yellow Pages, com **dois contêineres permanentes: API FastAPI + IYP Neo4j**. O próprio contêiner IYP verifica novos dumps, prepara a base separadamente e faz a troca com rollback. Não precisa do socket Docker dentro de um contêiner nem de timer no host.

**Estado em 26/11/2026:** revisão executada e validada. Os 46 testes unitários passaram; a integração com Neo4j real e os ensaios de instalação/atualização/rollback passaram. O dump oficial de **15/11/2026 foi baixado, restaurado e ativado** na instância local, preservando a base anterior para rollback. A validação nesse novo snapshot terminou com `aprovado=true`, sem perfis parciais. No top 1000 do Tranco, as medianas foram 0,612 s por ASN, 0,612 s por prefixo, 0,629 s por país e 0,618 s na associação com IXPs. O primeiro perfil completo levou 14,227 s. A atualização diária dentro do contêiner está habilitada. Veja [as evidências e os limites](VALIDACAO-2026-11-26.md).

## Requisitos da atividade

O slide “Tarefas — Iuca”, página 55, pede:

- Top domains por AS, prefixo e país.
- Siblings de um AS.
- Relação entre top domains e IXPs onde o AS está presente.

O alinhamento com Renan acrescenta API e IYP separados em Docker e atualização do snapshot quando houver novo dump. Pelo retorno sobre as consultas: medir o tempo real e aceitar nomes associados a vários ASNs, desde que cada ASN venha com suas informações reunidas.

## Iniciar ou migrar da v0.4

Requisitos: Linux, Docker Compose, Python 3 no host, acesso HTTPS ao arquivo oficial e espaço para o dump e a base expandida.

```bash
./scripts/iniciar.sh
docker compose logs -f iyp
```

O script configura `IYP_STORAGE_DIR`, que é o **pai** de `data/`. Se o `.env` antigo contém `IYP_DATA_DIR=/caminho/iyp-dados/data`, a configuração será migrada para `IYP_STORAGE_DIR=/caminho/iyp-dados`, preservando os dados no mesmo lugar. Caminhos conflitantes são rejeitados. Não execute outra instância do Neo4j usando essa mesma base ao mesmo tempo.

Para este checkout, a configuração antiga aponta para `/home/iucamendonca/Documents/SmartIX/iyp-dados/data`. O script só altera o `.env` depois de confirmar acesso ao Docker. A revisão não moveu nem substituiu essa base.

O IYP inicia a base existente e então verifica o arquivo oficial. Na primeira instalação sem base, baixa e restaura o dump antes de ficar saudável. Isso pode demorar bastante. A API inicia junto e seu `/health/ready` retorna 503 enquanto a carga do IYP não estiver pronta; o Swagger fica disponível para acompanhar a integração.

```bash
curl -fsS http://127.0.0.1:8000/health/ready
```

Swagger: http://127.0.0.1:8000/docs. Neo4j Browser: http://127.0.0.1:7474. As portas ficam em `127.0.0.1`; o banco está sem autenticação, adequado a esse acesso local.

## Consultas

```bash
# Perfil: nomes, tags, países, organizações, IXPs, siblings, prefixos e domínios
curl -fsS 'http://127.0.0.1:8000/consulta?asn=15169&ranking_max=1000'

# Nome ambíguo: um perfil para cada ASN, com indicação de mais resultados
curl -fsS 'http://127.0.0.1:8000/consulta?nome=Google&limite_ases=3'

# Perfil filtrado por prefixo: os domínios também respeitam o prefixo
curl -fsS 'http://127.0.0.1:8000/consulta?prefixo=8.8.8.0%2F24'

# Seções específicas
curl -fsS 'http://127.0.0.1:8000/ases/15169/siblings'
curl -fsS 'http://127.0.0.1:8000/ases/15169/top-dominios?ranking_max=1000'
curl -fsS 'http://127.0.0.1:8000/prefixos/top-dominios?cidr=8.8.8.0%2F24&ranking_max=1000'
curl -fsS 'http://127.0.0.1:8000/paises/US/top-dominios?ranking_max=1000'
curl -fsS 'http://127.0.0.1:8000/ases/15169/top-dominios-ixps?ranking_max=1000'
```

`8.8.8.0/24` é um prefixo conhecido de resolvedores: **não é garantia de que hospede sites ranqueados**. Para demonstrar um resultado positivo por prefixo, use um prefixo retornado no resultado por ASN. O script de validação faz essa escolha automaticamente.

`/consulta` exige exatamente um seletor: `asn`, `nome`, `prefixo`, `pais` ou `tag`. `pais_ixp` e `tld` são filtros independentes. Até três ASNs por resposta; o campo `mais_ases_correspondentes` informa quando há outros. A busca por nome é parcial, ordenada numericamente por ASN, e não por relevância.

**País:** `/paises/{codigo}/top-dominios` filtra pelo vínculo `COUNTRY` do AS que origina o prefixo. Consulta todos os ASNs correspondentes antes de limitar os domínios. Não mede popularidade entre usuários do país nem prova geolocalização do servidor. `/consulta?pais=BR` continua sendo uma seleção limitada de perfis, com outra finalidade.

**Ranking:** o padrão é `Tranco top 1M`; os endpoints específicos aceitam `ranking` com o nome exato de outro ranking. As posições de rankings diferentes não são misturadas. Todos os endpoints de top domains usam `ranking_max=1000` por padrão; faixas maiores devem ser solicitadas explicitamente. `ranking_max` é a faixa pesquisada no ranking, e `limite` é o número máximo de domínios retornados. Uma lista vazia em top 1000 não prova inexistência fora dessa faixa.

**DNS e BGP:** domínio do ranking → hostname de mesmo nome → resolução DNS OpenINTEL → IP → BGPPrefix → AS de origem. `PART_OF` de hostname e resolução DNS devem ter a mesma fonte. As rotas padrão `0.0.0.0/0` e `::/0` são excluídas: um vínculo por default route não prova origem específica para hospedar o domínio. Não há filtro fixo exigindo que a origem BGP venha somente de `bgpkit.pfx2asn`; a fonte efetiva é retornada. O IYP já materializa resoluções transitivas de CNAME em seus crawlers. Não se infere hospedagem exclusiva ou propriedade do domínio.

**IXPs:** `/ases/{asn}/top-dominios-ixps` devolve domínios originados naquele AS e os IXPs dos quais esse mesmo AS é membro, com fontes. Isso atende à associação domínio–AS–IXP; não é evidência de que o tráfego do domínio passe por determinado IXP ou de peering bilateral.

**Falhas:** `perfil_parcial=true` e `erros_secoes` distinguem timeout/indisponibilidade de uma lista vazia com consulta concluída. O header `X-Process-Time-Ms` mede o processamento HTTP; `tempos_secoes_ms` detalha as seções opcionais do perfil.

## Top domains: estratégia e medição

A consulta começa pelos domínios do ranking dentro de `ranking_max` e expande DNS/BGP por domínio em uma subconsulta. Evita partir de todos os IPs de um AS grande. A consulta foi validada na base real; os tempos estão no relatório de validação. Não foi feito um experimento controlado de comparação com o plano anterior.

Índices opcionais para auxiliar o planejamento (operação administrativa, fora da API de leitura):

```bash
./scripts/criar_indices.sh
```

Eles precisam ser reaplicados depois de substituir o snapshot, se não existirem no dump. O script espera a população dos índices por até 300 segundos.

```bash
python3 scripts/validar_entrega.py --repeticoes 3
```

O relatório `storage/validacao-entrega.json` registra respostas, tempos, quantidades, erros, medianas e máximos. Usa um prefixo observado nos domínios do AS pesquisado. É possível informar `--asn`, `--pais`, `--prefixo`, `--base` e `--timeout`. O teste exige resultados positivos no cenário de demonstração, inclusive siblings e IXPs, e sai com erro em perfis parciais ou dados vazios obrigatórios. Isso não significa que todo ASN real deva ter siblings ou IXPs.

As repetições não limpam caches do Neo4j/SO; não são um experimento controlado de cache frio. Compare a primeira chamada com as seguintes e informe a configuração. O timeout do cliente é distinto de `QUERY_TIMEOUT_SECONDS` da API (20 s por consulta por padrão). Não há prazo global único por requisição; vários perfis e seções podem somar seus tempos.

## Atualização automática no IYP

Configurações no `.env`:

```dotenv
IYP_AUTO_UPDATE=true
IYP_UPDATE_INTERVAL_SECONDS=86400
```

O supervisor verifica na inicialização e a cada intervalo. Com `false`, uma base existente é servida sem atualizações automáticas; a primeira instalação ainda precisa de um dump. Solicitação manual:

```bash
./scripts/atualizar.sh
docker compose exec -T iyp cat /iyp/update-status.json
```

Fluxo:

1. Descobre a data/URL uma única vez. A data gravada corresponde ao dump preparado.
2. Verifica espaço e baixa com retomada, mantendo o banco ativo.
3. Restaura em `data-next/`, usando configuração separada de dados e transações.
4. Para o processo Neo4j antes de renomear os diretórios.
5. Preserva `data-previous/`, inicia a base nova e verifica conexão, nós AS e uma cadeia ranking/DNS/BGP de exemplo.
6. Só então grava `active.json`. Falhas de ativação provocam rollback. Um journal persistente permite recuperar troca interrompida no próximo início.

O diretório **pai** é montado no contêiner, por isso renomear `data/` altera de fato o caminho reaberto pelo Neo4j. Há lock exclusivo para impedir dois supervisores no mesmo armazenamento.

São necessários espaço e memória para duas bases durante a preparação. O supervisor lê um trecho pequeno do arquivo remoto e usa `neo4j-admin --info` para descobrir o tamanho descompactado. Reserva esse tamanho acrescido de 10% + 1 GiB, além do download restante com margem de 5% + 256 MiB. Os bytes já baixados para a mesma URL são descontados. Depois do download completo, o tamanho descompactado e o espaço livre são verificados novamente antes de carregar a base. Um backup de rollback é mantido; o anterior é descartado na próxima preparação. O dump anterior é substituído pelo mais recente. A troca causa indisponibilidade breve; download/restauração ocorrem com a base anterior disponível. Durante a troca a API pode retornar 503 ou perfil parcial.

O loader interno usa a mesma versão do servidor, configurada por `NEO4J_IMAGE`. Um formato de dump incompatível causa erro e preserva a base em uso; não há atualização automática da versão do Neo4j. Não atualizar a imagem de servidor sem conferir compatibilidade dos stores e rollback.

`data-next/` remanescente indica restauração incompleta: inspecione os logs e esse diretório antes de removê-lo. Bases `data-failed-*` preservadas por falhas de ativação também precisam de limpeza administrativa. O supervisor não apaga esses diagnósticos automaticamente.

Se havia timer antigo no host, desative-o para evitar verificações redundantes:

```bash
systemctl --user disable --now smartix-iyp-update.timer
```

## Testes

Regressões da revisão, sem dependências extras de teste:

```bash
PYTHONPATH=api python3 -m unittest discover -s api/tests -p test_delivery.py -v
```

Suíte completa (inclui os testes anteriores com driver simulado):

```bash
python3 -m venv .venv
.venv/bin/pip install -r api/requirements-dev.txt
(cd api && PYTHONPATH=. ../.venv/bin/python -m pytest -q)
```

Integração com Neo4j real em grafo sintético isolado:

```bash
./scripts/testar_integracao.sh
```

Esse teste usa portas 17474/18000 e um volume de teste próprio, removido ao final. Não monta a base de pesquisa. Verifica a execução real do Cypher, ordenação por país, filtros, siblings, IXPs e perfis por nome. Não substitui o benchmark na base grande. O ensaio separado de importação/rollback está em `python3 scripts/testar_atualizacao.py`; usa contêineres e diretórios isolados, sem montar a base de pesquisa. Usa a mesma verificação real de espaço do supervisor, baseada no cabeçalho dos dumps pequenos, e não exige espaço para uma cópia da base grande. O workflow de CI foi ampliado para construir o IYP e executar a integração.

## Arquivos e fontes

- `api/app/domains.py`: consulta compartilhada de top domains.
- `api/app/main.py`: endpoints e composição dos perfis.
- `iyp/supervisor.py`: ciclo de vida do Neo4j e atualização.
- `scripts/latest_dump.py`: descoberta/download do arquivo oficial.
- `scripts/validar_entrega.py`: evidência de latência e resultados reais.
- `ENTREGA-E-LIMITACOES.md`: critérios e pendências da entrega.

Dados, dumps, `.env` e relatórios em `storage/` não vão ao Git.

Fontes: [IYP](https://github.com/InternetHealthReport/internet-yellow-pages), [ontologia](https://github.com/InternetHealthReport/internet-yellow-pages/blob/main/documentation/relationship-types.md), [arquivo de dumps](https://archive.ihr.live/ihr/iyp/), [restauração Neo4j](https://neo4j.com/docs/operations-manual/current/backup-restore/restore-dump/).
