"""Conteúdo não textual (RF04): tabelas, figuras/diagramas e fórmulas.

* Tabelas com linhas de grade são detectadas pelo PyMuPDF e convertidas para
  Markdown; o texto das células vem das nossas linhas (já com as correções de
  fonte), não da extração crua.
* Figuras: imagens raster e agrupamentos de desenho vetorial (gráficos,
  diagramas) são recortados em PNG. Sem LLM não há como transformar um
  diagrama em Mermaid; o recorte preserva a informação e fica rastreável.
* Fórmulas: linhas com fonte matemática ou densidade alta de símbolos ganham
  uma versão LaTeX por heurística (símbolo -> comando, expoentes, raiz).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import pymupdf

from .texto import _RE_NUNCA_CABECALHO as RE_TITULO
from .texto import Linha, Pagina, sem_acento

MAX_FIGURAS_POR_PAGINA = 12

if hasattr(pymupdf, "no_recommend_layout"):
    pymupdf.no_recommend_layout()  # silencia a sugestão impressa pelo find_tables


@dataclass
class Tabela:
    pagina: int
    indice: int
    bbox: tuple[float, float, float, float]
    markdown: str


@dataclass
class Figura:
    pagina: int
    bbox: tuple[float, float, float, float]
    origem: str  # "raster" | "vetorial" | "misto"


# --------------------------------------------------------------------------- #
# tabelas
# --------------------------------------------------------------------------- #
def _celula(texto: str) -> str:
    return re.sub(r"\s+", " ", texto.replace("|", "\\|")).strip()


def tabelas_da_pagina(page: pymupdf.Page, pagina: Pagina) -> list[Tabela]:
    try:
        achadas = page.find_tables()
    except Exception:  # noqa: BLE001 - PDFs com desenho malformado
        return []
    saida: list[Tabela] = []
    for tab in achadas.tables:
        try:
            if tab.row_count < 2 or tab.col_count < 2 or tab.row_count * tab.col_count > 600:
                continue
            linhas_md: list[list[str]] = []
            for row in tab.rows:
                cels = []
                for cel in row.cells:
                    if cel is None:
                        cels.append("")
                        continue
                    x0, y0, x1, y1 = cel
                    dentro = [
                        s for s in pagina.segs
                        if x0 - 1 <= (s.x0 + s.x1) / 2 <= x1 + 1 and y0 - 1 <= (s.y0 + s.y1) / 2 <= y1 + 1
                    ]
                    dentro.sort(key=lambda s: (round(s.y0 / 3), s.x0))
                    cels.append(_celula(" ".join(s.texto for s in dentro)))
                linhas_md.append(cels)
            cheias = [c for r in linhas_md for c in r if c]
            x0, y0, x1, y1 = tab.bbox
            if (
                (x1 - x0) * (y1 - y0) > 0.5 * page.rect.get_area()
                or (cheias and max(len(c) for c in cheias) > 300)
                or (cheias and sum(len(c) for c in cheias) / len(cheias) > 120)
            ):
                continue  # moldura da página ou caixas de texto corrido tomadas por tabela
            preenchidas = sum(1 for r in linhas_md for c in r if c)
            if preenchidas < 4 or sum(1 for r in linhas_md if sum(1 for c in r if c) >= 2) < 2:
                continue  # moldura em volta de texto, não tabela de dados
            ncol = max(len(r) for r in linhas_md)
            linhas_md = [r + [""] * (ncol - len(r)) for r in linhas_md]
            md = ["| " + " | ".join(linhas_md[0]) + " |", "|" + " --- |" * ncol]
            md += ["| " + " | ".join(r) + " |" for r in linhas_md[1:]]
            saida.append(Tabela(pagina.numero, len(saida), tuple(tab.bbox), "\n".join(md)))
        except Exception:  # noqa: BLE001
            continue
    return saida


def marcar_linhas_em_tabela(pagina: Pagina, tabelas: list[Tabela]) -> None:
    for l in pagina.linhas:
        cx, cy = (l.x0 + l.x1) / 2, (l.y0 + l.y1) / 2
        for t in tabelas:
            x0, y0, x1, y1 = t.bbox
            if x0 - 2 <= cx <= x1 + 2 and y0 - 2 <= cy <= y1 + 2:
                l.em_tabela = t.indice
                break


# --------------------------------------------------------------------------- #
# figuras
# --------------------------------------------------------------------------- #
def _unir(rects: list[pymupdf.Rect], folga: float = 4.0) -> list[pymupdf.Rect]:
    rects = [pymupdf.Rect(r) for r in rects]
    mudou = True
    while mudou:
        mudou = False
        saida: list[pymupdf.Rect] = []
        for r in rects:
            for i, s in enumerate(saida):
                if (r + (-folga, -folga, folga, folga)).intersects(s):
                    saida[i] = s | r
                    mudou = True
                    break
            else:
                saida.append(r)
        rects = saida
    return rects


def figuras_da_pagina(page: pymupdf.Page, pagina: Pagina, tabelas: list[Tabela]) -> list[Figura]:
    area_pag = page.rect.get_area()
    rasters: list[pymupdf.Rect] = []
    try:
        for info in page.get_image_info():
            r = pymupdf.Rect(info["bbox"]) & page.rect
            if r.is_empty or r.width < 24 or r.height < 24:
                continue
            if r.get_area() > 0.80 * area_pag:  # fundo de página / página escaneada
                continue
            rasters.append(r)
    except Exception:  # noqa: BLE001
        pass

    vetoriais: list[pymupdf.Rect] = []
    try:
        larg, alt = page.rect.width, page.rect.height
        # fora o "mobiliário" da página: fios de cabeçalho/rodapé, moldura, fio entre colunas
        desenhos = [
            d for d in page.get_drawings()
            if not (d["rect"].width > 0.5 * larg and d["rect"].height < 4)
            and not (d["rect"].height > 0.5 * alt and d["rect"].width < 4)
            and not (d["rect"].width > 0.85 * larg and d["rect"].height > 0.6 * alt)
            and not (d["rect"].y1 < 0.10 * alt or d["rect"].y0 > 0.92 * alt)
        ]
        livres = [l for l in pagina.linhas if re.fullmatch(r"(?i)[áa]rea\s+livre", l.texto.strip())]
        if 4 <= len(desenhos) <= 6000:
            for c in page.cluster_drawings(drawings=desenhos, x_tolerance=4, y_tolerance=4):
                c = pymupdf.Rect(c) & page.rect
                if c.width < 45 or c.height < 30 or c.get_area() > 0.60 * area_pag:
                    continue
                dentro = [d for d in desenhos if c.contains(d["rect"])]
                n_itens = sum(len(d["items"]) for d in dentro)
                curvas = any(it[0] == "c" for d in dentro for it in d["items"])
                if n_itens < 6 and not curvas:
                    continue  # moldura de caixa de texto, sublinhado, fundo cinza
                if any(l.y0 - 6 <= c.y0 <= l.y1 + 45 for l in livres):
                    continue  # hachura da "Área livre"
                if any(
                    (c & pymupdf.Rect(t.bbox)).get_area() > 0.5 * c.get_area() for t in tabelas
                ):
                    continue  # é uma tabela (já convertida para Markdown)
                # área de rascunho: linhas numeradas 1..15
                txt = [l for l in pagina.linhas if c.contains(pymupdf.Point((l.x0 + l.x1) / 2, (l.y0 + l.y1) / 2))]
                if txt and sum(1 for l in txt if re.fullmatch(r"\d{1,2}\s*\.?", l.texto.strip())) >= 0.7 * len(txt) and len(txt) >= 5:
                    continue
                # caixa com texto corrido dentro não é figura
                chars = sum(len(l.texto) for l in txt)
                if chars > 0.035 * c.get_area() and not curvas and n_itens < 40:
                    continue
                vetoriais.append(c)
    except Exception:  # noqa: BLE001
        pass

    figuras: list[Figura] = []
    for r in _unir(rasters + vetoriais):
        if r.width < 40 or r.height < 28 or r.get_area() > 0.75 * area_pag:
            continue
        # logotipos e enfeites de cabeçalho/rodapé
        if (r.y1 < 0.09 * page.rect.height or r.y0 > 0.93 * page.rect.height) and r.height < 60:
            continue
        tem_r = any(r.intersects(x) for x in rasters)
        tem_v = any(r.intersects(x) for x in vetoriais)
        figuras.append(Figura(pagina.numero, tuple(r), "misto" if tem_r and tem_v else ("raster" if tem_r else "vetorial")))
    figuras.sort(key=lambda f: (f.bbox[1], f.bbox[0]))
    return figuras[:MAX_FIGURAS_POR_PAGINA]


def marcar_rotulos_de_figura(pagina: Pagina, figuras: list[Figura]) -> None:
    """Rótulos curtos dentro de um diagrama (nós de grafo, eixos) saem do texto corrido."""
    for l in pagina.linhas:
        t = l.texto.strip()
        if len(t) > 18 or re.fullmatch(r"\(?[A-E]\)?\.?", t) or l.marcador_forte or RE_TITULO.match(sem_acento(t)):
            continue  # texto corrido ou letra de alternativa: fica no fluxo
        cx, cy = (l.x0 + l.x1) / 2, (l.y0 + l.y1) / 2
        for f in figuras:
            if f.origem == "raster":
                continue
            x0, y0, x1, y1 = f.bbox
            if x0 + 1 < cx < x1 - 1 and y0 + 1 < cy < y1 - 1:
                l.cabecalho = True  # fica fora do conteúdo; a informação está no recorte
                break


def recortar(page: pymupdf.Page, figura: Figura, destino: Path, dpi: int = 100) -> bool:
    try:
        clip = (pymupdf.Rect(figura.bbox) + (-3, -3, 3, 3)) & page.rect
        pix = page.get_pixmap(clip=clip, dpi=dpi, colorspace=pymupdf.csRGB, alpha=False)
        if pix.width < 30 or pix.height < 20:
            return False
        destino.parent.mkdir(parents=True, exist_ok=True)
        pix.save(destino)
        return True
    except Exception:  # noqa: BLE001
        return False


# --------------------------------------------------------------------------- #
# fórmulas
# --------------------------------------------------------------------------- #
_SIMBOLOS = {
    "≤": r"\leq ", "≥": r"\geq ", "≠": r"\neq ", "≈": r"\approx ", "≡": r"\equiv ", "±": r"\pm ",
    "×": r"\times ", "÷": r"\div ", "·": r"\cdot ", "⋅": r"\cdot ", "∞": r"\infty ", "∑": r"\sum ",
    "∏": r"\prod ", "∫": r"\int ", "∂": r"\partial ", "∇": r"\nabla ", "√": r"\sqrt", "∈": r"\in ",
    "∉": r"\notin ", "⊂": r"\subset ", "⊆": r"\subseteq ", "∪": r"\cup ", "∩": r"\cap ", "∅": r"\emptyset ",
    "∀": r"\forall ", "∃": r"\exists ", "¬": r"\neg ", "∧": r"\land ", "∨": r"\lor ", "→": r"\rightarrow ",
    "←": r"\leftarrow ", "↔": r"\leftrightarrow ", "⇒": r"\Rightarrow ", "⇔": r"\Leftrightarrow ",
    "∝": r"\propto ", "∠": r"\angle ", "⊥": r"\perp ", "°": r"^{\circ}", "′": "'", "−": "-", "–": "-",
    "α": r"\alpha ", "β": r"\beta ", "γ": r"\gamma ", "δ": r"\delta ", "ε": r"\varepsilon ", "ζ": r"\zeta ",
    "η": r"\eta ", "θ": r"\theta ", "λ": r"\lambda ", "μ": r"\mu ", "µ": r"\mu ", "ν": r"\nu ", "ξ": r"\xi ",
    "π": r"\pi ", "ρ": r"\rho ", "σ": r"\sigma ", "τ": r"\tau ", "φ": r"\varphi ", "ϕ": r"\phi ", "χ": r"\chi ",
    "ψ": r"\psi ", "ω": r"\omega ", "Γ": r"\Gamma ", "Δ": r"\Delta ", "Θ": r"\Theta ", "Λ": r"\Lambda ",
    "Π": r"\Pi ", "Σ": r"\Sigma ", "Φ": r"\Phi ", "Ψ": r"\Psi ", "Ω": r"\Omega ",
}
_SOBRE = dict(zip("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿ", "0123456789+-=()n"))
_SUB = dict(zip("₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎", "0123456789+-=()"))
_MATEMATICOS = set(_SIMBOLOS) - {"°", "−", "–", "·", "′", "µ"}
_RE_OPERADOR = re.compile(r"[=<>+*/^]")


def parece_formula(linha: Linha) -> bool:
    """Linha que é (quase) só expressão matemática — frase com um símbolo no meio não conta."""
    t = linha.texto.strip()
    if not t or len(t) > 90 or linha.mono:
        return False
    n_mat = sum(1 for c in t if c in _MATEMATICOS or c in _SOBRE or c in _SUB)
    n_op = len(_RE_OPERADOR.findall(t))
    palavras = len(re.findall(r"[A-Za-zÀ-ú]{4,}", t))
    if n_mat >= 2 and palavras <= 2:
        return True
    if n_mat >= 1 and n_op >= 1 and palavras <= 1:
        return True
    if linha.math and n_op >= 1 and palavras <= 1 and len(t) >= 3:
        return True
    # expressão algébrica curta: "f(x) = 2x + 3"
    return bool(n_op >= 2 and palavras == 0 and re.search(r"[A-Za-z]\s*=\s*[-\dA-Za-z(]", t) and len(t) <= 60)


def para_latex(texto: str) -> str:
    """Conversão heurística de uma linha com símbolos Unicode para LaTeX."""
    saida: list[str] = []
    i = 0
    t = texto.strip()
    while i < len(t):
        c = t[i]
        if c in _SOBRE or c in _SUB:
            tabela, op = (_SOBRE, "^") if c in _SOBRE else (_SUB, "_")
            j = i
            grupo = ""
            while j < len(t) and t[j] in tabela:
                grupo += tabela[t[j]]
                j += 1
            saida.append(f"{op}{{{grupo}}}")
            i = j
            continue
        if c == "√":
            m = re.match(r"√\s*(\([^)]*\)|[\w.,]+)", t[i:])
            if m:
                arg = m.group(1).strip("()")
                saida.append(rf"\sqrt{{{arg}}}")
                i += m.end()
                continue
        if c in _SIMBOLOS:
            saida.append(_SIMBOLOS[c])
        elif c in "%&#_$":
            saida.append("\\" + c)
        else:
            saida.append(c)
        i += 1
    latex = "".join(saida)
    latex = re.sub(r"(\b[\w)]+)\s*/\s*([\w(]+\b)", r"\\frac{\1}{\2}", latex) if latex.count("/") == 1 else latex
    return re.sub(r"\s+", " ", latex).strip()
