"""Logs estruturados em JSON (uma linha por evento) para `docker compose logs`."""
from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone

from .config import CFG


class _FormatoJson(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        base = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "nivel": record.levelname,
            "servico": record.name,
            "msg": record.getMessage(),
        }
        extra = getattr(record, "dados", None)
        if isinstance(extra, dict):
            base.update(extra)
        if record.exc_info:
            base["erro"] = self.formatException(record.exc_info)
        return json.dumps(base, ensure_ascii=False)


def configurar(nome: str) -> logging.Logger:
    manipulador = logging.StreamHandler(sys.stdout)
    manipulador.setFormatter(_FormatoJson())
    raiz = logging.getLogger()
    raiz.handlers[:] = [manipulador]
    raiz.setLevel(CFG.log_nivel)
    logging.getLogger("kafka").setLevel(logging.WARNING)
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    return logging.getLogger(nome)


def ev(log: logging.Logger, msg: str, nivel: int = logging.INFO, **dados) -> None:
    log.log(nivel, msg, extra={"dados": dados})
