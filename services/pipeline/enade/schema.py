"""Contrato de dados da plataforma.

Este é o formato único de uma questão do ENADE em todas as camadas:
o extrator o produz, o produtor o publica no Kafka, o consumidor o valida
antes de indexar e a API o devolve ao cliente. Qualquer mensagem que não
passe nesta validação vai para o tópico de erro (DLQ).
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

VERSAO_ESQUEMA = 1


def slugificar(texto: str) -> str:
    """'Sistemas de Informação' -> 'sistemas-de-informacao'."""
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", sem_acento.lower()).strip("-")


def hash_conteudo(texto: str) -> str:
    """Impressão digital do texto normalizado.

    Questões de Formação Geral se repetem na prova de todos os cursos de uma
    mesma edição; o hash igual permite agrupar as equivalentes (RF14).
    """
    base = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "", base)
    return hashlib.sha1(base.encode()).hexdigest()[:16]


class _Estrito(BaseModel):
    # campo desconhecido é erro de contrato (vai para a DLQ), igual ao "dynamic: strict" do índice
    model_config = ConfigDict(extra="forbid")


class Alternativa(_Estrito):
    letra: Literal["A", "B", "C", "D", "E"]
    texto: str


class Midia(_Estrito):
    """Conteúdo não textual convertido para um formato estruturado (RF04)."""

    tipo: Literal["tabela", "formula", "diagrama", "imagem"]
    formato: Literal["markdown", "latex", "mermaid", "imagem"]
    # markdown/latex/mermaid: o código-fonte; imagem: caminho relativo do recorte PNG
    conteudo: str
    pagina: int = Field(ge=1)
    descricao: str | None = None
    # como foi obtido: "pymupdf", "heuristica", "llm:<modelo>"
    metodo: str = "pymupdf"


class Origem(_Estrito):
    """Rastreabilidade (RF06): de qual PDF e de quais páginas a questão saiu."""

    pdf: str
    url: str
    sha256: str
    pagina_inicial: int = Field(ge=1)
    pagina_final: int = Field(ge=1)


class OrigemGabarito(_Estrito):
    pdf: str
    url: str
    pagina: int = Field(ge=1)


class Questao(_Estrito):
    id: str
    versao_esquema: int = VERSAO_ESQUEMA

    # --- metadados (RF05) ---
    ano: int = Field(ge=2004, le=2100)
    area: str = Field(min_length=2)
    curso: str = Field(min_length=2)
    curso_slug: str
    grau: Literal["bacharelado", "licenciatura", "tecnologia"] | None = None
    componente: Literal["FG", "CE"]
    tipo_questao: Literal["objetiva", "discursiva"]
    numero: int = Field(ge=1, le=99)
    rotulo: str  # "Q09", "D1"
    objetos_conhecimento: list[str] = []
    competencias: list[str] = []

    # --- conteúdo (RF02) ---
    texto_base: str = ""
    enunciado: str = Field(min_length=1)
    alternativas: list[Alternativa] = []
    gabarito: Literal["A", "B", "C", "D", "E"] | None = None
    anulada: bool = False  # RF03: sinalizada, nunca descartada
    padrao_resposta: str | None = None  # discursivas

    # --- mídia (RF04) ---
    midias: list[Midia] = []
    tem_formula: bool = False
    tem_tabela: bool = False
    tem_imagem: bool = False

    # --- controle ---
    hash_conteudo: str
    origem: Origem
    gabarito_origem: OrigemGabarito | None = None
    extrator_versao: str
    extraido_em: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("id")
    @classmethod
    def _id_valido(cls, v: str) -> str:
        if not re.fullmatch(r"[a-z0-9-]{8,120}", v):
            raise ValueError("id deve conter apenas [a-z0-9-]")
        return v

    @model_validator(mode="after")
    def _coerencia(self) -> "Questao":
        if self.tipo_questao == "discursiva" and self.alternativas:
            raise ValueError("questão discursiva não tem alternativas")
        if self.tipo_questao == "discursiva" and self.gabarito:
            raise ValueError("questão discursiva não tem gabarito de letra")
        if self.origem.pagina_final < self.origem.pagina_inicial:
            raise ValueError("pagina_final menor que pagina_inicial")
        return self

    @staticmethod
    def montar_id(ano: int, curso_slug: str, rotulo: str) -> str:
        """Id determinístico: reprocessar o mesmo PDF gera o mesmo id (RF10)."""
        return f"{ano}-{curso_slug}-{rotulo.lower()}"
