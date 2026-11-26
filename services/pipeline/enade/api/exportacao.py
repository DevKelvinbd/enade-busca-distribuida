"""Exportação da lista de questões em PDF para montagem de simulados (RF21)."""
from __future__ import annotations

import io
import re
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_JUSTIFY
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, Preformatted,
                                SimpleDocTemplate, Spacer, Table, TableStyle)

_FONTE, _FONTE_NEGRITO, _FONTE_MONO = "Helvetica", "Helvetica-Bold", "Courier"
_DEJAVU = Path("/usr/share/fonts/truetype/dejavu")
if (_DEJAVU / "DejaVuSans.ttf").exists():  # cobre símbolos matemáticos e letras gregas
    pdfmetrics.registerFont(TTFont("DejaVu", str(_DEJAVU / "DejaVuSans.ttf")))
    pdfmetrics.registerFont(TTFont("DejaVu-Bold", str(_DEJAVU / "DejaVuSans-Bold.ttf")))
    pdfmetrics.registerFont(TTFont("DejaVuMono", str(_DEJAVU / "DejaVuSansMono.ttf")))
    _FONTE, _FONTE_NEGRITO, _FONTE_MONO = "DejaVu", "DejaVu-Bold", "DejaVuMono"


def _estilos() -> dict:
    base = getSampleStyleSheet()
    return {
        "titulo": ParagraphStyle("titulo", parent=base["Title"], fontName=_FONTE_NEGRITO, fontSize=18, spaceAfter=4),
        "sub": ParagraphStyle("sub", parent=base["Normal"], fontName=_FONTE, fontSize=9,
                              textColor=colors.HexColor("#555555"), alignment=1, spaceAfter=14),
        "cab": ParagraphStyle("cab", parent=base["Normal"], fontName=_FONTE_NEGRITO, fontSize=11,
                              textColor=colors.white, backColor=colors.HexColor("#1f3a5f"),
                              borderPadding=(4, 6, 4, 6), spaceBefore=14, spaceAfter=8),
        "meta": ParagraphStyle("meta", parent=base["Normal"], fontName=_FONTE, fontSize=8,
                               textColor=colors.HexColor("#666666"), spaceAfter=6),
        "texto": ParagraphStyle("texto", parent=base["Normal"], fontName=_FONTE, fontSize=10, leading=14,
                                alignment=TA_JUSTIFY, spaceAfter=6),
        "alt": ParagraphStyle("alt", parent=base["Normal"], fontName=_FONTE, fontSize=10, leading=14,
                              leftIndent=14, spaceAfter=3),
        "mono": ParagraphStyle("mono", parent=base["Code"], fontName=_FONTE_MONO, fontSize=7.5, leading=9.5,
                               backColor=colors.HexColor("#f4f4f4"), borderPadding=4, spaceAfter=6),
    }


def _p(texto: str, estilo) -> list:
    """Quebra em parágrafos; negrito/itálico simples de Markdown viram marcação do ReportLab."""
    saida = []
    for bloco in re.split(r"\n\s*\n", texto.strip()):
        if not bloco.strip():
            continue
        t = escape(bloco.strip()).replace("\n", "<br/>")
        t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
        saida.append(Paragraph(t, estilo))
    return saida


def _midias(q: dict, media_dir: Path, est: dict) -> list:
    blocos = []
    for m in q.get("midias", []):
        if m["formato"] == "imagem":
            raizes = [media_dir] if isinstance(media_dir, Path) else list(media_dir)
            arq = next((c for r in raizes for c in [(r / m["conteudo"]).resolve()]
                        if r.resolve() in c.parents and c.is_file()), None)
            if arq is not None:
                try:
                    img = Image(str(arq))
                    larg, alt = img.imageWidth, img.imageHeight
                    escala = min(15 * cm / larg, 10 * cm / alt, 1.0)
                    img.drawWidth, img.drawHeight = larg * escala, alt * escala
                    blocos += [img, Spacer(1, 6)]
                except Exception:  # imagem corrompida não impede a exportação
                    pass
        else:
            # tabela em Markdown, fórmula em LaTeX ou diagrama Mermaid: vai o código-fonte
            rotulo = {"markdown": "Tabela", "latex": "Fórmula (LaTeX)", "mermaid": "Diagrama (Mermaid)"}[m["formato"]]
            blocos.append(Paragraph(f"<i>{rotulo} — pág. {m['pagina']} do PDF original</i>", est["meta"]))
            blocos.append(Preformatted(m["conteudo"][:3000], est["mono"]))
    return blocos


def gerar_pdf(titulo: str, questoes: list[dict], com_gabarito: bool, media_dir: Path, autor: str) -> bytes:
    est = _estilos()
    buf = io.BytesIO()

    def _rodape(canvas, doc):
        canvas.saveState()
        canvas.setFont(_FONTE, 7.5)
        canvas.setFillColor(colors.HexColor("#777777"))
        canvas.drawString(2 * cm, 1.2 * cm, "Questões do ENADE/INEP (domínio público) — gerado pela plataforma ENADE Busca")
        canvas.drawRightString(A4[0] - 2 * cm, 1.2 * cm, f"pág. {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.8 * cm,
                            bottomMargin=2 * cm, title=titulo, author=autor)
    fluxo: list = [
        Paragraph(escape(titulo), est["titulo"]),
        Paragraph(f"{len(questoes)} questões · gerado em {datetime.now():%d/%m/%Y %H:%M} por {escape(autor)}", est["sub"]),
    ]

    for n, q in enumerate(questoes, 1):
        tipo = "Discursiva" if q["tipo_questao"] == "discursiva" else "Objetiva"
        comp = "Formação Geral" if q["componente"] == "FG" else "Componente Específico"
        cab = Paragraph(f"Questão {n} — {tipo}" + (" — ANULADA" if q.get("anulada") else ""), est["cab"])
        meta = Paragraph(
            f"ENADE {q['ano']} · {escape(q['curso'])} · {comp} · {q['rotulo']} · "
            f"origem: {escape(q['origem']['pdf'])}, pág. {q['origem']['pagina_inicial']}", est["meta"])
        corpo: list = []
        if q.get("texto_base"):
            corpo += _p(q["texto_base"], est["texto"])
        corpo += _midias(q, media_dir, est)
        corpo += _p(q["enunciado"], est["texto"])
        for a in q.get("alternativas", []):
            corpo.append(Paragraph(f"<b>({a['letra']})</b> {escape(a['texto'])}", est["alt"]))
        fluxo.append(KeepTogether([cab, meta] + corpo[:2]))
        fluxo += corpo[2:]

    if com_gabarito:
        fluxo.append(PageBreak())
        fluxo.append(Paragraph("Gabarito", est["titulo"]))
        linhas = [["#", "Edição / curso", "Questão", "Resposta"]]
        for n, q in enumerate(questoes, 1):
            if q.get("anulada"):
                resp = "ANULADA"
            elif q["tipo_questao"] == "discursiva":
                resp = "discursiva (ver padrão)"
            else:
                resp = q.get("gabarito") or "—"
            linhas.append([str(n), f"{q['ano']} · {q['curso']}"[:60], q["rotulo"], resp])
        tabela = Table(linhas, colWidths=[1.2 * cm, 9.5 * cm, 2.3 * cm, 4 * cm], repeatRows=1)
        tabela.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (-1, -1), _FONTE), ("FONTNAME", (0, 0), (-1, 0), _FONTE_NEGRITO),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f3a5f")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f5f9")]),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#c8d0da")),
        ]))
        fluxo.append(tabela)
        for n, q in enumerate(questoes, 1):
            if q["tipo_questao"] == "discursiva" and q.get("padrao_resposta"):
                fluxo.append(Paragraph(f"Padrão de resposta — questão {n}", est["cab"]))
                fluxo += _p(q["padrao_resposta"][:6000], est["texto"])

    doc.build(fluxo, onFirstPage=_rodape, onLaterPages=_rodape)
    return buf.getvalue()
