# Critérios de entrega e evidências — 26/11/2026

A tarefa de Iuca está na página 55 do PDF local. O retorno de Renan aceita ambiguidade de nomes e pede saber quanto tempo os top domains levam. A revisão v0.5 foi executada com Docker e validada na base local.

| Requisito | Implementação | Evidência |
|---|---|---|
| Dois contêineres API + IYP | Compose com supervisor dentro do IYP | Imagens construídas; serviços executando |
| Top domains por ASN | Ranking → DNS → IP → BGPPrefix → AS | 3/3 sucessos na base real, mediana 0,612 s após aquecimento |
| Top domains por prefixo | Mesmo percurso com filtro CIDR exato | 3/3 sucessos; mediana 0,612 s |
| Top domains por país | COUNTRY do AS; limite aplicado aos domínios | 3/3 sucessos; mediana 0,629 s |
| Siblings | SIBLING_OF com fontes | AS15169 retornou trinta no endpoint específico |
| Relação domínios–IXPs | Domínios e IXPs associados ao mesmo ASN | 3/3 sucessos; mediana 0,618 s |
| Nome retorna múltiplos perfis | Informações reunidas por ASN e indicação de outros resultados | Busca Google retornou AS6432, AS13949 e AS15169, sem erros |
| Atualizar dentro do IYP | Verificação, staging, journal, healthcheck e rollback | Instalação, atualização e rollback passaram em isolamento; dump oficial de 15/11 ativado na instância real |
| Tempo dos top domains | Header, tempos de seções e relatório repetível | Primeira seção levou 11,426 s; consultas seguintes ~0,6 s |

## Verificação realizada

- 46 testes unitários passaram em Python 3.14, incluindo os vinte anteriores.
- Integração real com Neo4j 5.26.28 e grafo sintético: aprovada.
- Construção das imagens e inicialização dos serviços: concluídas.
- Dump oficial de 15/11/2026 ativado, com backup anterior preservado e atualização diária habilitada.
- Benchmark no novo snapshot: `storage/validacao-dump-2026-11-15.json`, com `aprovado=true`. Os relatórios anteriores foram preservados separadamente.
- Instalação inicial de dump sintético por HTTP, atualização e rejeição de dump sem DNS com recuperação da base anterior: aprovadas em `storage/atualizacao-integracao.json`.
- Configuração Compose, compilação Python, sintaxe shell e OpenAPI verificados.
- O checkout e o GitHub estavam em `66a2d19` antes das alterações. A revisão v0.5 reúne as alterações e validações descritas neste documento.

Os tempos detalhados, parâmetros, exemplos e limites estão em [VALIDACAO-2026-11-26.md](VALIDACAO-2026-11-26.md). O resumo do áudio foi fornecido por Iuca na conversa.

## Limites da validação

O snapshot ativo está identificado em `active.json` como 2026-11-15, com URL do arquivo oficial. A base anterior foi preservada em `data-previous/`; sua data de publicação não foi inferida. Os ensaios isolados de falha/rollback são adicionais à atualização real concluída.

Não houve experimento controlado com cache frio nem comparação simultânea com a consulta antiga. Os tempos valem para top 1000 do Tranco e para a configuração local. Não representam um SLA nem garantem o mesmo desempenho em top 1 milhão.

O país é o vínculo COUNTRY do AS de origem, não popularidade local. A associação a IXP é pelo AS, não uma medida do caminho de tráfego. As resoluções DNS têm escopo de hostname igual ao domínio ranqueado e refletem o snapshot.

A troca do dump causa indisponibilidade enquanto o Neo4j reinicia. Não apresentar timeout como sucesso nem lista vazia como prova de inexistência. Selecionar para demonstração um prefixo observado nos resultados; não presumir que o prefixo de resolvedores 8.8.8.0/24 hospede websites ranqueados.
