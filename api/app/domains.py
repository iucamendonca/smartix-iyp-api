"""Ranking first: bound DNS expansion before walking IPs and BGP origins."""

TOP_DOMAINS = """
    MATCH (ranking:Ranking {name:$ranking})<-[r:RANK]-(d:DomainName)
    WHERE r.rank <= $ranking_max
      AND ($sufixo IS NULL OR toLower(d.name) ENDS WITH $sufixo)
    WITH d, ranking, min(r.rank) AS posicao,
         collect(DISTINCT r.reference_name) AS fontes_ranking
    CALL {
        WITH d
        MATCH (h:HostName {name:d.name})-[dom:PART_OF]->(d)
        MATCH (h)-[dns:RESOLVES_TO]->(ip:IP)
        WHERE dns.reference_name STARTS WITH 'openintel.'
          AND dom.reference_name = dns.reference_name
        MATCH (ip)-[part:PART_OF]->(p:BGPPrefix)<-[orig:ORIGINATE]-(a:AS)
        // Default routes do not establish a specific BGP origin for hosting.
        WHERE NOT p.prefix IN ['0.0.0.0/0', '::/0']
          AND ($asn IS NULL OR a.asn = $asn)
          AND ($prefixo IS NULL OR p.prefix = $prefixo)
          AND ($pais IS NULL OR EXISTS {
              MATCH (a)-[:COUNTRY]-(:Country {country_code:$pais})
          })
        RETURN collect(DISTINCT p.prefix) AS todos_prefixos,
               collect(DISTINCT ip.ip) AS todos_ips,
               collect(DISTINCT a.asn) AS todos_ases,
               collect(DISTINCT dns.reference_name) AS fontes_dns,
               collect(DISTINCT part.reference_name) AS fontes_ip_prefixo,
               collect(DISTINCT orig.reference_name) AS fontes_origem
    }
    WITH * WHERE size(todos_ases) > 0
    RETURN d.name AS dominio, ranking.name AS ranking, posicao, fontes_ranking,
           todos_prefixos[0..5] AS prefixos, todos_ips[0..5] AS ips,
           todos_ases[0..100] AS ases, fontes_dns, fontes_ip_prefixo, fontes_origem,
           size(todos_prefixos) > 5 OR size(todos_ips) > 5
               OR size(todos_ases) > 100 AS evidencias_limitadas
    ORDER BY posicao, dominio
    LIMIT $limite
"""
