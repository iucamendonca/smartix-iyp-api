"""Exercise real Cypher and HTTP against the isolated test Compose only."""
import json
import time
from urllib.request import Request, urlopen


def cypher(statement):
    body = json.dumps({'statements': [{'statement': statement}]}).encode()
    req = Request('http://127.0.0.1:17474/db/neo4j/tx/commit', data=body,
                  headers={'Content-Type': 'application/json'})
    with urlopen(req, timeout=30) as response:
        result = json.load(response)
    if result['errors']:
        raise RuntimeError(result['errors'])
    return result['results']


def get(path):
    with urlopen('http://127.0.0.1:18000' + path, timeout=30) as response:
        return json.load(response)


def main():
    for attempt in range(90):
        try:
            get('/health/ready')
            break
        except OSError:
            if attempt == 89:
                raise
            time.sleep(2)
    count = cypher('MATCH (n) RETURN count(n) AS n')[0]['data'][0]['row'][0]
    if count:
        raise RuntimeError('Base de teste não está vazia; nenhuma alteração efetuada')
    cypher("""
        CREATE (a:AS {asn:15169}), (b:AS {asn:99999}),
               (c:Country {country_code:'US'}),
               (ix:IXP {name:'Fixture IX'}), (n:Name {name:'Google Fixture'}),
               (p:Prefix:BGPPrefix {prefix:'192.0.2.0/24'}),
               (q:Prefix:BGPPrefix {prefix:'198.51.100.0/24'}),
               (ip:IP {ip:'192.0.2.1'}), (ip2:IP {ip:'198.51.100.1'}),
               (d:DomainName {name:'fixture.example'}),
               (e:DomainName {name:'better.example'}),
               (h:HostName {name:'fixture.example'}),
               (j:HostName {name:'better.example'}),
               (r:Ranking {name:'Tranco top 1M'}),
               (a)-[:COUNTRY {reference_name:'fixture'}]->(c),
               (b)-[:COUNTRY {reference_name:'fixture'}]->(c),
               (a)-[:MEMBER_OF {reference_name:'fixture'}]->(ix),
               (ix)-[:COUNTRY {reference_name:'fixture'}]->(c),
               (a)-[:SIBLING_OF {reference_name:'fixture'}]->(b),
               (a)-[:NAME {reference_name:'fixture'}]->(n),
               (b)-[:NAME {reference_name:'fixture'}]->(n),
               (a)-[:ORIGINATE {reference_name:'fixture.origin'}]->(p),
               (b)-[:ORIGINATE {reference_name:'fixture.origin'}]->(q),
               (ip)-[:PART_OF {reference_name:'iyp.ip2prefix'}]->(p),
               (ip2)-[:PART_OF {reference_name:'iyp.ip2prefix'}]->(q),
               (h)-[:RESOLVES_TO {reference_name:'openintel.fixture'}]->(ip),
               (j)-[:RESOLVES_TO {reference_name:'openintel.fixture'}]->(ip2),
               (h)-[:PART_OF {reference_name:'openintel.fixture'}]->(d),
               (j)-[:PART_OF {reference_name:'openintel.fixture'}]->(e),
               (d)-[:RANK {rank:10,reference_name:'tranco.top1m'}]->(r),
               (e)-[:RANK {rank:5,reference_name:'tranco.top1m'}]->(r)
    """)
    # A top-ranked hostname resolving to loopback must not be attributed to ASes
    # merely because the snapshot contains an advertised default route.
    cypher("""
        MATCH (a:AS {asn:15169}), (r:Ranking {name:'Tranco top 1M'})
        CREATE (d:DomainName {name:'default-route.example'}),
               (h:HostName {name:'default-route.example'}),
               (v4:IP {ip:'127.0.0.1'}), (v6:IP {ip:'::1'}),
               (p4:Prefix:BGPPrefix {prefix:'0.0.0.0/0'}),
               (p6:Prefix:BGPPrefix {prefix:'::/0'}),
               (d)-[:RANK {rank:1}]->(r),
               (h)-[:PART_OF {reference_name:'openintel.fixture'}]->(d),
               (h)-[:RESOLVES_TO {reference_name:'openintel.fixture'}]->(v4),
               (h)-[:RESOLVES_TO {reference_name:'openintel.fixture'}]->(v6),
               (v4)-[:PART_OF]->(p4), (v6)-[:PART_OF]->(p6),
               (a)-[:ORIGINATE]->(p4), (a)-[:ORIGINATE]->(p6)
    """)
    assert get('/ases/15169/top-dominios')['dominios'][0]['dominio'] == 'fixture.example'
    assert get('/prefixos/top-dominios?cidr=192.0.2.0%2F24')['dominios'][0]['prefixos'] == ['192.0.2.0/24']
    country = get('/paises/US/top-dominios?limite=1')['dominios']
    assert country[0]['dominio'] == 'better.example' and country[0]['ases'] == [99999]
    assert get('/ases/15169/top-dominios?tld=br')['dominios'] == []
    assert get('/ases/15169/top-dominios?ranking_max=9')['dominios'] == []
    assert get('/ases/15169/top-dominios?ranking=missing')['dominios'] == []
    assert get('/prefixos/top-dominios?cidr=0.0.0.0%2F0')['dominios'] == []
    assert get('/prefixos/top-dominios?cidr=%3A%3A%2F0')['dominios'] == []
    assert get('/ases/15169/siblings')['siblings'][0]['asn'] == 99999
    relation = get('/ases/15169/top-dominios-ixps')
    assert relation['dominios'][0]['ases'] == [15169]
    assert relation['ixps'][0]['ixp'] == 'Fixture IX'
    profiles = get('/consulta?nome=Google&limite_ases=2')['resultados']
    assert [p['asn'] for p in profiles] == [15169, 99999]
    assert all(not p['perfil_parcial'] and p['top_dominios'] for p in profiles)
    scoped = get('/consulta?prefixo=192.0.2.0%2F24')['resultados'][0]
    assert scoped['top_dominios'][0]['dominio'] == 'fixture.example'
    print('Integração real aprovada: AS, prefixo, país, filtros, siblings, IXPs e perfis por nome.')


if __name__ == '__main__':
    main()
