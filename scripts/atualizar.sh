#!/usr/bin/env bash
# Request an update in the existing supervisor. No host-side store mutation.
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
docker compose exec -T iyp touch /iyp/update-requested
printf 'Verificação solicitada. Acompanhe docker compose logs -f iyp\n'
printf 'Status: docker compose exec -T iyp cat /iyp/update-status.json\n'
