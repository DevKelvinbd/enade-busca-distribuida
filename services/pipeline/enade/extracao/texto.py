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

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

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


# --------------------------------------------------------------------------- #
# spans -> segmentos
# --------------------------------------------------------------------------- #
def _familia(nome: str) -> str:
    return nome.split("+")[-1]


def _texto_span(span: dict, ruins: dict | None, fonte: str) -> str:
    """Texto do span, corrigindo ligaduras e glifos sem ToUnicode.

    Numa ligadura ("ti", "fi") o segundo caractere tem largura zero e o MuPDF
    acrescenta um espaço cuja origem fica *antes* dele. Espaço real nunca
    começa à esquerda do caractere anterior.
    """
    partes: list[str] = []
    ant = None
    for c in span["chars"]:
        ch = c["c"]
        if ch == " " and ant is not None and c["bbox"][0] < ant["bbox"][0] - 0.3:
            continue
        if ruins is not None:
            gid = ruins.get(chave_origem(c["origin"]))
            if gid is not None:
                ch = decodificar_gid(gid, fonte)
                if not ch:
                    continue
        partes.append(ch)
        ant = c
    return "".join(partes)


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
               negrito, mono, math, pi, isolada, brutos)


def _chars_uteis(linha: dict):
    for span in linha["spans"]:
        fl = span["font"].lower()
        if span["size"] < 5.0 or any(b in fl for b in _FONTES_BARRAS):
            continue
        for c in span["chars"]:
            yield c


def _inicios(linha: dict) -> list[float]:
    """x onde começa a linha e cada palavra precedida de um vão (>= 3 pt)."""
    saida: list[float] = []
    x1_ant = None
    for c in _chars_uteis(linha):
        if not c["c"].strip():
            continue
        x0, x1 = c["bbox"][0], c["bbox"][2]
        if x1_ant is None or x0 - x1_ant >= 3.0:
            saida.append(x0)
        x1_ant = max(x1, x0)
    return saida


def detectar_calha(linhas: list[dict], largura: float) -> float | None:
    """Margem esquerda da coluna direita, se a página tem duas colunas.

    Não assume calha no centro: há provas com colunas assimétricas e outras em
    que o MuPDF entrega as duas colunas numa mesma linha. A coluna direita se
    revela porque muitas linhas têm uma palavra começando exatamente no mesmo
    x, na faixa central da página, logo depois de um vão.
    """
    if len(linhas) < 12:
        return None
    hist: Counter = Counter()
    extremos = []  # (x0, x1) de cada trecho contínuo
    for ln in linhas:
        ini = _inicios(ln)
        for x in {round(v) for v in ini}:
            hist[x] += 1
    # as linhas da coluna direita começam quase todas no mesmo x (janela de 6 pt:
    # texto corrido na margem, letras das alternativas um pouco recuadas)
    cand = []
    for x in range(int(0.30 * largura), int(0.72 * largura)):
        if not hist[x]:
            continue
        n = sum(hist[x + k] for k in range(0, 7))
        if n >= max(6, 0.12 * len(linhas)) and hist[x] >= 3:
            cand.append((n, -x))
    if not cand:
        return None
    # a margem da coluna é o candidato mais à esquerda com apoio comparável ao
    # do melhor (recuos de parágrafo e de código formam picos mais à direita)
    melhor = max(n for n, _ in cand)
    g = min(-x for n, x in cand if n >= 0.4 * melhor)
    # texto à esquerda da calha deve existir e terminar antes dela
    n_esq = 0
    for ln in linhas:
        xs = [c["bbox"] for c in _chars_uteis(ln) if c["c"].strip()]
        if not xs:
            continue
        x0 = min(b[0] for b in xs)
        fim_esq = max((b[2] for b in xs if b[0] < g - 1.5), default=None)
        if fim_esq is not None and x0 < g - 0.25 * largura and fim_esq <= g + 1 and fim_esq - x0 > 0.2 * largura:
            n_esq += 1
    if n_esq < 5:
        return None
    return float(g)


def _cortar_na_calha(linha: dict, calha: float | None) -> list[dict]:
    """Divide em duas a linha do MuPDF que junta texto das duas colunas."""
    if calha is None:
        return [linha]
    ini = _inicios(linha)
    if len(ini) < 2 or not any(abs(x - calha) <= 1.6 for x in ini[1:]):
        return [linha]
    partes = []
    for lado in (0, 1):
        spans = []
        for span in linha["spans"]:
            chars = [c for c in span["chars"] if (c["bbox"][0] >= calha - 1.6) == bool(lado)]
            if chars:
                spans.append({**span, "chars": chars})
        if spans:
            xs = [c["bbox"] for sp in spans for c in sp["chars"]]
            bbox = (min(b[0] for b in xs), linha["bbox"][1], max(b[2] for b in xs), linha["bbox"][3])
            partes.append({**linha, "spans": spans, "bbox": bbox})
    return partes or [linha]


def _segs_da_pagina(page: pymupdf.Page, numero: int) -> tuple[list[Seg], float | None]:
    segs: list[Seg] = []
    ruins = origens_embaralhadas(page.parent, page)
    d = page.get_text("rawdict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_MEDIABOX_CLIP)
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
    return segs, calha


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
    segs, calha = _segs_da_pagina(page, numero)
    largura, altura = page.rect.width, page.rect.height
    classes = [_classe(s, calha, largura) for s in segs]
    duas = calha is not None
    linhas = _ordenar(_juntar_em_linhas(segs, classes), duas)
    return Pagina(numero, largura, altura, linhas, segs, duas, n_imagens=len(page.get_images()), calha=calha)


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
