"""Recuperação de texto de fontes sem tabela ToUnicode.

Várias provas (principalmente 2013–2016) foram exportadas com a fonte Calibri
embutida em codificação Identity-H **sem** o mapa ToUnicode. Nesses PDFs o
texto extraído é a sequência de índices de glifo (GID) interpretada como
Unicode: "Considere" vira "\\x12ŽŶƐŝĚĞƌĞ".

A ordem dos glifos de uma fonte é fixa, então o mesmo GID significa a mesma
letra em qualquer PDF que use aquela fonte. A tabela GID -> caractere é
aprendida com os PDFs do próprio acervo que trazem o ToUnicode correto
(``python -m enade.extracao.gid <dir de PDFs>`` gera ``dados/gid_fontes.json``)
e aplicada aos trechos embaralhados.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

_ARQ = Path(__file__).parent / "dados" / "gid_fontes.json"


def _estranho(ch: str) -> bool:
    """Caractere que português legítimo não usa (controle, Latim Estendido, copta)."""
    o = ord(ch)
    return (o < 0x20 and ch not in "\t\n\r") or 0x0100 <= o <= 0x02FF or 0x0309 <= o <= 0x0390 or 0x03E2 <= o <= 0x03FF


def chave_origem(origem) -> tuple[int, int]:
    return (round(origem[0] * 2), round(origem[1] * 2))


def origens_embaralhadas(doc, page) -> dict | None:
    """Posição -> índice de glifo dos caracteres sem Unicode conhecido.

    Para fontes Identity-H sem ToUnicode o MuPDF informa U+FFFD como caractere,
    mas o rastreio de texto (``get_texttrace``) ainda traz o índice do glifo.
    Só custa processamento nas páginas que realmente têm uma fonte assim.
    """
    suspeita = False
    for f in doc.get_page_fonts(page.number, full=True):
        if "Identity" in (f[5] or "") and doc.xref_get_key(f[0], "ToUnicode")[0] != "xref":
            suspeita = True
            break
    if not suspeita:
        return None
    ruins: dict = {}
    for sp in page.get_texttrace():
        for c in sp["chars"]:
            if c[0] == 0xFFFD:
                ruins[chave_origem(c[2])] = c[1]
    return ruins or None


def _base_familia(fonte: str) -> str:
    f = fonte.split("+")[-1].lower()
    f = re.sub(r"[,\-_ ]?(bold|italic|oblique|regular|light|bd|it|bi|mt|ps)+", "", f)
    return re.sub(r"[^a-z0-9]", "", f)


def _estilo(fonte: str) -> str:
    f = fonte.lower()
    return ("b" if "bold" in f else "") + ("i" if ("italic" in f or "oblique" in f) else "")


@lru_cache(maxsize=1)
def _tabelas() -> dict[str, dict[int, str]]:
    if not _ARQ.exists():
        return {}
    bruto = json.loads(_ARQ.read_text(encoding="utf-8"))
    return {fam: {int(k): v for k, v in t.items()} for fam, t in bruto.items()}


@lru_cache(maxsize=256)
def tabela_da_fonte(fonte: str) -> dict[int, str]:
    tabs = _tabelas()
    base = _base_familia(fonte)
    tab: dict[int, str] = {}
    for c in (f"{base}|", f"{base}|{_estilo(fonte)}"):  # o estilo exato tem prioridade
        tab = {**tab, **tabs.get(c, {})}
    if not tab:
        # família desconhecida: a ordem de glifos do Calibri é a mais comum no acervo
        tab = tabs.get("calibri|", {})
    return tab


def decodificar_gid(gid: int, fonte: str) -> str:
    return tabela_da_fonte(fonte).get(gid, "")


# --------------------------------------------------------------------------- #
# construção da tabela a partir do acervo
# --------------------------------------------------------------------------- #
def _ler_cmap(dados: bytes) -> dict[int, str]:
    m: dict[int, str] = {}
    txt = dados.decode("latin-1")

    def u(h: str) -> str | None:
        try:
            return bytes.fromhex(h).decode("utf-16-be")
        except Exception:  # noqa: BLE001
            return None

    for blk in re.findall(r"beginbfchar(.*?)endbfchar", txt, re.S):
        for a, b in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", blk):
            v = u(b)
            if v:
                m[int(a, 16)] = v
    for blk in re.findall(r"beginbfrange(.*?)endbfrange", txt, re.S):
        sem_listas = re.sub(r"\[.*?\]", "", blk, flags=re.S)
        for a, b, c in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", sem_listas):
            ia, ib, base = int(a, 16), int(b, 16), u(c)
            if not base or ib - ia > 512:
                continue
            for k in range(ia, ib + 1):
                m[k] = base[:-1] + chr(ord(base[-1]) + k - ia)
        for a, _b, arr in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*\[(.*?)\]", blk, re.S):
            ia = int(a, 16)
            for k, h in enumerate(re.findall(r"<([0-9A-Fa-f]+)>", arr)):
                v = u(h)
                if v:
                    m[ia + k] = v
    return m


def construir(dir_pdfs: Path, limite: int | None = None) -> dict[str, dict[str, str]]:
    import pymupdf

    votos: dict[str, dict[int, Counter]] = defaultdict(lambda: defaultdict(Counter))
    arquivos = sorted(dir_pdfs.rglob("*.pdf"))
    if limite:
        arquivos = arquivos[:limite]
    for arq in arquivos:
        try:
            doc = pymupdf.open(arq)
            vistos = set()
            for pno in range(len(doc)):
                for f in doc.get_page_fonts(pno, full=True):
                    xref, _ext, tipo, basefont, _nome, enc = f[:6]
                    if xref in vistos or "Identity" not in (enc or ""):
                        continue
                    vistos.add(xref)
                    tu = doc.xref_get_key(xref, "ToUnicode")
                    if tu[0] != "xref":
                        continue
                    cmap = _ler_cmap(doc.xref_stream(int(tu[1].split()[0])))
                    chave = f"{_base_familia(basefont)}|{_estilo(basefont)}"
                    for gid, ch in cmap.items():
                        if len(ch) <= 3 and ch.isprintable():
                            votos[chave][gid][ch] += 1
            doc.close()
        except Exception as e:  # noqa: BLE001
            print(f"ignorado {arq.name}: {e}", file=sys.stderr)
    tabela: dict[str, dict[str, str]] = {}
    for chave, gids in votos.items():
        t = {}
        for gid, c in gids.items():
            (ch, n), total = c.most_common(1)[0], sum(c.values())
            if n / total >= 0.8:  # só entra o que é consistente entre PDFs
                t[str(gid)] = ch
        if len(t) >= 40:
            tabela[chave] = t
    return tabela


if __name__ == "__main__":
    raiz = Path(sys.argv[1])
    tab = construir(raiz)
    _ARQ.parent.mkdir(exist_ok=True)
    _ARQ.write_text(json.dumps(tab, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    for k in sorted(tab):
        print(f"{k:40s} {len(tab[k])} glifos")
