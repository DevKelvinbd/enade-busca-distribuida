"""Montagem das consultas do Elasticsearch (RF12 a RF16)."""
from __future__ import annotations

from typing import Any

# campos que o perfil Estudante não pode receber (RF24)
CAMPOS_RESTRITOS = ["gabarito", "padrao_resposta", "gabarito_origem"]
# campos pesados/irrelevantes na listagem
CAMPOS_FORA_DA_LISTA = ["kafka", "midias.conteudo"]

CAMPOS_TEXTO = [
    "enunciado^3",
    "texto_base^1.5",
    "alternativas.texto",
    "objetos_conhecimento.texto^2",
    "competencias.texto^2",
    "curso.texto",
    "midias.descricao",
]
CAMPOS_FRASE = ["enunciado.exato^4", "texto_base.exato^2"]


def filtros(area: list[str] | None, curso: list[str] | None, ano: list[int] | None,
            ano_de: int | None, ano_ate: int | None, tipo: str | None, componente: str | None,
            competencia: list[str] | None, objeto: list[str] | None, anulada: bool | None,
            com_midia: bool | None) -> list[dict]:
    """Filtros estruturados combináveis (RF12). Vão em contexto de filtro: não afetam a
    relevância e o ES guarda o resultado em cache de bitset."""
    f: list[dict] = []
    if area:
        f.append({"terms": {"area": area}})
    if curso:
        f.append({"terms": {"curso": curso}})
    if ano:
        f.append({"terms": {"ano": ano}})
    if ano_de is not None or ano_ate is not None:
        faixa: dict[str, int] = {}
        if ano_de is not None:
            faixa["gte"] = ano_de
        if ano_ate is not None:
            faixa["lte"] = ano_ate
        f.append({"range": {"ano": faixa}})
    if tipo:
        f.append({"term": {"tipo_questao": tipo}})
    if componente:
        f.append({"term": {"componente": componente}})
    if competencia:
        f.append({"terms": {"competencias": competencia}})
    if objeto:
        f.append({"terms": {"objetos_conhecimento": objeto}})
    if anulada is not None:
        f.append({"term": {"anulada": anulada}})
    if com_midia:
        f.append({"bool": {"should": [{"term": {"tem_imagem": True}}, {"term": {"tem_tabela": True}},
                                      {"term": {"tem_formula": True}}], "minimum_should_match": 1}})
    return f


def consulta_texto(q: str | None) -> dict:
    """Busca full-text em PT-BR (RF13).

    must:   todos os termos (já radicalizados e expandidos por sinônimos pelo analisador
            de busca) precisam aparecer em algum campo -> precisão;
    should: a frase exata, sem radicalização, sobe no ranking -> relevância.
    """
    if not q or not q.strip():
        return {"match_all": {}}
    return {
        "bool": {
            "must": [{
                "multi_match": {
                    "query": q,
                    "fields": CAMPOS_TEXTO,
                    "type": "cross_fields",
                    "operator": "and",
                }
            }],
            "should": [
                {"multi_match": {"query": q, "fields": CAMPOS_FRASE, "type": "phrase", "slop": 2}},
                {"multi_match": {"query": q, "fields": ["enunciado^2", "texto_base"], "type": "best_fields"}},
            ],
        }
    }


def corpo_busca(q: str | None, f: list[dict], pagina: int, tamanho: int, ordenar: str,
                professor: bool, agrupar: bool) -> dict[str, Any]:
    tem_texto = bool(q and q.strip())
    corpo: dict[str, Any] = {
        "query": {"bool": {"must": [consulta_texto(q)], "filter": f}},
        "from": (pagina - 1) * tamanho,
        "size": tamanho,
        "track_total_hits": True,
        "_source": {"excludes": CAMPOS_FORA_DA_LISTA + ([] if professor else CAMPOS_RESTRITOS)},
        # facetas para a barra lateral de filtros
        "aggs": {
            "area": {"terms": {"field": "area", "size": 30}},
            "curso": {"terms": {"field": "curso", "size": 200, "order": {"_key": "asc"}}},
            "ano": {"terms": {"field": "ano", "size": 40, "order": {"_key": "desc"}}},
            "tipo_questao": {"terms": {"field": "tipo_questao"}},
            "componente": {"terms": {"field": "componente"}},
            "competencias": {"terms": {"field": "competencias", "size": 40}},
            "cursos_distintos": {"cardinality": {"field": "curso"}},
        },
    }
    if tem_texto:
        # RF16: trecho com o termo destacado
        corpo["highlight"] = {
            "pre_tags": ["<mark>"], "post_tags": ["</mark>"],
            "encoder": "html",
            "fields": {
                "enunciado": {"number_of_fragments": 2, "fragment_size": 220, "no_match_size": 220},
                "texto_base": {"number_of_fragments": 1, "fragment_size": 220},
                "alternativas.texto": {"number_of_fragments": 1, "fragment_size": 160},
            },
        }
    if ordenar == "ano_desc":
        corpo["sort"] = [{"ano": "desc"}, "_score", {"id": "asc"}]
    elif ordenar == "ano_asc":
        corpo["sort"] = [{"ano": "asc"}, "_score", {"id": "asc"}]
    else:
        corpo["sort"] = ["_score", {"ano": "desc"}, {"id": "asc"}]

    if agrupar:
        # RF14: a mesma questão (ex.: Formação Geral) aparece na prova de vários cursos.
        # Agrupa pelo hash do conteúdo e lista em quais cursos ela caiu.
        corpo["collapse"] = {
            "field": "hash_conteudo",
            "inner_hits": {"name": "equivalentes", "size": 60, "_source": ["curso", "ano", "id", "area"],
                           "sort": [{"curso": "asc"}]},
        }
        corpo["aggs"]["grupos"] = {"cardinality": {"field": "hash_conteudo"}}
    return corpo


def corpo_competencias_por_ano(f: list[dict], top: int) -> dict:
    """RF15: histograma de competências ao longo do tempo."""
    return {
        "size": 0,
        "query": {"bool": {"filter": f}},
        "aggs": {
            "por_ano": {
                "histogram": {"field": "ano", "interval": 1, "min_doc_count": 1},
                "aggs": {"competencias": {"terms": {"field": "competencias", "size": top}}},
            },
            "top_competencias": {"terms": {"field": "competencias", "size": top}},
        },
    }


def corpo_distribuicao_cursos(f: list[dict]) -> dict:
    """RF15: distribuição quantitativa por curso (com quebra por tipo de questão)."""
    return {
        "size": 0,
        "query": {"bool": {"filter": f}},
        "aggs": {
            "por_curso": {
                "terms": {"field": "curso", "size": 300},
                "aggs": {
                    "tipo": {"terms": {"field": "tipo_questao"}},
                    "anuladas": {"filter": {"term": {"anulada": True}}},
                    "edicoes": {"cardinality": {"field": "ano"}},
                },
            },
            "por_area": {"terms": {"field": "area", "size": 30}},
            "total_cursos": {"cardinality": {"field": "curso"}},
        },
    }
