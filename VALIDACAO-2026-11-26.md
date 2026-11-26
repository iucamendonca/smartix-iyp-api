# Validação real — 26/11/2026

Revisão local v0.5 executada no computador de Iuca. API e IYP estão rodando em dois contêineres, com atualização diária habilitada dentro do IYP.

## Snapshot oficial ativado

O dump de **15/11/2026** foi descoberto no arquivo oficial, baixado com retomada, restaurado separadamente e ativado após os healthchecks. `active.json` confirma a data e a URL:

`https://archive.ihr.live/ihr/iyp/2026/11/15/iyp-2026-11-15.dump`

O arquivo tem 21.289.471.320 bytes comprimidos (19,83 GiB); o cabeçalho informa 206.243.218.262 bytes descompactados e 99 arquivos. A imagem Neo4j 5.26.28 importou o arquivo completo com sucesso. A base anterior está preservada em `data-previous/` para rollback; sua data de publicação não foi adivinhada.

O supervisor permaneceu ativo no contêiner durante o processo. A API respondeu 200 em verificações de readiness durante download/restauração na base anterior. A troca parou o Neo4j, renomeou os diretórios e iniciou a nova base. A data só foi gravada depois de validar conexão, presença de AS e uma cadeia específica ranking → DNS → IP → BGP → AS, excluindo rotas padrão.

## Consultas no novo snapshot

Parâmetros: ASN 15169, ranking `Tranco top 1M`, `ranking_max=1000`, até dez domínios nos endpoints específicos. País US significa `COUNTRY` do AS de origem. Para prefixo, o validador selecionou `2a00:1450:400e::/48` entre os prefixos efetivamente retornados para os domínios do ASN.

| Consulta | Sucessos | Mediana | Máximo | Resultados por chamada |
|---|---:|---:|---:|---:|
| Top domains por ASN | 3/3 | 0,612 s | 0,615 s | 10 |
| Top domains por prefixo | 3/3 | 0,612 s | 1,017 s | 10 |
| Top domains por país | 3/3 | 0,629 s | 2,184 s | 10 |
| Top domains e IXPs do AS | 3/3 | 0,618 s | 0,619 s | 10 |

O primeiro perfil completo por ASN foi consultado antes dessas repetições: **14,227 s** no total, sendo **11,426 s** na seção de top domains. Retornou os cinco domínios solicitados, vinte IXPs e vinte siblings, sem perfil parcial.

Exemplos reais do perfil: `google.com` (posição 1), `gstatic.com` (7), `googleapis.com` (8), `youtube.com` (10) e `googlevideo.com` (23). As respostas preservam prefixos, IPs e fontes dos vínculos.

A busca `nome=Google&limite_ases=3`, com domínios habilitados, respondeu em **6,598 s**. Retornou AS6432, AS13949 e AS15169, com indicação de mais ASNs correspondentes. Os três perfis vieram completos, sem erro de seção. AS15169 trouxe cinco domínios; os dois primeiros não tinham resultados dentro do top 1000. A ordenação é numérica, não por relevância, conforme a ambiguidade discutida com Renan.

A consulta BR/top 1000 retornou associações específicas:

| Domínio | Posição | AS de origem |
|---|---:|---:|
| globo.com | 388 | 28604 |
| uol.com.br | 593 | 7162 |
| www.gov.br | 864 | 10954 |
| caixa.gov.br | 981 | 20116 |

País do AS não implica popularidade do domínio no país nem localização física do servidor. A associação a IXP é pelo mesmo AS; não prova caminho de tráfego ou peering bilateral.

Não houve limpeza dos caches do SO/Neo4j. O primeiro perfil ocorreu após a ativação do novo snapshot, mas não constitui experimento controlado de cache frio. As medianas dos endpoints específicos foram medidas depois dele. Os números valem para a configuração local: heap máximo de 2 GiB e page cache de 2 GiB. Não representam SLA nem extrapolação para top 1 milhão.

Evidências locais, ignoradas pelo Git:

- `storage/validacao-dump-2026-11-15.json`: relatório completo, com **`aprovado=true`**.
- `storage/top-dominios-BR-dump-2026-11-15.json`: respostas brasileiras com prefixos e fontes.
- `storage/validacao-entrega.json` e `storage/validacao-sem-rotas-padrao.json`: medições anteriores, feitas no snapshot antigo e preservadas separadamente.

## Código, integração e falhas

- `PYTHONPATH=api .venv/bin/python -m pytest -q api/tests`: **46 passed**.
- Integração com Neo4j 5.26.28 em grafo sintético: **aprovada** para ASN, prefixo, país, ranking/TLD, siblings, IXPs e perfis por nome.
- Atualizador: **instalação inicial, atualização e rollback reais aprovados** com três dumps sintéticos. Um dump sem DNS foi rejeitado; dados e data da segunda base foram preservados. Resultados em `storage/atualizacao-integracao.json` e `storage/atualizacao-integracao.log`.
- Trocas interrompidas antes/depois das renomeações e depois do commit são cobertas pelos testes de recuperação do journal.
- Construção das duas imagens, geração do OpenAPI, configuração Compose e sintaxe verificadas. Os hashes do supervisor e do downloader no contêiner coincidem com os arquivos locais.
- Migração v0.4: testada com `--renew-anon-volumes`; `/data` ficou temporário e vazio, e a base persistente usa o pai montado em `/iyp`.
- O CI foi ampliado para construir o IYP e executar integração e atualização/rollback. As verificações relatadas aqui foram executadas localmente; não são uma execução remota de CI no GitHub.

## Correções verificadas nos dados reais

A consulta antiga partia dos IPs do AS antes de limitar o ranking. A revisão começa pelos domínios ranqueados e expande DNS/BGP por domínio. Houve resultados positivos na base grande, mas não foi feito um experimento controlado de comparação com o plano anterior.

Uma consulta para BR revelou associações enganosas via `0.0.0.0/0`, inclusive para resoluções em `127.0.0.1`. A consulta e o healthcheck passaram a excluir defaults IPv4/IPv6. O teste de integração inclui um domínio em posição 1 ligado apenas a defaults e verifica sua exclusão.

O planejamento de espaço usa o tamanho descompactado informado pelo próprio Neo4j, com margem de 10% + 1 GiB, mais o download restante com margem de 5% + 256 MiB. Desconta apenas bytes já baixados para a mesma URL. Depois do download, confere novamente o arquivo completo e o espaço livre antes da carga. Os testes cobrem retomada, falta de espaço e preservação da base ativa.
