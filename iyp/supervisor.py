"""Own the Neo4j process and update its snapshot without access to Docker's socket.

Only the parent storage directory is mounted. Sibling directories can consequently
be renamed without leaving Neo4j bound to an old mount inode. A durable journal
makes interrupted swaps recoverable on restart.
"""
import fcntl
import json
import logging
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import threading
import tempfile
import time
from urllib.request import Request, urlopen

import latest_dump

log = logging.getLogger("smartix.update")


def atomic_json(path, value):
    tmp = path.with_suffix('.tmp')
    with tmp.open('w') as stream:
        json.dump(value, stream)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())
    tmp.replace(path)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Supervisor:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.active = self.root / 'data'
        self.staging = self.root / 'data-next'
        self.backup = self.root / 'data-previous'
        self.journal = self.root / 'update-journal.json'
        self.marker = self.root / 'active.json'
        self.status = self.root / 'update-status.json'
        self.request_file = self.root / 'update-requested'
        self.stopping = threading.Event()
        self.requested = threading.Event()
        self.child = None

    def state(self, phase, **extra):
        atomic_json(self.status, {'phase': phase, 'time': time.time(), **extra})
        log.info('phase=%s dump=%s', phase, extra.get('dump', {}).get('date', 'unknown'))

    def stop_server(self):
        if self.child is None:
            return
        if self.child.poll() is None:
            os.killpg(self.child.pid, signal.SIGTERM)
            try:
                self.child.wait(timeout=120)
            except subprocess.TimeoutExpired:
                # Never rename a store after an unclean shutdown during an update.
                raise RuntimeError('Neo4j não parou em 120s; troca cancelada')
        self.child = None

    def start_server(self):
        env = dict(os.environ)
        env['NEO4J_server_directories_data'] = str(self.active)
        env['NEO4J_server_directories_transaction_logs_root'] = str(self.active / 'transactions')
        self.child = subprocess.Popen(['/startup/docker-entrypoint.sh', 'neo4j'],
                                      env=env, start_new_session=True)

    def cypher(self, query):
        return subprocess.run(['cypher-shell', '-a', 'bolt://localhost:7687',
                               '--format', 'plain', query], check=True,
                              capture_output=True, text=True, timeout=30).stdout

    def wait_ready(self, validate=False):
        deadline = time.monotonic() + int(os.getenv('IYP_READY_TIMEOUT', '600'))
        while time.monotonic() < deadline and not self.stopping.is_set():
            if self.child is None or self.child.poll() is not None:
                raise RuntimeError('Neo4j encerrou antes do healthcheck')
            try:
                self.cypher('RETURN 1 AS ok;')
                if validate:
                    # Reject an empty / unrelated database before accepting its date.
                    result = self.cypher('MATCH (:AS) RETURN 1 AS snapshot_valid LIMIT 1;')
                    if '1' not in result.strip().splitlines():
                        raise RuntimeError('Dump sem nós AS')
                    result = self.cypher("""
                        MATCH (d:DomainName)-[r:RANK]->(:Ranking)
                        WHERE r.rank <= 1000
                        WITH DISTINCT d
                        MATCH (h:HostName {name:d.name})-[dom:PART_OF]->(d)
                        MATCH (h)-[dns:RESOLVES_TO]->(ip:IP)
                        WHERE dns.reference_name STARTS WITH 'openintel.'
                          AND dom.reference_name = dns.reference_name
                        MATCH (ip)-[:PART_OF]->(p:BGPPrefix)<-[:ORIGINATE]-(a:AS)
                        WHERE NOT p.prefix IN ['0.0.0.0/0', '::/0']
                        RETURN 1 AS snapshot_valid LIMIT 1;
                    """)
                    if '1' not in result.strip().splitlines():
                        raise RuntimeError('Dump sem cadeia ranking → DNS → IP → BGP → AS nos top 1000')
                return
            except (subprocess.SubprocessError, OSError):
                self.stopping.wait(3)
        raise RuntimeError('Neo4j não passou no healthcheck')

    def recover(self):
        """No child is running here; undo any uncommitted directory swap."""
        if not self.journal.exists():
            return
        record = json.loads(self.journal.read_text())
        if self.marker.exists() and json.loads(self.marker.read_text()) == record['new']:
            # Commit happened; only journal cleanup was interrupted.
            self.journal.unlink()
            return
        if self.backup.exists():
            if self.active.exists():
                failed = self.root / ('data-failed-' + str(time.time_ns()))
                self.active.rename(failed)
            self.backup.rename(self.active)
        elif not record['had_active'] and self.active.exists():
            self.active.rename(self.root / ('data-failed-' + str(time.time_ns())))
        self.journal.unlink()
        self.state('rollback', reason='Troca interrompida recuperada')

    def dump_bytes(self, directory):
        result = subprocess.run([
            'neo4j-admin', 'database', 'load', 'neo4j', '--info',
            '--from-path=' + str(directory),
        ], check=True, capture_output=True, text=True, timeout=60)
        match = re.search(r'^Bytes:\s*(\d+)\s*$', result.stdout, re.MULTILINE)
        if not match or int(match.group(1)) <= 0:
            raise RuntimeError('neo4j-admin --info não informou o tamanho descompactado do dump')
        return int(match.group(1))

    def archive_plan(self, meta):
        # Neo4j's dump header contains the expanded byte count. Read a small
        # HTTP range, never the full archive, before reserving restore space.
        request = Request(meta['url'], headers={
            'Range': 'bytes=0-65535', 'User-Agent': 'SmartIX-IYP/0.5',
        })
        with urlopen(request, timeout=30) as response:
            content_range = response.headers.get('Content-Range', '')
            total = re.search(r'/(\d+)$', content_range)
            if total:
                compressed = int(total.group(1))
            elif response.status == 200 and response.headers.get('Content-Length'):
                compressed = int(response.headers['Content-Length'])
            else:
                compressed = 22 * 1024**3  # conservative fallback without a length
            header = response.read(65536)
        with tempfile.TemporaryDirectory(prefix='dump-probe-', dir=self.root) as directory:
            (Path(directory) / 'neo4j.dump').write_bytes(header)
            expanded = self.dump_bytes(directory)
        return {'compressed': compressed, 'expanded': expanded}

    @staticmethod
    def restore_budget(expanded):
        # Room for the store, recovery/checkpoint writes and a fresh system DB.
        return expanded * 11 // 10 + 1024**3

    def prepare(self, meta):
        if self.staging.exists():
            raise RuntimeError('data-next já existe: inspecione a restauração anterior antes de remover')
        if self.backup.exists():
            # One rollback snapshot only; retain it until the next successful update
            # is requested, when the currently healthy active store is the fallback.
            shutil.rmtree(self.backup)
        plan = self.archive_plan(meta)
        # A resumed download already occupies disk space. Charging the full dump
        # again would reject otherwise safe restarts on a nearly full host.
        dump_budget = plan['compressed'] * 105 // 100 + 256 * 1024**2
        remaining_download = max(0, dump_budget - latest_dump.cached_bytes(meta))
        needed = self.restore_budget(plan['expanded']) + remaining_download
        if shutil.disk_usage(self.root).free < needed:
            raise RuntimeError(f'Espaço insuficiente para dump + base separada: mínimo {needed} bytes')
        self.state('download', dump=meta, archive_bytes=plan, required_free_bytes=needed)
        latest_dump.download(meta, required_free_bytes=remaining_download)
        if self.stopping.is_set():
            raise RuntimeError('Encerramento solicitado antes da restauração')
        # Recheck the complete file and actual free space: the archive or other
        # disk users may have changed since the initial metadata request.
        expanded = self.dump_bytes(latest_dump.DUMPS)
        if shutil.disk_usage(self.root).free < self.restore_budget(expanded):
            raise RuntimeError('Espaço insuficiente após baixar o dump; base ativa preservada')
        self.state('restore', dump=meta)
        self.staging.mkdir()
        config = self.root / 'load.conf'
        config.write_text(f'server.directories.data={self.staging}\n'
                          f'server.directories.transaction.logs.root={self.staging / "transactions"}\n')
        # The importer is deliberately the SAME version as the serving DBMS. If a
        # future dump changes store format, fail here with the old store untouched.
        subprocess.run(['neo4j-admin', 'database', 'load', 'neo4j',
                        '--from-path=' + str(latest_dump.DUMPS),
                        '--additional-config=' + str(config)], check=True)
        if not (self.staging / 'databases' / 'neo4j').is_dir():
            raise RuntimeError('Restauração não produziu databases/neo4j')

    def activate(self, meta):
        if self.stopping.is_set():
            raise RuntimeError('Encerramento solicitado antes da troca')
        self.stop_server()
        record = {'new': meta, 'had_active': self.active.exists()}
        atomic_json(self.journal, record)
        try:
            if self.active.exists():
                self.active.rename(self.backup)
            self.staging.rename(self.active)
            self.start_server()
            self.wait_ready(validate=True)
            atomic_json(self.marker, meta)
        except BaseException:
            self.stop_server()
            self.recover()
            if record['had_active'] and not self.stopping.is_set():
                self.start_server()
                self.wait_ready()
            raise
        self.journal.unlink()
        self.state('ready', dump=meta)

    def update(self):
        meta = latest_dump.latest()  # resolve ONCE; never relabel an older download
        current = json.loads(self.marker.read_text()) if self.marker.exists() else {}
        if current.get('date', '') >= meta['date']:
            self.state('current', dump=current)
            return
        self.prepare(meta)
        self.activate(meta)

    def run(self):
        lock = (self.root / '.supervisor.lock').open('w')
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.recover()
        if (self.active / 'databases' / 'neo4j').is_dir():
            self.start_server()
            self.wait_ready()
            self.state('serving_existing')
        elif self.active.exists() and any(self.active.iterdir()):
            raise RuntimeError('Diretório data não vazio e sem banco reconhecido; não será sobrescrito')
        elif self.active.exists():
            self.active.rmdir()
        interval = max(60, int(os.getenv('IYP_UPDATE_INTERVAL_SECONDS', '86400')))
        automatic = os.getenv('IYP_AUTO_UPDATE', 'true').lower() == 'true'
        try:
            while not self.stopping.is_set():
                if self.request_file.exists():
                    self.request_file.unlink(missing_ok=True)
                    self.requested.set()
                if automatic or self.requested.is_set() or self.child is None:
                    self.requested.clear()
                    try:
                        self.update()
                    except Exception as exc:
                        log.exception('Atualização não concluída; base anterior preservada')
                        self.state('error', error=str(exc))
                        if self.child is None:
                            raise
                deadline = time.monotonic() + interval
                while time.monotonic() < deadline and not self.stopping.wait(1):
                    if self.child is not None and self.child.poll() is not None:
                        raise RuntimeError('Processo Neo4j encerrou inesperadamente')
                    if self.requested.is_set() or self.request_file.exists():
                        break
        finally:
            self.stop_server()
            lock.close()


def main():
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    supervisor = Supervisor(os.getenv('IYP_STORAGE_DIR', '/iyp'))
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: supervisor.stopping.set())
    supervisor.run()


if __name__ == '__main__':
    main()
