#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
dc=(docker compose -p "smartix-iyp-test-$$" -f tests/compose.integration.yaml)
cleanup() { "${dc[@]}" down -v; }
trap cleanup EXIT
"${dc[@]}" up -d --build
python3 tests/integration.py
