"""Segmentação de uma prova em questões (RF02, RF03).

Entrada: as páginas lidas por ``texto.ler_documento`` (linhas em ordem de
leitura). Saída: uma lista de ``QuestaoBruta`` com texto-base, enunciado e
alternativas, ainda sem gabarito nem metadados.

Formatos de título tratados (todos sem diferenciar maiúsculas/acentos):
  QUESTÃO 09 · Questão 9 · QUESTÃO DISCURSIVA 2 · QUESTÃO 9 – DISCURSIVA
  QUESTÃO DISCURSIVA (2025, sem número)
  seção "QUESTÕES DISCURSIVAS" em que a numeração recomeça (2004–2005)
Formatos de alternativa: (A) · A) · A. · A + tabulação · bolinha com a letra.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .texto import Linha, Pagina, sem_acento

RE_QUESTAO = re.compile(
    r"^QUESTAO\s*(?:"
    r"DISCURSIVA(?:\s*N?[.o]?\s*(?P<nd>\d{1,2}))?"
    r"|(?:N?[.o]?\s*)?(?P<n>\d{1,2})(?:\s*-*\s*(?P<disc>\(?DISCURSIVA\)?))?"
    r")\s*[.:]?$",
    re.I,
)
RE_DISCURSIVA_SO = re.compile(r"^DISCURSIVA\s+(?P<nd>\d{1,2})$", re.I)
RE_FG = re.compile(r"^(?:\d+\s*)?(?:PARTE\s+\w+\s*-*\s*)?FORMACAO\s+GERAL\s*$", re.I)
RE_CE = re.compile(r"^(?:\d+\s*)?(?:PARTE\s+\w+\s*-*\s*)?COMPONENTES?\s+ESPECIFICOS?\b.{0,70}$", re.I)
RE_MODO_DISC = re.compile(r"^QUESTOES\s+DISCURSIVAS\b.{0,40}$", re.I)  # "... DE 1 A 3"
RE_MODO_OBJ = re.compile(r"^QUESTOES\s+(?:DE\s+MULTIPLA\s+ESCOLHA|OBJETIVAS)\b.{0,40}$", re.I)
RE_QUESTIONARIO = re.compile(r"^QUESTIONARIO\s+DE\s+PERCEPCAO|^PERCEPCAO\s+(?:SOBRE|D)A\s+PROVA", re.I)
RE_CAPA = re.compile(r"LEIA COM ATENCAO|CARTAO-RESPOSTA|CADERNO DE RESPOSTAS|CHEFE DE SALA|FOLHA DE RESPOSTAS", re.I)
RE_LIXO_FINAL = re.compile(
    r"^(AREA\s+LIVRE|RASCUNHO\b.*|ESPACO\s+PARA\s+RASCUNHO.*|\(?VALOR:?\s*[\d,]+\s*PONTOS?\)?"
    r"|ENADE\s*-?\s*\d{4}.*|\d{1,2})$",
    re.I,
)
RE_ALT = re.compile(r"^\(?(?P<l>[A-E])(?P<p>\)|\.(?=\s)|\s*\)|(?=\s)|$)\s*(?P<resto>.*)$", re.S)
RE_ITEM = re.compile(r"^(?:[IVX]{1,4}\s*[\.\-–)]|[a-e]\)|\d{1,2}\s*[\.\)])\s")
RE_COMANDO = re.compile(
    r"\b(assinale|avalie|analise|considerando|considere|com base|a partir d|a respeito d|acerca d|e correto|"
    r"esta correto|estao corretas?|conclui-se|nesse contexto|nessa situacao|nesse sentido|diante d|redija|"
    r"elabore|explique|descreva|justifique|responda|faca o que se pede|apresente|discorra|em relacao a|"
    r"depreende-se|infere-se|pode-se afirmar|verifica-se que|qual |quais |e correto afirmar)",
    re.I,
)


RE_TEXTO_N = re.compile(r"(?i)textos?\s+([ivx]+|\d+)\s*:?")
RE_COMANDO_DISC = re.compile(
    r"\b(redija|elabore|faca o que se pede|responda|discorra|explique|descreva|apresente|justifique|"
    r"com base n|a partir d|considerando|tendo em vista|em relacao a)",
    re.I,
)


@dataclass
class QuestaoBruta:
    tipo: str  # "objetiva" | "discursiva"
    numero: int
    componente: str | None = None
    linhas_pre: list[Linha] = field(default_factory=list)  # texto antes do título (texto-base compartilhado)
    linhas: list[Linha] = field(default_factory=list)
    titulo: Linha | None = None
    duplicada: int = 0  # 0 = única; n = n-ésima repetição do mesmo número no PDF
    # preenchidos por ``montar``
    texto_base: str = ""
    enunciado: str = ""
    alternativas: list[tuple[str, str]] = field(default_factory=list)
    linhas_alt: dict = field(default_factory=dict)  # letra -> linhas
    linhas_enunciado: list[Linha] = field(default_factory=list)
    sobra: list[Linha] = field(default_factory=list)  # texto após a última alternativa

    @property
    def rotulo(self) -> str:
        base = f"D{self.numero}" if self.tipo == "discursiva" else f"Q{self.numero:02d}"
        return base if not self.duplicada else f"{base}-{chr(ord('a') + self.duplicada)}"

    @property
    def todas_linhas(self) -> list[Linha]:
        return self.linhas_pre + ([self.titulo] if self.titulo else []) + self.linhas

    @property
    def paginas(self) -> tuple[int, int]:
        ps = [l.pagina for l in ([self.titulo] if self.titulo else []) + self.linhas] or [l.pagina for l in self.linhas_pre]
        return min(ps), max(ps)


def _norm(texto: str) -> str:
    return re.sub(r"\s+", " ", sem_acento(texto).replace("\t", " ")).strip().upper()


def identificar_titulo(texto: str) -> tuple[str, int | None] | None:
    """'QUESTÃO 9 – DISCURSIVA' -> ('discursiva', 9). None se a linha não é título."""
    n = _norm(texto)
    if len(n) > 40:
        return None
    n = re.sub(r"[^A-Z0-9 .:()-]", "", n)
    m = RE_QUESTAO.match(n)
    if m:
        if m.group("n"):
            return ("discursiva" if m.group("disc") else "objetiva", int(m.group("n")))
        return ("discursiva", int(m.group("nd")) if m.group("nd") else None)
    return None


# --------------------------------------------------------------------------- #
# 1) corte do fluxo em questões
# --------------------------------------------------------------------------- #
def segmentar(
    paginas: list[Pagina], tabelas_md: dict | None = None, so_numero: bool = False
) -> list[QuestaoBruta]:
    """Corta o fluxo de linhas em questões.

    ``so_numero``: provas de 2004–2005 (Cesgranrio) em que o título da questão
    é só o número ("8" ou "21."). Para não confundir com números soltos do
    texto, o número precisa ser o próximo da sequência; a faixa vem dos
    títulos de seção ("QUESTÕES DE MÚLTIPLA ESCOLHA de 8 a 34").
    """
    # "FORMAÇÃO GERAL" como cabeçalho corrente (2025): o componente é dado pela página
    def na_margem(l: Linha, p: Pagina) -> bool:
        return l.y1 < 0.12 * p.altura or l.y0 > 0.88 * p.altura

    paginas_fg = set()
    for p in paginas:
        if any(RE_FG.match(_norm(l.texto)) for l in p.linhas if na_margem(l, p)):
            paginas_fg.add(p.numero)
    fg_por_pagina = len(paginas_fg) >= 3

    questoes: list[QuestaoBruta] = []
    vistos: dict[tuple[str, int], int] = {}
    atual: QuestaoBruta | None = None
    pendentes: list[Linha] = []  # linhas depois do fim de uma questão e antes do próximo título
    componente: str | None = None
    modo_discursivo = False
    marcador_visto = False
    fim = False
    prox = {"objetiva": 1, "discursiva": 1}  # próximo número esperado (modo so_numero)
    limite = {"objetiva": 99, "discursiva": 99}

    def faixa(n: str, tipo: str) -> None:
        m = re.search(r"\bDE\s+(\d{1,2})\s+A\s+(\d{1,2})\b", n)
        if m:
            prox[tipo], limite[tipo] = int(m.group(1)), int(m.group(2))

    for p in paginas:
        if fim:
            break
        if p.numero == 1 and any(RE_CAPA.search(_norm(l.texto)) for l in p.linhas):
            continue  # capa com instruções: a tabela de pesos cita "Questão discursiva", "Formação Geral"...
        # o questionário de percepção fica no fim do caderno (a capa também o menciona)
        tem_questionario = (
            p.numero > max(2, len(paginas) // 2)
            and any(RE_QUESTIONARIO.match(_norm(l.texto)) for l in p.linhas)
            and bool(questoes)
        )
        for l in p.linhas:
            n = _norm(l.texto)
            if not n:
                continue
            if tem_questionario and RE_QUESTIONARIO.match(n):
                fim = True
                break
            if fg_por_pagina and na_margem(l, p) and (RE_FG.match(n) or RE_CE.match(n)):
                continue  # cabeçalho corrente, não início de seção
            if RE_FG.match(n):
                componente = "FG"
                marcador_visto = True
                atual, pendentes = None, []
                continue
            if RE_CE.match(n) and len(n) < 90:
                componente = "CE"
                marcador_visto = True
                modo_discursivo = False
                atual, pendentes = None, []
                continue
            if RE_MODO_DISC.match(n):
                faixa(n, "discursiva")
                modo_discursivo = True
                marcador_visto = True
                atual, pendentes = None, []
                continue
            if RE_MODO_OBJ.match(n):
                faixa(n, "objetiva")
                modo_discursivo = False
                atual, pendentes = None, []
                continue
            if l.cabecalho:
                continue
            tit = identificar_titulo(l.texto)
            if tit is None and so_numero and marcador_visto:
                m = re.fullmatch(r"(\d{1,2})\s*\.?", l.texto.strip())
                tipo_n = "discursiva" if modo_discursivo else "objetiva"
                if m and prox[tipo_n] <= int(m.group(1)) <= min(prox[tipo_n] + 2, limite[tipo_n]):
                    tit = ("objetiva", int(m.group(1)))  # vira discursiva abaixo, se for o caso
            if tit is not None:
                tipo, numero = tit
                if tipo == "objetiva" and modo_discursivo:
                    tipo = "discursiva"
                if numero is None:
                    numero = 1 + sum(1 for q in questoes if q.tipo == "discursiva")
                chave = (tipo, numero)
                prox[tipo] = numero + 1
                if tem_questionario and chave in vistos:
                    # página do questionário de percepção: as "QUESTÃO 1..9" dele não são do exame
                    fim = True
                    break
                comp = componente
                if fg_por_pagina:
                    comp = "FG" if p.numero in paginas_fg else "CE"
                # antes da 1ª questão só vale como texto-base o que vem depois de um título de seção
                pre = pendentes if (questoes or marcador_visto) else []
                q = QuestaoBruta(tipo, numero, comp, linhas_pre=pre, titulo=l)
                q.duplicada = vistos.get(chave, 0)
                vistos[chave] = q.duplicada + 1
                questoes.append(q)
                atual, pendentes = q, []
                continue
            if atual is not None:
                atual.linhas.append(l)
            else:
                pendentes.append(l)

    # texto que sobra depois da última alternativa pertence à questão seguinte
    for i, q in enumerate(questoes):
        montar(q, tabelas_md)
        if q.sobra and i + 1 < len(questoes) and not questoes[i + 1].linhas_pre:
            questoes[i + 1].linhas_pre = q.sobra
    return questoes


# --------------------------------------------------------------------------- #
# 2) alternativas
# --------------------------------------------------------------------------- #
def _candidatas(linhas: list[Linha]) -> list[tuple[int, str, int]]:
    """(índice, letra, força) das linhas que podem iniciar uma alternativa."""
    saida = []
    for i, l in enumerate(linhas):
        t = l.texto.lstrip()
        m = RE_ALT.match(t)
        if not m:
            continue
        letra, pont, resto = m.group("l"), m.group("p"), m.group("resto")
        forca = 0
        if t.startswith("(") and ")" in pont:
            forca = 3
        elif pont.strip() in (")", "."):
            forca = 2
        elif l.marcador_forte:
            forca = 3
        elif not resto:
            forca = 2  # letra sozinha na linha
        elif "\t" in t[:3] or t[1:3] == "  ":
            forca = 2
        saida.append((i, letra, forca))
    return saida


def _melhor_cadeia(linhas: list[Linha], letras: str) -> list[int] | None:
    """Escolhe as linhas A<B<C<D<E mais prováveis; None se não houver cadeia."""
    cands = _candidatas(linhas)
    por_letra = {x: [(i, f) for i, l, f in cands if l == x] for x in letras}
    if any(not por_letra[x] for x in letras):
        return None
    melhor: tuple[float, list[int]] | None = None

    def busca(k: int, minimo: int, cadeia: list[int], pontos: float) -> None:
        nonlocal melhor
        if k == len(letras):
            x0s = [linhas[i].x0 for i in cadeia]
            alinh = sum(1 for a, b in zip(x0s, x0s[1:]) if abs(a - b) < 3)
            # desempate: cadeia mais compacta e mais ao fim da questão
            total = pontos + 0.5 * alinh - 0.01 * (cadeia[-1] - cadeia[0]) + 0.001 * cadeia[0]
            if melhor is None or total > melhor[0]:
                melhor = (total, list(cadeia))
            return
        for i, f in por_letra[letras[k]]:
            if i > minimo:
                busca(k + 1, i, cadeia + [i], pontos + f)

    busca(0, -1, [], 0.0)
    if melhor is None:
        return None
    cadeia = melhor[1]
    # sem nenhum sinal forte, "A empresa..." "E assim..." podem enganar: exige alinhamento
    forcas = {i: f for i, _l, f in cands}
    if sum(forcas[i] for i in cadeia) == 0:
        x0s = [linhas[i].x0 for i in cadeia]
        alinhadas = sum(1 for a, b in zip(x0s, x0s[1:]) if abs(a - b) < 3)
        if alinhadas < len(cadeia) - 2:
            return None
    return cadeia


_RE_INLINE_PAR = re.compile(
    r"\(A\)\s*(.+?)\s*\(B\)\s*(.+?)\s*\(C\)\s*(.+?)\s*\(D\)\s*(.+?)(?:\s*\(E\)\s*(.+))?$", re.S
)
_RE_INLINE_NUA = re.compile(r"^A\s+(.+?)\s+B\s+(.+?)\s+C\s+(.+?)\s+D\s+(.+?)(?:\s+E\s+(.+))?$", re.S)


def _alternativas_em_linha(linhas: list[Linha]) -> tuple[int, list[tuple[str, str]]] | None:
    """Alternativas dispostas lado a lado: "(A) 10% (B) 20% (C) 40% (D) 50% (E) 80%".

    Devolve (índice da 1ª linha das alternativas, [(letra, texto)]).
    """
    for n in range(1, min(8, len(linhas)) + 1):
        ini = len(linhas) - n
        cauda = " ".join(l.texto.strip() for l in linhas[ini:])
        m = _RE_INLINE_PAR.search(cauda)
        if m and m.start() <= 2:
            grupos = [g for g in m.groups() if g]
        else:
            m = _RE_INLINE_NUA.match(cauda)
            grupos = [g for g in m.groups() if g] if m else []
            primeira = linhas[ini]
            forte = primeira.marcador_forte or re.fullmatch(r"A", primeira.texto.strip()) is not None
            # sem marcador forte só vale para respostas curtas ("A 0111 B 1011 ...")
            if grupos and not forte and not all(len(g) <= 25 for g in grupos):
                grupos = []
        if len(grupos) >= 4 and all(len(g) <= 160 for g in grupos):
            return ini, [("ABCDE"[k], g.strip()) for k, g in enumerate(grupos)]
    # "(A)" no meio da última linha: enunciado e alternativas na mesma linha
    if linhas:
        m = _RE_INLINE_PAR.search(linhas[-1].texto)
        if m and len([g for g in m.groups() if g]) >= 4:
            return len(linhas) - 1, [("ABCDE"[k], g.strip()) for k, g in enumerate(m.groups()) if g]
    return None


def _fim_da_ultima(linhas: list[Linha], inicio: int) -> int:
    """Índice (exclusivo) onde termina o texto da última alternativa."""
    fim = inicio + 1
    base = linhas[inicio]
    for j in range(inicio + 1, len(linhas)):
        ant, l = linhas[j - 1], linhas[j]
        n = _norm(l.texto)
        if RE_LIXO_FINAL.match(n):
            break
        mesma = ant.pagina == l.pagina and ant.coluna == l.coluna
        if mesma:
            salto = l.y0 - ant.y1
            if salto > 0.9 * max(ant.altura, 8.0):
                break
            if l.x0 < base.x0 - 4:
                break
            if l.negrito and not ant.negrito and len(n) < 40:
                break
        else:
            # continuação em outra coluna/página só se a frase claramente não terminou
            if re.search(r"[.!?:;]\s*$", ant.texto) or not re.match(r"[a-zà-ú(,]", l.texto.lstrip()[:1] or "X"):
                break
        fim = j + 1
    return fim


# --------------------------------------------------------------------------- #
# 3) parágrafos e divisão texto-base / enunciado
# --------------------------------------------------------------------------- #
_ENCLITICOS = re.compile(r"^(se|me|te|lo|la|los|las|lhe|lhes|nos|vos|o|a|os|as|no|na|nos|nas)\b", re.I)


def _juntar(linhas: list[Linha]) -> str:
    """Une as linhas de um parágrafo, desfazendo a hifenização de fim de linha."""
    partes: list[str] = []
    for l in linhas:
        t = l.texto.strip()
        if not t:
            continue
        if partes and partes[-1].endswith("-") and len(partes[-1]) > 2 and partes[-1][-2].isalpha():
            if t[:1].islower() and not _ENCLITICOS.match(t):
                partes[-1] = partes[-1][:-1] + t
                continue
            partes[-1] = partes[-1] + t
            continue
        partes.append(t)
    return re.sub(r"\s+", " ", " ".join(partes)).strip()


def paragrafos(linhas: list[Linha], tabelas_md: dict | None = None) -> list[tuple[str, list[Linha]]]:
    """Agrupa linhas em parágrafos: (texto, linhas). Código vira bloco Markdown."""
    grupos: list[list[Linha]] = []
    for l in linhas:
        if not l.texto.strip():
            continue
        novo = True
        if grupos:
            ant = grupos[-1][-1]
            mesma = ant.pagina == l.pagina and ant.coluna == l.coluna
            if l.em_tabela >= 0 or ant.em_tabela >= 0:
                novo = not (mesma and l.em_tabela == ant.em_tabela)
            elif l.mono != ant.mono:
                novo = True
            elif l.mono:
                novo = not mesma or (l.y0 - ant.y1) > 1.6 * max(ant.altura, 8.0)
            elif RE_TEXTO_N.fullmatch(l.texto.strip()) or RE_TEXTO_N.fullmatch(ant.texto.strip()):
                novo = True
            elif mesma:
                salto = l.y0 - ant.y1
                novo = (
                    salto > 0.55 * max(ant.altura, 8.0)
                    or abs(l.tamanho - ant.tamanho) >= 1.2
                    or bool(RE_ITEM.match(l.texto.lstrip()))
                    or (l.x0 > ant.x0 + 10 and re.search(r"[.!?:]\s*$", ant.texto) is not None
                        and len(grupos[-1]) > 1)
                )
            else:
                novo = bool(re.search(r"[.!?:]\s*$", ant.texto)) or bool(RE_ITEM.match(l.texto.lstrip()))
        if novo:
            grupos.append([l])
        else:
            grupos[-1].append(l)
    saida = []
    for g in grupos:
        if g[0].em_tabela >= 0 and tabelas_md is not None:
            md = tabelas_md.get((g[0].pagina, g[0].em_tabela))
            if md:
                saida.append((md, g))
                continue
        if g[0].mono:
            corpo = "\n".join(x.texto.rstrip() for x in g)
            saida.append((f"```\n{corpo}\n```", g))
        else:
            t = _juntar(g)
            if RE_TEXTO_N.fullmatch(t):
                t = t.upper()
            if t:
                saida.append((t, g))
    return saida


def _eh_item(t: str) -> bool:
    return (
        bool(RE_ITEM.match(t))
        or sem_acento(t).strip().upper() == "PORQUE"
        or t.startswith("```")
        or t.startswith("|")
    )


def dividir_base_enunciado(pars: list[str], discursiva: bool = False) -> tuple[str, str]:
    """Separa o texto-base (contexto) do enunciado (comando da questão).

    O enunciado é o último parágrafo. Se acima dele há itens (I, II, a), b),
    "PORQUE", um bloco de código ou tabela), eles e o parágrafo que os
    introduz também fazem parte do enunciado. Nas discursivas o enunciado
    começa no primeiro comando explícito ("redija", "faça o que se pede"...).
    """
    if not pars:
        return "", ""
    if len(pars) == 1:
        return "", pars[0]
    ultimo = len(pars) - 1
    i = ultimo if _eh_item(pars[ultimo]) else ultimo - 1
    teve_itens = False
    while i >= 0 and _eh_item(pars[i]):
        i -= 1
        teve_itens = True
    inicio = max(i, 0) if teve_itens else ultimo
    if discursiva:
        for k, t in enumerate(pars):
            if k and RE_COMANDO_DISC.search(sem_acento(t)):
                inicio = min(inicio, k)
                break
    return "\n\n".join(pars[:inicio]).strip(), "\n\n".join(pars[inicio:]).strip()


def montar(q: QuestaoBruta, tabelas_md: dict | None = None) -> None:
    """Preenche texto_base, enunciado e alternativas a partir das linhas."""
    linhas = [l for l in q.linhas if not l.cabecalho]
    # tira lixo do fim (área de rascunho, número de página)
    while linhas and RE_LIXO_FINAL.match(_norm(linhas[-1].texto)):
        linhas.pop()
    q.alternativas, q.linhas_alt = [], {}
    corpo = linhas
    sobra: list[Linha] = []
    if q.tipo == "objetiva":
        cadeia = _melhor_cadeia(linhas, "ABCDE") or _melhor_cadeia(linhas, "ABCD")
        if cadeia:
            fim = _fim_da_ultima(linhas, cadeia[-1])
            limites = cadeia + [fim]
            for k, ini in enumerate(cadeia):
                bloco = linhas[ini:limites[k + 1]]
                letra = "ABCDE"[k]
                m = RE_ALT.match(bloco[0].texto.lstrip())
                primeiro = m.group("resto") if m else bloco[0].texto
                pars = paragrafos(bloco[1:], tabelas_md)
                texto = " ".join([primeiro.strip()] + [t for t, _ in pars]).strip()
                if bloco and bloco[0].mono:
                    texto = "```\n" + "\n".join([primeiro] + [b.texto for b in bloco[1:]]) + "\n```"
                q.alternativas.append((letra, re.sub(r"[ \t]+", " ", texto) if not texto.startswith("```") else texto))
                q.linhas_alt[letra] = bloco
            corpo = linhas[: cadeia[0]]
            sobra = [l for l in linhas[fim:] if not RE_LIXO_FINAL.match(_norm(l.texto))]
            q.linhas = linhas[:fim]
        else:
            em_linha = _alternativas_em_linha(linhas)
            if em_linha:
                ini, alts = em_linha
                q.alternativas = alts
                for letra, _ in alts:
                    q.linhas_alt[letra] = linhas[ini:]
                corpo = list(linhas[:ini])
                m = _RE_INLINE_PAR.search(linhas[ini].texto)
                if m and m.start() > 2:  # texto do enunciado antes do "(A)" na mesma linha
                    resto = Linha(**{**linhas[ini].__dict__, "texto": linhas[ini].texto[: m.start()].strip()})
                    corpo.append(resto)
    else:
        # discursiva: corta a área de rascunho (linhas numeradas 1..15)
        for k, l in enumerate(linhas):
            if re.match(r"^RASCUNHO\b", _norm(l.texto)):
                corpo = linhas[:k]
                break
        while corpo and RE_LIXO_FINAL.match(_norm(corpo[-1].texto)):
            corpo = corpo[:-1]
    if sobra:
        q.sobra = sobra
    pre = [l for l in q.linhas_pre if not l.cabecalho and not RE_LIXO_FINAL.match(_norm(l.texto))]
    pars_pre = [t for t, _ in paragrafos(pre, tabelas_md)]
    pars = [t for t, _ in paragrafos(corpo, tabelas_md)]
    base, enun = dividir_base_enunciado(pars, discursiva=q.tipo == "discursiva")
    if pars_pre:
        base = "\n\n".join(pars_pre + ([base] if base else []))
    q.texto_base, q.enunciado = base.strip(), enun.strip()
    q.linhas_enunciado = corpo
