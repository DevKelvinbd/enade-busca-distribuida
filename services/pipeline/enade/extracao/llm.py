"""Gancho opcional de LLM multimodal (RF04/RF05).

Só é ativado quando ``ANTHROPIC_API_KEY`` existe no ambiente e o pacote
``anthropic`` está instalado (``pip install anthropic``). Sem isso o pipeline
roda inteiro com PyMuPDF e heurísticas — nenhuma etapa depende do LLM.

O que faz quando ativo:
  * ``converter_figura``: recebe o recorte PNG de uma figura e devolve a versão
    estruturada — diagrama em Mermaid, tabela em Markdown ou fórmula em LaTeX.
  * ``classificar_questao`` (``LLM_CLASSIFICAR=1``): escolhe objetos de
    conhecimento e competências dentre listas fechadas de candidatos.

Variáveis: ``LLM_MODELO`` (padrão ``claude-opus-5-5``), ``LLM_MAX_FIGURAS``
(teto de figuras convertidas por prova; padrão 40, para limitar custo).
Cada resposta fica em cache por hash da imagem e o consumo de tokens é
acumulado em ``processed/_uso_llm.jsonl`` para estimar o custo no relatório.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path

MODELO_PADRAO = "claude-opus-5-5"

_ESQUEMA_FIGURA = {
    "type": "object",
    "properties": {
        "tipo": {"type": "string", "enum": ["diagrama", "tabela", "formula", "imagem"]},
        "formato": {"type": "string", "enum": ["mermaid", "markdown", "latex", "nenhum"]},
        "conteudo": {"type": "string"},
        "descricao": {"type": "string"},
    },
    "required": ["tipo", "formato", "conteudo", "descricao"],
    "additionalProperties": False,
}

_INSTRUCAO_FIGURA = (
    "A imagem é um recorte de uma questão do ENADE (prova brasileira de ensino superior). "
    "Converta o conteúdo para um formato de texto estruturado, para que possa ser indexado e "
    "renderizado numa página web:\n"
    "- diagrama, fluxograma, grafo, organograma, UML ou árvore: tipo \"diagrama\", formato \"mermaid\", "
    "com o código Mermaid completo e válido;\n"
    "- tabela: tipo \"tabela\", formato \"markdown\";\n"
    "- fórmula ou expressão matemática: tipo \"formula\", formato \"latex\" (sem os delimitadores $);\n"
    "- fotografia, charge, mapa, gráfico de dados ou qualquer imagem que não caiba nos formatos acima: "
    "tipo \"imagem\", formato \"nenhum\" e conteúdo vazio.\n"
    "Em \"descricao\", descreva em português, em uma ou duas frases, o que a figura mostra. "
    "Transcreva apenas o que está visível; não invente rótulos nem valores."
)

_ESQUEMA_CLASSIFICACAO = {
    "type": "object",
    "properties": {
        "objetos_conhecimento": {"type": "array", "items": {"type": "string"}},
        "competencias": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["objetos_conhecimento", "competencias"],
    "additionalProperties": False,
}


def ativo() -> bool:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return False
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    return True


def modelo() -> str:
    return os.environ.get("LLM_MODELO") or MODELO_PADRAO


def _chamar(conteudo: list[dict], esquema: dict, raiz: Path | None) -> dict | None:
    """Uma chamada com saída estruturada. Devolve None em recusa ou erro (o lote segue)."""
    import anthropic

    cliente = anthropic.Anthropic()
    try:
        # fallbacks="default": se o modelo recusar por política, a própria API
        # refaz o pedido num modelo substituto dentro da mesma chamada
        resposta = cliente.beta.messages.create(
            model=modelo(),
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=[{"role": "user", "content": conteudo}],
            output_config={"format": {"type": "json_schema", "schema": esquema}},
        )
    except anthropic.RateLimitError:
        return None
    except anthropic.APIStatusError:
        return None
    except anthropic.APIConnectionError:
        return None
    if resposta.stop_reason in ("refusal", "max_tokens"):
        return None
    texto = next((b.text for b in resposta.content if b.type == "text"), None)
    if not texto:
        return None
    if raiz is not None:
        (raiz / "processed").mkdir(parents=True, exist_ok=True)
        uso = {
            "modelo": resposta.model,
            "entrada": resposta.usage.input_tokens,
            "saida": resposta.usage.output_tokens,
        }
        with (raiz / "processed" / "_uso_llm.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(uso) + "\n")
    try:
        return json.loads(texto)
    except json.JSONDecodeError:
        return None


def _cache(raiz: Path) -> dict[str, dict]:
    arq = raiz / "processed" / "_cache_llm.jsonl"
    saida: dict[str, dict] = {}
    if arq.exists():
        for linha in arq.read_text(encoding="utf-8").splitlines():
            try:
                d = json.loads(linha)
                saida[d["chave"]] = d["valor"]
            except (json.JSONDecodeError, KeyError):
                continue
    return saida


def converter_figura(png: Path, raiz: Path) -> dict | None:
    """PNG -> {"tipo", "formato", "conteudo", "descricao", "metodo"} ou None."""
    dados = png.read_bytes()
    chave = f"fig:{modelo()}:{hashlib.sha256(dados).hexdigest()}"
    cache = _cache(raiz)
    if chave in cache:
        valor = cache[chave]
    else:
        valor = _chamar(
            [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                             "data": base64.standard_b64encode(dados).decode("ascii")}},
                {"type": "text", "text": _INSTRUCAO_FIGURA},
            ],
            _ESQUEMA_FIGURA,
            raiz,
        )
        if valor is None:
            return None
        with (raiz / "processed" / "_cache_llm.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"chave": chave, "valor": valor}, ensure_ascii=False) + "\n")
    if valor.get("formato") == "nenhum" or not valor.get("conteudo", "").strip():
        return {"tipo": "imagem", "formato": "nenhum", "conteudo": "", "descricao": valor.get("descricao", ""),
                "metodo": f"llm:{modelo()}"}
    return {**valor, "metodo": f"llm:{modelo()}"}


def classificar_questao(texto: str, objetos: list[str], competencias: list[str], raiz: Path) -> dict | None:
    """Escolhe até 2 objetos e até 3 competências dentre os candidatos (listas fechadas)."""
    if not objetos and not competencias:
        return None
    chave = "cls:" + modelo() + ":" + hashlib.sha256(
        json.dumps([texto, objetos, competencias], ensure_ascii=False).encode()
    ).hexdigest()
    cache = _cache(raiz)
    if chave in cache:
        return cache[chave]
    pedido = (
        "Classifique a questão do ENADE abaixo. Escolha, SOMENTE dentre as listas fornecidas e copiando o "
        "texto exato do item, até 2 objetos de conhecimento e até 3 competências que a questão avalia. "
        "Se nenhum item se aplicar, devolva a lista vazia.\n\n"
        f"OBJETOS DE CONHECIMENTO:\n{json.dumps(objetos, ensure_ascii=False)}\n\n"
        f"COMPETÊNCIAS:\n{json.dumps(competencias, ensure_ascii=False)}\n\n"
        f"QUESTÃO:\n{texto}"
    )
    valor = _chamar([{"type": "text", "text": pedido}], _ESQUEMA_CLASSIFICACAO, raiz)
    if valor is None:
        return None
    # só entra o que realmente está nas listas (o modelo não cria rótulos)
    valor = {
        "objetos_conhecimento": [o for o in valor["objetos_conhecimento"] if o in objetos][:2],
        "competencias": [c for c in valor["competencias"] if c in competencias][:3],
    }
    with (raiz / "processed" / "_cache_llm.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"chave": chave, "valor": valor}, ensure_ascii=False) + "\n")
    return valor
