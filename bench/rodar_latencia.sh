#!/bin/bash
# Mede latência da busca sem e com cache em vários níveis de concorrência (RNF01).
# Saída: bench/resultados/latencia.csv
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
NIVEIS="${NIVEIS:-1 5 10 25 50}"   # MODOS="sem_cache" ou "com_cache" repete só um dos modos
DURACAO="${DURACAO:-40s}"
mkdir -p bench/saida bench/resultados

for modo in ${MODOS:-sem_cache com_cache}; do
  for vus in $NIVEIS; do
    echo ">> $modo com $vus usuários virtuais por $DURACAO"
    docker run --rm --network enade_default -v "$PWD/bench:/bench" \
      -e MODO="$modo" -e VUS="$vus" -e DURACAO="$DURACAO" \
      -e USUARIO=ana.souza -e SENHA="$LDAP_SENHA_PROFESSOR" \
      grafana/k6:0.57.0 run --quiet /bench/latencia.js | tail -1
  done
done

python3 - <<'PY'
import csv, glob, json
linhas = sorted((json.load(open(f)) for f in glob.glob("bench/saida/latencia-*.json")), key=lambda r: (r["modo"], r["vus"]))
campos = ["modo", "vus", "requisicoes", "rps", "falhas", "p50_ms", "p90_ms", "p95_ms", "p99_ms", "max_ms", "media_ms", "cache_hit", "cache_miss", "taxa_acerto",
          "hit_p50_ms", "hit_p95_ms", "hit_p99_ms", "miss_p50_ms", "miss_p95_ms", "miss_p99_ms"]
with open("bench/resultados/latencia.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=campos, extrasaction="ignore"); w.writeheader()
    for r in linhas:
        w.writerow({k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()})
print("bench/resultados/latencia.csv gravado")
PY
