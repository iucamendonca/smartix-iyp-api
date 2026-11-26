#!/usr/bin/env python3
"""Migrate only storage configuration; never move, copy or remove existing data."""
import os
from pathlib import Path


def configure(root):
    root = Path(root)
    envfile = root / '.env'
    content = envfile.read_text() if envfile.exists() else ''
    values = {}
    for line in content.splitlines():
        if line.strip() and not line.lstrip().startswith('#') and '=' in line:
            key, value = line.split('=', 1)
            values[key.strip()] = value.strip().strip('"\'')
    storage = os.getenv('IYP_STORAGE_DIR') or values.get('IYP_STORAGE_DIR')
    legacy = os.getenv('IYP_DATA_DIR') or values.get('IYP_DATA_DIR')
    if not storage:
        if legacy:
            data = Path(legacy)
            if data.name != 'data':
                raise RuntimeError('IYP_DATA_DIR deve terminar em /data; configure IYP_STORAGE_DIR explicitamente')
            storage = str(data.parent)
        else:
            storage = './storage'
    path = Path(storage)
    if not path.is_absolute():
        path = root / path
    path = path.resolve()
    if legacy:
        legacy_path = Path(legacy)
        if not legacy_path.is_absolute():
            legacy_path = root / legacy_path
        if legacy_path.resolve() != path / 'data':
            raise RuntimeError('IYP_STORAGE_DIR/data diverge do IYP_DATA_DIR antigo; revise os caminhos')
    if (path / 'data').is_symlink():
        raise RuntimeError('data é um link simbólico; configure o diretório pai real')
    path.mkdir(parents=True, exist_ok=True)
    additions = {}
    if 'IYP_STORAGE_DIR' not in values:
        additions['IYP_STORAGE_DIR'] = '"' + str(path).replace('$', '$$') + '"'
    for key, value in [('LOCAL_UID', os.getuid()), ('LOCAL_GID', os.getgid()), ('API_PORT', 8000)]:
        if key not in values:
            additions[key] = str(value)
    if additions:
        with envfile.open('a') as stream:
            if content and not content.endswith('\n'):
                stream.write('\n')
            for key, value in additions.items():
                stream.write(f'{key}={value}\n')
        envfile.chmod(0o600)
    print(f'Armazenamento configurado: {path}; base: {path / "data"}')


if __name__ == '__main__':
    configure(Path(__file__).resolve().parents[1])
