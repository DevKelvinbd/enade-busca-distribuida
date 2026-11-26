"""Inspeciona o tópico de erro (DLQ): mostra o motivo e a origem de cada mensagem rejeitada.

    make dlq        (lê do início, sem commitar offset; termina após 5 s sem mensagens)

Usa `assign` (sem grupo de consumo), então não interfere no consumidor em produção.
A ACL de leitura da DLQ para svc-consumidor é criada pelo kafka-init.
"""
from __future__ import annotations

import json
from collections import Counter

from kafka import TopicPartition

from ..config import CFG
from ..kafka_io import criar_consumidor


def main() -> None:
    c = criar_consumidor(grupo=None, consumer_timeout_ms=5000, enable_auto_commit=False)
    particoes = [TopicPartition(CFG.topico_dlq, p) for p in sorted(c.partitions_for_topic(CFG.topico_dlq) or [])]
    c.assign(particoes)
    c.seek_to_beginning(*particoes)
    motivos: Counter[str] = Counter()
    for msg in c:
        try:
            e = json.loads(msg.value)
        except ValueError:
            continue
        motivos[e.get("motivo", "?")] += 1
        o = e.get("origem", {})
        print(f"[{e.get('rejeitada_em')}] {e.get('motivo'):<22} origem={o.get('topico')}/{o.get('particao')}@{o.get('offset')}  "
              f"{e.get('detalhe', '')[:140]}")
    print(f"\ntotal na DLQ: {sum(motivos.values())}  por motivo: {dict(motivos)}")
    c.close()


if __name__ == "__main__":
    main()
