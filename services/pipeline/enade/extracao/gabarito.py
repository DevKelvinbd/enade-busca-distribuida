"""Leitura dos PDFs de gabarito e de padrão de resposta (RF03).

Os gabaritos mudam de desenho a cada edição: pares "1 - C", pares
"QUESTÃO 9 / C" em tabela, ou grades com uma linha de números seguida de uma
linha de letras (2025). Em todos eles vale a mesma regra de leitura: uma
sequência de k números é respondida pela sequência de k respostas que vem logo
depois. Questões anuladas são registradas à parte — nunca descartadas.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import pymupdf

from .segmentador import identificar_titulo
from .texto import ler_documento, ler_pagina, sem_acento

_RE_TOKEN = re.compile(
    r"(?P<anulada>\bANULAD[AO]S?\b|\bNULA\b|\bANUL\.?(?=\s|$))"
    r"|(?P<disc>\bDISCURSIVAS?\b|\bDISC\.?(?=\s|$))"
    r"|(?P<num>(?<![\d/.,])\d{1,2}(?![\d/.,]\d|\d))"
    r"|(?P<letra>(?<![A-Z0-9])[A-E](?![A-Z0-9]))"
)
_RE_DISC_TITULO = re.compile(r"(?:QUESTAO\s+)?DISCURSIVA\s*N?[.o]?\s*\d{1,2}")


@dataclass
class Gabarito:
    respostas: dict[int, str] = field(default_factory=dict)  # número -> letra
    anuladas: set[int] = field(default_factory=set)
    discursivas: set[int] = field(default_factory=set)
    paginas: dict[int, int] = field(default_factory=dict)  # número -> página do PDF
    conflitos: int = 0

    @property
    def total(self) -> int:
        return len(self.respostas) + len(self.anuladas)


def _tokens(linha: str) -> list[tuple[str, str]]:
    t = sem_acento(linha).upper()
    t = _RE_DISC_TITULO.sub(" ", t)
    # datas e horários não são números de questão
    t = re.sub(r"\b\d{1,2}\s*(?:/|DE)\s*(?:\d{1,2}|[A-Z]+)\s*(?:/|DE)\s*\d{2,4}\b", " ", t)
    return [(m.lastgroup, m.group()) for m in _RE_TOKEN.finditer(t)]


def interpretar_linhas(linhas: list[tuple[int, str]]) -> Gabarito:
    """``linhas`` = [(página, texto)] na ordem de leitura."""
    g = Gabarito()
    pagina_atual = None
    nums: list[int] = []
    resp: list[tuple[str, str]] = []

    def fechar() -> None:
        nonlocal nums, resp
        if nums and resp:
            k = min(len(nums), len(resp))
            for n, (tipo, valor) in zip(nums[-k:] if len(nums) > len(resp) else nums[:k], resp[:k]):
                if tipo == "anulada":
                    if n in g.respostas:
                        g.conflitos += 1
                        continue
                    g.anuladas.add(n)
                elif tipo == "disc":
                    g.discursivas.add(n)
                    continue
                else:
                    if n in g.anuladas or (n in g.respostas and g.respostas[n] != valor):
                        g.conflitos += 1
                        continue
                    g.respostas[n] = valor
                g.paginas.setdefault(n, pagina_atual or 1)
        nums, resp = [], []

    for pagina, texto in linhas:
        if pagina != pagina_atual:
            fechar()
            pagina_atual = pagina
        for tipo, valor in _tokens(texto):
            if tipo == "num":
                if resp:  # começou nova sequência de números: fecha a anterior
                    fechar()
                nums.append(int(valor))
            else:
                if not nums:
                    continue  # letra solta ("ARQUITETURA E URBANISMO")
                resp.append((tipo, valor))
                if len(resp) == len(nums) and len(nums) == 1:
                    fechar()
    fechar()
    return g


def _coerente(g: Gabarito) -> float:
    """Fração dos números que formam sequência contígua (mede a qualidade da leitura)."""
    ks = sorted(set(g.respostas) | g.anuladas | g.discursivas)
    if not ks:
        return 0.0
    seguidos = sum(1 for a, b in zip(ks, ks[1:]) if b - a == 1)
    return (seguidos + 1) / (ks[-1] - ks[0] + 1) * min(1.0, len(ks) / 8)


def ler_gabarito(caminho) -> Gabarito:
    doc = pymupdf.open(caminho)
    try:
        candidatos: list[Gabarito] = []
        # 1) linhas reconstruídas pela geometria (trata grades e tabelas lado a lado)
        linhas = []
        for i, page in enumerate(doc, 1):
            linhas += [(i, l.texto) for l in ler_pagina(page, i).linhas]
        candidatos.append(interpretar_linhas(linhas))
        # 2) ordem em que o texto foi gravado no arquivo
        bruto = []
        for i, page in enumerate(doc, 1):
            bruto += [(i, t) for t in page.get_text().splitlines()]
        candidatos.append(interpretar_linhas(bruto))
        return max(candidatos, key=lambda g: (round(_coerente(g), 2), g.total - g.conflitos))
    finally:
        doc.close()


# --------------------------------------------------------------------------- #
# padrão de resposta das discursivas
# --------------------------------------------------------------------------- #
_RE_PADRAO = re.compile(r"PADRAO\s+DE\s+RESPOSTA.{0,40}?(?:QUESTAO|DISCURSIVA)\D{0,15}(\d{1,2})", re.I)


def ler_padrao_resposta(caminho, limite: int = 8000) -> dict[int, str]:
    """{número da questão discursiva: texto do padrão de resposta}.

    Se o PDF não tem títulos de questão (edições com uma única discursiva), o
    texto inteiro fica na chave 0.
    """
    doc = pymupdf.open(caminho)
    try:
        paginas = ler_documento(doc)
    finally:
        doc.close()
    blocos: dict[int, list[str]] = {}
    atual: int | None = None
    solto: list[str] = []
    for p in paginas:
        for l in p.linhas:
            if l.cabecalho:
                continue
            t = l.texto.strip()
            n = sem_acento(t).upper()
            numero = None
            tit = identificar_titulo(t)
            if tit and tit[1] is not None:
                numero = tit[1]
            else:
                m = _RE_PADRAO.search(n) if len(n) < 90 else None
                if m:
                    numero = int(m.group(1))
            if numero is not None:
                atual = numero
                blocos.setdefault(atual, [])
                continue
            (blocos[atual] if atual is not None else solto).append(t)
    saida = {k: re.sub(r"\s+", " ", " ".join(v)).strip()[:limite] for k, v in blocos.items() if v}
    texto_solto = re.sub(r"\s+", " ", " ".join(solto)).strip()
    if not saida and len(texto_solto) > 80:
        saida[0] = texto_solto[:limite]
    return saida
