"""Orquestra a extração: um PDF de prova -> lista de ``Questao`` validadas.

Para cada prova do manifesto:
  1. lê o texto em ordem de leitura e detecta tabelas e figuras por página;
  2. segmenta em questões (texto-base, enunciado, alternativas);
  3. cruza com o PDF de gabarito (letra correta, anuladas) e com o padrão de
     resposta das discursivas;
  4. recorta as figuras, converte tabelas/fórmulas e classifica a questão;
  5. valida cada questão no contrato (``schema.Questao``) e grava um JSONL.

A falha de um PDF fica registrada no relatório e não interrompe o lote.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import pymupdf
from pydantic import ValidationError

from ..schema import Alternativa, Midia, Origem, OrigemGabarito, Questao, hash_conteudo
from . import curadoria
from . import classificador as cl
from . import llm
from . import midia as md
from .areas import area_do_curso
from .gabarito import Gabarito, ler_gabarito, ler_padrao_resposta
from .segmentador import QuestaoBruta, montar, segmentar
from .texto import Linha, Pagina, _ocr_idioma, ler_documento, sem_acento

VERSAO_EXTRATOR = "1.0.0"
MAX_MIDIAS = 8
SEM_TEXTO = "[Enunciado não textual: consulte a imagem ou o PDF de origem]"
_RE_MATH = re.compile(r"[∑∫√≤≥≠±×÷∞∈∀∃∂∇≈≡⇒⇔αβγδθλμπσφω²³⁴ⁿ₀₁₂₃]")


def _sha256(caminho: Path) -> str:
    h = hashlib.sha256()
    with caminho.open("rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


# --------------------------------------------------------------------------- #
# figura -> questão
# --------------------------------------------------------------------------- #
def _donos(questoes: list[QuestaoBruta]) -> dict[int, tuple[int, str]]:
    """id(linha) -> (índice da questão, parte do texto onde a linha está)."""
    dono: dict[int, tuple[int, str]] = {}
    for i, q in enumerate(questoes):
        for l in q.linhas_pre:
            dono[id(l)] = (i, "texto-base")
        if q.titulo is not None:
            dono[id(q.titulo)] = (i, "enunciado")
        for l in q.linhas:
            dono.setdefault(id(l), (i, "enunciado"))
        for letra, bloco in q.linhas_alt.items():
            for l in bloco:
                dono[id(l)] = (i, f"alternativa {letra}")
    return dono


def _dono_da_figura(fig: md.Figura, pagina: Pagina, todas: list[Linha], dono: dict) -> tuple[int, str] | None:
    x0, y0, x1, y1 = fig.bbox
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    col = 0
    if pagina.calha is not None and (x1 - x0) < 0.55 * pagina.largura:
        col = 1 if cx < pagina.calha else 2

    def mesma_coluna(l: Linha) -> bool:
        return col == 0 or l.coluna in (0, col)

    linhas = [l for l in pagina.linhas if mesma_coluna(l)]
    acima = [l for l in linhas if (l.y0 + l.y1) / 2 <= cy]
    ref: Linha | None = None
    if acima:
        ref = max(acima, key=lambda l: l.ordem)
    else:
        abaixo = [l for l in linhas if (l.y0 + l.y1) / 2 > cy]
        if abaixo:
            primeira = min(abaixo, key=lambda l: l.ordem)
            # figura acima do título da questão pertence ao texto-base dela
            if id(primeira) in dono and primeira.ordem > 0:
                ant = todas[primeira.ordem - 1]
                ref = primeira if dono.get(id(ant)) is None else ant
                if dono.get(id(primeira), (None, ""))[1] == "texto-base":
                    ref = primeira
            elif primeira.ordem > 0:
                ref = todas[primeira.ordem - 1]
    if ref is None:
        return None
    k = ref.ordem
    for _ in range(25):  # recua até uma linha que pertença a alguma questão
        if id(todas[k]) in dono:
            return dono[id(todas[k])]
        k -= 1
        if k < 0:
            break
    return None


# --------------------------------------------------------------------------- #
# um PDF
# --------------------------------------------------------------------------- #
def _componente(q: QuestaoBruta, curso: str, sem_marca_ce: bool) -> str:
    if curso == "Formação Geral":
        return "FG"
    # sem_marca_ce: o título "COMPONENTE ESPECÍFICO" não está no texto do PDF (é imagem);
    # vale então a estrutura fixa do exame: 8 objetivas + 2 discursivas de Formação Geral
    if q.componente and not sem_marca_ce:
        return q.componente
    if q.tipo == "objetiva":
        return "FG" if q.numero <= 8 else "CE"
    return "FG" if q.numero <= 2 or q.numero in (9, 10) else "CE"


_RE_VALOR = re.compile(r"(?i)valor\s*:?\s*[\d,]+\s*pontos?|\bdiscursiv")


def mapa_de_numeracao(gab: Gabarito, brutas: list[QuestaoBruta]) -> dict[int, int]:
    """Número da questão na prova -> número no gabarito, quando as numerações divergem.

    Em 2005 (Cesgranrio) a prova numera as objetivas de forma contínua (1–7 de
    Formação Geral, 8 em diante no componente específico), mas o gabarito
    reserva os números 8–10 para as discursivas e continua em 11. Sem este
    ajuste a letra ficaria deslocada três posições.

    Regra: se a prova e o gabarito têm a mesma quantidade de objetivas e os
    números não coincidem, vale a correspondência pela ordem. Se a quantidade
    difere (alguma questão não foi segmentada), só se aceita um deslocamento
    constante a partir da primeira lacuna do gabarito que alinhe o último número.
    """
    g = sorted(set(gab.respostas) | gab.anuladas)
    e = sorted({
        q.numero for q in brutas
        if q.tipo == "objetiva" and not q.duplicada
        and not (not q.alternativas and _RE_VALOR.search(" ".join(l.texto for l in q.linhas)))
    })
    if not g or not e or g == e or set(e) <= set(g):
        return {}
    if len(g) == len(e):
        return {n: m for n, m in zip(e, g) if n != m}
    lacuna = next((n for n in range(g[0], g[-1]) if n not in g), None)
    if lacuna is None:
        return {}
    fim = lacuna
    while fim + 1 not in g:
        fim += 1
    d = fim - lacuna + 1
    if any(lacuna <= n <= fim for n in e) and g[-1] - e[-1] == d:
        return {n: n + d for n in e if n >= lacuna}
    return {}


_RE_SECAO_CE = re.compile(r"COMPONENTE\s+ESPEC\w*\s*/\s*([A-Z ]{4,})")


def cadernos_compartilhados(provas: list[dict]) -> dict[tuple[int, str], str]:
    """(ano, curso_slug) -> habilitação, para cursos que dividem o MESMO PDF de prova.

    Em 2009 as seis habilitações de Comunicação Social têm um caderno único: Formação
    Geral e parte comum valem para todas, e as questões específicas repetem a numeração
    em um bloco por habilitação. A habilitação é o que sobra do nome do curso depois do
    prefixo comum ("Comunicação Social - Jornalismo" -> "Jornalismo").
    """
    grupos: dict[tuple[int, str], list[dict]] = {}
    for p in provas:
        if p.get("sha256"):
            grupos.setdefault((p["ano"], p["sha256"]), []).append(p)
    saida: dict[tuple[int, str], str] = {}
    for (ano, _), grupo in grupos.items():
        nomes = sorted({p["curso"] for p in grupo})
        if len(nomes) < 2:
            continue
        comum = os.path.commonprefix(nomes)
        for p in grupo:
            saida[(ano, p["curso_slug"])] = p["curso"][len(comum):].strip(" -–—/")
    return saida


def bloco_da_habilitacao(brutas: list[QuestaoBruta], paginas: list[Pagina], habilitacao: str) -> list[QuestaoBruta]:
    """Num caderno compartilhado, fica só o bloco de questões específicas desta habilitação.

    O bloco é reconhecido pelo cabeçalho de seção ("COMPONENTE ESPECÍFICO/JORNALISMO") da
    página em que ele começa. Sem cabeçalho correspondente, nada é descartado.
    """
    repetidos = {q.numero for q in brutas if q.duplicada}
    alvo = re.sub(r"[^A-Z]", "", sem_acento(habilitacao).upper())
    if not repetidos or not alvo:
        return brutas
    secao: dict[int, str] = {}
    for p in paginas:
        for l in p.linhas:
            m = _RE_SECAO_CE.search(sem_acento(l.texto).upper())
            if m:
                secao[p.numero] = re.sub(r"[^A-Z]", "", m.group(1))
                break
    for bloco in sorted({q.duplicada for q in brutas}):
        do_bloco = [q for q in brutas if q.duplicada == bloco and q.numero in repetidos]
        if not do_bloco:
            continue
        inicio = min(q.paginas[0] for q in do_bloco)
        nome = next((secao[n] for n in range(inicio, 0, -1) if n in secao), "")
        if nome and (alvo in nome or nome in alvo):
            fica = [q for q in brutas if q.numero not in repetidos or q.duplicada == bloco]
            for q in fica:
                q.duplicada = 0
            return fica
    return brutas


def extrair_prova(prova: dict, ctx: dict) -> tuple[list[dict], dict]:
    """Extrai as questões de uma prova. Devolve (questões em dict JSON, estatísticas)."""
    t0 = time.time()
    raiz = Path(ctx["dados"])
    ano, curso, slug = prova["ano"], prova["curso"], prova["curso_slug"]
    caminho = raiz / "raw" / str(ano) / prova["arquivo"]
    est: dict = {
        "pdf": prova["arquivo"], "ano": ano, "curso": curso, "curso_slug": slug, "paginas": 0,
        "extraidas": 0, "objetivas": 0, "discursivas": 0, "anuladas": 0, "com_gabarito": 0,
        "objetivas_sem_alternativas": 0, "com_midia": 0, "imagens": 0, "tabelas": 0, "formulas": 0,
        "esperadas_objetivas": None, "objetivas_do_gabarito_encontradas": None, "duplicadas": 0,
        "sem_texto": 0, "invalidas": 0, "paginas_sem_texto": 0, "erros": [], "segundos": 0.0,
    }
    saida: list[dict] = []
    doc = pymupdf.open(caminho)
    try:
        est["paginas"] = len(doc)
        paginas = ler_documento(doc)
        est["paginas_sem_texto"] = sum(1 for p in paginas if len(p.linhas) < 3)
        tabelas_md: dict[tuple[int, int], str] = {}
        tabelas_pag: dict[int, list[md.Tabela]] = {}
        figuras_pag: dict[int, list[md.Figura]] = {}
        for p in paginas[1:] if len(paginas) > 1 else paginas:
            page = doc[p.numero - 1]
            tabs = md.tabelas_da_pagina(page, p) if len(p.linhas) >= 3 else []
            md.marcar_linhas_em_tabela(p, tabs)
            for t in tabs:
                tabelas_md[(p.numero, t.indice)] = t.markdown
            tabelas_pag[p.numero] = tabs
            figs = md.figuras_da_pagina(page, p, tabs)
            md.marcar_rotulos_de_figura(p, figs)
            figuras_pag[p.numero] = figs

        compartilhado = ano <= 2006
        brutas = segmentar(paginas, tabelas_md, texto_antes_do_titulo=compartilhado)
        if len(brutas) < 20:
            # 2004–2005: título da questão é só o número
            alternativa = segmentar(paginas, tabelas_md, so_numero=True, texto_antes_do_titulo=compartilhado)
            if len(alternativa) >= len(brutas) + 5:
                brutas = alternativa
        est["paginas_ocr"] = sum(1 for p in paginas if p.ocr)
        habilitacao = ctx.get("cadernos", {}).get((ano, slug))
        if habilitacao:  # PDF dividido por várias habilitações: descarta os blocos das outras
            antes = len(brutas)
            brutas = bloco_da_habilitacao(brutas, paginas, habilitacao)
            est["de_outras_habilitacoes"] = antes - len(brutas)

        # ---- gabarito e padrão de resposta
        gab: Gabarito | None = None
        gab_doc = ctx["gabaritos"].get((ano, slug))
        gab_fg_doc = ctx["gabaritos"].get((ano, "formacao-geral"))
        gab_fg: Gabarito | None = None
        if gab_doc:
            try:
                gab = ler_gabarito(raiz / "raw" / str(ano) / gab_doc["arquivo"])
            except Exception as e:  # noqa: BLE001
                est["erros"].append(f"gabarito: {e}")
        if gab_fg_doc and slug != "formacao-geral" and (gab is None or not any(n <= 8 for n in gab.respostas)):
            # 2004–2010: o gabarito da Formação Geral é um PDF à parte
            try:
                gab_fg = ler_gabarito(raiz / "raw" / str(ano) / gab_fg_doc["arquivo"])
            except Exception as e:  # noqa: BLE001
                est["erros"].append(f"gabarito FG: {e}")
        padrao: dict[int, str] = {}
        pr_doc = ctx["padroes"].get((ano, slug))
        if pr_doc:
            try:
                padrao = ler_padrao_resposta(raiz / "raw" / str(ano) / pr_doc["arquivo"])
            except Exception as e:  # noqa: BLE001
                est["erros"].append(f"padrão de resposta: {e}")
        mapa = ctx["mapas"].get((ano, slug)) or {}
        objetos_diretriz = (
            ctx["diretrizes"].objetos_do_curso(ano, curso, prova.get("grau")) if ctx.get("diretrizes") else []
        )

        if gab is not None:
            est["esperadas_objetivas"] = gab.total + (gab_fg.total if gab_fg else 0)
        renumera = mapa_de_numeracao(gab, brutas) if gab is not None and ano <= 2008 else {}
        est["numeracao_ajustada"] = len(renumera)

        # ---- figuras -> questão
        todas = [l for p in paginas for l in p.linhas]
        dono = _donos(brutas)
        figs_q: dict[int, list[tuple[md.Figura, str]]] = {}
        for p in paginas:
            for f in figuras_pag.get(p.numero, []):
                d = _dono_da_figura(f, p, todas, dono)
                if d is not None:
                    figs_q.setdefault(d[0], []).append((f, d[1]))

        sha = prova.get("sha256") or _sha256(caminho)
        idioma_ocr = _ocr_idioma() or "x"
        carimbo = ctx["carimbo"]
        n_disc_novas = sum(1 for q in brutas if q.tipo == "discursiva")
        sem_marca_ce = len(brutas) > 12 and all(q.componente in (None, "FG") for q in brutas)
        achadas_gab: set[int] = set()

        for i, q in enumerate(brutas):
            try:
                ngab = renumera.get(q.numero, q.numero)  # número da questão no gabarito
                # 2006–2008: o gabarito marca "Discursiva" em questões com título comum
                if q.tipo == "objetiva" and not q.alternativas and gab and ngab in gab.discursivas:
                    q.tipo = "discursiva"
                    montar(q, tabelas_md)
                # 2004–2009 (Cespe): discursivas numeradas na mesma sequência e ausentes do
                # gabarito. Sem alternativas, fora do gabarito e com "valor: N pontos" = discursiva.
                elif (
                    q.tipo == "objetiva" and not q.alternativas and not q.duplicada and gab is not None
                    and gab.total >= 20 and ngab not in gab.respostas and ngab not in gab.anuladas
                    and not (gab_fg and (q.numero in gab_fg.respostas or q.numero in gab_fg.anuladas))
                    and _RE_VALOR.search(" ".join(l.texto for l in q.linhas))
                ):
                    q.tipo = "discursiva"
                    montar(q, tabelas_md)
                componente = _componente(q, curso, sem_marca_ce)
                pag_ini, pag_fim = q.paginas

                letra = None
                anulada = False
                gab_origem = None
                if q.tipo == "objetiva" and not q.duplicada:
                    fonte, fonte_doc = gab, gab_doc
                    num = ngab
                    if gab_fg is not None and componente == "FG" and (
                        gab is None or (ngab not in gab.respostas and ngab not in gab.anuladas)
                    ):
                        fonte, fonte_doc, num = gab_fg, gab_fg_doc, q.numero
                    if fonte is not None:
                        if num in fonte.anuladas:
                            anulada = True
                        elif num in fonte.respostas:
                            letra = fonte.respostas[num]
                        if anulada or letra:
                            achadas_gab.add(q.numero)
                            gab_origem = OrigemGabarito(
                                pdf=fonte_doc["arquivo"], url=fonte_doc["url"], pagina=fonte.paginas.get(num, 1)
                            )
                    if not letra and not anulada and mapa.get(q.numero, {}).get("gabarito") in list("ABCDE"):
                        letra = mapa[q.numero]["gabarito"]

                # ---- mídias
                midias: list[Midia] = []
                linhas_q = q.linhas_pre + q.linhas
                vistas: set[tuple[int, int]] = set()
                for l in linhas_q:
                    if l.em_tabela >= 0 and (l.pagina, l.em_tabela) not in vistas:
                        vistas.add((l.pagina, l.em_tabela))
                        mdt = tabelas_md.get((l.pagina, l.em_tabela))
                        if mdt:
                            midias.append(Midia(tipo="tabela", formato="markdown", conteudo=mdt, pagina=l.pagina,
                                                metodo="pymupdf"))
                n_form = 0
                for l in linhas_q:
                    if l.cabecalho or l.em_tabela >= 0 or n_form >= 4:
                        continue
                    if md.parece_formula(l):
                        latex = md.para_latex(l.texto)
                        if latex and len(latex) >= 3:
                            midias.append(Midia(tipo="formula", formato="latex", conteudo=latex, pagina=l.pagina,
                                                descricao=l.texto.strip()[:200], metodo="heuristica"))
                            n_form += 1
                n_img = 0
                for f, parte in figs_q.get(i, []):
                    if n_img >= 6:
                        break
                    rel = f"{ano}/{slug}/{q.rotulo.lower()}-{n_img + 1}.png"
                    if ctx["recortar"]:
                        if not md.recortar(doc[f.pagina - 1], f, raiz / "media" / rel):
                            continue
                    midias.append(Midia(tipo="imagem", formato="imagem", conteudo=rel, pagina=f.pagina,
                                        descricao=f"figura ({f.origem}) no {parte}" if not parte.startswith("alt")
                                        else f"figura ({f.origem}) na {parte}", metodo="pymupdf"))
                    n_img += 1
                # gancho opcional: figura -> Mermaid/LaTeX/Markdown por LLM multimodal
                if ctx.get("llm") and ctx["recortar"]:
                    for m in [m for m in midias if m.tipo == "imagem"]:
                        if ctx["llm_restantes"] <= 0:
                            break
                        ctx["llm_restantes"] -= 1
                        conv = llm.converter_figura(raiz / "media" / m.conteudo, raiz)
                        if not conv:
                            continue
                        m.descricao = (conv.get("descricao") or m.descricao or "")[:400] or None
                        if conv["formato"] != "nenhum":
                            midias.append(Midia(tipo=conv["tipo"], formato=conv["formato"], conteudo=conv["conteudo"],
                                                pagina=m.pagina, descricao=f"convertido de {m.conteudo}",
                                                metodo=conv["metodo"]))
                midias = midias[:MAX_MIDIAS]

                enunciado = q.enunciado.strip()
                texto_base = q.texto_base.strip()
                if not enunciado and texto_base:
                    partes = texto_base.split("\n\n")
                    enunciado, texto_base = partes[-1], "\n\n".join(partes[:-1])
                if not enunciado:
                    enunciado = SEM_TEXTO
                    est["sem_texto"] += 1
                alternativas = [Alternativa(letra=a, texto=t) for a, t in q.alternativas] if q.tipo == "objetiva" else []
                texto_alt = " ".join(a.texto for a in alternativas)
                tudo = f"{texto_base}\n{enunciado}\n{texto_alt}"
                tem_tabela = any(m.tipo == "tabela" for m in midias)
                tem_imagem = any(m.tipo == "imagem" for m in midias)
                tem_formula = any(m.tipo == "formula" for m in midias) or len(_RE_MATH.findall(tudo)) >= 2

                # ---- classificação (RF05)
                info_mapa = mapa.get(q.numero) if q.tipo == "objetiva" else None
                if info_mapa:
                    comps, objetos = info_mapa["competencias"], info_mapa["objetos"]
                else:
                    comps = cl.competencias(enunciado, texto_base, texto_alt, q.tipo == "discursiva", componente,
                                            tem_imagem, tem_tabela, tem_formula)
                    if componente == "FG":
                        objetos = cl.temas_fg(tudo)
                    else:
                        objetos = cl.objetos_por_similaridade(tudo, objetos_diretriz)
                        if not objetos and area_do_curso(curso) == "Computação e TI":
                            objetos = cl.objetos_computacao(tudo)

                if ctx.get("llm_classificar") and not info_mapa:
                    candidatos = objetos_diretriz or (
                        list(cl.tx.TEMAS_FG) if componente == "FG" else list(cl.tx.OBJETOS_COMPUTACAO)
                    )
                    escolha = llm.classificar_questao(tudo[:6000], candidatos, list(cl.tx.COMPETENCIAS), raiz)
                    if escolha:
                        objetos = escolha["objetos_conhecimento"] or objetos
                        comps = escolha["competencias"] or comps

                pr = None
                if q.tipo == "discursiva":
                    pr = padrao.get(q.numero) or (padrao.get(0) if n_disc_novas == 1 else None)

                questao = Questao(
                    id=Questao.montar_id(ano, slug, q.rotulo),
                    ano=ano, area=area_do_curso(curso), curso=curso, curso_slug=slug, grau=prova.get("grau"),
                    componente=componente, tipo_questao=q.tipo, numero=q.numero, rotulo=q.rotulo,
                    objetos_conhecimento=objetos, competencias=comps,
                    texto_base=texto_base, enunciado=enunciado, alternativas=alternativas,
                    gabarito=letra if q.tipo == "objetiva" else None, anulada=anulada, padrao_resposta=pr,
                    midias=midias, tem_formula=tem_formula, tem_tabela=tem_tabela, tem_imagem=tem_imagem,
                    hash_conteudo=hash_conteudo(tudo),
                    origem=Origem(pdf=prova["arquivo"], url=prova["url"], sha256=sha,
                                  pagina_inicial=pag_ini, pagina_final=pag_fim),
                    gabarito_origem=gab_origem,
                    # questão lida por OCR fica identificada (texto menos confiável)
                    extrator_versao=VERSAO_EXTRATOR + (f"+ocr-{idioma_ocr}" if any(l.ocr for l in linhas_q) else ""),
                    extraido_em=carimbo,
                )
                saida.append(json.loads(questao.model_dump_json()))
                est["extraidas"] += 1
                est["objetivas" if q.tipo == "objetiva" else "discursivas"] += 1
                est["anuladas"] += int(anulada)
                est["com_gabarito"] += int(bool(letra))
                est["duplicadas"] += int(bool(q.duplicada))
                est["por_ocr"] = est.get("por_ocr", 0) + int(any(l.ocr for l in linhas_q))
                est["objetivas_sem_alternativas"] += int(q.tipo == "objetiva" and not alternativas)
                est["com_midia"] += int(bool(midias))
                est["imagens"] += sum(1 for m in midias if m.tipo == "imagem")
                est["tabelas"] += sum(1 for m in midias if m.tipo == "tabela")
                est["formulas"] += sum(1 for m in midias if m.tipo == "formula")
            except ValidationError as e:
                est["invalidas"] += 1
                est["erros"].append(f"{q.rotulo}: {e.errors()[0]['msg'][:120]}")
            except Exception as e:  # noqa: BLE001
                est["invalidas"] += 1
                est["erros"].append(f"{q.rotulo}: {type(e).__name__}: {str(e)[:120]}")
        if gab is not None:
            est["objetivas_do_gabarito_encontradas"] = len(achadas_gab)
    finally:
        doc.close()
    est["segundos"] = round(time.time() - t0, 2)
    return saida, est


def _trabalho(args: tuple[dict, dict]) -> dict:
    prova, ctx = args
    try:
        questoes, est = extrair_prova(prova, ctx)
        destino = Path(ctx["dados"]) / "processed" / str(prova["ano"]) / f"{prova['curso_slug']}.jsonl"
        destino.parent.mkdir(parents=True, exist_ok=True)
        tmp = destino.with_suffix(".jsonl.tmp")
        with tmp.open("w", encoding="utf-8") as f:
            for q in questoes:
                curadoria.aplicar(q)  # diagramas convertidos para Mermaid e conferidos (dados/midias_curadas.json)
                f.write(json.dumps(q, ensure_ascii=False, sort_keys=True) + "\n")
        tmp.replace(destino)
        # estatística por PDF ao lado do JSONL: o relatório geral é sempre refeito a
        # partir do que está em disco, mesmo em execuções parciais (--anos/--cursos)
        destino.with_suffix(".stats.json").write_text(json.dumps(est, ensure_ascii=False), encoding="utf-8")
        return est
    except Exception as e:  # noqa: BLE001 - um PDF ruim não derruba o lote
        return {
            "pdf": prova["arquivo"], "ano": prova["ano"], "curso": prova["curso"], "curso_slug": prova["curso_slug"],
            "extraidas": 0, "erros": [f"{type(e).__name__}: {e}", traceback.format_exc()[-400:]], "segundos": 0.0,
            "falhou": True,
        }


# --------------------------------------------------------------------------- #
# lote
# --------------------------------------------------------------------------- #
def _ler_manifesto(raiz: Path) -> list[dict]:
    caminho = raiz / "manifesto.jsonl"
    return [json.loads(l) for l in caminho.read_text(encoding="utf-8").splitlines() if l.strip()]


def preparar_contexto(
    raiz: Path, recortar: bool = True, carimbo: str | None = None, anos: list[int] | None = None
) -> tuple[list[dict], dict]:
    manifesto = _ler_manifesto(raiz)

    def existe(d: dict) -> bool:
        return (raiz / "raw" / str(d["ano"]) / d["arquivo"]).exists()

    # caderno 1 quando há várias versões (2025); versões de acessibilidade ficam de fora
    provas = [d for d in manifesto if d["tipo_doc"] == "prova" and d.get("variante", "") in ("", "1") and existe(d)]
    gabaritos = {
        (d["ano"], d["curso_slug"]): d
        for d in manifesto if d["tipo_doc"] == "gabarito" and d.get("variante", "") in ("", "1") and existe(d)
    }
    padroes = {
        (d["ano"], d["curso_slug"]): d
        for d in sorted(manifesto, key=lambda d: d.get("variante", ""), reverse=True)
        if d["tipo_doc"] == "padrao_resposta" and existe(d)
    }
    # mapas de prova e portarias são caros de ler: o resultado fica em cache por arquivo
    arq_cache = raiz / "processed" / "_cache_diretrizes.json"
    cache: dict = {}
    if arq_cache.exists():
        try:
            cache = json.loads(arq_cache.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            cache = {}
    mapas: dict = {}
    indice = cl.IndiceDiretrizes()
    mudou = False
    for d in manifesto:
        if d["tipo_doc"] != "diretriz" or not existe(d) or (anos and d["ano"] not in anos):
            continue
        caminho = raiz / "raw" / str(d["ano"]) / d["arquivo"]
        chave = f"{d['arquivo']}:{caminho.stat().st_size}:{VERSAO_EXTRATOR}"
        eh_mapa = d.get("variante") == "mapa_prova"
        if chave not in cache:
            try:
                cache[chave] = cl.ler_mapa_prova(caminho) if eh_mapa else cl.objetos_do_arquivo(caminho)
            except Exception:  # noqa: BLE001
                cache[chave] = {}
            mudou = True
        if eh_mapa:
            mapas[(d["ano"], d["curso_slug"])] = {int(k): v for k, v in cache[chave].items()}
        else:
            indice.adicionar(d["ano"], cache[chave])
    if mudou:
        arq_cache.parent.mkdir(parents=True, exist_ok=True)
        arq_cache.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    ctx = {
        "dados": str(raiz), "gabaritos": gabaritos, "padroes": padroes, "mapas": mapas, "diretrizes": indice,
        "recortar": recortar, "cadernos": cadernos_compartilhados(provas),
        "llm": llm.ativo(),
        "llm_classificar": llm.ativo() and os.environ.get("LLM_CLASSIFICAR") == "1",
        "llm_restantes": int(os.environ.get("LLM_MAX_FIGURAS", "40")),  # teto por prova
        "carimbo": carimbo or datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    return provas, ctx


def extrair_lote(
    raiz: Path, anos: list[int] | None = None, cursos: str | None = None, workers: int | None = None,
    recortar: bool = True, carimbo: str | None = None,
) -> dict:
    t0 = time.time()
    provas, ctx = preparar_contexto(raiz, recortar, carimbo, anos)
    if anos:
        provas = [p for p in provas if p["ano"] in anos]
    if cursos:
        rx = re.compile(cursos, re.I)
        provas = [p for p in provas if rx.search(p["curso"]) or rx.search(p["curso_slug"])]
    provas.sort(key=lambda p: (p["ano"], p["curso_slug"]))
    workers = workers or max(1, min(8, (os.cpu_count() or 2) - 2))
    estat: list[dict] = []
    if workers == 1 or len(provas) <= 2:
        estat = [_trabalho((p, ctx)) for p in provas]
    else:
        with ProcessPoolExecutor(max_workers=workers) as ex:
            futuros = [ex.submit(_trabalho, (p, ctx)) for p in provas]
            for f in as_completed(futuros):
                estat.append(f.result())
    seg = round(time.time() - t0, 1)
    desta = {
        "pdfs": len(estat), "questoes": sum(e.get("extraidas", 0) for e in estat), "segundos": seg,
        "workers": workers, "falhas": [e["pdf"] for e in estat if e.get("falhou")],
    }
    desta["questoes_por_segundo"] = round(desta["questoes"] / seg, 1) if seg else None
    falhas = {e["pdf"]: e for e in estat if e.get("falhou")}
    # a vazão (RNF02) é a da última execução completa; execuções parciais não a sobrescrevem
    arq_completa = raiz / "processed" / "_execucao_completa.json"
    if not anos and not cursos:
        arq_completa.parent.mkdir(parents=True, exist_ok=True)
        arq_completa.write_text(json.dumps({**desta, "em": ctx["carimbo"]}, ensure_ascii=False), encoding="utf-8")
    completa = json.loads(arq_completa.read_text(encoding="utf-8")) if arq_completa.exists() else None
    # relatório = tudo o que está extraído em disco (não só esta execução)
    estat = []
    for arq in sorted((raiz / "processed").glob("*/*.stats.json")):
        try:
            estat.append(json.loads(arq.read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001
            continue
    estat += [e for pdf, e in falhas.items() if pdf not in {x["pdf"] for x in estat}]
    estat.sort(key=lambda e: (e["ano"], e["curso_slug"]))
    total = sum(e.get("extraidas", 0) for e in estat)
    por_ano: dict[int, dict] = {}
    for e in estat:
        a = por_ano.setdefault(e["ano"], {"pdfs": 0, "questoes": 0, "objetivas": 0, "discursivas": 0, "anuladas": 0,
                                          "com_gabarito": 0, "com_midia": 0, "falhas": 0})
        a["pdfs"] += 1
        a["falhas"] += int(bool(e.get("falhou")) or e.get("extraidas", 0) == 0)
        for k, origem in (("questoes", "extraidas"), ("objetivas", "objetivas"), ("discursivas", "discursivas"),
                          ("anuladas", "anuladas"), ("com_gabarito", "com_gabarito"), ("com_midia", "com_midia")):
            a[k] += e.get(origem, 0)
    esperadas = sum(e["esperadas_objetivas"] for e in estat if e.get("esperadas_objetivas"))
    achadas = sum(e["objetivas_do_gabarito_encontradas"] or 0 for e in estat if e.get("esperadas_objetivas"))
    relatorio = {
        "gerado_em": ctx["carimbo"], "extrator_versao": VERSAO_EXTRATOR, "workers": workers,
        "llm": {"ativo": ctx["llm"], "modelo": llm.modelo() if ctx["llm"] else None},
        "pdfs": len(estat), "questoes": total,
        "segundos_de_processamento": round(sum(e.get("segundos", 0) for e in estat), 1),
        "ultima_execucao": desta,
        "execucao_completa": completa,
        "paginas": sum(e.get("paginas", 0) for e in estat),
        "paginas_com_ocr": sum(e.get("paginas_ocr", 0) for e in estat),
        "questoes_com_ocr": sum(e.get("por_ocr", 0) for e in estat),
        "objetivas": sum(e.get("objetivas", 0) for e in estat),
        "discursivas": sum(e.get("discursivas", 0) for e in estat),
        "anuladas": sum(e.get("anuladas", 0) for e in estat),
        "objetivas_com_gabarito": sum(e.get("com_gabarito", 0) for e in estat),
        "objetivas_sem_alternativas": sum(e.get("objetivas_sem_alternativas", 0) for e in estat),
        "questoes_com_midia": sum(e.get("com_midia", 0) for e in estat),
        "imagens": sum(e.get("imagens", 0) for e in estat),
        "tabelas": sum(e.get("tabelas", 0) for e in estat),
        "formulas": sum(e.get("formulas", 0) for e in estat),
        "objetivas_esperadas_pelo_gabarito": esperadas,
        "objetivas_do_gabarito_encontradas": achadas,
        "cobertura_do_gabarito": round(achadas / esperadas, 4) if esperadas else None,
        "pdfs_sem_questoes": [e["pdf"] for e in estat if e.get("extraidas", 0) == 0],
        "diretrizes_indexadas": {str(a): len(v) for a, v in sorted(ctx["diretrizes"].por_ano.items())},
        "mapas_de_prova": len(ctx["mapas"]),
        "por_ano": {str(a): v for a, v in sorted(por_ano.items())},
        "por_pdf": estat,
    }
    destino = raiz / "processed" / "_relatorio_extracao.json"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(relatorio, ensure_ascii=False, indent=1), encoding="utf-8")
    return relatorio
