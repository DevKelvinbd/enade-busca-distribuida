"""API REST da plataforma (camada 4). Documentação interativa em /docs (OpenAPI/Swagger - RF17)."""
from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Any, Literal

# métricas agregadas entre os workers do uvicorn (precisa existir antes do import)
os.environ.setdefault("PROMETHEUS_MULTIPROC_DIR", "/tmp/prometheus")
Path(os.environ["PROMETHEUS_MULTIPROC_DIR"]).mkdir(parents=True, exist_ok=True)

import redis  # noqa: E402
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse  # noqa: E402
from prometheus_client import (CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Histogram,  # noqa: E402
                               generate_latest, multiprocess)
from pydantic import BaseModel, Field  # noqa: E402

from ..config import CFG, CHAVE_GERACAO_CACHE, CHAVE_STATUS_CONSUMIDOR  # noqa: E402
from ..es import ClienteES, ErroES, ESIndisponivel  # noqa: E402
from ..registro import configurar, ev  # noqa: E402
from . import consultas as C  # noqa: E402
from . import exportacao  # noqa: E402
from .seguranca import (COOKIE, MAX_FALHAS, ErroLDAP, Sessao, autenticar_ldap, criar_sessao,  # noqa: E402
                        encerrar_sessao, exigir_professor, falhas_login, limpar_falhas, r,
                        registrar_falha, sessao_atual)

log = configurar("api")
es = ClienteES()

DESCRICAO = """
Busca e análise do acervo histórico de provas do **ENADE**.

**Autenticação**: `POST /auth/login` valida usuário e senha no servidor **LDAP** e devolve um token
de sessão (guardado no Redis). Envie-o em `Authorization: Bearer <token>` — o navegador usa o cookie
`enade_sessao`.

**Perfis** (grupo LDAP):

| Recurso | Estudante | Professor |
|---|---|---|
| Busca, filtros, detalhe da questão, lista (carrinho) | sim, **sem gabarito** | sim, com gabarito |
| Gabarito / padrão de resposta | **403** | sim |
| Painéis analíticos (`/analises/*`) | **403** | sim |
| Exportação da lista (PDF/JSON) | **403** | sim |
| Estatísticas e invalidação de cache | **403** | sim |

**Códigos**: `401` sem sessão válida · `403` sessão válida sem permissão · `404` recurso inexistente ·
`422` parâmetro inválido · `429` muitas tentativas de login · `503` dependência indisponível.
"""

app = FastAPI(
    title="ENADE Busca — API",
    version="1.0.0",
    description=DESCRICAO,
    openapi_tags=[
        {"name": "autenticação", "description": "Login LDAP e sessão"},
        {"name": "questões", "description": "Busca full-text, filtros, paginação e destaque"},
        {"name": "lista", "description": "Lista de questões selecionadas (carrinho) persistida no Redis"},
        {"name": "análises", "description": "Agregações — somente Professor"},
        {"name": "operação", "description": "Saúde, métricas e cache"},
    ],
)

M_LATENCIA = Histogram("enade_api_latencia_segundos", "Latência por rota", ["rota", "metodo", "status"],
                       buckets=(.005, .01, .025, .05, .1, .25, .5, 1, 2.5, 5))
M_CACHE = Counter("enade_api_cache_total", "Consultas ao cache", ["recurso", "resultado"])

RESP_AUTH = {401: {"description": "Sem sessão válida"}}
RESP_PROF = {401: {"description": "Sem sessão válida"},
             403: {"description": "Perfil sem permissão (exige Professor)"}}


# ------------------------------------------------------------------ infraestrutura
@app.middleware("http")
async def _medir(request: Request, call_next):
    t0 = time.perf_counter()
    resposta = await call_next(request)
    dur = time.perf_counter() - t0
    rota = request.scope.get("route")
    M_LATENCIA.labels(getattr(rota, "path", "outra"), request.method, resposta.status_code).observe(dur)
    resposta.headers["Server-Timing"] = f"app;dur={dur * 1000:.1f}"
    return resposta


@app.exception_handler(ESIndisponivel)
async def _es_fora(_: Request, exc: ESIndisponivel):
    ev(log, "Elasticsearch indisponível", 40, erro=str(exc)[:200])
    return JSONResponse({"detail": "Serviço de busca indisponível no momento"}, status_code=503,
                        headers={"Retry-After": "5"})


@app.exception_handler(ErroES)
async def _es_erro(_: Request, exc: ErroES):
    ev(log, "erro do Elasticsearch", 40, status=exc.status, erro=str(exc.corpo)[:300])
    if exc.status == 400:
        return JSONResponse({"detail": "Consulta inválida"}, status_code=400)
    return JSONResponse({"detail": "Falha no serviço de busca"}, status_code=502)


@app.exception_handler(redis.RedisError)
async def _redis_fora(_: Request, exc: redis.RedisError):
    ev(log, "Redis indisponível", 40, erro=str(exc)[:200])
    return JSONResponse({"detail": "Serviço de sessão indisponível no momento"}, status_code=503,
                        headers={"Retry-After": "5"})


# ------------------------------------------------------------------ cache (RF18)
def _geracao() -> int:
    return int(r().get(CHAVE_GERACAO_CACHE) or 0)


def com_cache(recurso: str, perfil: str, params: dict, ttl: int, calcular, usar: bool = True) -> tuple[Any, str]:
    """Cache-aside com duas políticas de invalidação:

    * expiração: TTL em cada chave;
    * por evento: a chave inclui a "geração" do índice, que o consumidor incrementa a cada
      lote indexado. Dado novo => geração nova => as chaves antigas deixam de ser lidas e
      somem sozinhas pelo TTL (sem varrer o Redis com KEYS/SCAN).
    O perfil entra na chave: a resposta do Professor (com gabarito) nunca é servida a Estudante.
    Se o Redis cair, a busca continua funcionando sem cache.
    """
    if not usar:
        M_CACHE.labels(recurso, "bypass").inc()
        return calcular(), "BYPASS"
    try:
        assinatura = hashlib.sha1(json.dumps(params, sort_keys=True, default=str).encode()).hexdigest()
        chave = f"cache:{recurso}:g{_geracao()}:{perfil}:{assinatura}"
        achado = r().get(chave)
        if achado is not None:
            r().incr("metricas:cache:hit")
            M_CACHE.labels(recurso, "hit").inc()
            return json.loads(achado), "HIT"
    except redis.RedisError:
        M_CACHE.labels(recurso, "erro").inc()
        return calcular(), "BYPASS"
    valor = calcular()
    try:
        p = r().pipeline()
        p.setex(chave, ttl, json.dumps(valor, ensure_ascii=False, default=str))
        p.incr("metricas:cache:miss")
        p.execute()
    except redis.RedisError:
        pass
    M_CACHE.labels(recurso, "miss").inc()
    return valor, "MISS"


def com_cache_bruto(recurso: str, perfil: str, params: dict, ttl: int, calcular, usar: bool = True) -> tuple[str, str]:
    """Como ``com_cache``, mas devolve o JSON já serializado (texto).

    Na busca, a resposta tem dezenas de KB. Desserializar o que veio do Redis para o FastAPI
    serializar de novo custava cerca de 10 ms por requisição, mais que todo o resto do acerto de
    cache. Aqui o texto guardado no Redis vai direto para a resposta HTTP.
    """
    if not usar:
        M_CACHE.labels(recurso, "bypass").inc()
        return json.dumps(calcular(), ensure_ascii=False, default=str), "BYPASS"
    try:
        assinatura = hashlib.sha1(json.dumps(params, sort_keys=True, default=str).encode()).hexdigest()
        chave = f"cache:{recurso}:g{_geracao()}:{perfil}:{assinatura}"
        achado = r().get(chave)
        if achado is not None:
            r().incr("metricas:cache:hit")
            M_CACHE.labels(recurso, "hit").inc()
            return achado, "HIT"
    except redis.RedisError:
        M_CACHE.labels(recurso, "erro").inc()
        return json.dumps(calcular(), ensure_ascii=False, default=str), "BYPASS"
    texto = json.dumps(calcular(), ensure_ascii=False, default=str)
    try:
        p = r().pipeline()
        p.setex(chave, ttl, texto)
        p.incr("metricas:cache:miss")
        p.execute()
    except redis.RedisError:
        pass
    M_CACHE.labels(recurso, "miss").inc()
    return texto, "MISS"


def _facetas(aggs: dict) -> dict:
    return {
        nome: [{"valor": b["key"], "total": b["doc_count"]} for b in aggs[nome]["buckets"]]
        for nome in ("area", "curso", "ano", "tipo_questao", "componente", "competencias")
        if nome in aggs
    }


# ================================================================== autenticação
class Credenciais(BaseModel):
    usuario: str = Field(min_length=1, max_length=64, examples=["joao.silva"])
    senha: str = Field(min_length=1, max_length=128)


class UsuarioOut(BaseModel):
    uid: str
    nome: str
    perfil: Literal["professor", "estudante"]
    grupos: list[str]


class LoginOut(BaseModel):
    token: str
    expira_em_s: int
    usuario: UsuarioOut


@app.post("/auth/login", response_model=LoginOut, tags=["autenticação"],
          summary="Autentica no LDAP e abre uma sessão",
          responses={401: {"description": "Usuário ou senha inválidos"},
                     429: {"description": "Muitas tentativas; aguarde"},
                     503: {"description": "Servidor LDAP indisponível"}})
def login(cred: Credenciais, response: Response):
    uid = cred.usuario.strip().lower()
    if falhas_login(uid) >= MAX_FALHAS:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            "Muitas tentativas de login. Tente novamente em alguns minutos.",
                            headers={"Retry-After": "300"})
    try:
        usuario = autenticar_ldap(uid, cred.senha)
    except ErroLDAP as e:
        ev(log, "LDAP indisponível", 40, erro=str(e)[:200])
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Servidor de autenticação indisponível")
    if usuario is None:
        registrar_falha(uid)
        ev(log, "login recusado", 30, usuario=uid)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Usuário ou senha inválidos")
    limpar_falhas(uid)
    token = criar_sessao(usuario)
    response.set_cookie(COOKIE, token, max_age=CFG.sessao_ttl_s, httponly=True, samesite="lax", path="/")
    ev(log, "login", usuario=uid, perfil=usuario.perfil)
    return {"token": token, "expira_em_s": CFG.sessao_ttl_s,
            "usuario": {"uid": usuario.uid, "nome": usuario.nome, "perfil": usuario.perfil,
                        "grupos": usuario.grupos}}


@app.post("/auth/logout", status_code=204, tags=["autenticação"], summary="Encerra a sessão",
          responses=RESP_AUTH)
def logout(response: Response, sessao: Sessao = Depends(sessao_atual)):
    encerrar_sessao(sessao.token)
    response.delete_cookie(COOKIE, path="/")
    response.status_code = 204


@app.get("/auth/eu", response_model=UsuarioOut, tags=["autenticação"], summary="Usuário da sessão atual",
         responses=RESP_AUTH)
def eu(sessao: Sessao = Depends(sessao_atual)):
    u = sessao.usuario
    return {"uid": u.uid, "nome": u.nome, "perfil": u.perfil, "grupos": u.grupos}


# ================================================================== questões
def _parametros_filtro(
    area: Annotated[list[str] | None, Query(description="Grande área (pode repetir)")] = None,
    curso: Annotated[list[str] | None, Query(description="Curso (pode repetir)")] = None,
    ano: Annotated[list[int] | None, Query(description="Edição (pode repetir)")] = None,
    ano_de: Annotated[int | None, Query(ge=2004, le=2100)] = None,
    ano_ate: Annotated[int | None, Query(ge=2004, le=2100)] = None,
    tipo: Annotated[Literal["objetiva", "discursiva"] | None, Query(description="Tipo de questão")] = None,
    componente: Annotated[Literal["FG", "CE"] | None,
                          Query(description="FG = Formação Geral, CE = Componente Específico")] = None,
    competencia: Annotated[list[str] | None, Query(description="Competência (pode repetir)")] = None,
    objeto: Annotated[list[str] | None, Query(description="Objeto de conhecimento (pode repetir)")] = None,
    anulada: Annotated[bool | None, Query(description="true = só anuladas; false = exclui anuladas")] = None,
    com_midia: Annotated[bool | None, Query(description="Só questões com figura, tabela ou fórmula")] = None,
) -> dict:
    return dict(area=area, curso=curso, ano=ano, ano_de=ano_de, ano_ate=ano_ate, tipo=tipo,
                componente=componente, competencia=competencia, objeto=objeto, anulada=anulada,
                com_midia=com_midia)


@app.get("/questoes", tags=["questões"], summary="Busca full-text com filtros, paginação e destaque",
         responses={**RESP_AUTH, 422: {"description": "Parâmetro inválido"},
                    503: {"description": "Busca indisponível"}})
def buscar(
    response: Response,
    q: Annotated[str | None, Query(max_length=300, description="Texto livre em português. Radicalização "
                 "(ex.: *ético* acha *ética*) e sinônimos (ex.: *ética* acha *moral*) são aplicados.")] = None,
    f: dict = Depends(_parametros_filtro),
    pagina: Annotated[int, Query(ge=1, le=1000)] = 1,
    tamanho: Annotated[int, Query(ge=1, le=50)] = 10,
    ordenar: Annotated[Literal["relevancia", "ano_desc", "ano_asc"], Query()] = "relevancia",
    agrupar: Annotated[bool, Query(description="Agrupa questões idênticas aplicadas a cursos diferentes "
                                   "e lista os cursos (visão interdisciplinar)")] = False,
    sem_cache: Annotated[bool, Query(description="Ignora o cache (só Professor; usado em medições)")] = False,
    sessao: Sessao = Depends(sessao_atual),
):
    if pagina * tamanho > 10_000:
        raise HTTPException(422, "Paginação limitada aos 10.000 primeiros resultados; refine a busca.")
    t0 = time.perf_counter()
    params = dict(q=(q or "").strip().lower(), **f, pagina=pagina, tamanho=tamanho, ordenar=ordenar,
                  agrupar=agrupar)

    def calcular() -> dict:
        corpo = C.corpo_busca(q, C.filtros(**f), pagina, tamanho, ordenar, sessao.professor, agrupar)
        res = es.buscar(corpo)
        total = res["hits"]["total"]["value"]
        itens = []
        for h in res["hits"]["hits"]:
            item = h["_source"]
            item["pontuacao"] = h.get("_score")
            item["destaques"] = h.get("highlight", {})
            if agrupar:
                eq = h.get("inner_hits", {}).get("equivalentes", {}).get("hits", {})
                item["equivalentes"] = [e["_source"] for e in eq.get("hits", [])]
                item["total_equivalentes"] = eq.get("total", {}).get("value", 1)
            itens.append(item)
        aggs = res.get("aggregations", {})
        return {
            "total": total,
            "grupos": aggs.get("grupos", {}).get("value") if agrupar else None,
            "cursos_distintos": aggs.get("cursos_distintos", {}).get("value", 0),
            "pagina": pagina,
            "tamanho": tamanho,
            "paginas": max(1, -(-(aggs.get("grupos", {}).get("value", total) if agrupar else total) // tamanho)),
            "tempo_es_ms": res.get("took"),
            "itens": itens,
            "facetas": _facetas(aggs),
        }

    usar = not (sem_cache and sessao.professor)
    texto, estado = com_cache_bruto("busca", sessao.usuario.perfil, params, CFG.cache_ttl_s, calcular, usar)
    tempo = round((time.perf_counter() - t0) * 1000, 2)
    # o corpo em cache é um objeto JSON; os três campos próprios desta requisição entram no fim dele
    extra = json.dumps({"cache": estado, "tempo_ms": tempo, "perfil": sessao.usuario.perfil})
    return Response(texto[:-1] + "," + extra[1:], media_type="application/json",
                    headers={"X-Cache": estado, "X-Tempo-Ms": str(tempo)})


@app.get("/filtros", tags=["questões"], summary="Valores disponíveis para os filtros", responses=RESP_AUTH)
def filtros_disponiveis(response: Response, sessao: Sessao = Depends(sessao_atual)):
    def calcular() -> dict:
        res = es.buscar({
            "size": 0,
            "aggs": {
                "area": {"terms": {"field": "area", "size": 50, "order": {"_key": "asc"}}},
                "curso": {"terms": {"field": "curso", "size": 300, "order": {"_key": "asc"}}},
                "ano": {"terms": {"field": "ano", "size": 50, "order": {"_key": "desc"}}},
                "tipo_questao": {"terms": {"field": "tipo_questao"}},
                "componente": {"terms": {"field": "componente"}},
                "competencias": {"terms": {"field": "competencias", "size": 200, "order": {"_key": "asc"}}},
            },
        })
        return {"total_questoes": res["hits"]["total"]["value"], **_facetas(res["aggregations"])}

    dados, estado = com_cache("filtros", "todos", {}, 600, calcular)
    response.headers["X-Cache"] = estado
    return dados


@app.get("/questoes/{id}", tags=["questões"], summary="Questão completa (com mídias convertidas)",
         responses={**RESP_AUTH, 404: {"description": "Questão não encontrada"}})
def detalhe(id: str, sessao: Sessao = Depends(sessao_atual)):
    excluir = ["kafka"] + ([] if sessao.professor else C.CAMPOS_RESTRITOS)
    doc = es.obter(id, _source_excludes=",".join(excluir))
    if not doc or not doc.get("found"):
        raise HTTPException(404, "Questão não encontrada")
    return doc["_source"]


@app.get("/questoes/{id}/gabarito", tags=["questões"],
         summary="Gabarito e padrão de resposta — somente Professor",
         responses={**RESP_PROF, 404: {"description": "Questão não encontrada"}})
def gabarito(id: str, sessao: Sessao = Depends(exigir_professor)):
    doc = es.obter(id, _source_includes="id,gabarito,anulada,padrao_resposta,gabarito_origem,tipo_questao")
    if not doc or not doc.get("found"):
        raise HTTPException(404, "Questão não encontrada")
    return doc["_source"]


# ================================================================== lista / carrinho (RF19)
MAX_ITENS = 200


class ItemIn(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9-]{8,120}$", examples=["2021-sistemas-de-informacao-q09"])


def _chave_carrinho(s: Sessao) -> str:
    return f"carrinho:{s.token}"


def _ids_carrinho(s: Sessao) -> list[str]:
    return r().zrange(_chave_carrinho(s), 0, -1)


def _docs(ids: list[str], professor: bool, resumo: bool) -> list[dict]:
    if not ids:
        return []
    excluir = ["kafka"] + ([] if professor else C.CAMPOS_RESTRITOS)
    if resumo:
        excluir += ["midias", "alternativas", "texto_base", "padrao_resposta"]
    res = es.req("POST", f"/{CFG.es_alias}/_mget", {"ids": ids},
                 params={"_source_excludes": ",".join(excluir)})
    por_id = {d["_id"]: d["_source"] for d in res["docs"] if d.get("found")}
    return [por_id[i] for i in ids if i in por_id]


@app.get("/carrinho", tags=["lista"], summary="Lista de questões selecionadas", responses=RESP_AUTH)
def ver_carrinho(sessao: Sessao = Depends(sessao_atual)):
    ids = _ids_carrinho(sessao)
    itens = _docs(ids, sessao.professor, resumo=True)
    for it in itens:
        it["enunciado"] = it.get("enunciado", "")[:240]
    return {"total": len(ids), "ids": ids, "itens": itens,
            "expira_em_s": r().ttl(_chave_carrinho(sessao))}


@app.post("/carrinho/itens", status_code=201, tags=["lista"], summary="Adiciona uma questão à lista",
          responses={**RESP_AUTH, 200: {"description": "Já estava na lista"},
                     404: {"description": "Questão não encontrada"},
                     422: {"description": "Lista cheia ou id inválido"}})
def adicionar(item: ItemIn, response: Response, sessao: Sessao = Depends(sessao_atual)):
    chave = _chave_carrinho(sessao)
    if r().zscore(chave, item.id) is not None:
        response.status_code = 200
        return {"total": r().zcard(chave), "id": item.id, "adicionado": False}
    if r().zcard(chave) >= MAX_ITENS:
        raise HTTPException(422, f"A lista comporta no máximo {MAX_ITENS} questões.")
    doc = es.obter(item.id, _source="false")
    if not doc or not doc.get("found"):
        raise HTTPException(404, "Questão não encontrada")
    p = r().pipeline()
    p.zadd(chave, {item.id: time.time()})
    p.expire(chave, CFG.sessao_ttl_s)
    p.zcard(chave)
    total = p.execute()[-1]
    return {"total": total, "id": item.id, "adicionado": True}


@app.delete("/carrinho/itens/{id}", status_code=204, tags=["lista"], summary="Remove uma questão da lista",
            responses={**RESP_AUTH, 404: {"description": "A questão não está na lista"}})
def remover(id: str, sessao: Sessao = Depends(sessao_atual)):
    if not r().zrem(_chave_carrinho(sessao), id):
        raise HTTPException(404, "A questão não está na lista")
    return Response(status_code=204)


@app.delete("/carrinho", status_code=204, tags=["lista"], summary="Esvazia a lista", responses=RESP_AUTH)
def esvaziar(sessao: Sessao = Depends(sessao_atual)):
    r().delete(_chave_carrinho(sessao))
    return Response(status_code=204)


@app.get("/carrinho/exportar", tags=["lista"],
         summary="Exporta a lista em PDF ou JSON para montar um simulado — somente Professor",
         responses={**RESP_PROF, 404: {"description": "Lista vazia"},
                    200: {"content": {"application/pdf": {}, "application/json": {}}}})
def exportar(
    formato: Annotated[Literal["json", "pdf"], Query()] = "json",
    com_gabarito: Annotated[bool, Query(description="Inclui a folha de gabarito")] = True,
    titulo: Annotated[str, Query(max_length=120)] = "Simulado ENADE",
    sessao: Sessao = Depends(exigir_professor),
):
    ids = _ids_carrinho(sessao)
    if not ids:
        raise HTTPException(404, "A lista está vazia")
    questoes = _docs(ids, professor=True, resumo=False)
    quando = datetime.now(timezone.utc)
    nome = f"simulado-enade-{quando:%Y%m%d-%H%M}"
    if formato == "json":
        if not com_gabarito:
            for q in questoes:
                for campo in C.CAMPOS_RESTRITOS:
                    q.pop(campo, None)
        corpo = {"titulo": titulo, "gerado_em": quando.isoformat(timespec="seconds"),
                 "gerado_por": sessao.usuario.uid, "total": len(questoes), "questoes": questoes}
        return JSONResponse(corpo, headers={"Content-Disposition": f'attachment; filename="{nome}.json"'})
    pdf = exportacao.gerar_pdf(titulo, questoes, com_gabarito, RAIZES_MIDIA,
                               sessao.usuario.nome)
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{nome}.pdf"'})


# ================================================================== análises (RF15)
@app.get("/analises/competencias-por-ano", tags=["análises"],
         summary="Histograma de competências ao longo das edições — somente Professor", responses=RESP_PROF)
def competencias_por_ano(
    response: Response,
    f: dict = Depends(_parametros_filtro),
    top: Annotated[int, Query(ge=1, le=20, description="Quantas competências exibir")] = 8,
    sessao: Sessao = Depends(exigir_professor),
):
    def calcular() -> dict:
        res = es.buscar(C.corpo_competencias_por_ano(C.filtros(**f), top))
        aggs = res["aggregations"]
        nomes = [b["key"] for b in aggs["top_competencias"]["buckets"]]
        anos = [int(b["key"]) for b in aggs["por_ano"]["buckets"]]
        tabela = {int(b["key"]): {c["key"]: c["doc_count"] for c in b["competencias"]["buckets"]}
                  for b in aggs["por_ano"]["buckets"]}
        totais = {int(b["key"]): b["doc_count"] for b in aggs["por_ano"]["buckets"]}
        return {
            "anos": anos,
            "questoes_por_ano": [totais[a] for a in anos],
            "series": [{"competencia": n, "valores": [tabela[a].get(n, 0) for a in anos]} for n in nomes],
            "total_questoes": res["hits"]["total"]["value"],
        }

    dados, estado = com_cache("analise_comp", "professor", {**f, "top": top}, 600, calcular)
    response.headers["X-Cache"] = estado
    return dados


@app.get("/analises/distribuicao-cursos", tags=["análises"],
         summary="Distribuição quantitativa de questões por curso — somente Professor", responses=RESP_PROF)
def distribuicao_cursos(response: Response, f: dict = Depends(_parametros_filtro),
                        sessao: Sessao = Depends(exigir_professor)):
    def calcular() -> dict:
        res = es.buscar(C.corpo_distribuicao_cursos(C.filtros(**f)))
        aggs = res["aggregations"]
        cursos = []
        for b in aggs["por_curso"]["buckets"]:
            tipos = {t["key"]: t["doc_count"] for t in b["tipo"]["buckets"]}
            cursos.append({"curso": b["key"], "total": b["doc_count"],
                           "objetivas": tipos.get("objetiva", 0), "discursivas": tipos.get("discursiva", 0),
                           "anuladas": b["anuladas"]["doc_count"], "edicoes": b["edicoes"]["value"]})
        return {"total_questoes": res["hits"]["total"]["value"],
                "total_cursos": aggs["total_cursos"]["value"],
                "cursos": cursos,
                "areas": [{"area": b["key"], "total": b["doc_count"]} for b in aggs["por_area"]["buckets"]]}

    dados, estado = com_cache("analise_cursos", "professor", f, 600, calcular)
    response.headers["X-Cache"] = estado
    return dados


# ================================================================== mídia
RAIZES_MIDIA = [Path(CFG.dados_dir) / "media", Path("/amostra/media")]


@app.get("/media/{caminho:path}", tags=["questões"], summary="Recorte de figura extraída do PDF",
         responses={**RESP_AUTH, 404: {"description": "Arquivo não encontrado"}})
def midia(caminho: str, sessao: Sessao = Depends(sessao_atual)):
    for raiz in RAIZES_MIDIA:  # acervo extraído primeiro; depois a amostra versionada
        raiz = raiz.resolve()
        alvo = (raiz / caminho).resolve()
        if raiz in alvo.parents and alvo.is_file() and alvo.suffix.lower() in (".png", ".jpg", ".jpeg"):
            return FileResponse(alvo, headers={"Cache-Control": "private, max-age=86400"})
    raise HTTPException(404, "Arquivo não encontrado")


# ================================================================== operação (RNF06)
@app.get("/health", tags=["operação"], summary="Liveness: o processo da API responde")
def health():
    return {"status": "ok"}


def _checar(nome: str, fn) -> dict:
    t0 = time.perf_counter()
    try:
        detalhe = fn()
        return {"componente": nome, "ok": True, "ms": round((time.perf_counter() - t0) * 1000, 1), **detalhe}
    except Exception as e:  # noqa: BLE001 - o objetivo é relatar qualquer falha
        return {"componente": nome, "ok": False, "ms": round((time.perf_counter() - t0) * 1000, 1),
                "erro": str(e)[:200]}


@app.get("/health/detalhado", tags=["operação"],
         summary="Readiness: Elasticsearch (via Kerberos), Redis, LDAP e consumidores Kafka",
         responses={**RESP_AUTH, 503: {"description": "Alguma dependência está fora"}})
def health_detalhado(response: Response, sessao: Sessao = Depends(sessao_atual)):
    def _es():
        s = es.saude()
        if s["status"] == "red":
            raise RuntimeError("cluster vermelho")
        return {"status": s["status"], "nos": s["number_of_nodes"], "shards_ativos": s["active_shards"],
                "shards_nao_alocados": s["unassigned_shards"], "documentos": es.contar(),
                "autenticacao": "Kerberos/SPNEGO (svc-api@ENADE.LOCAL)"}

    def _redis():
        info = r().info()
        return {"versao": info["redis_version"], "memoria_usada": info["used_memory_human"],
                "chaves": r().dbsize(), "politica": info.get("maxmemory_policy")}

    def _ldap():
        from ldap3 import Connection, Server
        with Connection(Server(CFG.ldap_url, connect_timeout=3), CFG.ldap_bind_dn, CFG.ldap_bind_password,
                        auto_bind=True, receive_timeout=3) as c:
            c.search(f"ou=pessoas,{CFG.ldap_base_dn}", "(objectClass=inetOrgPerson)", attributes=["uid"])
            return {"usuarios": len(c.entries)}

    def _consumidores():
        instancias = [r().hgetall(k) for k in r().scan_iter(f"{CHAVE_STATUS_CONSUMIDOR}:*")]
        if not instancias:
            raise RuntimeError("nenhum consumidor ativo nos últimos 60 s")
        return {"instancias": sorted(instancias, key=lambda i: i.get("instancia", "")),
                "lag_total": sum(max(0, int(i.get("lag", 0))) for i in instancias)}

    checks = [_checar("elasticsearch", _es), _checar("redis", _redis), _checar("ldap", _ldap),
              _checar("kafka_consumidores", _consumidores)]
    ok = all(c["ok"] for c in checks)
    if not ok:
        response.status_code = 503
    return {"status": "ok" if ok else "degradado",
            "verificado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"), "componentes": checks}


@app.get("/metrics", tags=["operação"], summary="Métricas no formato Prometheus", include_in_schema=True)
def metrics():
    registro = CollectorRegistry()
    multiprocess.MultiProcessCollector(registro)
    return Response(generate_latest(registro), media_type=CONTENT_TYPE_LATEST)


@app.get("/cache/estatisticas", tags=["operação"], summary="Taxa de acerto do cache — somente Professor",
         responses=RESP_PROF)
def cache_estatisticas(sessao: Sessao = Depends(exigir_professor)):
    hit = int(r().get("metricas:cache:hit") or 0)
    miss = int(r().get("metricas:cache:miss") or 0)
    info = r().info("stats")
    return {
        "acertos": hit, "faltas": miss,
        "taxa_acerto": round(hit / (hit + miss), 4) if hit + miss else None,
        "geracao_indice": _geracao(),
        "ttl_s": CFG.cache_ttl_s,
        "chaves_de_cache": sum(1 for _ in r().scan_iter("cache:*", count=1000)),
        "redis": {"keyspace_hits": info.get("keyspace_hits"), "keyspace_misses": info.get("keyspace_misses"),
                  "evicted_keys": info.get("evicted_keys"), "expired_keys": info.get("expired_keys")},
    }


@app.post("/cache/invalidar", tags=["operação"], summary="Invalida todo o cache de consultas — somente Professor",
          responses=RESP_PROF)
def cache_invalidar(zerar_contadores: bool = False, sessao: Sessao = Depends(exigir_professor)):
    nova = r().incr(CHAVE_GERACAO_CACHE)
    if zerar_contadores:
        r().delete("metricas:cache:hit", "metricas:cache:miss")
    ev(log, "cache invalidado manualmente", usuario=sessao.usuario.uid, geracao=nova)
    return {"geracao_indice": nova}
