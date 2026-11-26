"""Fábricas de produtor e consumidor Kafka autenticados por Kerberos (SASL/GSSAPI).

A credencial vem do keytab do serviço (variável KRB5_CLIENT_KTNAME): a biblioteca
GSSAPI obtém e renova o TGT sozinha, sem senha e sem `kinit`.
"""
from __future__ import annotations

from kafka import KafkaConsumer, KafkaProducer

from .config import CFG

_SEGURANCA = dict(
    security_protocol="SASL_PLAINTEXT",
    sasl_mechanism="GSSAPI",
    sasl_kerberos_service_name="kafka",
)


def criar_produtor(**extras) -> KafkaProducer:
    """Produtor durável: nada é confirmado antes de estar em 2 réplicas.

    - acks=all + min.insync.replicas=2 no tópico: a escrita sobrevive à queda de 1 broker;
    - enable_idempotence: o broker descarta reenvios duplicados causados por retry;
    - retries altos: falha transitória (eleição de líder) não vira perda.
    """
    opcoes = dict(
        bootstrap_servers=CFG.kafka_bootstrap,
        acks="all",
        enable_idempotence=True,
        retries=2_147_483_647,
        max_in_flight_requests_per_connection=1,  # exigido pela idempotência nesta biblioteca
        delivery_timeout_ms=120_000,
        linger_ms=20,
        batch_size=128 * 1024,
        compression_type="gzip",
        key_serializer=lambda k: k.encode() if isinstance(k, str) else k,
        **_SEGURANCA,
    )
    opcoes.update(extras)
    return KafkaProducer(**opcoes)


def criar_consumidor(*topicos: str, grupo: str | None = None, **extras) -> KafkaConsumer:
    """Consumidor com commit manual: o offset só avança depois do bulk confirmado no ES."""
    opcoes = dict(
        bootstrap_servers=CFG.kafka_bootstrap,
        group_id=grupo or CFG.grupo,
        enable_auto_commit=False,
        auto_offset_reset="earliest",
        max_poll_records=500,
        max_poll_interval_ms=300_000,
        session_timeout_ms=30_000,
        heartbeat_interval_ms=3_000,
        fetch_max_bytes=16 * 1024 * 1024,
        # O kafka-python recusa quadros de rede acima de receive_message_max_bytes (padrão: 1.000.000),
        # valor MENOR que uma partição cheia (max_partition_fetch_bytes = 1 MiB). Com fila acumulada o
        # fetch falhava com "Invalid frame length"; o limite precisa cobrir fetch_max_bytes com folga.
        receive_message_max_bytes=32 * 1024 * 1024,
        **_SEGURANCA,
    )
    opcoes.update(extras)
    return KafkaConsumer(*topicos, **opcoes)
