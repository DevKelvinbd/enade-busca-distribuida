"""Amostra para medir a qualidade da extração (RNF03).

    python -m enade.extracao.amostra --dados ../../data --saida ../../docs/validacao --n 60 --seed 42

Sorteia ``n`` questões estratificadas por edição (mesma quantidade por ano,
sobra distribuída para os anos com mais questões) e gera:

* ``<saida>/amostra.csv`` — uma linha por questão com o que foi extraído e as
  colunas de conferência em branco (enunciado, alternativas, gabarito,
  tipo/componente, mídia);
* ``<dados>/validacao/<id>-p<N>.png`` — recorte da região da questão em cada
  página, para comparar com o JSON;
* ``<dados>/validacao/amostra.jsonl`` — as questões sorteadas, como extraídas;
* ``<dados>/validacao/gabarito_releitura.json`` — releitura *posicional* do PDF
  de gabarito (número e resposta vizinhos na página), independente do
  algoritmo sequencial usado na extração, para conferir o campo gabarito.

O sorteio é determinístico para a mesma semente e o mesmo conjunto de dados.
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import re
from collections import defaultdict
from pathlib import Path

import pymupdf

from .segmentador import segmentar
from .texto import ler_documento, sem_acento

CAMPOS = [
    "n", "id", "ano", "curso", "componente", "tipo_questao", "rotulo", "pdf", "pagina_inicial", "pagina_final",
    "gabarito_extraido", "anulada", "n_alternativas", "n_midias", "recortes",
    "enunciado_ok", "alternativas_ok", "gabarito_ok", "tipo_componente_ok", "midia_ok", "observacao",
]


def sortear(questoes: list[dict], n: int, seed: int) -> list[dict]:
    por_ano: dict[int, list[dict]] = defaultdict(list)
    for q in questoes:
        por_ano[q["ano"]].append(q)
    anos = sorted(por_ano)
    if not anos:
        return []
    cota = {a: min(n // len(anos), len(por_ano[a])) for a in anos}
    falta = n - sum(cota.values())
    for a in sorted(anos, key=lambda a: -len(por_ano[a])):
        if falta <= 0:
            break
        if cota[a] < len(por_ano[a]):
            cota[a] += 1
            falta -= 1
    rnd = random.Random(seed)
    escolhidas: list[dict] = []
    for a in anos:
        base = sorted(por_ano[a], key=lambda q: q["id"])
        escolhidas += rnd.sample(base, cota[a])
    return sorted(escolhidas, key=lambda q: q["id"])


def recortar_questao(
    caminho_pdf: Path, rotulo: str, destino: Path, ident: str, dpi: int = 80, ano: int = 2100
) -> list[str]:
    """Renderiza a região da questão em cada página. Devolve os nomes dos PNGs."""
    doc = pymupdf.open(caminho_pdf)
    nomes: list[str] = []
    try:
        paginas = ler_documento(doc)
        brutas = segmentar(paginas, texto_antes_do_titulo=ano <= 2006)
        if len(brutas) < 20:  # mesmo critério do pipeline para as provas com título só numérico
            alternativa = segmentar(paginas, None, so_numero=True, texto_antes_do_titulo=ano <= 2006)
            if len(alternativa) >= len(brutas) + 5:
                brutas = alternativa
        bruta = next((q for q in brutas if q.rotulo == rotulo), None)
        if bruta is None:
            # o pipeline pode ter trocado o tipo (Q -> D) com base no gabarito
            numero = re.sub(r"\D", "", rotulo.split("-")[0])
            bruta = next((q for q in brutas if str(q.numero) == numero and bool(q.duplicada) == ("-" in rotulo)), None)
        if bruta is None:
            return nomes
        por_pagina: dict[int, list] = defaultdict(list)
        for l in bruta.todas_linhas:
            por_pagina[l.pagina].append(l)
        for num in sorted(por_pagina)[:3]:
            ls = por_pagina[num]
            page = doc[num - 1]
            pag = paginas[num - 1]
            x0, x1 = min(l.x0 for l in ls), max(l.x1 for l in ls)
            y0, y1 = min(l.y0 for l in ls), max(l.y1 for l in ls)
            # a figura da questão costuma ficar entre linhas de texto; abre o recorte até a coluna inteira
            if pag.calha is not None and x1 <= pag.calha + 2:
                x0, x1 = 0, pag.calha
            elif pag.calha is not None and x0 >= pag.calha - 2:
                x0, x1 = pag.calha - 6, page.rect.width
            else:
                x0, x1 = 0, page.rect.width
            clip = pymupdf.Rect(x0, y0 - 14, x1, y1 + 14) & page.rect
            pix = page.get_pixmap(clip=clip, dpi=dpi, colorspace=pymupdf.csRGB, alpha=False)
            nome = f"{ident}-p{num}.png"
            pix.save(destino / nome)
            nomes.append(nome)
    finally:
        doc.close()
    return nomes


def reler_gabarito_por_posicao(caminho_pdf: Path) -> dict[int, str]:
    """Releitura independente: para cada número, a resposta mais próxima à direita ou abaixo."""
    doc = pymupdf.open(caminho_pdf)
    saida: dict[int, str] = {}
    try:
        for page in doc:
            palavras = page.get_text("words")
            nums, resps = [], []
            for x0, y0, x1, y1, w, *_ in palavras:
                t = sem_acento(w).upper().strip(".-:;()")
                if re.fullmatch(r"\d{1,2}", t):
                    nums.append(((x0 + x1) / 2, (y0 + y1) / 2, int(t)))
                elif re.fullmatch(r"[A-E]", t) or t.startswith("ANUL") or t == "NULA":
                    resps.append(((x0 + x1) / 2, (y0 + y1) / 2, "ANULADA" if len(t) > 1 else t))
            for nx, ny, n in nums:
                melhor, dist = None, 1e9
                for rx, ry, r in resps:
                    dx, dy = rx - nx, ry - ny
                    if abs(dy) <= 4 and 0 < dx <= 120:  # mesma linha, à direita
                        d = dx
                    elif abs(dx) <= 12 and 0 < dy <= 40:  # mesma coluna, logo abaixo
                        d = dy + 0.5
                    else:
                        continue
                    if d < dist:
                        melhor, dist = r, d
                if melhor and n not in saida:
                    saida[n] = melhor
    finally:
        doc.close()
    return saida


def main() -> None:
    ap = argparse.ArgumentParser(description="Sorteia a amostra de validação da extração")
    ap.add_argument("--dados", type=Path, required=True)
    ap.add_argument("--saida", type=Path, required=True, help="pasta de docs/validacao")
    ap.add_argument("--n", type=int, default=60)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--dpi", type=int, default=80)
    ap.add_argument("--csv", default="amostra.csv", help="nome do CSV de saída dentro de --saida")
    ap.add_argument(
        "--reusar", action="store_true",
        help="mantém as questões (ids) do CSV existente em vez de sortear; serve para reavaliar a mesma "
             "amostra depois de reprocessar o acervo",
    )
    a = ap.parse_args()

    questoes = []
    for arq in sorted((a.dados / "processed").glob("*/*.jsonl")):
        questoes += [json.loads(l) for l in arq.read_text(encoding="utf-8").splitlines() if l.strip()]
    arq_csv = a.saida / a.csv
    if a.reusar and arq_csv.exists():
        with arq_csv.open(encoding="utf-8", newline="") as f:
            ids = [linha["id"] for linha in csv.DictReader(f)]
        por_id = {q["id"]: q for q in questoes}
        amostra = [por_id[i] for i in ids if i in por_id]
        sumidas = [i for i in ids if i not in por_id]
        if sumidas:
            print("ids que não existem mais na extração atual:", ", ".join(sumidas))
    else:
        amostra = sortear(questoes, a.n, a.seed)

    destino = a.dados / "validacao"
    destino.mkdir(parents=True, exist_ok=True)
    a.saida.mkdir(parents=True, exist_ok=True)
    releituras: dict[str, dict] = {}
    with (destino / arq_csv.with_suffix(".jsonl").name).open("w", encoding="utf-8") as f:
        for q in amostra:
            f.write(json.dumps(q, ensure_ascii=False, sort_keys=True) + "\n")
    with arq_csv.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS)
        w.writeheader()
        for i, q in enumerate(amostra, 1):
            pdf = a.dados / "raw" / str(q["ano"]) / q["origem"]["pdf"]
            recortes = recortar_questao(pdf, q["rotulo"], destino, q["id"], a.dpi, q["ano"])
            go = q.get("gabarito_origem")
            if go and go["pdf"] not in releituras:
                try:
                    releituras[go["pdf"]] = reler_gabarito_por_posicao(a.dados / "raw" / str(q["ano"]) / go["pdf"])
                except Exception:  # noqa: BLE001
                    releituras[go["pdf"]] = {}
            w.writerow({
                "n": i, "id": q["id"], "ano": q["ano"], "curso": q["curso"], "componente": q["componente"],
                "tipo_questao": q["tipo_questao"], "rotulo": q["rotulo"], "pdf": q["origem"]["pdf"],
                "pagina_inicial": q["origem"]["pagina_inicial"], "pagina_final": q["origem"]["pagina_final"],
                "gabarito_extraido": q["gabarito"] or "", "anulada": q["anulada"],
                "n_alternativas": len(q["alternativas"]), "n_midias": len(q["midias"]),
                "recortes": ";".join(recortes),
            })
    (destino / f"gabarito_releitura_{arq_csv.stem}.json").write_text(
        json.dumps({k: {str(n): r for n, r in v.items()} for k, v in releituras.items()}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(f"{len(amostra)} questões sorteadas de {len(questoes)}; recortes em {destino}")


if __name__ == "__main__":
    main()
