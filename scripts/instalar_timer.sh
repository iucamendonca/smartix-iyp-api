#!/usr/bin/env bash
set -Eeuo pipefail
printf 'O timer do host foi substituído pela verificação dentro do contêiner IYP.\n'
printf 'Se você habilitou o timer antigo, desative-o com:\n'
printf '  systemctl --user disable --now smartix-iyp-update.timer\n'
printf 'O intervalo é definido por IYP_UPDATE_INTERVAL_SECONDS (padrão: 86400).\n'
