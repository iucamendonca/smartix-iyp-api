#!/usr/bin/env python3
"""Exercise actual Neo4j dump/load, HTTP download, activation and rollback.

All data live in a temporary directory and dedicated Docker containers/network.
No production store is mounted. This uses the supervisor's real disk-space guard,
which reads the expanded size from each dump's header rather than a fixed floor.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]


def command(*args, timeout=180):
    result = subprocess.run(args, text=True, capture_output=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f'{args[:4]}: {result.stdout}\n{result.stderr}')
    return result.stdout


def wait_for(description, predicate, timeout=240):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            value = predicate()
            if value:
                return value
        except (OSError, ValueError, RuntimeError) as exc:
            last = str(exc)
        time.sleep(2)
    raise RuntimeError(f'Timeout: {description}; último erro: {last}')


def run(image):
    prefix = 'smartix-update-test-' + uuid.uuid4().hex[:10]
    source, archive, serving = [prefix + '-' + suffix for suffix in ('source', 'archive', 'iyp')]
    containers = []
    report = {'executado_em': datetime.now(timezone.utc).isoformat(),
              'image': image, 'aprovado': False, 'etapas': []}
    (ROOT / 'storage').mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='update-test-', dir=ROOT / 'storage'))
    data, published, snapshots, serving_data = [work / p for p in ('source', 'archive', 'snapshots', 'serving')]
    for path in (data, published, snapshots, serving_data):
        path.mkdir()
    identity = f'{os.getuid()}:{os.getgid()}'

    def cypher(container, query):
        return command('docker', 'exec', container, 'cypher-shell',
                       '-a', 'bolt://localhost:7687', '--format', 'plain', query, timeout=40)

    def source_start():
        if source not in containers:
            command('docker', 'run', '-d', '--name', source, '--user', identity,
                    '-e', 'NEO4J_AUTH=none', '-e', 'NEO4J_server_memory_heap_max__size=512m',
                    '-e', 'NEO4J_server_memory_pagecache_size=256m',
                    '-v', f'{data}:/data', 'neo4j:5.26.28')
            containers.append(source)
        else:
            command('docker', 'start', source)
        wait_for('iniciar fonte do dump', lambda: cypher(source, 'RETURN 1;'))

    def dump(day):
        command('docker', 'stop', '-t', '120', source)
        target = snapshots / day
        target.mkdir()
        command('docker', 'run', '--rm', '--user', identity, '--entrypoint', 'neo4j-admin',
                '-v', f'{data}:/data', '-v', f'{target}:/dumps',
                'neo4j:5.26.28', 'database', 'dump', 'neo4j', '--to-path=/dumps')
        output = target / 'neo4j.dump'
        if output.stat().st_size < 1024**2:
            raise RuntimeError('Fixture comprimida menor que o mínimo de segurança de 1 MiB')
        return output

    def publish(day, snapshot):
        target = published / '2026' / '11' / day
        target.mkdir(parents=True)
        shutil.copyfile(snapshot, target / f'iyp-2026-11-{day}.dump')

    def accepted(day):
        marker = serving_data / 'active.json'
        return marker.is_file() and json.loads(marker.read_text())['date'] == f'2026-11-{day}'

    try:
        command('docker', 'network', 'create', prefix)
        print('Preparando três dumps reais em banco isolado...', flush=True)
        source_start()
        cypher(source, """
            CREATE (a:AS {asn:15169, snapshot:'one'}),
                   (d:DomainName {name:'fixture.example'}),
                   (h:HostName {name:'fixture.example'}),
                   (ip:IP {ip:'192.0.2.1'}),
                   (p:Prefix:BGPPrefix {prefix:'192.0.2.0/24'}),
                   (rank:Ranking {name:'Tranco top 1M'}),
                   (a)-[:ORIGINATE]->(p), (ip)-[:PART_OF]->(p),
                   (h)-[:PART_OF {reference_name:'openintel.fixture'}]->(d),
                   (h)-[:RESOLVES_TO {reference_name:'openintel.fixture'}]->(ip),
                   (d)-[:RANK {rank:1}]->(rank);
        """)
        # Random content makes a small but valid dump exceed the downloader's
        # production minimum size. No artificial bytes are appended to the archive.
        cypher(source, "UNWIND range(1,60000) AS i CREATE (:FixturePadding {value:randomUUID()+randomUUID()+randomUUID()});")
        first = dump('01')
        source_start()
        cypher(source, "MATCH (a:AS) SET a.snapshot='two';")
        second = dump('02')
        source_start()
        cypher(source, "MATCH (d:DomainName) DETACH DELETE d;")
        cypher(source, "MATCH (a:AS) SET a.snapshot='bad';")
        invalid = dump('03')
        publish('01', first)
        command('docker', 'run', '-d', '--name', archive, '--network', prefix,
                '--network-alias', 'archive', '-v', f'{published}:/archive:ro',
                'python:3.12-slim', 'python', '-m', 'http.server', '8080', '--directory', '/archive')
        containers.append(archive)
        wait_for('servidor HTTP do arquivo de teste', lambda: command(
            'docker', 'exec', archive, 'python', '-c',
            'import urllib.request; print(urllib.request.urlopen("http://localhost:8080/", timeout=5).status)',
        ))
        command('docker', 'run', '-d', '--name', serving, '--network', prefix,
                '--user', identity, '-e', 'NEO4J_AUTH=none', '-e', 'IYP_AUTO_UPDATE=false',
                '-e', 'IYP_UPDATE_INTERVAL_SECONDS=60', '-e', 'NEO4J_server_memory_heap_max__size=512m',
                '-e', 'NEO4J_server_memory_pagecache_size=256m',
                '-v', f'{serving_data}:/iyp', '-v', f'{ROOT / "tests"}:/tests:ro',
                '--entrypoint', 'tini', image, '-g', '--', 'python3', '/tests/update_driver.py')
        containers.append(serving)
        wait_for('primeira restauração', lambda: accepted('01'))
        assert '"one"' in cypher(serving, 'MATCH (a:AS) RETURN a.snapshot;')
        report['etapas'].append('Instalação inicial: descoberta, HTTP download, importação e healthcheck passaram')
        print(report['etapas'][-1], flush=True)

        publish('02', second)
        command('docker', 'exec', serving, 'touch', '/iyp/update-requested')
        wait_for('atualização para segundo dump', lambda: accepted('02'))
        assert '"two"' in cypher(serving, 'MATCH (a:AS) RETURN a.snapshot;')
        assert (serving_data / 'data-previous' / 'databases' / 'neo4j').is_dir()
        report['etapas'].append('Atualização: segunda importação, troca e preservação de backup passaram')
        print(report['etapas'][-1], flush=True)

        publish('03', invalid)
        command('docker', 'exec', serving, 'touch', '/iyp/update-requested')

        def rolled_back():
            state = serving_data / 'update-status.json'
            if not state.is_file():
                return False
            status = json.loads(state.read_text())
            return status if status['phase'] == 'error' else False

        rejected = wait_for('rejeitar dump sem DNS e recuperar anterior', rolled_back)
        assert accepted('02')
        assert '"two"' in cypher(serving, 'MATCH (a:AS) RETURN a.snapshot;')
        assert list(serving_data.glob('data-failed-*'))
        report['erro_esperado'] = rejected['error']
        report['etapas'].append('Rollback real: dump sem DNS rejeitado; data e dados do segundo dump preservados')
        print(report['etapas'][-1], flush=True)
        report['aprovado'] = True
    except Exception as exc:
        report['erro'] = str(exc)
        raise
    finally:
        if serving in containers:
            # docker logs writes stderr separately; collect both for the artifact.
            result = subprocess.run(['docker', 'logs', serving], capture_output=True, text=True)
            (ROOT / 'storage' / 'atualizacao-integracao.log').write_text(result.stdout + result.stderr)
        for container in reversed(containers):
            subprocess.run(['docker', 'rm', '-fv', container], capture_output=True)
        subprocess.run(['docker', 'network', 'rm', prefix], capture_output=True)
        shutil.rmtree(work)
        (ROOT / 'storage' / 'atualizacao-integracao.json').write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--image', default='smartix-iyp-iyp:latest')
    args = parser.parse_args()
    result = run(args.image)
    print(json.dumps(result, ensure_ascii=False, indent=2))
