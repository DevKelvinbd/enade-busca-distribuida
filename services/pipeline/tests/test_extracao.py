"""Testes da camada de ingestão com trechos sintéticos (não dependem do acervo)."""
from __future__ import annotations

import json

import pymupdf
import pytest

from enade.coleta.coletor import classificar_link, extrair_documentos_provas, normalizar_curso, slug_curso
from enade.extracao import classificador as cl
from enade.extracao import midia as md
from enade.extracao.gabarito import interpretar_linhas, ler_gabarito
from enade.extracao.pipeline import extrair_prova
from enade.extracao.segmentador import (
    dividir_base_enunciado, identificar_titulo, montar, segmentar,
)
from enade.extracao.texto import Linha, Pagina, ler_documento
from enade.schema import Questao


# --------------------------------------------------------------------------- #
# auxiliares
# --------------------------------------------------------------------------- #
def pagina(numero: int, textos: list, forte: bool = False) -> Pagina:
    """Página sintética de uma coluna; cada item é texto ou (texto, marcador_forte)."""
    linhas = []
    y = 100.0
    for t in textos:
        marc = forte
        if isinstance(t, tuple):
            t, marc = t
        if t == "":
            y += 14  # linha em branco = novo parágrafo
            continue
        linhas.append(Linha(numero, 50, y, 500, y + 12, t, 12.0, marcador_forte=marc and len(t) > 1 and t[1] == " "))
        y += 14
    return Pagina(numero, 595, 842, linhas, [], False)


def numerar(paginas: list[Pagina]) -> list[Pagina]:
    k = 0
    for p in paginas:
        for l in p.linhas:
            l.ordem = k
            k += 1
    return paginas


# --------------------------------------------------------------------------- #
# títulos e segmentação (RF02, RF03)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "texto,esperado",
    [
        ("QUESTÃO 09", ("objetiva", 9)),
        ("Questão 3", ("objetiva", 3)),
        ("QUEStãO 03", ("objetiva", 3)),  # versalete mal mapeado nos PDFs de 2021
        ("QUESTÃO DISCURSIVA 2", ("discursiva", 2)),
        ("QUESTÃO 9 – DISCURSIVA", ("discursiva", 9)),
        ("QUESTÃO DISCURSIVA", ("discursiva", None)),
        ("RASCUNHO – QUESTÃO 9", None),
        ("Figura para a questão 61", None),
        ("caso de uso em questão.", None),
    ],
)
def test_identificar_titulo(texto, esperado):
    assert identificar_titulo(texto) == esperado


def test_segmentacao_basica():
    paginas = numerar([
        pagina(1, [
            "FORMAÇÃO GERAL",
            "QUESTÃO 01",
            "A sustentabilidade tornou-se tema central das políticas públicas",
            "no século XXI, exigindo novas formas de produção e de consumo.",
            "",
            "Considerando o texto, assinale a opção correta.",
            "",
            "(A) alternativa um.",
            "(B) alternativa dois,",
            "que continua na linha seguinte.",
            "(C) alternativa três.",
            "(D) alternativa quatro.",
            "(E) alternativa cinco.",
            "",
            "",
            "QUESTÃO DISCURSIVA 1",
            "Texto de apoio da questão discursiva sobre mobilidade urbana.",
            "",
            "A partir do texto, redija um texto dissertativo sobre o tema.",
        ]),
        pagina(2, [
            "COMPONENTE ESPECÍFICO",
            "QUESTÃO 09",
            "Enunciado único da questão nove",
            "",
            ("A resposta com bolinha um", True),
            ("B resposta com bolinha dois", True),
            ("C resposta com bolinha três", True),
            ("D resposta com bolinha quatro", True),
            ("E resposta com bolinha cinco", True),
        ]),
    ])
    qs = segmentar(paginas)
    assert [(q.rotulo, q.tipo, q.componente) for q in qs] == [
        ("Q01", "objetiva", "FG"), ("D1", "discursiva", "FG"), ("Q09", "objetiva", "CE"),
    ]
    q1 = qs[0]
    assert [l for l, _ in q1.alternativas] == list("ABCDE")
    assert q1.alternativas[1][1] == "alternativa dois, que continua na linha seguinte."
    assert q1.enunciado == "Considerando o texto, assinale a opção correta."
    assert q1.texto_base.startswith("A sustentabilidade") and "consumo." in q1.texto_base
    assert qs[1].alternativas == [] and "redija" in qs[1].enunciado
    assert "Texto de apoio" in qs[1].texto_base
    assert [t for _, t in qs[2].alternativas][0] == "resposta com bolinha um"
    assert qs[2].paginas == (2, 2)


def test_frase_iniciada_por_artigo_nao_vira_alternativa():
    """'A empresa...' no enunciado não pode ser confundido com a alternativa (A)."""
    paginas = numerar([pagina(1, [
        "QUESTÃO 05",
        "A empresa Alfa contratou um novo gerente.",
        "E decidiu rever seus processos internos.",
        "",
        "Nesse contexto, a decisão correta é",
        "",
        ("A manter o processo.", True),
        ("B rever o processo.", True),
        ("C terceirizar o processo.", True),
        ("D eliminar o processo.", True),
        ("E automatizar o processo.", True),
    ])])
    (q,) = segmentar(paginas)
    assert [t for _, t in q.alternativas] == [
        "manter o processo.", "rever o processo.", "terceirizar o processo.", "eliminar o processo.",
        "automatizar o processo.",
    ]
    assert "A empresa Alfa" in q.texto_base


def test_alternativas_lado_a_lado():
    paginas = numerar([pagina(1, ["QUESTÃO 11", "A saturação de bases é", "(A) 10% (B) 20% (C) 40% (D) 50% (E) 80%"])])
    (q,) = segmentar(paginas)
    assert q.alternativas == [("A", "10%"), ("B", "20%"), ("C", "40%"), ("D", "50%"), ("E", "80%")]
    assert q.enunciado == "A saturação de bases é"


def test_quatro_alternativas_2025():
    paginas = numerar([pagina(1, [
        "QUESTÃO 16", "Enunciado.", "",
        ("A um", True), ("B dois", True), ("C três", True), ("D quatro", True),
    ])])
    (q,) = segmentar(paginas)
    assert [l for l, _ in q.alternativas] == list("ABCD")


def test_numeracao_recomeca_na_secao_de_discursivas():
    """2004: seção 'QUESTÕES DISCURSIVAS' com 'Questão 1' de novo."""
    paginas = numerar([pagina(1, [
        "FORMAÇÃO GERAL", "Questão 1", "Enunciado objetivo.", "",
        "(A) a", "(B) b", "(C) c", "(D) d", "(E) e", "", "",
        "QUESTÕES DISCURSIVAS", "Questão 1", "Explique a relação entre os temas.",
    ])])
    qs = segmentar(paginas)
    assert [(q.rotulo, q.tipo) for q in qs] == [("Q01", "objetiva"), ("D1", "discursiva")]


def test_questionario_de_percepcao_nao_e_questao():
    paginas = numerar([
        pagina(1, ["LEIA COM ATENÇÃO AS INSTRUÇÕES", "Questão discursiva 1", "Questionário de percepção da prova"]),
        pagina(2, ["QUESTÃO 01", "Enunciado.", "", "(A) a", "(B) b", "(C) c", "(D) d", "(E) e"]),
        pagina(3, ["QUESTÃO 02", "Enunciado dois.", "", "(A) a", "(B) b", "(C) c", "(D) d", "(E) e"]),
        pagina(4, [
            "QUESTIONÁRIO DE PERCEPÇÃO DA PROVA",
            "QUESTÃO 01", "Qual o grau de dificuldade desta prova?", "(A) Muito fácil.", "(B) Fácil.",
            "(C) Médio.", "(D) Difícil.", "(E) Muito difícil.",
        ]),
    ])
    qs = segmentar(paginas)
    assert [q.rotulo for q in qs] == ["Q01", "Q02"]


def test_numero_repetido_ganha_sufixo():
    paginas = numerar([pagina(1, [
        "QUESTÃO 21", "Perfil A.", "", "(A) a", "(B) b", "(C) c", "(D) d", "(E) e", "", "",
        "QUESTÃO 21", "Perfil B.", "", "(A) a", "(B) b", "(C) c", "(D) d", "(E) e",
    ])])
    qs = segmentar(paginas)
    assert [q.rotulo for q in qs] == ["Q21", "Q21-b"]


def test_dividir_base_enunciado_com_itens():
    pars = [
        "Texto de contexto.",
        "Considerando o texto, avalie as afirmações a seguir.",
        "I. Primeira afirmação.",
        "II. Segunda afirmação.",
        "É correto o que se afirma em",
    ]
    base, enun = dividir_base_enunciado(pars)
    assert base == "Texto de contexto."
    assert enun.startswith("Considerando o texto") and enun.endswith("É correto o que se afirma em")


# --------------------------------------------------------------------------- #
# gabarito (RF03)
# --------------------------------------------------------------------------- #
def test_gabarito_pares():
    g = interpretar_linhas([(1, "1 - C"), (1, "2 - E"), (1, "9 - Discursiva"), (1, "44 - ANULADA"), (1, "45 - B")])
    assert g.respostas == {1: "C", 2: "E", 45: "B"}
    assert g.anuladas == {44} and g.discursivas == {9}


def test_gabarito_tabela_2021_com_ruido():
    linhas = [(1, t) for t in [
        "NOVEMBRO | 21", "SISTEMAS DE INFORMAÇÃO", "27", "Item Gabarito",
        "QUESTÃO DISCURSIVA 1 ***", "QUESTÃO 1 E", "QUESTÃO 2 C", "QUESTÃO 33 ANULADA", "QUESTÃO 34 D",
        "GABARITO DEFINITIVO",
    ]]
    g = interpretar_linhas(linhas)
    assert g.respostas == {1: "E", 2: "C", 34: "D"}
    assert g.anuladas == {33}


def test_gabarito_grade_2025():
    g = interpretar_linhas([(1, "Gabarito Definitivo"), (1, "1 2 3 4 5"), (1, "C A D B C"),
                            (1, "16 17 18 19 20"), (1, "B B C ANULADO D")])
    assert g.respostas == {1: "C", 2: "A", 3: "D", 4: "B", 5: "C", 16: "B", 17: "B", 18: "C", 20: "D"}
    assert g.anuladas == {19}


def test_gabarito_ignora_letra_solta_de_titulo():
    g = interpretar_linhas([(1, "ARQUITETURA E URBANISMO"), (1, "1 A"), (1, "2 B")])
    assert g.respostas == {1: "A", 2: "B"}


# --------------------------------------------------------------------------- #
# coleta (RF01)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "bruto,curso,grau,slug",
    [
        ("Ciência da computação (licenciatura)", "Ciência da Computação", "licenciatura",
         "ciencia-da-computacao-licenciatura"),
        ("Filosofia – Bacharelado", "Filosofia", "bacharelado", "filosofia-bacharelado"),
        ("CST Gestão Comercial", "Tecnologia em Gestão Comercial", "tecnologia", "tecnologia-em-gestao-comercial"),
        ("Curso Superior de Tecnologia em Marketing", "Tecnologia em Marketing", "tecnologia",
         "tecnologia-em-marketing"),
        ("Sistema de Informação", "Sistemas de Informação", None, "sistemas-de-informacao"),
        ("Engenharia - Grupo VII", "Engenharia - Grupo VII", None, "engenharia-grupo-vii"),
    ],
)
def test_normalizar_curso(bruto, curso, grau, slug):
    c, g = normalizar_curso(bruto)
    assert (c, g, slug_curso(c, g)) == (curso, grau, slug)


def test_classificar_link():
    assert classificar_link("Prova") == ("prova", "")
    assert classificar_link("Prova | Super Ampliada") == ("prova", "superampliada")
    assert classificar_link("Gabarito 3") == ("gabarito", "3")
    assert classificar_link("Padrão de resposta") == ("padrao_resposta", "")
    assert classificar_link("Mapa de prova") == ("diretriz", "mapa_prova")
    assert classificar_link("") is None


def test_extrair_documentos_da_aba():
    html = """
    <div id="content-core"><div id="parent-fieldname-text">
    <p class="callout"><b>Sistemas de informação (bacharelado)</b></p>
    <ul>
      <li><a href="https://download.inep.gov.br/enade/provas_e_gabaritos/2021_PV_bacharelado_sistema_informacao.pdf">Prova</a></li>
      <li><a href="https://download.inep.gov.br/enade/provas_e_gabaritos/2021_GB_bacharelado_sistema_informacao.pdf">Gabarito</a></li>
      <li><a href="https://download.inep.gov.br/x.pdf">P</a><a href="https://download.inep.gov.br/x.pdf">adrão de resposta</a></li>
      <li><a href="https://download.inep.gov.br/antigo.pdf"></a></li>
    </ul></div></div>"""
    docs = extrair_documentos_provas(html, 2021, "https://www.gov.br/inep/2021")
    assert sorted((d.tipo_doc, d.arquivo) for d in docs) == [
        ("gabarito", "2021_GB_sistemas_de_informacao_bacharelado.pdf"),
        ("padrao_resposta", "2021_PR_sistemas_de_informacao_bacharelado.pdf"),
        ("prova", "2021_PV_sistemas_de_informacao_bacharelado.pdf"),
    ]
    assert all(d.curso == "Sistemas de Informação" and d.grau == "bacharelado" for d in docs)


# --------------------------------------------------------------------------- #
# mídia e classificação (RF04, RF05)
# --------------------------------------------------------------------------- #
def test_para_latex():
    assert md.para_latex("x² + y² ≤ r²") == r"x^{2} + y^{2} \leq r^{2}"
    assert r"\sqrt{2}" in md.para_latex("√2 × π")
    assert md.parece_formula(Linha(1, 0, 0, 100, 12, "x² + y² ≤ r²", 12.0))
    assert not md.parece_formula(Linha(1, 0, 0, 400, 12, "O crescimento da população urbana foi maior que o esperado.", 12.0))


def test_objetos_da_portaria_e_similaridade():
    portaria = (
        "PORTARIA Nº 387, DE 23 DE AGOSTO DE 2021 Dispõe sobre diretrizes de prova e componentes específicos da "
        "área de Sistemas de Informação, modalidade Bacharelado, no âmbito do Enade. " + "x " * 200 +
        "Art. 7º A prova do Enade 2021, no componente específico da área de Sistemas de Informação, tomará como "
        "referencial os conteúdos que contemplam: I - Banco de dados; II - Engenharia de software; "
        "III - Redes de computadores; IV - Gestão de projetos. Art. 8º Esta Portaria entra em vigor."
    )
    objetos = cl.extrair_objetos_da_portaria(portaria)
    assert objetos == ["Banco de dados", "Engenharia de software", "Redes de computadores", "Gestão de projetos"]
    escolhidos = cl.objetos_por_similaridade(
        "Considere um banco de dados relacional em que a tabela de dados de clientes foi normalizada.", objetos
    )
    assert escolhidos == ["Banco de dados"]
    assert cl.objetos_por_similaridade("Texto sobre poesia modernista brasileira.", objetos) == []


def test_temas_fg():
    assert "Meio ambiente e sustentabilidade" in cl.temas_fg(
        "O desmatamento da Amazônia agrava o aquecimento global e ameaça a biodiversidade."
    )


# --------------------------------------------------------------------------- #
# ponta a ponta com PDFs sintéticos (RF02, RF03, RF06, RF10)
# --------------------------------------------------------------------------- #
def _pdf(caminho, paginas: list[list[str]]):
    doc = pymupdf.open()
    for linhas in paginas:
        page = doc.new_page(width=595, height=842)
        y = 90
        for t in linhas:
            if t:
                page.insert_text((60, y), t, fontsize=11, fontname="helv")
            y += 16 if t else 14
    doc.save(caminho)
    doc.close()


@pytest.fixture()
def acervo(tmp_path):
    raw = tmp_path / "raw" / "2021"
    raw.mkdir(parents=True)
    _pdf(raw / "2021_PV_teste.pdf", [
        ["Caderno de prova"],
        ["FORMACAO GERAL", "QUESTAO 01", "Texto de apoio sobre cidadania e direitos humanos no Brasil.", "",
         "Com base no texto, assinale a opcao correta.", "",
         "(A) primeira.", "(B) segunda.", "(C) terceira.", "(D) quarta.", "(E) quinta.", "", "",
         "QUESTAO 02", "Outro enunciado sobre etica.", "",
         "(A) um.", "(B) dois.", "(C) tres.", "(D) quatro.", "(E) cinco."],
        ["COMPONENTE ESPECIFICO", "QUESTAO DISCURSIVA 3", "Explique o conceito de indice invertido."],
    ])
    _pdf(raw / "2021_GB_teste.pdf", [["GABARITO", "QUESTAO 1", "C", "QUESTAO 2", "ANULADA"]])
    prova = {"ano": 2021, "curso": "Sistemas de Informação", "curso_slug": "teste", "grau": "bacharelado",
             "tipo_doc": "prova", "url": "https://exemplo/prova.pdf", "arquivo": "2021_PV_teste.pdf", "sha256": None}
    gab = {"arquivo": "2021_GB_teste.pdf", "url": "https://exemplo/gab.pdf"}
    ctx = {"dados": str(tmp_path), "gabaritos": {(2021, "teste"): gab}, "padroes": {}, "mapas": {},
           "diretrizes": cl.IndiceDiretrizes(), "recortar": False, "carimbo": "2026-01-01T00:00:00+00:00",
           "llm": False, "llm_classificar": False, "llm_restantes": 0}
    return prova, ctx


def test_ponta_a_ponta(acervo):
    prova, ctx = acervo
    questoes, est = extrair_prova(prova, ctx)
    por_id = {q["id"]: q for q in questoes}
    assert sorted(por_id) == ["2021-teste-d3", "2021-teste-q01", "2021-teste-q02"]
    q1, q2, d3 = por_id["2021-teste-q01"], por_id["2021-teste-q02"], por_id["2021-teste-d3"]
    # gabarito e anulada (RF03): a anulada é sinalizada, não descartada
    assert q1["gabarito"] == "C" and q1["anulada"] is False
    assert q2["gabarito"] is None and q2["anulada"] is True
    assert d3["tipo_questao"] == "discursiva" and d3["alternativas"] == [] and d3["gabarito"] is None
    # metadados e rastreabilidade (RF05, RF06)
    assert (q1["componente"], d3["componente"]) == ("FG", "CE")
    assert q1["area"] == "Computação e TI" and q1["ano"] == 2021
    assert q1["origem"]["pdf"] == "2021_PV_teste.pdf" and q1["origem"]["pagina_inicial"] == 2
    assert d3["origem"]["pagina_inicial"] == 3 and len(q1["origem"]["sha256"]) == 64
    assert q1["gabarito_origem"] == {"pdf": "2021_GB_teste.pdf", "url": "https://exemplo/gab.pdf", "pagina": 1}
    assert [a["letra"] for a in q1["alternativas"]] == list("ABCDE")
    assert est["extraidas"] == 3 and est["anuladas"] == 1 and est["esperadas_objetivas"] == 2
    # todas passam no contrato
    for q in questoes:
        Questao.model_validate(q)


def test_saida_deterministica(acervo):
    """Reprocessar o mesmo PDF gera exatamente os mesmos ids e o mesmo conteúdo (RF10)."""
    prova, ctx = acervo
    a, _ = extrair_prova(prova, ctx)
    b, _ = extrair_prova(prova, ctx)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    assert Questao.montar_id(2021, "teste", "Q01") == "2021-teste-q01"


def test_gabarito_de_pdf(acervo):
    prova, ctx = acervo
    g = ler_gabarito(f"{ctx['dados']}/raw/2021/2021_GB_teste.pdf")
    assert g.respostas == {1: "C"} and g.anuladas == {2}


def test_leitura_em_duas_colunas(tmp_path):
    """A coluna esquerda inteira é lida antes da direita."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    for i in range(12):
        page.insert_text((40, 100 + 14 * i), f"esquerda linha {i:02d} com texto suficiente para a coluna", fontsize=9)
        page.insert_text((310, 100 + 14 * i), f"direita linha {i:02d} com texto suficiente para a coluna", fontsize=9)
    caminho = tmp_path / "colunas.pdf"
    doc.save(caminho)
    doc.close()
    d = pymupdf.open(caminho)
    (p,) = ler_documento(d)
    textos = [l.texto for l in p.linhas]
    assert p.duas_colunas
    assert textos[:12] == [f"esquerda linha {i:02d} com texto suficiente para a coluna" for i in range(12)]
    assert textos[12].startswith("direita linha 00")


def test_titulo_so_com_numero_2005():
    """Cesgranrio 2004–2005: o título é só o número; vale apenas o próximo da sequência."""
    paginas = numerar([pagina(1, [
        "FORMAÇÃO GERAL", "QUESTÕES DE MÚLTIPLA ESCOLHA de 1 a 2",
        "1", "A população da cidade cresceu", "15", "por cento no período.", "",
        "(A) a", "(B) b", "(C) c", "(D) d", "(E) e", "", "",
        "2. Enunciado na mesma linha do número.", "",
        "(A) a", "(B) b", "(C) c", "(D) d", "(E) e", "", "",
        "QUESTÕES DISCURSIVAS DE 1 A 1", "1", "Explique o fenômeno descrito.",
    ])])
    assert segmentar(paginas) == []  # sem o modo, nenhum título é reconhecido
    qs = segmentar(paginas, so_numero=True)
    assert [(q.rotulo, q.tipo) for q in qs] == [("Q01", "objetiva"), ("Q02", "objetiva"), ("D1", "discursiva")]
    assert "15" in qs[0].enunciado  # número solto no texto não abriu outra questão
    assert qs[1].enunciado == "Enunciado na mesma linha do número."


def test_alternativas_em_grade():
    """Duas colunas de alternativas lidas linha a linha: A/D, B/E, C."""
    paginas = numerar([pagina(1, [
        "QUESTÃO 11", "Estão CORRETAS somente as afirmativas", "",
        "A) I e II. D) II e IV.",
        "B) I e III. E) III e IV.",
        "C) I, III e IV.",
    ])])
    (q,) = segmentar(paginas)
    assert q.alternativas == [
        ("A", "I e II."), ("B", "I e III."), ("C", "I, III e IV."), ("D", "II e IV."), ("E", "III e IV."),
    ]
    assert q.enunciado == "Estão CORRETAS somente as afirmativas"


def test_hifenizacao_desfeita_na_alternativa():
    paginas = numerar([pagina(1, [
        "QUESTÃO 12", "Enunciado.", "",
        "(A) a garantia de uma alimentação rica em vitaminas e mi-", "nerais, que permite a recuperação.",
        "(B) b", "(C) c", "(D) d", "(E) e",
    ])])
    (q,) = segmentar(paginas)
    assert q.alternativas[0][1] == "a garantia de uma alimentação rica em vitaminas e minerais, que permite a recuperação."


def test_questionario_sem_titulo_no_fim_do_caderno():
    """Quando o título do questionário é imagem, a numeração que recomeça no fim denuncia."""
    corpo = lambda n: [f"QUESTÃO {n:02d}", "Enunciado.", "", "(A) a", "(B) b", "(C) c", "(D) d", "(E) e"]  # noqa: E731
    paginas = numerar([pagina(i, corpo(i)) for i in range(1, 7)] + [
        pagina(7, ["QUESTÃO 01", "Qual o grau de dificuldade?", "(A) a", "(B) b", "(C) c", "(D) d", "(E) e",
                   "QUESTÃO 02", "Outra pergunta de percepção", "(A) a", "(B) b", "(C) c", "(D) d", "(E) e"]),
    ])
    assert [q.rotulo for q in segmentar(paginas)] == ["Q01", "Q02", "Q03", "Q04", "Q05", "Q06"]


def test_curadoria_mermaid_e_idempotente_e_respeita_o_contrato():
    from enade.extracao import curadoria
    from enade.schema import Midia

    curadas = curadoria._curadas()
    assert curadas, "o arquivo de mídias curadas deve existir"
    for qid, midias in curadas.items():
        for m in midias:
            Midia(**m)  # cada entrada precisa ser válida no contrato
            assert m["formato"] == "mermaid" and m["metodo"].startswith("llm-assistido")
        q = {"id": qid, "midias": []}
        assert curadoria.aplicar(q) == len(midias)
        assert curadoria.aplicar(q) == 0  # segunda aplicação não duplica
        assert len(q["midias"]) == len(midias)


def test_caderno_compartilhado_fica_so_com_o_bloco_da_habilitacao():
    from types import SimpleNamespace

    from enade.extracao.pipeline import bloco_da_habilitacao, cadernos_compartilhados
    from enade.extracao.segmentador import QuestaoBruta
    from enade.extracao.texto import Linha

    provas = [
        {"ano": 2009, "sha256": "abc", "curso": "Comunicação Social - Jornalismo", "curso_slug": "cs-jornalismo"},
        {"ano": 2009, "sha256": "abc", "curso": "Comunicação Social - Relações Públicas", "curso_slug": "cs-rp"},
        {"ano": 2009, "sha256": "zzz", "curso": "Direito", "curso_slug": "direito"},
    ]
    cad = cadernos_compartilhados(provas)
    assert cad == {(2009, "cs-jornalismo"): "Jornalismo", (2009, "cs-rp"): "Relações Públicas"}

    def linha(pagina, texto):
        return Linha(pagina, 50, 50, 300, 62, texto, 10.0)

    def q(numero, pagina, duplicada=0):
        return QuestaoBruta("objetiva", numero, titulo=linha(pagina, f"QUESTÃO {numero}"), duplicada=duplicada)

    def caderno():  # 1-2 comuns; 3-4 repetidas em dois blocos (Jornalismo na pág. 3, Relações Públicas na 4)
        return [q(1, 1), q(2, 2), q(3, 3), q(4, 3), q(3, 4, 1), q(4, 4, 1)]

    paginas = [
        SimpleNamespace(numero=1, linhas=[linha(1, "FORMAÇÃO GERAL")]),
        SimpleNamespace(numero=2, linhas=[linha(2, "COMPONENTE ESPECÍFICO/COMUM")]),
        SimpleNamespace(numero=3, linhas=[linha(3, "COMPONENTE ESPECÍFICO/JORNALISMO")]),
        SimpleNamespace(numero=4, linhas=[linha(4, "COMPONENTE ESPECÍFICO/ RELAÇÕES PÚBLICAS")]),
    ]
    jor = bloco_da_habilitacao(caderno(), paginas, "Jornalismo")
    assert [(x.numero, x.paginas[0], x.rotulo) for x in jor] == [(1, 1, "Q01"), (2, 2, "Q02"), (3, 3, "Q03"), (4, 3, "Q04")]
    rp = bloco_da_habilitacao(caderno(), paginas, "Relações Públicas")
    assert [(x.numero, x.paginas[0], x.rotulo) for x in rp] == [(1, 1, "Q01"), (2, 2, "Q02"), (3, 4, "Q03"), (4, 4, "Q04")]
    # habilitação sem cabeçalho correspondente: nada é descartado
    assert len(bloco_da_habilitacao(caderno(), paginas, "Cinema")) == 6
