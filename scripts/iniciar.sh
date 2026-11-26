#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
command -v docker >/dev/null || { echo 'Docker não encontrado' >&2; exit 1; }
docker compose version >/dev/null
docker info >/dev/null  # fail BEFORE modifying configuration if Docker is inaccessible
python3 scripts/configurar_storage.py
docker compose up -d --build --renew-anon-volumes
printf '\nAPI: http://127.0.0.1:8000/docs (ajuste se alterar API_PORT)\n'
printf 'IYP verifica novos dumps dentro do contêiner; acompanhe: docker compose logs -f iyp\n'
