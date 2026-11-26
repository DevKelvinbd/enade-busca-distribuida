#!/bin/bash
# RNF02 - vazão de ingestão: índice vazio -> publica todo o acervo extraído -> mede até tudo estar indexado.
# Saídas: bench/resultados/ingestao.csv (série temporal) e bench/resultados/vazao.json (resumo)
set -euo pipefail
cd "$(dirname "$0")/.."
ESPERADO=$(.venv/bin/python bench/contar_esperado.py data/processed | python3 -c "import sys,json; print(json.load(sys.stdin)['ids_distintos_validos'])")
echo ">> documentos esperados: $ESPERADO"
./bench/reiniciar_indice.sh

docker compose run --rm --no-deps -T -e PYTHONPATH=/app -v "$PWD/bench:/bench" api \
  python /bench/amostrar.py --saida /bench/resultados/ingestao.csv --esperado "$ESPERADO" --intervalo 1 --limite 3600 &
AMOSTRADOR=$!
sleep 6

T0=$(python3 -c "import time; print(time.time())")
docker compose run --rm --no-deps -T produtor python -m enade.produtor --forcar | tail -1 > bench/saida/produtor.json
T1=$(python3 -c "import time; print(time.time())")
wait $AMOSTRADOR
T2=$(python3 -c "import time; print(time.time())")

python3 - "$ESPERADO" "$T0" "$T1" "$T2" <<'PY'
import csv, json, sys
esperado, t0, t1, t2 = int(sys.argv[1]), *map(float, sys.argv[2:])
prod = json.load(open("bench/saida/produtor.json"))
serie = list(csv.DictReader(open("bench/resultados/ingestao.csv")))
# instante em que o índice passou a ter documentos e instante em que atingiu o total
ini = next(float(r["t_s"]) for r in serie if int(r["docs_indice"]) > 0)
fim = next(float(r["t_s"]) for r in serie if int(r["docs_indice"]) >= esperado)
resumo = {
    "documentos": esperado,
    "produtor_segundos": prod["segundos"], "produtor_msgs_por_s": prod["msgs_por_s"],
    "indexacao_segundos": round(fim - ini, 1), "indexacao_docs_por_s": round(esperado / max(fim - ini, 0.1), 1),
    "ponta_a_ponta_segundos": round(t2 - t0, 1),
    "lag_maximo": max(int(r.get("lag_kafka") or r["lag"]) for r in serie),
    "lag_maximo_informado_pelos_consumidores": max(int(r["lag"]) for r in serie),
}
json.dump(resumo, open("bench/resultados/vazao.json", "w"), indent=1)
print(json.dumps(resumo, indent=1))
PY
