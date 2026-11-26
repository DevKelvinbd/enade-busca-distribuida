"""Amostrador da ingestão (RNF02/RNF04): a cada intervalo grava em CSV
    t_s, documentos no índice, total indexado e lag informados pelos consumidores, nº de consumidores e
    lag_kafka: lag do grupo lido direto dos brokers (fim de cada partição - offset confirmado pelo grupo).
O lag informado pelos consumidores congela quando eles morrem; o lag_kafka continua valendo nesse caso
(fica -1 enquanto os brokers não respondem).
Roda dentro da rede Docker autenticado como svc-api (Kerberos):
    docker compose run --rm --no-deps -v ./bench:/bench api python /bench/amostrar.py --saida /bench/resultados/x.csv --esperado N
Para quando o índice atinge --esperado (e o lag zera) ou ao estourar --limite segundos.
"""
import argparse
import csv
import threading
import time

import redis

from enade.config import CFG, CHAVE_STATUS_CONSUMIDOR
from enade.es import ClienteES
from enade.kafka_io import criar_consumidor


class LagKafka(threading.Thread):
    """Mede o lag do grupo nos brokers, em segundo plano, para não travar a amostragem numa falha."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.valor, self.quando = -1, 0.0

    def run(self) -> None:
        from kafka import TopicPartition
        while True:
            c = None
            try:
                c = criar_consumidor(grupo=CFG.grupo, request_timeout_ms=11_000, session_timeout_ms=10_000,
                                     heartbeat_interval_ms=3_000, default_offset_commit_callback=None)
                while True:
                    partes = [TopicPartition(CFG.topico_questoes, p) for p in sorted(c.partitions_for_topic(CFG.topico_questoes) or [])]
                    fins = c.end_offsets(partes)
                    lag = sum(max(0, fins[tp] - (c.committed(tp) or 0)) for tp in partes)
                    self.valor, self.quando = lag, time.monotonic()
                    time.sleep(0.5)
            except Exception:  # noqa: BLE001 - broker caiu ou coordenador mudou: reconecta
                time.sleep(1.0)
            finally:
                try:
                    c and c.close(autocommit=False)
                except Exception:  # noqa: BLE001
                    pass

    def ler(self) -> int:
        return self.valor if time.monotonic() - self.quando < 5 else -1

ap = argparse.ArgumentParser()
ap.add_argument("--saida", required=True)
ap.add_argument("--esperado", type=int, default=0)
ap.add_argument("--intervalo", type=float, default=1.0)
ap.add_argument("--limite", type=float, default=1800)
args = ap.parse_args()

es = ClienteES(timeout=5)
r = redis.Redis.from_url(CFG.redis_url, decode_responses=True)
lag_kafka = LagKafka()
lag_kafka.start()
time.sleep(3)  # primeira leitura dos offsets
t0 = time.monotonic()
estavel = 0
with open(args.saida, "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["epoca", "t_s", "docs_indice", "indexados_consumidores", "lag", "consumidores", "es_ok", "lag_kafka"])
    while True:
        t = time.monotonic() - t0
        try:
            docs, ok = es.contar(), 1
        except Exception:
            docs, ok = -1, 0
        inst = [r.hgetall(k) for k in r.scan_iter(f"{CHAVE_STATUS_CONSUMIDOR}:*")]
        lag = sum(max(0, int(i.get("lag", 0))) for i in inst)
        w.writerow([round(time.time(), 2), round(t, 2), docs, sum(int(i.get("indexados_total", 0)) for i in inst), lag, len(inst), ok, lag_kafka.ler()])
        f.flush()
        if args.esperado and docs >= args.esperado:
            estavel += 1
            if estavel >= 5:
                break
        if t > args.limite:
            break
        time.sleep(max(0.0, args.intervalo - ((time.monotonic() - t0) - t)))
print(f"fim: {docs} documentos em {time.monotonic() - t0:.1f}s -> {args.saida}")
