"""Serviço produtor (RF07): publica no Kafka as questões estruturadas pelo extrator.

    python -m enade.produtor                 # publica data/processed/**/*.jsonl ainda não publicados
    python -m enade.produtor --semear        # idem; se não houver nada extraído, publica ./amostra
    python -m enade.produtor --forcar        # republica tudo (o índice não duplica: id determinístico)
    python -m enade.produtor --anos 2021 2023

Garantias:
  * chave da mensagem = id da questão -> mesma partição sempre -> ordem por questão;
  * acks=all + idempotência (ver kafka_io) -> sem perda e sem duplicata por retry;
  * um arquivo só é marcado como publicado depois que TODAS as suas mensagens foram
    confirmadas pelos brokers; se o processo cair no meio, a próxima execução republica
    o arquivo inteiro e o consumidor/índice absorve as repetições (RF09/RF10).
O produtor não filtra conteúdo inválido: quem decide é o consumidor, que valida contra
o contrato e desvia o que não passa para a DLQ (RF11).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from .config import CFG
from .kafka_io import criar_produtor
from .registro import configurar, ev
from .schema import VERSAO_ESQUEMA

log = configurar("produtor")


def _sha256(caminho: Path) -> str:
    h = hashlib.sha256()
    with caminho.open("rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


class Livro:
    """Registro local de arquivos já publicados (caminho -> sha256)."""

    def __init__(self, caminho: Path):
        self.caminho = caminho
        self.dados: dict[str, str] = {}
        if caminho.exists():
            self.dados = json.loads(caminho.read_text(encoding="utf-8"))

    def ja_publicado(self, chave: str, sha: str) -> bool:
        return self.dados.get(chave) == sha

    def marcar(self, chave: str, sha: str) -> None:
        self.dados[chave] = sha
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.caminho.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.dados, indent=1, sort_keys=True), encoding="utf-8")
        tmp.replace(self.caminho)  # troca atômica: nunca fica um livro pela metade


def _listar(base: Path, anos: list[int] | None) -> list[Path]:
    arquivos = sorted(p for p in base.rglob("*.jsonl") if not p.name.startswith("_"))
    if anos:
        arquivos = [p for p in arquivos if p.parent.name.isdigit() and int(p.parent.name) in anos]
    return arquivos


def publicar(arquivos: list[Path], raiz: Path, livro: Livro | None, forcar: bool) -> dict:
    produtor = criar_produtor()
    trava = threading.Lock()
    cont = {"enviadas": 0, "confirmadas": 0, "falhas": 0, "arquivos": 0, "pulados": 0}
    inicio = time.monotonic()

    for arq in arquivos:
        chave_livro = str(arq.relative_to(raiz))
        sha = _sha256(arq)
        if livro and not forcar and livro.ja_publicado(chave_livro, sha):
            cont["pulados"] += 1
            continue

        falhas_arquivo = [0]

        def _ok(_meta):
            with trava:
                cont["confirmadas"] += 1

        def _erro(exc, _f=falhas_arquivo):
            with trava:
                cont["falhas"] += 1
                _f[0] += 1
            ev(log, "falha de entrega", 40, erro=repr(exc))

        with arq.open("rb") as f:
            for n_linha, bruta in enumerate(f, 1):
                bruta = bruta.strip()
                if not bruta:
                    continue
                chave = None
                try:
                    chave = json.loads(bruta).get("id")
                except Exception:
                    pass  # não é JSON: segue assim mesmo, o consumidor manda para a DLQ
                cabecalhos = [
                    ("versao_esquema", str(VERSAO_ESQUEMA).encode()),
                    ("arquivo", chave_livro.encode()),
                    ("linha", str(n_linha).encode()),
                ]
                produtor.send(CFG.topico_questoes, key=chave, value=bruta, headers=cabecalhos) \
                    .add_callback(_ok).add_errback(_erro)
                cont["enviadas"] += 1

        produtor.flush(timeout=180)  # só segue quando os brokers confirmaram o arquivo todo
        if falhas_arquivo[0] == 0:
            if livro:
                livro.marcar(chave_livro, sha)
            cont["arquivos"] += 1
        else:
            ev(log, "arquivo NÃO marcado como publicado", 40, arquivo=chave_livro, falhas=falhas_arquivo[0])

    produtor.flush(timeout=180)
    produtor.close()
    dur = time.monotonic() - inicio
    cont["segundos"] = round(dur, 3)
    cont["msgs_por_s"] = round(cont["confirmadas"] / dur, 1) if dur > 0 else 0.0
    return cont


def _topico_vazio() -> bool:
    """True se o tópico de questões nunca recebeu mensagem (cluster novo ou volumes apagados).

    O fim de uma partição não regride com a retenção; só é zero em tópico recém-criado.
    """
    from kafka import TopicPartition

    from .kafka_io import criar_consumidor

    consumidor = None
    try:
        consumidor = criar_consumidor(group_id=None)  # sem grupo: apenas consulta offsets
        partes = [TopicPartition(CFG.topico_questoes, p)
                  for p in (consumidor.partitions_for_topic(CFG.topico_questoes) or [])]
        return bool(partes) and sum(consumidor.end_offsets(partes).values()) == 0
    except Exception:  # noqa: BLE001 - na dúvida, respeita o livro
        return False
    finally:
        if consumidor is not None:
            consumidor.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Publica questões do ENADE no Kafka")
    ap.add_argument("--dados", default=CFG.dados_dir)
    ap.add_argument("--anos", type=int, nargs="*")
    ap.add_argument("--arquivo", action="append", help="publica um .jsonl específico (pode repetir)")
    ap.add_argument("--forcar", action="store_true", help="ignora o livro de publicados")
    ap.add_argument("--semear", action="store_true", help="sem dados extraídos, publica /amostra")
    args = ap.parse_args(argv)

    dados = Path(args.dados)
    livro = Livro(dados / "estado" / "publicados.json")
    if livro.dados and not args.forcar and not args.arquivo and _topico_vazio():
        # o livro fica no disco do hospedeiro e sobrevive a um "docker compose down -v";
        # se o tópico está vazio, ele descreve um cluster que não existe mais
        ev(log, "tópico vazio: ignorando o registro de arquivos já publicados", arquivos=len(livro.dados))
        livro.dados = {}

    if args.arquivo:
        arquivos, raiz = [Path(a) for a in args.arquivo], Path("/")
        livro = None
    else:
        raiz = dados / "processed"
        arquivos = _listar(raiz, args.anos) if raiz.exists() else []
        if not arquivos and args.semear:
            raiz = Path("/amostra")
            arquivos = _listar(raiz, None)
            ev(log, "nenhum dado extraído; publicando a amostra versionada", arquivos=len(arquivos))

    if not arquivos:
        ev(log, "nada a publicar")
        return 0

    resumo = publicar(arquivos, raiz, livro, args.forcar)
    resumo["topico"] = CFG.topico_questoes
    resumo["fim"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    ev(log, "publicação concluída", **resumo)
    try:
        estado = dados / "estado"
        estado.mkdir(parents=True, exist_ok=True)
        (estado / "ultima_publicacao.json").write_text(json.dumps(resumo, indent=1), encoding="utf-8")
    except OSError:
        pass
    return 1 if resumo["falhas"] else 0


if __name__ == "__main__":
    sys.exit(main())
