"""Diagramas convertidos para Mermaid com assistência de IA e conferidos (RF04).

O extrator recorta diagramas como imagem: sem um modelo multimodal não há como
transformá-los em texto estruturado. Este módulo aplica um pequeno conjunto de
conversões **curadas**, guardadas em ``dados/midias_curadas.json``: cada entrada
foi gerada por um modelo de linguagem a partir do recorte da figura e conferida
contra a página do PDF antes de entrar no repositório. O campo ``metodo`` da
mídia registra essa origem, e a imagem original continua na questão.

    python -m enade.extracao.curadoria --dados ../../data     # aplica aos JSONL já extraídos

A aplicação é idempotente: rodar de novo não duplica a mídia.
"""
from __future__ import annotations

import argparse
import json
from functools import lru_cache
from pathlib import Path

ARQUIVO = Path(__file__).parent / "dados" / "midias_curadas.json"


@lru_cache(maxsize=1)
def _curadas() -> dict[str, list[dict]]:
    if not ARQUIVO.exists():
        return {}
    por_id: dict[str, list[dict]] = {}
    for item in json.loads(ARQUIVO.read_text(encoding="utf-8")):
        por_id.setdefault(item["id"], []).append(item["midia"])
    return por_id


def aplicar(questao: dict) -> int:
    """Acrescenta à questão as mídias curadas que ela ainda não tem. Devolve quantas entraram."""
    novas = 0
    for midia in _curadas().get(questao["id"], []):
        if not any(m["formato"] == midia["formato"] and m["conteudo"] == midia["conteudo"] for m in questao["midias"]):
            questao["midias"].append(dict(midia))
            novas += 1
    return novas


def aplicar_aos_arquivos(dados: Path) -> dict:
    """Reescreve os JSONL de ``processed`` que contêm questões com mídia curada."""
    slugs = {(i.split("-", 1)[0], i) for i in _curadas()}
    resumo = {"arquivos": 0, "midias": 0}
    for arq in sorted((dados / "processed").glob("*/*.jsonl")):
        if not any(ano == arq.parent.name and i.startswith(f"{ano}-{arq.stem}-") for ano, i in slugs):
            continue
        questoes = [json.loads(l) for l in arq.open(encoding="utf-8")]
        n = sum(aplicar(q) for q in questoes)
        if n:
            tmp = arq.with_suffix(".jsonl.tmp")
            tmp.write_text("".join(json.dumps(q, ensure_ascii=False, sort_keys=True) + "\n" for q in questoes), encoding="utf-8")
            tmp.replace(arq)
            resumo["arquivos"] += 1
            resumo["midias"] += n
    return resumo


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Aplica as conversões curadas (Mermaid) aos JSONL extraídos")
    ap.add_argument("--dados", type=Path, required=True)
    print(json.dumps(aplicar_aos_arquivos(ap.parse_args().dados), ensure_ascii=False))
