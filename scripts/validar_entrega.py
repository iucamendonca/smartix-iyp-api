#!/usr/bin/env python3
"""Real HTTP checks + reproducible repeated top-domain latency measurements.

Exit nonzero on partial profiles, empty required results or transport errors.
Report is evidence of this execution, never fabricated example data.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import statistics
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen


def run(base, asn, prefixo, pais, repeticoes, timeout):
    cases = [
        ('ready', '/health/ready', {}, 'status'),
        ('perfil_asn', '/consulta', {'asn': asn, 'incluir_dominios': 'true'}, 'resultados'),
        ('perfil_nome', '/consulta', {'nome': 'Google', 'limite_ases': 3,
                                    'incluir_dominios': 'true'}, 'resultados'),
        ('siblings', f'/ases/{asn}/siblings', {}, 'siblings'),
        ('dominios_asn', f'/ases/{asn}/top-dominios', {'ranking_max': 1000}, 'dominios'),
        ('dominios_prefixo', '/prefixos/top-dominios', {'cidr': prefixo, 'ranking_max': 1000}, 'dominios'),
        ('dominios_pais', f'/paises/{pais}/top-dominios', {'ranking_max': 1000}, 'dominios'),
        ('dominios_ixps', f'/ases/{asn}/top-dominios-ixps', {'ranking_max': 1000}, 'dominios'),
    ]
    report = {'executado_em': datetime.now(timezone.utc).isoformat(),
              'base': base, 'asn': asn, 'prefixo': prefixo, 'pais': pais,
              'timeout_cliente_s': timeout, 'amostras': []}
    for name, path, params, field in cases:
        if name == 'dominios_prefixo' and not prefixo:
            previous = [s for s in report['amostras'] if s['teste'] == 'dominios_asn' and s['ok']]
            candidates = [p for s in previous for d in s['resposta']['dominios'] for p in d.get('prefixos', [])]
            if candidates:
                prefixo = candidates[0]
                report['prefixo'] = prefixo
                params['cidr'] = prefixo
            else:
                report['amostras'].append({'teste': name, 'ok': False,
                                           'erro': 'Sem prefixo observado nos top domains do ASN',
                                           'tempo_cliente_s': 0})
                continue
        for attempt in range(repeticoes if 'dominios' in name else 1):
            url = base.rstrip('/') + path + ('?' + urlencode(params) if params else '')
            started = time.perf_counter()
            sample = {'teste': name, 'repeticao': attempt + 1, 'url': url, 'ok': False}
            try:
                with urlopen(url, timeout=timeout) as response:
                    body = json.load(response)
                    sample['http_status'] = response.status
                    sample['tempo_servidor_ms'] = response.headers.get('X-Process-Time-Ms')
                value = body.get(field)
                sample['quantidade'] = len(value) if isinstance(value, list) else int(bool(value))
                sample['perfis_parciais'] = [x['asn'] for x in body.get('resultados', [])
                                             if x.get('perfil_parcial')]
                sample['ok'] = bool(value) and not sample['perfis_parciais']
                if name == 'perfil_asn':
                    sample['ok'] = sample['ok'] and all(x.get('top_dominios') for x in body['resultados'])
                if name == 'dominios_ixps':
                    sample['ok'] = sample['ok'] and bool(body.get('ixps'))
                sample['resposta'] = body
            except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
                sample['erro'] = str(exc)
            sample['tempo_cliente_s'] = round(time.perf_counter() - started, 3)
            report['amostras'].append(sample)
            print(f"{name} #{attempt+1}: {sample['tempo_cliente_s']}s ok={sample['ok']} n={sample.get('quantidade', 0)}", flush=True)
    report['latencias'] = {}
    for name, *_ in cases:
        samples = [s for s in report['amostras'] if s['teste'] == name]
        times = [s['tempo_cliente_s'] for s in samples if s['ok']]
        report['latencias'][name] = {'sucessos': len(times), 'tentativas': len(samples),
                                     'mediana_s': statistics.median(times) if times else None,
                                     'maximo_s': max(times) if times else None}
    report['aprovado'] = all(s['ok'] for s in report['amostras'])
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--base', default='http://127.0.0.1:8000')
    parser.add_argument('--asn', type=int, default=15169)
    # 8.8.8.0/24 is a resolver prefix: it should NOT be used as a guarantee of
    # hosting ranked websites. Supply a prefix observed in the ASN result.
    parser.add_argument('--prefixo', help='Padrão: usa um prefixo observado nos top domains do ASN')
    parser.add_argument('--pais', default='US')
    parser.add_argument('--repeticoes', type=int, choices=range(1, 11), default=3)
    parser.add_argument('--timeout', type=int, default=180)
    parser.add_argument('--esperar-ready', type=int, default=600,
                        help='Segundos para aguardar a inicialização antes de medir')
    parser.add_argument('--saida', default='storage/validacao-entrega.json')
    args = parser.parse_args()
    deadline = time.monotonic() + args.esperar_ready
    print('Aguardando /health/ready antes de medir...', flush=True)
    while True:
        try:
            with urlopen(args.base.rstrip('/') + '/health/ready', timeout=5) as response:
                if response.status == 200:
                    break
        except (OSError, ValueError):
            pass
        if time.monotonic() >= deadline:
            # Still run the checks and write an honest failure report.
            break
        time.sleep(2)
    report = run(args.base, args.asn, args.prefixo, args.pais, args.repeticoes, args.timeout)
    target = Path(args.saida)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n')
    print(f'Relatório: {target}; aprovado={report["aprovado"]}')
    raise SystemExit(0 if report['aprovado'] else 1)


if __name__ == '__main__':
    main()
