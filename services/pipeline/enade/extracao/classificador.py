"""Objetos de conhecimento e competências de cada questão (RF05).

Três fontes, da mais confiável para a menos:

1. **Mapa de prova (2025)** — tabela oficial do INEP com competência e objetos
   de conhecimento de cada item. É usada tal como publicada.
2. **Portarias de diretrizes** — listam os conteúdos/objetos de conhecimento
   do componente específico de cada área. A questão recebe os itens cujo
   vocabulário mais aparece no seu texto (similaridade lexical com limiar).
3. **Taxonomia própria** (``taxonomia.py``) — temas da Formação Geral, objetos
   de Computação e competências transversais, por palavras-chave.

Sem evidência suficiente a lista fica vazia: é preferível a um rótulo errado.
"""
from __future__ import annotations

import html
import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

import pymupdf

from ..schema import slugificar
from . import taxonomia as tx
from .texto import sem_acento, texto_simples

_STOP = set(
    "a o e de da do das dos em no na nos nas um uma uns umas para por com sem sob sobre entre que se ao aos as os "
    "como mais menos ou e seu sua seus suas seja sao ser foi nao sim este esta esse essa isto isso aquele aquela "
    "area areas basico basica basicos basicas geral gerais nocoes fundamentos conceitos principios introducao "
    "aplicacoes aplicacao tecnicas tecnica metodos metodo estudo estudos processos processo sistemas sistema "
    "analise teoria teorias tipos uso".split()
)


def _norm(texto: str) -> str:
    return re.sub(r"\s+", " ", sem_acento(texto).lower())


@lru_cache(maxsize=4096)
def _re_termo(termo: str) -> re.Pattern:
    if termo.endswith("*"):
        return re.compile(r"\b" + re.escape(termo[:-1]) + r"\w*")
    return re.compile(r"\b" + re.escape(termo) + r"\b")


def _pontuar(taxonomia: dict[str, list[str]], texto_norm: str) -> list[tuple[int, str]]:
    saida = []
    for rotulo, termos in taxonomia.items():
        n = sum(1 for t in termos if _re_termo(t).search(texto_norm))
        if n:
            saida.append((n, rotulo))
    return sorted(saida, key=lambda x: (-x[0], x[1]))


def temas_fg(texto: str, maximo: int = 2) -> list[str]:
    pts = _pontuar(tx.TEMAS_FG, _norm(texto))
    fortes = [r for n, r in pts if n >= 2][:maximo]
    return fortes or [r for _n, r in pts[:1]]


def objetos_computacao(texto: str, maximo: int = 2) -> list[str]:
    return [r for n, r in _pontuar(tx.OBJETOS_COMPUTACAO, _norm(texto)) if n >= 2][:maximo]


def competencias(
    enunciado: str, texto_base: str, alternativas: str, discursiva: bool, componente: str,
    tem_imagem: bool, tem_tabela: bool, tem_formula: bool,
) -> list[str]:
    en = _norm(enunciado)
    tudo = _norm(f"{texto_base} {enunciado}")
    saida: list[str] = []
    if discursiva:
        saida.append(tx.COMPETENCIA_DISCURSIVA)

    def bate(rotulo: str, onde: str) -> bool:
        return any(_re_termo(t).search(onde) for t in tx.COMPETENCIAS[rotulo])

    if (tem_imagem or tem_tabela) and bate("Análise de gráficos, tabelas e imagens", tudo):
        saida.append("Análise de gráficos, tabelas e imagens")
    numeros_nas_alternativas = len(re.findall(r"\d", alternativas)) >= 5
    if bate("Raciocínio lógico e quantitativo", en) and (tem_formula or numeros_nas_alternativas):
        saida.append("Raciocínio lógico e quantitativo")
    if bate("Análise crítica e argumentação", en):
        saida.append("Análise crítica e argumentação")
    if bate("Resolução de problemas e tomada de decisão", en):
        saida.append("Resolução de problemas e tomada de decisão")
    if bate("Leitura e interpretação de textos", en) or (componente == "FG" and len(texto_base) > 400 and not saida):
        saida.append("Leitura e interpretação de textos")
    if bate("Ética e responsabilidade social", tudo) and componente == "FG":
        saida.append("Ética e responsabilidade social")
    if not saida or (saida == [tx.COMPETENCIA_DISCURSIVA] and componente == "CE"):
        saida.append(tx.COMPETENCIA_TECNICA if componente == "CE" else "Leitura e interpretação de textos")
    return list(dict.fromkeys(saida))[:3]


# --------------------------------------------------------------------------- #
# mapa de prova (2025)
# --------------------------------------------------------------------------- #
_RE_CODIGO = re.compile(r"(?:\b[A-Z]{2,8}\s)?\b(?:OC|C|H)\s?\d{1,3}\s*[.:\-]\s*")


def _limpar_codigo(celula: str) -> str:
    """'FG_OC04. Meio ambiente, ...' -> 'Meio ambiente, ...'.

    A extração da célula às vezes traz letras soltas do texto que transborda da
    célula vizinha, antes do código ou no fim; elas são descartadas.
    """
    t = re.sub(r"\s+", " ", (celula or "").replace("_", " ")).strip()
    m = _RE_CODIGO.search(t)
    if m:
        t = t[m.end():]
    t = re.sub(r"(?:\s+[a-zà-ú])+$", "", t)  # "... profissionais ou l i"
    return t.strip(" .;")


def _rotulo_competencia(celula: str) -> str:
    t = _limpar_codigo(celula).split(":")[0]
    t = re.sub(r"(?i)^compet[êe]ncia\s+(em|de|para)\s+", "", t).strip()
    return (t[:1].upper() + t[1:])[:110]


_RE_CEL_COMP = re.compile(r"(?<![A-Z])C\s?\d{1,3}\s*\.")
_RE_CEL_OBJ = re.compile(r"\bOC\s?\d{1,3}\s*\.")


def ler_mapa_prova(caminho) -> dict[int, dict]:
    """{nº do item no caderno 1: {"competencias": [...], "objetos": [...], "gabarito": "C"}}.

    As colunas são reconhecidas pelo conteúdo (código C01., OC04.), não pela
    posição: o número de colunas vazias varia de um mapa para outro.
    """
    doc = pymupdf.open(caminho)
    mapa: dict[int, dict] = {}
    try:
        for page in doc:
            try:
                tabelas = page.find_tables().tables
            except Exception:  # noqa: BLE001
                continue
            for tab in tabelas:
                for linha in tab.extract():
                    cels = [re.sub(r"\s+", " ", (c or "").replace("_", " ")).strip() for c in linha]
                    numero = next((c for c in cels if re.fullmatch(r"\d{1,2}", c)), None)
                    if numero is None:
                        continue
                    n = int(numero)
                    if n in mapa:
                        return mapa  # a numeração recomeçou: cadernos 2 a 5 (mesmos itens, outra ordem)
                    gabarito = next((c.upper() for c in cels if re.fullmatch(r"[A-Ea-e]|(?i:anulad[ao])", c)), "")
                    comps = [_rotulo_competencia(c) for c in cels if _RE_CEL_COMP.search(c) and not _RE_CEL_OBJ.search(c)]
                    objetos = [_limpar_codigo(c) for c in cels if _RE_CEL_OBJ.search(c)]
                    mapa[n] = {
                        "gabarito": gabarito,
                        "competencias": [c for c in comps if c][:1],
                        "objetos": [o[:1].upper() + o[1:110] for o in objetos if len(o) > 3][:2],
                    }
    finally:
        doc.close()
    return mapa


# --------------------------------------------------------------------------- #
# portarias de diretrizes
# --------------------------------------------------------------------------- #
_RE_PORTARIA = re.compile(r"PORTARIA\s+(?:INEP\s+)?N\s*[ºo°.]", re.I)
_RE_AREA = re.compile(
    r"(?:componentes?\s+espec[ií]ficos?\s+d[ae]s?\s+[áa]reas?|na\s+[áa]rea|d[ae]\s+[áa]rea)\s+de\s+"
    r"(.{3,90}?)(?=,|\s+modalidade|\s+-\s|\s+no\s+[âa]mbito|\s+do\s+Enade|\s+do\s+Exame|\.|;|\s+ter[áa]|"
    r"\s+tomar[áa]|\s+avaliar[áa]|\s+ser[áa]|\s+do\s+ENADE)",
    re.I,
)
_RE_INICIO_OBJETOS = re.compile(
    r"(?:tomar[áa]\s+como\s+referencial\s+(?:os\s+)?(?:seguintes\s+)?(?:conte[úu]dos|objetos)|"
    r"(?:seguintes\s+)?(?:conte[úu]dos\s+(?:curriculares|que\s+contemplam)|objetos\s+de\s+conhecimento))[^:]{0,220}:",
    re.I,
)
_RE_ITEM = re.compile(r"(?:^|\s)(?:[IVXL]{1,7}|[a-z]|\d{1,2})\s*[-–—\)\.]\s+(?=[A-ZÁÉÍÓÚÂÊÔÃÕÇa-z])")


def _texto_do_arquivo(caminho: Path) -> str:
    if caminho.suffix.lower() == ".html":
        bruto = caminho.read_text(encoding="utf-8", errors="ignore")
        i = bruto.find("texto-dou")
        if i > 0:
            bruto = bruto[i : i + 200_000]
            fim = bruto.find("assina")
            bruto = bruto[: fim if fim > 2000 else len(bruto)]
        t = re.sub(r"<(script|style)\b.*?</\1>", " ", bruto, flags=re.S | re.I)
        t = re.sub(r"<[^>]+>", "\n", t)
        return re.sub(r"[ \t]+", " ", html.unescape(t))
    doc = pymupdf.open(caminho)
    try:
        return "\n".join(t for _p, t in texto_simples(doc))
    finally:
        doc.close()


def _rotular(item: str) -> str | None:
    t = re.sub(r"\s+", " ", item).strip(" ;.,:-–")
    t = re.split(r";|\.\s", t)[0].strip()
    if len(t) < 4 or len(t.split()) > 22:
        return None
    if len(t) > 90:
        t = t[:90].rsplit(" ", 1)[0] + "…"
    return t[:1].upper() + t[1:]


def extrair_objetos_da_portaria(texto: str) -> list[str]:
    """Lista de conteúdos/objetos de conhecimento de uma portaria de diretrizes."""
    plano = re.sub(r"\s+", " ", texto)
    m = _RE_INICIO_OBJETOS.search(plano)
    if not m:
        return []
    resto = plano[m.end() : m.end() + 6000]
    fim = re.search(r"\bArt\.\s*\d+", resto)
    if fim:
        resto = resto[: fim.start()]
    partes = _RE_ITEM.split(" " + resto)
    itens = [r for r in (_rotular(p) for p in partes) if r]
    return list(dict.fromkeys(itens))[:60]


def objetos_do_arquivo(caminho: Path) -> dict[str, list[str]]:
    """{slug da área: [objetos de conhecimento]} de um arquivo de diretrizes.

    Um mesmo PDF pode trazer várias portarias (2014: uma por área, no mesmo arquivo).
    """
    try:
        texto = _texto_do_arquivo(caminho)
    except Exception:  # noqa: BLE001
        return {}
    saida: dict[str, list[str]] = {}
    cortes = [m.start() for m in _RE_PORTARIA.finditer(texto)] or [0]
    if cortes[0] > 200:
        cortes = [0] + cortes
    for a, b in zip(cortes, cortes[1:] + [len(texto)]):
        trecho = texto[a:b]
        if len(trecho) < 600:
            continue
        objetos = extrair_objetos_da_portaria(trecho)
        if len(objetos) < 3:
            continue
        m = _RE_AREA.search(re.sub(r"\s+", " ", trecho[:3000]))
        if not m:
            continue
        atual = saida.setdefault(slugificar(m.group(1)), [])
        atual += [o for o in objetos if o not in atual]
    return saida


class IndiceDiretrizes:
    """Objetos de conhecimento por (ano, área), lidos das portarias coletadas."""

    def __init__(self) -> None:
        self.por_ano: dict[int, dict[str, list[str]]] = {}

    def adicionar(self, ano: int, por_area: dict[str, list[str]]) -> None:
        for chave, objetos in por_area.items():
            atual = self.por_ano.setdefault(ano, {}).setdefault(chave, [])
            for o in objetos:
                if o not in atual:
                    atual.append(o)

    def objetos_do_curso(self, ano: int, curso: str, grau: str | None = None) -> list[str]:
        """Objetos da área que corresponde ao curso (melhor coincidência de nome no ano)."""
        areas = self.por_ano.get(ano) or {}
        if not areas:
            return []
        ignorar = {"de", "da", "do", "em", "e", "tecnologia"}
        base = {t for t in slugificar(curso).split("-") if t not in ignorar}
        melhor, melhor_s = None, 0.0
        for chave in areas:
            toks = {t for t in chave.split("-") if t not in ignorar}
            if not toks or not base:
                continue
            # há anos com uma portaria por grau ("...-licenciatura") e anos sem distinção
            for alvo in ([base | {grau}] if grau in ("bacharelado", "licenciatura") else []) + [base]:
                s = len(alvo & toks) / len(alvo | toks)
                if s > melhor_s:
                    melhor, melhor_s = chave, s
        return areas[melhor] if melhor and melhor_s >= 0.6 else []

    def como_dict(self) -> dict:
        return {str(a): v for a, v in self.por_ano.items()}

    @classmethod
    def de_dict(cls, d: dict) -> "IndiceDiretrizes":
        i = cls()
        i.por_ano = {int(a): v for a, v in d.items()}
        return i


def _radicais(texto: str) -> list[str]:
    """Radicais simples (sem acento, sem plural/sufixo) das palavras de conteúdo."""
    saida = []
    for p in re.findall(r"[a-z]{3,}", _norm(texto)):
        if p in _STOP:
            continue
        for suf in ("mente", "coes", "cao", "oes", "ais", "eis", "res", "es", "os", "as", "s", "a", "o"):
            if len(p) - len(suf) >= 4 and p.endswith(suf):
                p = p[: -len(suf)]
                break
        saida.append(p)
    return saida


def objetos_por_similaridade(texto_questao: str, objetos: list[str], maximo: int = 2) -> list[str]:
    """Itens da diretriz cujo vocabulário mais aparece na questão."""
    if not objetos:
        return []
    doc = Counter(_radicais(texto_questao))
    if not doc:
        return []
    radicais = [set(_radicais(o)) for o in objetos]
    df = Counter(r for rs in radicais for r in rs)
    n = len(objetos)
    pontos = []
    for rotulo, rs in zip(objetos, radicais):
        if not rs:
            continue
        peso_total = sum(math.log(1 + n / df[r]) for r in rs)
        achados = [r for r in rs if r in doc]
        peso = sum(math.log(1 + n / df[r]) for r in achados)
        cobertura = peso / peso_total
        minimo = 1 if len(rs) <= 2 else 2
        if len(achados) >= minimo and cobertura >= 0.5:
            pontos.append((cobertura * (1 + 0.1 * sum(min(doc[r], 3) for r in achados)), rotulo))
    return [r for _s, r in sorted(pontos, reverse=True)[:maximo]]
