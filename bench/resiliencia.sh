#!/bin/bash
# RNF04 - experimento de falha induzida durante a ingestão.
# Com o índice vazio, publica todo o acervo e, enquanto isso, derruba com SIGKILL:
#   um consumidor, um broker Kafka, um nó do Elasticsearch e depois o consumidor restante.
# Em seguida religa tudo e confere: documentos no índice == ids distintos válidos publicados
# (zero perda) e nenhum id repetido (zero duplicata).
# Saídas: bench/resultados/resiliencia.csv, resiliencia_eventos.csv e resiliencia.json
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
T_CONSUMIDOR1="${T_CONSUMIDOR1:-6}"; T_BROKER="${T_BROKER:-12}"; T_ES="${T_ES:-18}"
T_CONSUMIDOR2="${T_CONSUMIDOR2:-24}"; T_RELIGAR="${T_RELIGAR:-40}"

ESPERADO=$(.venv/bin/python bench/contar_esperado.py data/processed | python3 -c "import sys,json; print(json.load(sys.stdin)['ids_distintos_validos'])")
echo ">> documentos esperados: $ESPERADO"
./bench/reiniciar_indice.sh

EVENTOS=bench/resultados/resiliencia_eventos.csv
echo "epoca,evento" > "$EVENTOS"
docker compose run --rm --no-deps -T -e PYTHONPATH=/app -v "$PWD/bench:/bench" api \
  python /bench/amostrar.py --saida /bench/resultados/resiliencia.csv --esperado "$ESPERADO" --intervalo 1 --limite 900 &
AMOSTRADOR=$!
sleep 6   # tempo para o amostrador iniciar; eventos e amostras são alinhados depois pela coluna "epoca"
INICIO=$(date +%s)
evento() { echo "$(python3 -c 'import time; print(round(time.time(), 2))'),$1" | tee -a "$EVENTOS"; }
esperar_ate() { while [ "$(( $(date +%s) - INICIO ))" -lt "$1" ]; do sleep 0.5; done; }

evento "produtor inicia a publicação"
docker compose run --rm --no-deps -T produtor python -m enade.produtor --forcar > bench/saida/produtor_resiliencia.log 2>&1 &
PRODUTOR=$!

esperar_ate "$T_CONSUMIDOR1"; docker kill enade-consumidor-1 >/dev/null; evento "SIGKILL consumidor-1"
esperar_ate "$T_BROKER";      docker kill enade-kafka2-1 >/dev/null;     evento "SIGKILL broker kafka2"
esperar_ate "$T_ES";          docker kill enade-es03-1 >/dev/null;       evento "SIGKILL nó es03"
esperar_ate "$T_CONSUMIDOR2"; docker kill enade-consumidor-2 >/dev/null; evento "SIGKILL consumidor-2 (nenhum consumidor ativo)"
esperar_ate "$T_RELIGAR";     docker compose up -d --no-deps kafka2 es03 consumidor >/dev/null 2>&1; evento "serviços religados"

wait $PRODUTOR || echo "!! produtor terminou com erro (ver bench/saida/produtor_resiliencia.log)"
evento "produtor terminou"
wait $AMOSTRADOR
evento "índice completo"

sleep 3
CONTAGEM=$(curl -sS -u "elastic:$ELASTIC_PASSWORD" "http://127.0.0.1:9200/enade-questoes/_count" | python3 -c "import sys,json; print(json.load(sys.stdin)['count'])")
DISTINTOS=$(curl -sS -u "elastic:$ELASTIC_PASSWORD" -H 'Content-Type: application/json' "http://127.0.0.1:9200/enade-questoes/_search?size=0" \
  -d '{"aggs":{"ids":{"cardinality":{"field":"id","precision_threshold":40000}}}}' | python3 -c "import sys,json; print(json.load(sys.stdin)['aggregations']['ids']['value'])")
python3 - "$ESPERADO" "$CONTAGEM" "$DISTINTOS" <<'PY'
import json, sys
esperado, contagem, distintos = map(int, sys.argv[1:])
prod = [json.loads(l) for l in open("bench/saida/produtor_resiliencia.log") if l.startswith("{") and "publicação concluída" in l]
r = {"esperado": esperado, "no_indice": contagem, "ids_distintos_aprox": distintos,
     "perdidos": esperado - contagem, "duplicados": max(0, contagem - esperado),
     "produtor": prod[-1] if prod else None}
json.dump(r, open("bench/resultados/resiliencia.json", "w"), indent=1, ensure_ascii=False)
print(json.dumps(r, indent=1, ensure_ascii=False))
PY
