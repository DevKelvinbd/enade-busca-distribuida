"""Cliente REST mínimo do Elasticsearch com autenticação Kerberos (SPNEGO).

O cliente oficial não negocia SPNEGO; aqui cada requisição leva o cabeçalho
`Authorization: Negotiate <ticket>` e a resposta do servidor é verificada
(autenticação mútua): se o nó não provar que conhece a chave do principal
HTTP/<host>, a resposta é rejeitada.
"""
from __future__ import annotations

import itertools
import json
import threading
from typing import Any, Iterable

import requests
from requests_gssapi import HTTPSPNEGOAuth, REQUIRED

from .config import CFG


class ErroES(Exception):
    def __init__(self, status: int, corpo: Any):
        super().__init__(f"Elasticsearch respondeu {status}: {str(corpo)[:300]}")
        self.status = status
        self.corpo = corpo


class ESIndisponivel(Exception):
    """Nenhum nó respondeu (falha de rede/nó). É seguro tentar de novo."""


class ClienteES:
    def __init__(self, hosts: list[str] | None = None, timeout: float = 15.0):
        self.hosts = hosts or CFG.es_hosts
        self.timeout = timeout
        self._local = threading.local()
        self._rodizio = itertools.cycle(range(len(self.hosts)))
        self._trava = threading.Lock()

    def _sessao(self) -> requests.Session:
        s = getattr(self._local, "sessao", None)
        if s is None:
            s = requests.Session()
            # opportunistic_auth: envia o ticket já na 1ª requisição (sem ida e volta 401)
            s.auth = HTTPSPNEGOAuth(mutual_authentication=REQUIRED, opportunistic_auth=True)
            s.headers["Content-Type"] = "application/json"
            self._local.sessao = s
        return s

    def req(self, metodo: str, caminho: str, corpo: Any = None, params: dict | None = None,
            ndjson: bool = False) -> Any:
        if corpo is not None and not isinstance(corpo, (str, bytes)):
            corpo = json.dumps(corpo, ensure_ascii=False)
        if isinstance(corpo, str):
            corpo = corpo.encode("utf-8")
        cabecalhos = {"Content-Type": "application/x-ndjson"} if ndjson else None
        with self._trava:
            inicio = next(self._rodizio)
        ultimo_erro: Exception | None = None
        # failover no cliente: tenta os nós em rodízio
        for i in range(len(self.hosts)):
            host = self.hosts[(inicio + i) % len(self.hosts)]
            try:
                r = self._sessao().request(metodo, host + caminho, data=corpo, params=params,
                                           headers=cabecalhos, timeout=self.timeout)
            except requests.RequestException as e:
                ultimo_erro = e
                continue
            if r.status_code in (502, 503, 504):
                ultimo_erro = ErroES(r.status_code, r.text)
                continue
            try:
                dados = r.json() if r.content else {}
            except ValueError:
                dados = r.text
            if r.status_code >= 400:
                raise ErroES(r.status_code, dados)
            return dados
        raise ESIndisponivel(str(ultimo_erro))

    # --- operações usadas pela plataforma ---------------------------------
    def buscar(self, corpo: dict, indice: str | None = None, **params) -> dict:
        return self.req("POST", f"/{indice or CFG.es_alias}/_search", corpo, params or None)

    def obter(self, id_: str, indice: str | None = None, **params) -> dict | None:
        try:
            return self.req("GET", f"/{indice or CFG.es_alias}/_doc/{id_}", params=params or None)
        except ErroES as e:
            if e.status == 404:
                return None
            raise

    def contar(self, indice: str | None = None) -> int:
        return int(self.req("GET", f"/{indice or CFG.es_alias}/_count")["count"])

    def saude(self) -> dict:
        return self.req("GET", "/_cluster/health")

    def bulk(self, acoes: Iterable[tuple[dict, dict]], indice: str | None = None) -> dict:
        """acoes: pares (cabeçalho da ação, documento)."""
        linhas = []
        for cab, doc in acoes:
            linhas.append(json.dumps(cab, ensure_ascii=False))
            linhas.append(json.dumps(doc, ensure_ascii=False, default=str))
        corpo = "\n".join(linhas) + "\n"
        return self.req("POST", f"/{indice or CFG.es_alias}/_bulk", corpo, ndjson=True)
