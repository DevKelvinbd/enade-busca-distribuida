"""Mapa curso -> grande área do conhecimento (RF05).

As áreas seguem, de forma simplificada, as grandes áreas CAPES/CNPq, com
"Computação e TI" destacada por ser o recorte de maior interesse da disciplina.
A regra é por palavra-chave sobre o slug do curso; a primeira que casar vence,
por isso as mais específicas vêm antes.
"""
from __future__ import annotations

from ..schema import slugificar

_REGRAS: list[tuple[tuple[str, ...], str]] = [
    (("formacao-geral",), "Formação Geral"),
    (
        (
            "computacao", "sistemas-de-informacao", "sistema-de-informacao", "analise-e-desenvolvimento",
            "redes-de-computadores", "tecnologia-da-informacao",
        ),
        "Computação e TI",
    ),
    (
        (
            "engenharia", "automacao-industrial", "fabricacao-mecanica", "manutencao-industrial",
            "producao-industrial", "construcao-de-edificios", "processos-quimicos", "saneamento",
            "seguranca-do-trabalho", "tecnologia-em-alimentos",
        ),
        "Engenharias",
    ),
    (
        (
            "medicina-veterinaria", "agronomia", "zootecnia", "agronegocio", "agroindustria",
        ),
        "Ciências Agrárias",
    ),
    (
        (
            "medicina", "enfermagem", "farmacia", "fisioterapia", "fonoaudiologia", "nutricao", "odontologia",
            "biomedicina", "terapia-ocupacional", "educacao-fisica", "radiologia", "estetica", "gestao-hospitalar",
        ),
        "Ciências da Saúde",
    ),
    (("ciencias-biologicas", "biologia", "gestao-ambiental"), "Ciências Biológicas"),
    (("matematica", "fisica", "quimica", "estatistica"), "Ciências Exatas e da Terra"),
    (
        (
            "administracao", "ciencias-contabeis", "ciencias-economicas", "direito", "servico-social",
            "turismo", "secretariado", "relacoes-internacionais", "comunicacao-social", "jornalismo",
            "publicidade", "arquivologia", "biblioteconomia", "arquitetura", "design", "gestao", "logistica",
            "marketing", "processos-gerenciais", "comercio-exterior", "gastronomia", "recursos-humanos",
        ),
        "Ciências Sociais Aplicadas",
    ),
    (
        (
            "pedagogia", "normal-superior", "filosofia", "geografia", "historia", "ciencias-sociais",
            "psicologia", "teologia",
        ),
        "Ciências Humanas",
    ),
    (("letras", "musica", "artes", "teatro"), "Linguística, Letras e Artes"),
]


def area_do_curso(curso: str) -> str:
    slug = slugificar(curso)
    for chaves, area in _REGRAS:
        if any(c in slug for c in chaves):
            return area
    return "Multidisciplinar"
