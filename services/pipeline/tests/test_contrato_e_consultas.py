"""Testes do contrato de dados (o que o consumidor aceita) e da montagem das consultas."""
import pytest
from pydantic import ValidationError

from enade.api import consultas as C
from enade.schema import Questao, hash_conteudo, slugificar


def _questao(**mudancas) -> dict:
    base = dict(
        id="2021-sistemas-de-informacao-q09", ano=2021, area="Computação e TI", curso="Sistemas de Informação",
        curso_slug="sistemas-de-informacao", grau="bacharelado", componente="CE", tipo_questao="objetiva",
        numero=9, rotulo="Q09", enunciado="Assinale a opção correta.",
        alternativas=[{"letra": l, "texto": f"opção {l}"} for l in "ABCDE"], gabarito="C",
        hash_conteudo=hash_conteudo("Assinale a opção correta."),
        origem={"pdf": "p.pdf", "url": "https://x/p.pdf", "sha256": "0" * 64, "pagina_inicial": 12, "pagina_final": 13},
        extrator_versao="teste",
    )
    base.update(mudancas)
    return base


def test_questao_valida():
    q = Questao.model_validate(_questao())
    assert q.gabarito == "C" and not q.anulada and q.origem.pagina_inicial == 12


def test_id_e_deterministico():
    assert Questao.montar_id(2021, slugificar("Sistemas de Informação"), "Q09") == "2021-sistemas-de-informacao-q09"


def test_hash_ignora_acento_caixa_e_espacos():
    assert hash_conteudo("A Ética  profissional.") == hash_conteudo("a etica profissional")


@pytest.mark.parametrize("mudancas", [
    {"ano": 1999},                                  # fora do intervalo do ENADE
    {"componente": "XX"},                           # só FG ou CE
    {"campo_inesperado": 1},                        # contrato estrito
    {"tipo_questao": "discursiva"},                 # discursiva não tem alternativas nem letra
    {"gabarito": "F"},
    {"enunciado": ""},
    {"origem": {"pdf": "p.pdf", "url": "u", "sha256": "0", "pagina_inicial": 5, "pagina_final": 4}},
    {"id": "Com Espaço"},
])
def test_violacoes_de_contrato_sao_rejeitadas(mudancas):
    with pytest.raises(ValidationError):
        Questao.model_validate(_questao(**mudancas))


def test_anulada_e_mantida_sem_gabarito():
    q = Questao.model_validate(_questao(anulada=True, gabarito=None))
    assert q.anulada and q.gabarito is None


def test_filtros_combinaveis():
    f = C.filtros(area=["Saúde"], curso=None, ano=[2019, 2021], ano_de=None, ano_ate=None, tipo="objetiva",
                  componente="FG", competencia=["Ética"], objeto=None, anulada=False, com_midia=None)
    assert {"terms": {"ano": [2019, 2021]}} in f and {"term": {"componente": "FG"}} in f and len(f) == 6


def test_estudante_nao_recebe_campos_restritos():
    estudante = C.corpo_busca("ética", [], 1, 10, "relevancia", professor=False, agrupar=False)
    professor = C.corpo_busca("ética", [], 1, 10, "relevancia", professor=True, agrupar=False)
    assert set(C.CAMPOS_RESTRITOS) <= set(estudante["_source"]["excludes"])
    assert not set(C.CAMPOS_RESTRITOS) & set(professor["_source"]["excludes"])


def test_busca_com_texto_tem_destaque_e_paginacao():
    corpo = C.corpo_busca("banco de dados", [], pagina=3, tamanho=20, ordenar="relevancia", professor=False, agrupar=False)
    assert corpo["from"] == 40 and corpo["size"] == 20 and "enunciado" in corpo["highlight"]["fields"]


def test_agrupar_usa_collapse_pelo_hash():
    corpo = C.corpo_busca("ética", [], 1, 10, "relevancia", professor=False, agrupar=True)
    assert corpo["collapse"]["field"] == "hash_conteudo" and "grupos" in corpo["aggs"]


def test_busca_vazia_lista_tudo_sem_destaque():
    corpo = C.corpo_busca(None, [], 1, 10, "ano_desc", professor=False, agrupar=False)
    assert corpo["query"]["bool"]["must"] == [{"match_all": {}}] and "highlight" not in corpo
