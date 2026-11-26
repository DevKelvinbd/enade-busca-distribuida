"""Leitura do texto de um PDF em ordem de leitura.

O PyMuPDF devolve o texto na ordem em que foi gravado no arquivo, que nas
provas do ENADE raramente é a ordem de leitura (duas colunas, caixas de texto
soltas). Este módulo reconstrói as linhas a partir da geometria e ainda
corrige três defeitos recorrentes do acervo:

1. espaço falso depois de ligaduras ("alternati va", "verifi que");
2. fontes sem tabela ToUnicode, em que o texto sai como índices de glifo
   ("ŽŶƐŝĚĞƌĞ" em vez de "Considere") — ver ``gid.py``;
3. cabeçalhos, rodapés, numeração de página e códigos de barras repetidos.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache

import pymupdf

from .gid import chave_origem, decodificar_gid, origens_embaralhadas

_FONTES_PI = ("bundesbahn", "wingding", "zapfdingbats", "webding", "pistd", "dingbat")
_FONTES_MONO = ("courier", "consolas", "mono", "lucidacons", "andale")
_FONTES_MATH = ("symbol", "math", "mtextra", "mt-extra", "euclid", "cmmi", "cmsy", "cmex", "cmr", "msam", "msbm")
_FONTES_BARRAS = ("c39", "code39", "barcode", "3of9", "i2of5")

_SOBRESCRITO = str.maketrans("0123456789+-=()n", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿ")
_SUBSCRITO = str.maketrans("0123456789+-=()", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎")


def sem_acento(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


@dataclass
class Seg:
    """Um trecho contínuo de texto (uma 'line' do PyMuPDF), já limpo."""

    pagina: int  # 1-based
    x0: float
    y0: float
    x1: float
    y1: float
    texto: str
    tamanho: float
    negrito: bool = False
    mono: bool = False
    math: bool = False
    pi_inicial: bool = False  # começa com glifo de fonte de símbolos (bolinha da alternativa)
    letra_isolada: bool = False  # 1º span é só uma letra A–E em fonte diferente do resto
    ocr: bool = False
    brutos: list = field(default_factory=list)  # (texto, tamanho, flags, y_origem) por span


@dataclass
class Linha:
    """Linha lógica: segmentos da mesma linha de base, na mesma coluna."""

    pagina: int
    x0: float
    y0: float
    x1: float
    y1: float
    texto: str
    tamanho: float
    negrito: bool = False
    mono: bool = False
    math: bool = False
    marcador_forte: bool = False  # 1º segmento é só a letra da alternativa
    coluna: int = 0
    cabecalho: bool = False  # cabeçalho/rodapé repetido: não entra no conteúdo
    em_tabela: int = -1  # índice da tabela da página que contém a linha
    ocr: bool = False  # texto reconhecido por OCR (página escaneada ou fonte sem Unicode)
    ordem: int = 0

    @property
    def altura(self) -> float:
        return self.y1 - self.y0


@dataclass
class Pagina:
    numero: int
    largura: float
    altura: float
    linhas: list[Linha]
    segs: list[Seg]
    duas_colunas: bool
    n_imagens: int = 0
    calha: float | None = None
    ocr: bool = False  # parte do texto veio de OCR (fonte sem Unicode)


# --------------------------------------------------------------------------- #
# spans -> segmentos
# --------------------------------------------------------------------------- #
def _familia(nome: str) -> str:
    return nome.split("+")[-1]


def _decodificar_glifos(d: dict, ruins: dict | None) -> None:
    """Troca, no próprio rawdict, os caracteres sem Unicode pelo que o glifo representa."""
    if not ruins:
        return
    for bloco in d["blocks"]:
        for linha in bloco.get("lines", []):
            for span in linha["spans"]:
                fonte = _familia(span["font"])
                for c in span["chars"]:
                    gid = ruins.get(chave_origem(c["origin"]))
                    if gid is not None:
                        c["c"] = decodificar_gid(gid, fonte)


def _texto_span(span: dict, ruins: dict | None, fonte: str) -> str:
    """Texto do span sem o espaço sintético das ligaduras e com os espaços que faltam.

    Numa ligadura ("ti", "fi") o segundo caractere tem largura zero e o MuPDF
    acrescenta um espaço cuja origem fica *antes* dele. Espaço real nunca
    começa à esquerda do caractere anterior.

    Em linhas justificadas muito apertadas o PDF não traz o caractere de
    espaço e o vão entre palavras é pequeno demais para o MuPDF notar
    ("suabolsaháumacartela"). Se a linha quase não tem espaços, eles são
    recolocados onde há vão entre letras.
    """
    chars = []
    ant = None
    for c in span["chars"]:
        ch = c["c"]
        if not ch:
            continue
        if ch == " " and ant is not None and c["bbox"][0] < ant["bbox"][0] - 0.3:
            continue
        chars.append(c)
        ant = c
    texto = "".join(c["c"] for c in chars)
    if len(texto) >= 12 and texto.count(" ") < 0.04 * len(texto) and not any(
        m in fonte.lower() for m in _FONTES_MONO
    ):
        limiar = max(0.7, 0.09 * span["size"])
        partes = []
        for i, c in enumerate(chars):
            if i and c["c"] != " " and chars[i - 1]["c"] != " " and c["bbox"][0] - chars[i - 1]["bbox"][2] >= limiar:
                partes.append(" ")
            partes.append(c["c"])
        com_espacos = "".join(partes)
        # só troca se o resultado parece texto (palavras de tamanho razoável)
        palavras = com_espacos.split()
        if len(palavras) >= 2 and max(len(w) for w in palavras) <= 28:
            texto = com_espacos
    return texto


def _seg_de_linha(linha: dict, pagina: int, ruins: dict | None = None) -> Seg | None:
    if abs(linha["dir"][0] - 1.0) > 0.05:  # texto rotacionado (margens, marcas d'água)
        return None
    partes: list[str] = []
    tamanhos: Counter = Counter()
    negrito = math = False
    n_mono = n_total = 0
    fonte_inicial = None
    fonte_resto: Counter = Counter()
    brutos = []
    for span in linha["spans"]:
        fonte = _familia(span["font"])
        fl = fonte.lower()
        if any(b in fl for b in _FONTES_BARRAS):
            continue
        if span["size"] < 5.0:  # marca d'água microscópica ("ENADE2025ENADE2025...")
            continue
        t = _texto_span(span, ruins, fonte)
        if not t:
            continue
        t = t.replace(" ", " ").replace(" ", " ").replace(" ", " ").replace(" ", " ")
        t = t.replace("­", "")
        eh_mono = any(m in fl for m in _FONTES_MONO)
        if not eh_mono:
            t = t.replace("\t", " ")
        # índice/expoente vira caractere Unicode quando possível (m², H₂O)
        if span["flags"] & 1 and t.strip() and len(t.strip()) <= 3:
            conv = t.translate(_SOBRESCRITO)
            if conv != t:
                t = conv
        n = len(t.strip())
        if n:
            tamanhos[round(span["size"], 1)] += n
            if "bold" in fl or "black" in fl or span["flags"] & 16:
                negrito = negrito or n >= 2
            n_total += n
            n_mono += n if eh_mono else 0
            math = math or any(m in fl for m in _FONTES_MATH)
            if fonte_inicial is None:
                fonte_inicial = fl
            else:
                fonte_resto[fl] += n
        partes.append(t)
        brutos.append((t, span["size"], span["flags"], span["origin"][1], fl))
    texto = "".join(partes)
    if not texto.strip():
        return None
    mono = n_total >= 2 and n_mono / n_total >= 0.7
    if not mono:
        texto = texto.replace("\t", " ")
    x0, y0, x1, y1 = linha["bbox"]
    tamanho = tamanhos.most_common(1)[0][0] if tamanhos else 0.0
    pi = bool(fonte_inicial and any(p in fonte_inicial for p in _FONTES_PI))
    uteis = [b for b in brutos if b[0].strip()]
    isolada = bool(
        len(uteis) >= 2 and re.fullmatch(r"\(?[A-E]\)?", uteis[0][0].strip()) and uteis[0][4] != uteis[1][4]
    )
    texto_limpo = texto if mono else re.sub(r"[ \t]+", " ", texto)
    return Seg(pagina, x0, y0, x1, y1, texto_limpo.rstrip() if mono else texto_limpo.strip(), tamanho,
               negrito=negrito, mono=mono, math=math, pi_inicial=pi, letra_isolada=isolada, brutos=brutos)


def _chars_uteis(linha: dict):
    for span in linha["spans"]:
        fl = span["font"].lower()
        if span["size"] < 5.0 or any(b in fl for b in _FONTES_BARRAS):
            continue
        for c in span["chars"]:
            yield c, span["size"]


def _trechos(linha: dict) -> list[tuple[float, float]]:
    """(x0, x1) de cada trecho contínuo de texto da linha.

    Um vão maior que ~meio corpo da fonte separa trechos: é mais do que o
    espaço entre palavras de um texto justificado e menos do que a calha entre
    colunas ou a tabulação depois da letra de uma alternativa.
    """
    saida: list[list[float]] = []
    for c, tam in _chars_uteis(linha):
        if not c["c"].strip():
            continue
        x0, x1 = c["bbox"][0], max(c["bbox"][2], c["bbox"][0])
        if not saida or x0 - saida[-1][1] >= 0.55 * tam:
            saida.append([x0, x1])
        else:
            saida[-1][1] = max(saida[-1][1], x1)
    return [(a, b) for a, b in saida]


def _inicios(linha: dict) -> list[float]:
    return [a for a, _b in _trechos(linha)]


JANELA_CALHA = 30


def detectar_calha(linhas: list[dict], largura: float) -> float | None:
    """Margem esquerda da coluna direita, se a página tem duas colunas.

    Não assume calha no centro: há provas com colunas assimétricas e outras em
    que o MuPDF entrega as duas colunas numa mesma linha. A coluna direita se
    revela porque muitas linhas têm um trecho começando no mesmo x, na faixa
    central da página, e o texto da coluna esquerda termina antes desse x.
    """
    if len(linhas) < 12:
        return None
    dados = []  # por linha: (y, corpo da fonte, [(x0, x1) de cada caractere visível])
    hist: Counter = Counter()
    inicios_y: list[tuple[float, float]] = []
    for ln in linhas:
        cs = [(c["bbox"][0], max(c["bbox"][2], c["bbox"][0]), tam) for c, tam in _chars_uteis(ln) if c["c"].strip()]
        if not cs:
            continue
        y = (ln["bbox"][1] + ln["bbox"][3]) / 2
        dados.append((y, cs[0][2], [(a, b) for a, b, _t in cs]))
        ini = _inicios(ln)
        inicios_y += [(a, y) for a in ini]
        for x in {round(a) for a in ini}:
            hist[x] += 1
    cand = []
    for x in range(int(0.28 * largura), int(0.72 * largura)):
        if hist[x] < 2:
            continue
        # apoio = linhas que começam na margem ou até 30 pt depois dela (recuo de
        # parágrafo, verso de poema, texto da alternativa depois da letra)
        n = sum(hist[x + k] for k in range(0, JANELA_CALHA + 1))
        if n >= max(5, 0.08 * len(linhas)):
            cand.append((x, n))
    if not cand:
        return None
    melhor = max(n for _x, n in cand)
    for g, n in cand:  # da esquerda para a direita: recuos formam picos depois da margem
        if n < 0.4 * melhor:
            continue
        ys = sorted(y for a, y in inicios_y if g - 0.5 <= a <= g + JANELA_CALHA + 0.5)
        if not ys:
            continue
        # zona de colunas = grupos de linhas vizinhas (uma palavra solta que começa
        # nesse x em outro ponto da página não conta)
        grupos = [[ys[0]]]
        for y in ys[1:]:
            if y - grupos[-1][-1] > 90:
                grupos.append([y])
            else:
                grupos[-1].append(y)
        grupos = [gr for gr in grupos if len(gr) >= 3]
        n = sum(len(gr) for gr in grupos)
        if n < 5:
            continue
        faixas = [(min(gr) - 2, max(gr) + 2) for gr in grupos]
        cruzam = esquerda = direita = 0
        for y, tam, cs in dados:
            if not any(t <= y <= f for t, f in faixas):
                continue
            esq = [(a, b) for a, b in cs if b <= g + 1]
            dire = [(a, b) for a, b in cs if a >= g - 0.5]
            # linha de texto de verdade começando na margem da coluna direita
            if dire and min(a for a, _b in dire) <= g + JANELA_CALHA and max(b for _a, b in dire) - g > 0.18 * largura:
                direita += 1
            atravessa = any(a < g - 0.5 and b > g + 1 for a, b in cs)
            if esq and dire and min(a for a, _b in dire) - max(b for _a, b in esq) < 0.45 * tam:
                atravessa = True
            if atravessa:
                cruzam += 1
            elif esq and max(b for _a, b in esq) - min(a for a, _b in esq) > 0.18 * largura:
                esquerda += 1
        if esquerda >= 4 and direita >= max(2, 0.15 * n) and cruzam <= 0.2 * n:
            return float(g)
    return None


def _cortar_na_calha(linha: dict, calha: float | None) -> list[dict]:
    """Divide em duas a linha do MuPDF que junta texto das duas colunas."""
    if calha is None:
        return [linha]
    ts = _trechos(linha)
    corte = None
    for (a0, b0), (a1, _b1) in zip(ts, ts[1:]):
        # vão que contém a calha: o trecho anterior termina antes dela e o seguinte começa depois
        if b0 <= calha + 1.0 and a1 >= calha - 1.6:
            corte = a1 - 0.1
            break
    if corte is None:
        return [linha]
    partes = []
    for lado in (0, 1):
        spans = []
        for span in linha["spans"]:
            chars = [c for c in span["chars"] if (c["bbox"][0] >= corte) == bool(lado)]
            if chars:
                spans.append({**span, "chars": chars})
        if spans:
            xs = [c["bbox"] for sp in spans for c in sp["chars"]]
            bbox = (min(b[0] for b in xs), linha["bbox"][1], max(b[2] for b in xs), linha["bbox"][3])
            partes.append({**linha, "spans": spans, "bbox": bbox})
    return partes or [linha]


def _segs_da_pagina(page: pymupdf.Page, numero: int) -> tuple[list[Seg], float | None, bool]:
    segs: list[Seg] = []
    ruins = origens_embaralhadas(page.parent, page)
    d = page.get_text("rawdict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_MEDIABOX_CLIP)
    _decodificar_glifos(d, ruins)
    linhas = [
        ln for bloco in d["blocks"] if bloco.get("type") == 0 for ln in bloco["lines"]
        if abs(ln["dir"][0] - 1.0) <= 0.05
    ]
    calha = detectar_calha(linhas, page.rect.width)
    for linha in linhas:
        for parte in _cortar_na_calha(linha, calha):
            s = _seg_de_linha(parte, numero, ruins)
            if s is not None:
                segs.append(s)
    ocr = _corrigir_sem_unicode(page, segs) if any("\ufffd" in s.texto for s in segs) else False
    sem_camada_de_texto = page.get_images() or len(page.read_contents()) > 200_000
    if sum(len(s.texto) for s in segs) < 80 and sem_camada_de_texto and (
        _ocr_idioma() == "por" or os.environ.get("ENADE_OCR") == "forcar"
    ):
        # Página sem camada de texto: escaneada (imagem) ou com o texto convertido em curvas
        # (provas de 2009: nenhuma imagem, mas centenas de KB de desenho vetorial por página).
        # Só com o modelo de português: com o de inglês os acentos se perdem e quase nenhum
        # título de questão é reconhecido.
        por_ocr = _segs_por_ocr(page, numero)
        if sum(len(s.texto) for s in por_ocr) > 200:
            segs, ocr = por_ocr, True
    return segs, calha, ocr


# --------------------------------------------------------------------------- #
# OCR de trechos sem Unicode (opcional)
# --------------------------------------------------------------------------- #
@lru_cache(maxsize=1)
def _ocr_idioma() -> str | None:
    """Idioma do Tesseract a usar, ou None se o OCR não está disponível/ativado."""
    if os.environ.get("ENADE_OCR", "1") == "0" or not shutil.which("tesseract"):  # "forcar" = OCR mesmo sem "por"
        return None
    try:
        r = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, timeout=20)
        idiomas = set((r.stdout + r.stderr).split())
    except Exception:  # noqa: BLE001
        return None
    return "por" if "por" in idiomas else ("eng" if "eng" in idiomas else None)


def _ocr_palavras(page: pymupdf.Page, dpi: int = 200) -> list[tuple[float, float, float, float, str]]:
    """Palavras reconhecidas na página: (x0, y0, x1, y1, texto), em pontos."""
    idioma = _ocr_idioma()
    if idioma is None:
        return []
    try:
        png = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False).tobytes("png")
        r = subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", idioma, "--psm", "3", "tsv"],
            input=png, capture_output=True, timeout=180,
            env={**os.environ, "OMP_THREAD_LIMIT": "1"},  # o paralelismo já é por PDF
        )
    except Exception:  # noqa: BLE001
        return []
    k = 72.0 / dpi
    palavras = []
    for linha in r.stdout.decode("utf-8", "ignore").splitlines()[1:]:
        c = linha.split("\t")
        if len(c) < 12 or not c[11].strip():
            continue
        try:
            x, y, w, h, conf = int(c[6]), int(c[7]), int(c[8]), int(c[9]), float(c[10])
        except ValueError:
            continue
        if conf < 20:
            continue
        palavras.append((x * k, y * k, (x + w) * k, (y + h) * k, c[11].strip()))
    return palavras


def _segs_por_ocr(page: pymupdf.Page, numero: int) -> list[Seg]:
    """Página escaneada (sem camada de texto): as linhas vêm inteiras do OCR."""
    palavras = _ocr_palavras(page, dpi=300)
    if not palavras:
        return []
    palavras.sort(key=lambda w: ((w[1] + w[3]) / 2, w[0]))
    linhas: list[list] = []
    for w in palavras:
        cy, alt = (w[1] + w[3]) / 2, w[3] - w[1]
        posto = False
        for ln in reversed(linhas[-8:]):
            ly0, ly1 = min(x[1] for x in ln), max(x[3] for x in ln)
            perto = min(abs(w[0] - x[2]) for x in ln) <= 2.5 * max(alt, 8.0)
            if abs(cy - (ly0 + ly1) / 2) <= 0.4 * max(ly1 - ly0, alt, 6.0) and perto:
                ln.append(w)
                posto = True
                break
        if not posto:
            linhas.append([w])
    segs = []
    for ln in linhas:
        ln.sort(key=lambda w: w[0])
        y0, y1 = min(w[1] for w in ln), max(w[3] for w in ln)
        segs.append(Seg(numero, min(w[0] for w in ln), y0, max(w[2] for w in ln), y1,
                        " ".join(w[4] for w in ln), round(min(max((y1 - y0) * 0.95, 7.0), 14.0), 1), ocr=True))
    return segs


def _corrigir_sem_unicode(page: pymupdf.Page, segs: list[Seg]) -> bool:
    """Fontes com codificação própria e sem ToUnicode saem como U+FFFD.

    Se houver Tesseract, os trechos afetados são relidos por OCR (só eles; o
    resto da página continua vindo do texto do PDF). Devolve True se usou OCR.
    """
    ruins = [s for s in segs if s.texto.count("\ufffd") >= max(2, 0.3 * len(s.texto.replace(" ", "")))]
    usou = False
    if ruins:
        palavras = _ocr_palavras(page)
        for s in ruins:
            dentro = [
                w for w in palavras
                if s.x0 - 2 <= (w[0] + w[2]) / 2 <= s.x1 + 2 and s.y0 - 2 <= (w[1] + w[3]) / 2 <= s.y1 + 2
            ]
            if dentro:
                dentro.sort(key=lambda w: w[0])
                s.texto = " ".join(w[4] for w in dentro)
                s.ocr = True
                usou = True
    for s in segs:
        if "\ufffd" in s.texto:
            s.texto = re.sub(r"\s+", " ", s.texto.replace("\ufffd", "")).strip()
    segs[:] = [s for s in segs if s.texto.strip()]
    return usou


# --------------------------------------------------------------------------- #
# colunas e ordem de leitura
# --------------------------------------------------------------------------- #
def _classe(s, calha: float | None, largura: float) -> int:
    """0 = largura total, 1 = coluna esquerda, 2 = coluna direita."""
    if calha is None:
        return 0
    if s.x0 >= calha - 2.0:
        return 2
    if s.x1 <= calha + 1.0:
        return 1
    # cruza a calha: título ou parágrafo de largura total
    if (s.x1 - s.x0) > 0.45 * largura or s.x1 - calha > 0.12 * largura:
        return 0
    return 1


def _juntar_em_linhas(segs: list[Seg], classes: list[int]) -> list[Linha]:
    """Agrupa segmentos da mesma linha de base e coluna em linhas lógicas."""
    itens = sorted(zip(segs, classes), key=lambda sc: (sc[1], (sc[0].y0 + sc[0].y1) / 2, sc[0].x0))
    grupos: list[list[Seg]] = []
    cls_grupo: list[int] = []
    for s, c in itens:
        posto = False
        cy = (s.y0 + s.y1) / 2
        for i in range(len(grupos) - 1, max(-1, len(grupos) - 6), -1):
            if cls_grupo[i] != c:
                continue
            g = grupos[i]
            gy0 = min(x.y0 for x in g)
            gy1 = max(x.y1 for x in g)
            gcy = (gy0 + gy1) / 2
            alt = min(s.y1 - s.y0, gy1 - gy0)
            if abs(cy - gcy) <= 0.45 * max(alt, 1.0):
                gx1 = max(x.x1 for x in g)
                gx0 = min(x.x0 for x in g)
                folga = 3.2 * max(s.tamanho, 8.0)
                if s.x0 - gx1 <= folga and gx0 - s.x1 <= folga:
                    g.append(s)
                    posto = True
                    break
        if not posto:
            grupos.append([s])
            cls_grupo.append(c)
    linhas: list[Linha] = []
    min_mono = min((s.x0 for s in segs if s.mono), default=0.0)
    for g, c in zip(grupos, cls_grupo):
        g.sort(key=lambda x: x.x0)
        n_m = sum(len(x.texto) for x in g if x.mono)
        mono = n_m / max(1, sum(len(x.texto) for x in g)) >= 0.7
        partes = []
        for i, x in enumerate(g):
            if i and mono:
                # preserva o recuo de código: espaços proporcionais à distância
                esp = max(1, int(round((x.x0 - g[i - 1].x1) / (0.6 * max(x.tamanho, 6.0)))))
                partes.append(" " * esp)
            elif i:
                partes.append(" ")
            partes.append(x.texto)
        texto = "".join(partes)
        if mono:
            recuo = int(round(max(0.0, g[0].x0 - min_mono) / (0.6 * max(g[0].tamanho, 6.0))))
            texto = " " * min(recuo, 40) + texto
        primeiro = g[0].texto.strip()
        forte = bool(
            (len(g) > 1 and re.fullmatch(r"\(?[A-E]\)?\.?", primeiro))
            or (g[0].pi_inicial and re.match(r"[A-E](\s|$)", primeiro))
            or g[0].letra_isolada
        )
        tam = Counter()
        for x in g:
            tam[x.tamanho] += len(x.texto)
        linhas.append(
            Linha(
                g[0].pagina,
                min(x.x0 for x in g), min(x.y0 for x in g), max(x.x1 for x in g), max(x.y1 for x in g),
                texto if mono else texto.strip(),
                tam.most_common(1)[0][0],
                negrito=all(x.negrito for x in g),
                mono=mono,
                math=any(x.math for x in g),
                marcador_forte=forte,
                coluna=c,
                ocr=any(x.ocr for x in g),
            )
        )
    return linhas


def _restringir_zona_de_colunas(linhas: list[Linha]) -> None:
    """Páginas mistas: parte em coluna única, parte em duas colunas.

    Só é tratada como coluna a faixa vertical em que há texto lado a lado (ou
    alinhado na margem da coluna direita). Fora dela, linhas curtas são texto
    corrido e seguem a ordem de cima para baixo.
    """
    esq = [l for l in linhas if l.coluna == 1]
    dire = [l for l in linhas if l.coluna == 2]
    if not esq or not dire:
        return
    margem = Counter(round(l.x0 / 4) for l in dire).most_common(1)[0][0] * 4
    ys: list[float] = []
    for b in dire:
        alinhada = abs(b.x0 - margem) <= 6
        pareada = any(min(a.y1, b.y1) - max(a.y0, b.y0) > 0.3 * min(a.altura, b.altura) for a in esq)
        if alinhada or pareada:
            ys += [b.y0, b.y1]
    if not ys:
        for l in esq + dire:
            l.coluna = 0
        return
    topo, base = min(ys) - 2, max(ys) + 2
    for l in esq + dire:
        cy = (l.y0 + l.y1) / 2
        if cy < topo or (cy > base and l.coluna == 2):
            l.coluna = 0


def _ordenar(linhas: list[Linha], duas: bool) -> list[Linha]:
    if not duas:
        return sorted(linhas, key=lambda l: (round(l.y0 / 2.0), l.x0))
    _restringir_zona_de_colunas(linhas)
    totais = sorted((l for l in linhas if l.coluna == 0), key=lambda l: l.y0)
    colunas = [l for l in linhas if l.coluna != 0]
    saida: list[Linha] = []
    limites = [t.y0 for t in totais] + [float("inf")]
    y_ant = float("-inf")
    for i, lim in enumerate(limites):
        faixa = [l for l in colunas if y_ant <= (l.y0 + l.y1) / 2 < lim]
        saida += sorted((l for l in faixa if l.coluna == 1), key=lambda l: (round(l.y0 / 2.0), l.x0))
        saida += sorted((l for l in faixa if l.coluna == 2), key=lambda l: (round(l.y0 / 2.0), l.x0))
        if i < len(totais):
            saida.append(totais[i])
            y_ant = (totais[i].y0 + totais[i].y1) / 2
    # linhas de coluna acima da 1ª linha total já entraram; garante que nada se perdeu
    vistos = {id(l) for l in saida}
    saida += [l for l in colunas if id(l) not in vistos]
    return saida


# --------------------------------------------------------------------------- #
# cabeçalhos e rodapés
# --------------------------------------------------------------------------- #
_RE_LIXO = re.compile(
    r"^\*?[A-Z]?\d{5,}\*?$"  # código de barras legível
    r"|\.indd\b"  # marca de arquivo do InDesign
    r"|^(ENADE\s*[-–]?\s*\d{4})$"
    r"|^\d{1,3}$",
    re.I,
)


# títulos de questão e de seção ficam no fluxo mesmo quando caem na margem
_RE_NUNCA_CABECALHO = re.compile(r"\s*(QUEST(AO|OES)\b|FORMACAO GERAL|COMPONENTE ESPECIFICO|QUESTIONARIO)", re.I)


def _chave_repeticao(texto: str) -> str:
    return re.sub(r"\d+", "#", sem_acento(texto).lower()).strip()


def marcar_cabecalhos(paginas: list[Pagina]) -> None:
    """Marca como cabeçalho as linhas de margem que se repetem no documento."""
    n = len(paginas)
    freq: Counter = Counter()
    for p in paginas:
        vistos = set()
        for l in p.linhas:
            if l.y1 < 0.11 * p.altura or l.y0 > 0.92 * p.altura:
                vistos.add(_chave_repeticao(l.texto))
        freq.update(vistos)
    minimo = max(3, int(0.2 * n))
    for p in paginas:
        for l in p.linhas:
            margem = l.y1 < 0.11 * p.altura or l.y0 > 0.92 * p.altura
            t = l.texto.strip()
            if _RE_NUNCA_CABECALHO.match(sem_acento(t)):
                continue
            if re.fullmatch(r"\d{1,3}", t) and (l.y0 > 0.86 * p.altura or l.y1 < 0.08 * p.altura):
                l.cabecalho = True
                continue
            if margem and (freq[_chave_repeticao(t)] >= minimo or _RE_LIXO.search(t)):
                l.cabecalho = True
            elif re.fullmatch(r"\*?[A-Z]?\d{6,}\*?", t):
                l.cabecalho = True


# --------------------------------------------------------------------------- #
# API
# --------------------------------------------------------------------------- #
def ler_pagina(page: pymupdf.Page, numero: int) -> Pagina:
    segs, calha, ocr = _segs_da_pagina(page, numero)
    largura, altura = page.rect.width, page.rect.height
    classes = [_classe(s, calha, largura) for s in segs]
    duas = calha is not None
    linhas = _ordenar(_juntar_em_linhas(segs, classes), duas)
    return Pagina(numero, largura, altura, linhas, segs, duas, n_imagens=len(page.get_images()), calha=calha,
                  ocr=ocr)


def ler_documento(doc: pymupdf.Document) -> list[Pagina]:
    paginas = [ler_pagina(page, i) for i, page in enumerate(doc, 1)]
    marcar_cabecalhos(paginas)
    ordem = 0
    for p in paginas:
        for l in p.linhas:
            l.ordem = ordem
            ordem += 1
    return paginas


def texto_simples(doc: pymupdf.Document) -> list[tuple[int, str]]:
    """(página, texto) com as correções de fonte, para gabaritos e padrões de resposta."""
    saida = []
    for i, page in enumerate(doc, 1):
        p = ler_pagina(page, i)
        saida.append((i, "\n".join(l.texto for l in p.linhas)))
    return saida
