"""Coletor do acervo do ENADE (RF01).

Percorre o portal do INEP e monta um manifesto com tudo o que existe
publicado: provas, gabaritos, padrões de resposta e diretrizes de prova
(portarias), de todas as edições (2004 em diante) e todos os cursos.

Fontes:
  * Provas e gabaritos: a página índice tem uma aba por edição; o endereço de
    cada aba está no atributo ``data-url``. Dentro da aba, cada curso é um
    ``<p class="callout">`` seguido de uma lista de links.
  * Diretrizes: a página de legislação do ENADE tem a mesma estrutura de abas
    por ano. As portarias antigas são PDFs; as recentes são páginas do Diário
    Oficial (in.gov.br), salvas como HTML.

O download é retomável: arquivo já presente com o mesmo tamanho é pulado.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

import requests

from ..schema import slugificar

log = logging.getLogger("enade.coleta")

URL_PROVAS = (
    "https://www.gov.br/inep/pt-br/areas-de-atuacao/avaliacao-e-exames-educacionais/"
    "enade/provas-e-gabaritos"
)
URL_LEGISLACAO = "https://www.gov.br/inep/pt-br/centrais-de-conteudo/legislacao/enade"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)
SIGLA_TIPO = {"prova": "PV", "gabarito": "GB", "padrao_resposta": "PR", "diretriz": "DZ"}
# versões de acessibilidade têm o mesmo conteúdo da prova regular
VARIANTES_ACESSIVEIS = {"ampliada", "superampliada", "ledor"}


# --------------------------------------------------------------------------- #
# modelo
# --------------------------------------------------------------------------- #
@dataclass
class Documento:
    ano: int
    curso: str
    curso_slug: str
    grau: str | None
    tipo_doc: str  # prova | gabarito | padrao_resposta | diretriz
    url: str
    arquivo: str
    variante: str = ""  # "1".."5" (cadernos de 2025), "ampliada", "ledor", "mapa_prova"...
    rotulo_link: str = ""
    sha256: str | None = None
    bytes: int | None = None
    baixado_em: str | None = None
    erro: str | None = None

    @property
    def chave(self) -> tuple:
        return (self.ano, self.tipo_doc, self.curso_slug, self.variante)


# --------------------------------------------------------------------------- #
# normalização de nomes de curso
# --------------------------------------------------------------------------- #
_MINUSCULAS = {"de", "da", "do", "das", "dos", "e", "em", "a", "o"}
_CORRECOES = {
    "bibloteconomia": "Biblioteconomia",
    "sistema de informacao": "Sistemas de Informação",
    "engenharia da computacao": "Engenharia de Computação",
    "tecnologia em estetica e cosmetica": "Tecnologia em Estética e Cosmética",
    "tecnologia em analise e desenvolvimento de sistemas": "Tecnologia em Análise e Desenvolvimento de Sistemas",
    "tecnologia em gestao e tecnologia da informacao": "Tecnologia em Gestão da Tecnologia da Informação",
    "tecnologia em gestao de qualidade": "Tecnologia em Gestão da Qualidade",
    "tecnologia em recursos humanos": "Tecnologia em Gestão de Recursos Humanos",
    "biologia": "Ciências Biológicas",
    "letras ingles": "Letras - Inglês",
    "letras portugues": "Letras - Português",
    "letras portugues espanhol": "Letras - Português e Espanhol",
    "letras portugues e espanhol": "Letras - Português e Espanhol",
    "letras portugues ingles": "Letras - Português e Inglês",
    "letras portugues e ingles": "Letras - Português e Inglês",
    "formacao geral irregulares de anos anteriores": "Formação Geral",
}


def _capitalizar(nome: str) -> str:
    partes = []
    for i, p in enumerate(nome.split()):
        if p.lower() in _MINUSCULAS and i > 0:
            partes.append(p.lower())
        elif re.fullmatch(r"[IVX]+", p):  # Grupo VII
            partes.append(p)
        elif p in {"-", "–"}:
            partes.append("-")
        else:
            partes.append(p[:1].upper() + p[1:].lower())
    return " ".join(partes)


def normalizar_curso(nome_bruto: str) -> tuple[str, str | None]:
    """'Ciência da computação (licenciatura)' -> ('Ciência da Computação', 'licenciatura')."""
    nome = re.sub(r"\s+", " ", unescape(nome_bruto)).strip(" :-–")
    grau: str | None = None
    m = re.search(r"[\(\-–]?\s*\b(bacharelado|licenciatura)\b\s*\)?\s*$", nome, re.I)
    if m:
        grau = m.group(1).lower()
        nome = nome[: m.start()].strip(" -–(")
    m = re.match(r"(?:CST|Curso (?:Superior )?de Tecnologia em|Tecnologia em)\s+(.+)", nome, re.I)
    if m:
        grau = "tecnologia"
        nome = "Tecnologia em " + m.group(1)
    nome = _capitalizar(nome.replace("–", "-"))
    chave = slugificar(nome).replace("-", " ")
    nome = _CORRECOES.get(chave, nome)
    return nome, grau


def slug_curso(curso: str, grau: str | None) -> str:
    s = slugificar(curso)
    if grau in ("bacharelado", "licenciatura"):
        s += f"-{grau}"
    return s


# --------------------------------------------------------------------------- #
# parsing das páginas
# --------------------------------------------------------------------------- #
class _ParserAba(HTMLParser):
    """Lê o corpo de uma aba em ordem de documento: títulos e links."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.eventos: list[tuple[str, str, str]] = []  # (tipo, texto, href)
        self._pilha: list[dict] = []
        self._dentro = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("id") == "content-core":
            self._dentro = True
        if not self._dentro:
            return
        classes = a.get("class") or ""
        if tag == "a" and a.get("href"):
            self._pilha.append({"tipo": "link", "href": a["href"], "txt": []})
        elif tag in ("h1", "h2", "h3", "h4", "h5") or (tag == "p" and "callout" in classes):
            self._pilha.append({"tipo": "titulo", "href": "", "txt": [], "tag": tag})
        elif tag in ("strong", "b") and not self._pilha:
            self._pilha.append({"tipo": "negrito", "href": "", "txt": [], "tag": tag})

    def handle_endtag(self, tag):
        if not self._pilha:
            return
        topo = self._pilha[-1]
        fecha = (
            (topo["tipo"] == "link" and tag == "a")
            or (topo["tipo"] in ("titulo", "negrito") and tag == topo.get("tag"))
        )
        if fecha:
            self._pilha.pop()
            texto = re.sub(r"\s+", " ", "".join(topo["txt"])).strip()
            self.eventos.append((topo["tipo"], texto, topo["href"]))
            # texto de um link dentro de um título também compõe o título
            if self._pilha:
                self._pilha[-1]["txt"].append(" " + texto + " ")

    def handle_data(self, data):
        if self._pilha:
            self._pilha[-1]["txt"].append(data)


def _eventos(html: str) -> list[tuple[str, str, str]]:
    p = _ParserAba()
    p.feed(html)
    # junta âncoras consecutivas com o mesmo href ("P" + "adrão de resposta")
    saida: list[tuple[str, str, str]] = []
    for tipo, texto, href in p.eventos:
        if tipo == "link" and saida and saida[-1][0] == "link" and saida[-1][2] == href:
            saida[-1] = ("link", (saida[-1][1] + texto).strip(), href)
        else:
            saida.append((tipo, texto, href))
    return saida


def classificar_link(rotulo: str) -> tuple[str, str] | None:
    """Rótulo do link -> (tipo_doc, variante). None = não é documento do acervo."""
    r = slugificar(rotulo).replace("-", " ")
    if not r:
        return None
    m = re.match(r"(prova|gabarito)s?\b\s*(.*)", r)
    if m:
        tipo, resto = m.group(1), m.group(2).strip()
        if "super" in resto:
            return tipo, "superampliada"
        if "ampliada" in resto:
            return tipo, "ampliada"
        if "ledor" in resto:
            return tipo, "ledor"
        if re.fullmatch(r"\d", resto):
            return tipo, resto
        return tipo, resto.replace(" ", "_")
    if "padrao de resposta" in r or "padroes de resposta" in r:
        return "padrao_resposta", ""
    if "questao discursiva" in r or "questoes discursivas" in r:
        # 2025: caderno só com as discursivas e o padrão de resposta
        return "padrao_resposta", "discursiva"
    if "mapa de prova" in r:
        return "diretriz", "mapa_prova"
    return None


def _eh_arquivo(url: str) -> bool:
    return urlsplit(url).path.lower().endswith(".pdf")


def extrair_documentos_provas(html: str, ano: int, base: str) -> list[Documento]:
    docs: dict[tuple, Documento] = {}
    curso_bruto: str | None = None
    for tipo, texto, href in _eventos(html):
        if tipo == "titulo" and texto and not re.search(r"atualizado em", texto, re.I):
            curso_bruto = texto
            continue
        if tipo != "link" or curso_bruto is None:
            continue
        url = urljoin(base, href.strip())
        colado = re.match(r"(https?://.+?\.pdf)(?=https?://)", url, re.I)  # dois endereços no mesmo href
        if colado:
            url = colado.group(1)
        if not _eh_arquivo(url):
            continue
        cl = classificar_link(texto)
        if cl is None:
            continue
        tipo_doc, variante = cl
        curso, grau = normalizar_curso(curso_bruto)
        slug = slug_curso(curso, grau)
        sufixo = f"_{variante}" if variante else ""
        arquivo = f"{ano}_{SIGLA_TIPO[tipo_doc]}_{slug.replace('-', '_')}{sufixo}.pdf"
        d = Documento(ano, curso, slug, grau, tipo_doc, url, arquivo, variante, texto)
        # 2009 lista "Tecnologia em Gestão de Turismo" duas vezes: fica o primeiro
        docs.setdefault(d.chave, d)
    return list(docs.values())


_RE_DIRETRIZ = re.compile(
    r"diretriz|matriz de refer|componentes? espec[ií]ficos?|forma[cç][aã]o geral", re.I
)


def extrair_documentos_diretrizes(html: str, ano: int, base: str) -> list[Documento]:
    """Portarias de diretrizes de prova na aba de legislação de um ano."""
    docs: dict[str, Documento] = {}
    secao = ""
    for tipo, texto, href in _eventos(html):
        if tipo in ("titulo", "negrito"):
            if texto:
                secao = texto
            continue
        url = urljoin(base, href.strip())
        sp = urlsplit(url)
        if sp.scheme not in ("http", "https") or not sp.netloc:
            continue
        em_secao = bool(re.search(r"diretriz|forma[cç][aã]o geral", secao, re.I))
        no_rotulo = bool(
            re.search(r"diretrizes de prova|matriz de refer|portarias? d[ae]s? diretrizes", texto, re.I)
        )
        if not (em_secao or no_rotulo):
            continue
        if re.search(r"retifica|edital|dispensa|justificativa", texto, re.I):
            continue
        eh_pdf = _eh_arquivo(url)
        eh_dou = "in.gov.br" in sp.netloc
        if not (eh_pdf or eh_dou):
            continue
        # "Sistemas de informação | Portaria nº 387, ..." -> curso antes da barra
        nome = texto.split("|")[0].strip() if "|" in texto else texto
        nome = re.split(r"\s*[-–:]?\s*Portarias?\b", nome, flags=re.I)[0].strip(" -–:") or nome
        if re.match(r"portarias? ", nome, re.I) and re.search(r"forma[cç][aã]o geral", secao + texto, re.I):
            nome = "Formação Geral"
        grau_secao = None
        if re.search(r"licenciatura", secao, re.I) and not re.search(r"bacharel", secao, re.I):
            grau_secao = "licenciatura"
        elif re.search(r"bacharel", secao, re.I) and not re.search(r"licenciatura", secao, re.I):
            grau_secao = "bacharelado"
        elif re.search(r"tecn[oó]log", secao, re.I):
            grau_secao = "tecnologia"
        curso, grau = normalizar_curso(nome[:90])
        grau = grau or grau_secao
        slug = slug_curso(curso, grau) or "geral"
        ext = "pdf" if eh_pdf else "html"
        base_nome = f"{ano}_DZ_{slug.replace('-', '_')}"[:110]
        arquivo = f"{base_nome}.{ext}"
        n = 2
        while arquivo in docs and docs[arquivo].url != url:
            arquivo = f"{base_nome}_{n}.{ext}"
            n += 1
        docs.setdefault(arquivo, Documento(ano, curso, slug, grau, "diretriz", url, arquivo, "portaria", texto[:200]))
    return list(docs.values())


# --------------------------------------------------------------------------- #
# rede
# --------------------------------------------------------------------------- #
_local = threading.local()


def _sessao() -> requests.Session:
    if not hasattr(_local, "s"):
        s = requests.Session()
        s.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "pt-BR,pt;q=0.9"})
        _local.s = s
    return _local.s


def _get(url: str, tentativas: int = 5, stream: bool = False, timeout: int = 90) -> requests.Response:
    ultimo: Exception | None = None
    for i in range(tentativas):
        try:
            r = _sessao().get(url, timeout=timeout, stream=stream, allow_redirects=True)
            if r.status_code == 404:
                r.raise_for_status()
            if r.status_code >= 500 or r.status_code == 429:
                raise requests.HTTPError(f"HTTP {r.status_code}")
            r.raise_for_status()
            return r
        except requests.exceptions.SSLError as e:
            # download.inep.gov.br serve a cadeia de certificados incompleta; o mesmo
            # arquivo está disponível por HTTP (é assim que as páginas antigas o referenciam)
            ultimo = e
            if url.startswith("https://"):
                url = "http://" + url[len("https://"):]
                continue
            break
        except requests.HTTPError as e:
            ultimo = e
            if e.response is not None and e.response.status_code in (403, 404, 410):
                break
        except requests.RequestException as e:
            ultimo = e
        time.sleep(min(2 ** i, 30))
    raise RuntimeError(f"falha ao obter {url}: {ultimo}")


def listar_abas(url_indice: str) -> dict[int, str]:
    html = _get(url_indice).text
    abas: dict[int, str] = {}
    for u in re.findall(r'data-url="([^"]+)"', html):
        m = re.search(r"/(\d{4})/?$", u)
        if m:
            abas[int(m.group(1))] = u
    return abas


def _sha256(caminho: Path) -> str:
    h = hashlib.sha256()
    with caminho.open("rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def baixar(doc: Documento, raiz: Path, anterior: Documento | None = None) -> Documento:
    """Baixa um documento com retomada. Nunca lança: o erro fica em ``doc.erro``."""
    destino = raiz / "raw" / str(doc.ano) / doc.arquivo
    destino.parent.mkdir(parents=True, exist_ok=True)
    try:
        if destino.exists() and destino.stat().st_size > 0:
            tam = destino.stat().st_size
            if anterior and anterior.url == doc.url and anterior.bytes == tam and anterior.sha256:
                doc.sha256, doc.bytes, doc.baixado_em = anterior.sha256, tam, anterior.baixado_em
                return doc
            remoto = None
            try:
                cab = _sessao().head(doc.url, timeout=30, allow_redirects=True)
                remoto = int(cab.headers.get("content-length") or 0) or None
            except requests.RequestException:
                pass
            if remoto is None or remoto == tam or doc.arquivo.endswith(".html"):
                doc.sha256, doc.bytes = _sha256(destino), tam
                doc.baixado_em = (anterior.baixado_em if anterior else None) or _agora()
                return doc
        r = _get(doc.url, stream=True)
        tmp = destino.with_suffix(destino.suffix + ".part")
        with tmp.open("wb") as f:
            for bloco in r.iter_content(1 << 16):
                f.write(bloco)
        if doc.arquivo.endswith(".pdf"):
            with tmp.open("rb") as f:
                if b"%PDF" not in f.read(1024):
                    tmp.unlink(missing_ok=True)
                    raise RuntimeError("resposta não é um PDF")
        tmp.replace(destino)
        doc.sha256, doc.bytes, doc.baixado_em, doc.erro = _sha256(destino), destino.stat().st_size, _agora(), None
    except Exception as e:  # noqa: BLE001 - falha de um arquivo não derruba o lote
        doc.erro = str(e)[:300]
        log.warning("erro em %s: %s", doc.arquivo, doc.erro)
    return doc


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --------------------------------------------------------------------------- #
# manifesto
# --------------------------------------------------------------------------- #
def ler_manifesto(raiz: Path) -> list[Documento]:
    caminho = raiz / "manifesto.jsonl"
    if not caminho.exists():
        return []
    campos = Documento.__dataclass_fields__.keys()
    docs = []
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        if linha.strip():
            d = json.loads(linha)
            docs.append(Documento(**{k: v for k, v in d.items() if k in campos}))
    return docs


def gravar_manifesto(raiz: Path, docs: list[Documento]) -> None:
    raiz.mkdir(parents=True, exist_ok=True)
    docs = sorted(docs, key=lambda d: (d.ano, d.curso_slug, d.tipo_doc, d.variante, d.arquivo))
    tmp = raiz / "manifesto.jsonl.tmp"
    with tmp.open("w", encoding="utf-8") as f:
        for d in docs:
            f.write(json.dumps(asdict(d), ensure_ascii=False) + "\n")
    tmp.replace(raiz / "manifesto.jsonl")


@dataclass
class Resumo:
    listados: int = 0
    baixados: int = 0
    pulados_variante: int = 0
    erros: int = 0
    bytes: int = 0
    segundos: float = 0.0
    por_ano: dict = field(default_factory=dict)


def coletar(
    raiz: Path,
    anos: list[int] | None = None,
    cursos: str | None = None,
    so_manifesto: bool = False,
    diretrizes: bool = True,
    variantes_acessiveis: bool = False,
    workers: int = 4,
) -> Resumo:
    t0 = time.time()
    filtro = re.compile(cursos, re.I) if cursos else None
    achados: list[Documento] = []

    abas = listar_abas(URL_PROVAS)
    for ano in sorted(abas):
        if anos and ano not in anos:
            continue
        try:
            html = _get(abas[ano]).text
            docs = extrair_documentos_provas(html, ano, abas[ano])
            log.info("%d: %d documentos de prova listados", ano, len(docs))
            achados += docs
        except Exception as e:  # noqa: BLE001
            log.error("aba %d falhou: %s", ano, e)

    if diretrizes:
        try:
            abas_leg = listar_abas(URL_LEGISLACAO)
        except Exception as e:  # noqa: BLE001
            log.error("página de legislação falhou: %s", e)
            abas_leg = {}
        for ano in sorted(abas_leg):
            if anos and ano not in anos:
                continue
            try:
                html = _get(abas_leg[ano]).text
                docs = extrair_documentos_diretrizes(html, ano, abas_leg[ano])
                log.info("%d: %d diretrizes listadas", ano, len(docs))
                achados += docs
            except Exception as e:  # noqa: BLE001
                log.error("legislação %d falhou: %s", ano, e)

    if filtro:
        achados = [d for d in achados if filtro.search(d.curso) or filtro.search(d.curso_slug)]

    # preserva o que já estava no manifesto (execuções parciais com --anos/--cursos)
    antigos = {d.arquivo: d for d in ler_manifesto(raiz)}
    resumo = Resumo(listados=len(achados))

    if not so_manifesto:
        fila = []
        for d in achados:
            if d.variante in VARIANTES_ACESSIVEIS and not variantes_acessiveis:
                resumo.pulados_variante += 1
                continue
            fila.append(d)
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futuros = [ex.submit(baixar, d, raiz, antigos.get(d.arquivo)) for d in fila]
            for i, fut in enumerate(as_completed(futuros), 1):
                d = fut.result()
                if d.erro:
                    resumo.erros += 1
                elif d.bytes:
                    resumo.baixados += 1
                    resumo.bytes += d.bytes
                if i % 100 == 0:
                    log.info("progresso: %d/%d", i, len(fila))
    else:
        for d in achados:
            a = antigos.get(d.arquivo)
            if a and a.url == d.url:
                d.sha256, d.bytes, d.baixado_em = a.sha256, a.bytes, a.baixado_em

    novos = {d.arquivo: d for d in achados}
    for arq, d in antigos.items():
        novos.setdefault(arq, d)
    gravar_manifesto(raiz, list(novos.values()))

    for d in novos.values():
        a = resumo.por_ano.setdefault(d.ano, {})
        a[d.tipo_doc] = a.get(d.tipo_doc, 0) + 1
    resumo.segundos = round(time.time() - t0, 1)
    return resumo
