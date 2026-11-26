"""Configuração por variáveis de ambiente (nenhum segredo no código - RNF08)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _lista(nome: str, padrao: str) -> list[str]:
    return [p.strip() for p in os.environ.get(nome, padrao).split(",") if p.strip()]


@dataclass(frozen=True)
class Config:
    kafka_bootstrap: list[str] = field(default_factory=lambda: _lista("KAFKA_BOOTSTRAP", "kafka1:9092"))
    topico_questoes: str = os.environ.get("KAFKA_TOPICO_QUESTOES", "enade.questoes.v1")
    topico_dlq: str = os.environ.get("KAFKA_TOPICO_DLQ", "enade.questoes.dlq")
    grupo: str = os.environ.get("KAFKA_GRUPO", "enade-indexador")

    es_hosts: list[str] = field(default_factory=lambda: _lista("ES_HOSTS", "http://es01:9200"))
    es_alias: str = os.environ.get("ES_ALIAS", "enade-questoes")

    redis_url: str = os.environ.get("REDIS_URL", "redis://redis:6379/0")
    dados_dir: str = os.environ.get("DADOS_DIR", "/dados")

    ldap_url: str = os.environ.get("LDAP_URL", "ldap://ldap:389")
    ldap_base_dn: str = os.environ.get("LDAP_BASE_DN", "dc=enade,dc=local")
    ldap_bind_dn: str = os.environ.get("LDAP_BIND_DN", "")
    ldap_bind_password: str = os.environ.get("LDAP_BIND_PASSWORD", "")

    sessao_ttl_s: int = int(os.environ.get("SESSAO_TTL_S", "28800"))
    cache_ttl_s: int = int(os.environ.get("CACHE_TTL_S", "300"))
    log_nivel: str = os.environ.get("LOG_NIVEL", "INFO")


CFG = Config()

# Chaves do Redis compartilhadas entre serviços
CHAVE_GERACAO_CACHE = "cache:geracao"          # incrementada pelo consumidor a cada lote indexado
CHAVE_STATUS_CONSUMIDOR = "pipeline:consumidor"  # hash por instância com vazão/lag
