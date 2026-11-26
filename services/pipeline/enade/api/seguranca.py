"""Autenticação LDAP (RF23), sessão no Redis e perfis de acesso (RF24/RF25)."""
from __future__ import annotations

import json
import secrets
from dataclasses import asdict, dataclass

import redis
from fastapi import Cookie, Depends, Header, HTTPException, status
from ldap3 import ALL, Connection, Server
from ldap3.core.exceptions import LDAPException
from ldap3.utils.conv import escape_filter_chars

from ..config import CFG

COOKIE = "enade_sessao"
PERFIL_PROFESSOR = "professor"
PERFIL_ESTUDANTE = "estudante"
MAX_FALHAS = 5
JANELA_FALHAS_S = 300


@dataclass
class Usuario:
    uid: str
    nome: str
    perfil: str
    grupos: list[str]
    dn: str = ""


class ErroLDAP(Exception):
    pass


_redis: redis.Redis | None = None


def r() -> redis.Redis:
    global _redis
    if _redis is None:
        _redis = redis.Redis.from_url(CFG.redis_url, decode_responses=True, socket_timeout=2,
                                      health_check_interval=30)
    return _redis


def autenticar_ldap(uid: str, senha: str) -> Usuario | None:
    """Busca o usuário com a conta de serviço e valida a senha com um bind no DN dele.

    O perfil vem da participação em grupos: cn=professores -> professor; demais -> estudante.
    A API nunca armazena senha: quem confere é o servidor LDAP.
    """
    if not uid or not senha:  # bind com senha vazia seria "anônimo" e passaria
        return None
    servidor = Server(CFG.ldap_url, get_info=ALL, connect_timeout=5)
    try:
        with Connection(servidor, CFG.ldap_bind_dn, CFG.ldap_bind_password, auto_bind=True,
                        receive_timeout=5) as svc:
            svc.search(f"ou=pessoas,{CFG.ldap_base_dn}", f"(uid={escape_filter_chars(uid)})",
                       attributes=["cn", "uid"])
            if len(svc.entries) != 1:
                return None
            entrada = svc.entries[0]
            dn = entrada.entry_dn
            nome = str(entrada.cn)

            usuario = Connection(servidor, dn, senha, receive_timeout=5)
            if not usuario.bind():
                return None
            usuario.unbind()

            svc.search(f"ou=grupos,{CFG.ldap_base_dn}",
                       f"(&(objectClass=groupOfNames)(member={escape_filter_chars(dn)}))",
                       attributes=["cn"])
            grupos = sorted(str(g.cn) for g in svc.entries)
    except LDAPException as e:
        raise ErroLDAP(str(e)) from e

    perfil = PERFIL_PROFESSOR if "professores" in grupos else PERFIL_ESTUDANTE
    return Usuario(uid=uid, nome=nome, perfil=perfil, grupos=grupos, dn=dn)


# ------------------------------------------------------------------ sessão
def criar_sessao(u: Usuario) -> str:
    token = secrets.token_urlsafe(32)
    r().setex(f"sessao:{token}", CFG.sessao_ttl_s, json.dumps(asdict(u), ensure_ascii=False))
    return token


def encerrar_sessao(token: str) -> None:
    r().delete(f"sessao:{token}", f"carrinho:{token}")


def falhas_login(uid: str) -> int:
    return int(r().get(f"login:falhas:{uid}") or 0)


def registrar_falha(uid: str) -> None:
    p = r().pipeline()
    p.incr(f"login:falhas:{uid}")
    p.expire(f"login:falhas:{uid}", JANELA_FALHAS_S)
    p.execute()


def limpar_falhas(uid: str) -> None:
    r().delete(f"login:falhas:{uid}")


class Sessao:
    def __init__(self, token: str, usuario: Usuario):
        self.token = token
        self.usuario = usuario

    @property
    def professor(self) -> bool:
        return self.usuario.perfil == PERFIL_PROFESSOR


def sessao_atual(
    authorization: str | None = Header(default=None),
    cookie: str | None = Cookie(default=None, alias=COOKIE),
) -> Sessao:
    """401 = não sabemos quem é. (403 é outra coisa: sabemos quem é e não pode.)"""
    token = None
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    token = token or cookie
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Autenticação necessária",
                            headers={"WWW-Authenticate": "Bearer"})
    # sessão deslizante: cada uso renova a validade da sessão e do carrinho. Leitura e renovação vão
    # em um único pipeline (uma ida ao Redis por requisição autenticada, em vez de duas).
    p = r().pipeline()
    p.get(f"sessao:{token}")
    p.expire(f"sessao:{token}", CFG.sessao_ttl_s)
    p.expire(f"carrinho:{token}", CFG.sessao_ttl_s)
    bruto = p.execute()[0]
    if not bruto:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sessão expirada ou inválida",
                            headers={"WWW-Authenticate": "Bearer"})
    return Sessao(token, Usuario(**json.loads(bruto)))


def exigir_professor(sessao: Sessao = Depends(sessao_atual)) -> Sessao:
    """RF25: estudante autenticado em rota restrita recebe 403 explícito."""
    if not sessao.professor:
        r().incr("metricas:acesso_negado_403")
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"Acesso negado: o perfil '{sessao.usuario.perfil}' não tem permissão para este recurso "
            f"(exige perfil 'professor').",
        )
    return sessao
