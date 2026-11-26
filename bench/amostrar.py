"""Amostrador da ingestão (RNF02/RNF04): a cada intervalo grava em CSV
    t_s, documentos no índice, total indexado e lag somados dos consumidores, nº de consumidores vivos.
Roda dentro da rede Docker autenticado como svc-api (Kerberos):
    docker compose run --rm --no-deps -v ./bench:/bench api python /bench/amostrar.py --saida /bench/resultados/x.csv --esperado N
Para quando o índice atinge --esperado (e o lag zera) ou ao estourar --limite segundos.
"""
import argparse
import csv
import time

import redis

from enade.config import CFG, CHAVE_STATUS_CONSUMIDOR
from enade.es import ClienteES

ap = argparse.ArgumentParser()
ap.add_argument("--saida", required=True)
ap.add_argument("--esperado", type=int, default=0)
ap.add_argument("--intervalo", type=float, default=1.0)
ap.add_argument("--limite", type=float, default=1800)
args = ap.parse_args()

es = ClienteES(timeout=5)
r = redis.Redis.from_url(CFG.redis_url, decode_responses=True)
t0 = time.monotonic()
estavel = 0
with open(args.saida, "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["epoca", "t_s", "docs_indice", "indexados_consumidores", "lag", "consumidores", "es_ok"])
    while True:
        t = time.monotonic() - t0
        try:
            docs, ok = es.contar(), 1
        except Exception:
            docs, ok = -1, 0
        inst = [r.hgetall(k) for k in r.scan_iter(f"{CHAVE_STATUS_CONSUMIDOR}:*")]
        lag = sum(max(0, int(i.get("lag", 0))) for i in inst)
        w.writerow([round(time.time(), 2), round(t, 2), docs, sum(int(i.get("indexados_total", 0)) for i in inst), lag, len(inst), ok])
        f.flush()
        if args.esperado and docs >= args.esperado:
            estavel += 1
            if estavel >= 5:
                break
        if t > args.limite:
            break
        time.sleep(max(0.0, args.intervalo - ((time.monotonic() - t0) - t)))
print(f"fim: {docs} documentos em {time.monotonic() - t0:.1f}s -> {args.saida}")
