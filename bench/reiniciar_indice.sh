#!/bin/bash
# Apaga e recria o índice de questões (usado antes dos experimentos de vazão e de falha).
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
curl -sS -u "elastic:$ELASTIC_PASSWORD" -X DELETE "http://127.0.0.1:9200/enade-questoes-v1" >/dev/null || true
docker compose run --rm --no-deps es-setup 2>&1 | grep -E "índice|status" | head -3
