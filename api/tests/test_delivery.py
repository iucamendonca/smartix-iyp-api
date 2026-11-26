"""Delivery regression tests; stdlib runner works without Docker or pytest."""
import asyncio
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from app import db
from app.main import app

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'iyp'))
import configurar_storage
import latest_dump
from supervisor import Supervisor, atomic_json


async def request(url):
    parsed = urlsplit(url)
    sent = []
    once = False

    async def receive():
        nonlocal once
        if not once:
            once = True
            return {'type': 'http.request', 'body': b'', 'more_body': False}
        await asyncio.Event().wait()

    async def send(message):
        sent.append(message)

    # Some restricted hosts delay cross-thread event-loop wakeups. A bounded
    # ticker also keeps these tests from hanging on a worker notification.
    async def tick():
        while True:
            await asyncio.sleep(0.01)

    ticker = asyncio.create_task(tick())
    try:
        await asyncio.wait_for(app({'type': 'http', 'asgi': {'version': '3.0'}, 'http_version': '1.1',
               'method': 'GET', 'scheme': 'http', 'path': parsed.path,
               'raw_path': parsed.path.encode(), 'query_string': parsed.query.encode(),
               'headers': [], 'client': ('127.0.0.1', 1), 'server': ('test', 80),
               'root_path': ''}, receive, send), timeout=10)
    finally:
        ticker.cancel()
    start = next(m for m in sent if m['type'] == 'http.response.start')
    body = b''.join(m.get('body', b'') for m in sent if m['type'] == 'http.response.body')
    return start['status'], json.loads(body), dict(start['headers'])


class APITests(unittest.TestCase):
    def get(self, path):
        return asyncio.run(request(path))

    def test_country_does_not_limit_asns_before_ranking(self):
        with patch.object(db, 'read', return_value=[{'dominio': 'ranked.test', 'ases': [99999]}]) as read:
            status, body, headers = self.get('/paises/br/top-dominios?limite=2')
        self.assertEqual(status, 200)
        self.assertEqual(body['dominios'][0]['ases'], [99999])
        params = read.call_args.kwargs
        self.assertEqual(params['pais'], 'BR')
        self.assertIsNone(params['asn'])
        self.assertIn(b'x-process-time-ms', headers)

    def test_parameters_are_not_interpolated(self):
        with patch.object(db, 'read', return_value=[]) as read:
            status, body, _ = self.get('/ases/15169/top-dominios?tld=COM.BR&ranking=custom')
        self.assertEqual(status, 200)
        query = read.call_args.args[0]
        self.assertNotIn('15169', query)
        self.assertNotIn('custom', query)
        self.assertEqual(read.call_args.kwargs['sufixo'], '.com.br')
        self.assertEqual(read.call_args.kwargs['ranking'], 'custom')

    def test_prefix_profile_keeps_requested_prefix(self):
        calls = []

        def read(query, **params):
            calls.append((query, params))
            if 'RETURN DISTINCT a.asn AS asn ORDER BY asn LIMIT $limite' in query:
                return [{'asn': 15169}]
            if 'RETURN a.asn AS asn LIMIT 1' in query:
                return [{'asn': 15169}]
            return []

        with patch.object(db, 'read', side_effect=read):
            status, body, _ = self.get('/consulta?prefixo=8.8.8.0%2F24')
        self.assertEqual(status, 200)
        domain_params = [p for q, p in calls if 'dns:RESOLVES_TO' in q]
        self.assertEqual(domain_params[0]['prefixo'], '8.8.8.0/24')
        self.assertEqual(domain_params[0]['asn'], 15169)
        self.assertIn('top_dominios', body['resultados'][0]['tempos_secoes_ms'])

    def test_timeout_is_not_reported_as_successful_empty_result(self):
        def read(query, **params):
            if 'RETURN a.asn AS asn LIMIT 1' in query:
                return [{'asn': 15169}]
            if 'dns:RESOLVES_TO' in query:
                raise TimeoutError('simulated')
            return []

        with patch.object(db, 'read', side_effect=read):
            status, body, _ = self.get('/consulta?asn=15169')
        self.assertEqual(status, 200)
        self.assertTrue(body['resultados'][0]['perfil_parcial'])
        self.assertEqual(body['resultados'][0]['erros_secoes'][0]['secao'], 'top_dominios')
        with patch.object(db, 'read', side_effect=TimeoutError('simulated')):
            self.assertEqual(self.get('/ases/15169/top-dominios')[0], 503)

    def test_invalid_selectors_never_access_database(self):
        with patch.object(db, 'read') as read:
            for path in ['/consulta', '/consulta?asn=1&nome=Google',
                         '/paises/BRA/top-dominios', '/ases/0/top-dominios-ixps',
                         '/prefixos/top-dominios?cidr=8.8.8.1%2F24']:
                self.assertEqual(self.get(path)[0], 422, path)
            read.assert_not_called()

    def test_domain_ixp_relation_preserves_same_asn(self):
        def read(query, **params):
            self.assertEqual(params['asn'], 15169)
            if 'dns:RESOLVES_TO' in query:
                return [{'dominio': 'ranked.test', 'ases': [15169]}]
            return [{'ixp': 'Test IXP', 'pais': 'BR'}]

        with patch.object(db, 'read', side_effect=read):
            status, body, _ = self.get('/ases/15169/top-dominios-ixps?pais_ixp=br')
        self.assertEqual(status, 200)
        self.assertEqual(body['dominios'][0]['ases'], [body['asn']])
        self.assertEqual(body['ixps'][0]['pais'], 'BR')

    def test_ambiguous_name_returns_profiles_together(self):
        def read(query, **params):
            if 'RETURN DISTINCT a.asn AS asn ORDER BY asn LIMIT $limite' in query:
                return [{'asn': n} for n in [6432, 15169, 99999]]
            if 'RETURN a.asn AS asn LIMIT 1' in query:
                return [{'asn': params['asn']}]
            if 'n.name AS nome' in query:
                return [{'nome': 'Google', 'fonte': 'test'}]
            return []

        with patch.object(db, 'read', side_effect=read):
            status, body, _ = self.get('/consulta?nome=Google&incluir_dominios=false')
        self.assertEqual(status, 200)
        self.assertEqual([p['asn'] for p in body['resultados']], [6432, 15169])
        self.assertTrue(body['mais_ases_correspondentes'])
        self.assertTrue(all(p['nomes'] and 'ixps' in p and 'siblings' in p for p in body['resultados']))


class SwapTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.s = Supervisor(self.tmp.name)
        self.s.active.mkdir()
        (self.s.active / 'old').write_text('old-store')
        self.s.staging.mkdir()
        (self.s.staging / 'new').write_text('new-store')
        self.meta = {'date': '2026-11-12', 'url': 'https://test/dump'}

    def test_success_commits_only_after_healthcheck(self):
        def ready(validate=False):
            self.assertTrue(validate)
            self.assertFalse(self.s.marker.exists())
            self.assertTrue((self.s.active / 'new').exists())
        with patch.object(self.s, 'stop_server'), patch.object(self.s, 'start_server'), \
             patch.object(self.s, 'wait_ready', side_effect=ready):
            self.s.activate(self.meta)
        self.assertEqual(json.loads(self.s.marker.read_text()), self.meta)
        self.assertTrue((self.s.backup / 'old').exists())
        self.assertFalse(self.s.journal.exists())

    def test_bad_new_database_rolls_back_and_does_not_advance_date(self):
        with patch.object(self.s, 'stop_server'), patch.object(self.s, 'start_server'), \
             patch.object(self.s, 'wait_ready', side_effect=[RuntimeError('bad dump'), None]):
            with self.assertRaisesRegex(RuntimeError, 'bad dump'):
                self.s.activate(self.meta)
        self.assertTrue((self.s.active / 'old').exists())
        self.assertFalse(self.s.marker.exists())
        self.assertTrue(list(self.s.root.glob('data-failed-*')))

    def test_unclean_stop_aborts_before_renaming(self):
        with patch.object(self.s, 'stop_server', side_effect=RuntimeError('busy')):
            with self.assertRaisesRegex(RuntimeError, 'busy'):
                self.s.activate(self.meta)
        self.assertTrue((self.s.active / 'old').exists())
        self.assertFalse(self.s.journal.exists())

    def test_restart_after_first_rename_restores_previous_store(self):
        atomic_json(self.s.journal, {'new': self.meta, 'had_active': True})
        self.s.active.rename(self.s.backup)
        self.s.recover()
        self.assertTrue((self.s.active / 'old').exists())

    def test_restart_after_second_rename_restores_previous_store(self):
        atomic_json(self.s.journal, {'new': self.meta, 'had_active': True})
        self.s.active.rename(self.s.backup)
        self.s.staging.rename(self.s.active)
        self.s.recover()
        self.assertTrue((self.s.active / 'old').exists())

    def test_restart_after_commit_keeps_new_store(self):
        atomic_json(self.s.journal, {'new': self.meta, 'had_active': True})
        self.s.active.rename(self.s.backup)
        self.s.staging.rename(self.s.active)
        atomic_json(self.s.marker, self.meta)
        self.s.recover()
        self.assertTrue((self.s.active / 'new').exists())

    def test_restore_failure_keeps_server_running(self):
        shutil_remove(self.s.staging)
        with patch('supervisor.shutil.disk_usage') as usage, \
             patch.object(self.s, 'archive_plan', return_value={'compressed':20*1024**3, 'expanded':200*1024**3}), \
             patch.object(self.s, 'dump_bytes', return_value=200*1024**3), \
             patch.object(latest_dump, 'download'), \
             patch('supervisor.subprocess.run', side_effect=subprocess.CalledProcessError(1, 'load')):
            usage.return_value.free = 10**15
            with self.assertRaises(subprocess.CalledProcessError):
                self.s.prepare(self.meta)
        self.assertTrue((self.s.active / 'old').exists())
        self.assertFalse(self.s.marker.exists())

    def test_no_update_for_equal_or_older_dump(self):
        atomic_json(self.s.marker, self.meta)
        with patch.object(latest_dump, 'latest', return_value={**self.meta, 'date': '2026-11-01'}), \
             patch.object(self.s, 'prepare') as prepare:
            self.s.update()
        prepare.assert_not_called()

    def test_resumed_download_is_not_charged_twice_to_free_space(self):
        shutil_remove(self.s.staging)

        def loaded(*args, **kwargs):
            (self.s.staging / 'databases' / 'neo4j').mkdir(parents=True)

        with patch.object(latest_dump, 'cached_bytes', return_value=10 * 1024**3), \
             patch.object(self.s, 'archive_plan', return_value={'compressed':20*1024**3, 'expanded':200*1024**3}), \
             patch.object(self.s, 'dump_bytes', return_value=200*1024**3), \
             patch.object(latest_dump, 'download'), \
             patch('supervisor.shutil.disk_usage') as usage, \
             patch('supervisor.subprocess.run', side_effect=loaded):
            usage.return_value.free = 233 * 1024**3
            self.s.prepare(self.meta)
        self.assertTrue((self.s.active / 'old').exists())

    def test_insufficient_space_preserves_active_store(self):
        shutil_remove(self.s.staging)
        with patch.object(latest_dump, 'cached_bytes', return_value=0), \
             patch.object(self.s, 'archive_plan', return_value={'compressed':20*1024**3, 'expanded':200*1024**3}), \
             patch.object(latest_dump, 'download') as download, \
             patch('supervisor.shutil.disk_usage') as usage:
            usage.return_value.free = 233 * 1024**3
            with self.assertRaisesRegex(RuntimeError, 'Espaço insuficiente'):
                self.s.prepare(self.meta)
            download.assert_not_called()
        self.assertTrue((self.s.active / 'old').exists())

    def test_rechecks_actual_free_space_after_download(self):
        from types import SimpleNamespace
        shutil_remove(self.s.staging)
        with patch.object(latest_dump, 'cached_bytes', return_value=0), \
             patch.object(self.s, 'archive_plan', return_value={'compressed':20*1024**3, 'expanded':200*1024**3}), \
             patch.object(self.s, 'dump_bytes', return_value=200*1024**3), \
             patch.object(latest_dump, 'download'), \
             patch('supervisor.shutil.disk_usage', side_effect=[SimpleNamespace(free=10**15), SimpleNamespace(free=1)]), \
             patch('supervisor.subprocess.run') as load:
            with self.assertRaisesRegex(RuntimeError, 'após baixar'):
                self.s.prepare(self.meta)
            load.assert_not_called()
        self.assertTrue((self.s.active / 'old').exists())
        self.assertFalse(self.s.staging.exists())

    def test_reads_expanded_byte_count_from_admin(self):
        from types import SimpleNamespace
        with patch('supervisor.subprocess.run', return_value=SimpleNamespace(stdout='Database: neo4j\nFiles: 99\nBytes: 206243218262\n')):
            self.assertEqual(self.s.dump_bytes('/fixture'), 206243218262)

    def test_unknown_dump_size_is_rejected(self):
        from types import SimpleNamespace
        with patch('supervisor.subprocess.run', return_value=SimpleNamespace(stdout='Unknown format')):
            with self.assertRaisesRegex(RuntimeError, 'tamanho descompactado'):
                self.s.dump_bytes('/fixture')


def shutil_remove(path):
    import shutil
    shutil.rmtree(path)


class StorageTests(unittest.TestCase):
    def test_migrates_external_base_without_moving_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            external = root / 'external' / 'data'
            external.mkdir(parents=True)
            (root / '.env').write_text(f'IYP_DATA_DIR={external}\n')
            configurar_storage.configure(root)
            self.assertIn(str(external.parent), (root / '.env').read_text())
            self.assertTrue(external.is_dir())
            before = (root / '.env').read_text()
            configurar_storage.configure(root)
            self.assertEqual(before, (root / '.env').read_text())

    def test_conflicting_paths_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.env').write_text('IYP_DATA_DIR=./external/data\nIYP_STORAGE_DIR=./storage\n')
            with self.assertRaisesRegex(RuntimeError, 'diverge'):
                configurar_storage.configure(root)


class DownloadTests(unittest.TestCase):
    def test_only_matching_url_counts_toward_resume_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            dumps = Path(tmp)
            (dumps / 'neo4j.dump.part').write_bytes(b'partial')
            (dumps / '.pending-url').write_text('https://test/current.dump')
            with patch.object(latest_dump, 'DUMPS', dumps):
                self.assertEqual(latest_dump.cached_bytes({'date': '2026-11-25', 'url': 'https://test/current.dump'}), 7)
                self.assertEqual(latest_dump.cached_bytes({'date': '2026-11-25', 'url': 'https://test/other.dump'}), 0)

    def test_discovery_skips_latest_day_without_dump(self):
        archive = latest_dump.ARCHIVE
        listings = {archive: ['2026/'], archive + '2026/': ['11/'],
                    archive + '2026/11/': ['25/', '26/'],
                    archive + '2026/11/26/': ['incomplete.part'],
                    archive + '2026/11/25/': ['iyp-2026-11-25.dump']}
        with patch.object(latest_dump, 'listing', side_effect=listings.__getitem__):
            result = latest_dump.latest()
        self.assertEqual(result['date'], '2026-11-25')
        self.assertTrue(result['url'].endswith('/25/iyp-2026-11-25.dump'))

    def test_unidentified_partial_download_is_not_resumed(self):
        with tempfile.TemporaryDirectory() as tmp:
            dumps = Path(tmp)
            partial = dumps / 'neo4j.dump.part'
            partial.write_bytes(b'previous-unidentified-content')

            def curl(*args, **kwargs):
                self.assertFalse(partial.exists())
                partial.write_bytes(b'x' * (1024 * 1024))

            meta = {'date': '2026-11-25', 'url': 'https://test/iyp.dump'}
            with patch.object(latest_dump, 'DUMPS', dumps), \
                 patch.object(latest_dump.shutil, 'disk_usage') as usage, \
                 patch.object(latest_dump.subprocess, 'run', side_effect=curl):
                usage.return_value.free = 10**15
                latest_dump.download(meta)
            marker = json.loads((dumps / 'downloaded.json').read_text())
            self.assertEqual(marker['date'], meta['date'])
            self.assertEqual(marker['bytes'], (dumps / 'neo4j.dump').stat().st_size)

    def test_cached_dump_requires_matching_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            dumps = Path(tmp)
            meta = {'date': '2026-11-25', 'url': 'https://test/iyp.dump'}
            (dumps / 'neo4j.dump').write_bytes(b'truncated')
            (dumps / 'downloaded.json').write_text(json.dumps({**meta, 'bytes': 1024**2}))

            def curl(*args, **kwargs):
                (dumps / 'neo4j.dump.part').write_bytes(b'x' * 1024**2)

            with patch.object(latest_dump, 'DUMPS', dumps), \
                 patch.object(latest_dump.shutil, 'disk_usage') as usage, \
                 patch.object(latest_dump.subprocess, 'run', side_effect=curl) as run:
                usage.return_value.free = 10**15
                latest_dump.download(meta)
                self.assertEqual(run.call_count, 1)


if __name__ == '__main__':
    unittest.main()
