"""Serviço consumidor (RF08): lê o tópico de questões e indexa no Elasticsearch.

Semântica de entrega: pelo-menos-uma-vez + escrita idempotente = efeito de exatamente-uma-vez.
  1. poll() traz um lote (o offset NÃO é confirmado automaticamente);
  2. cada mensagem é validada contra o contrato (schema.Questao);
       inválida  -> tópico de erro (DLQ) com o motivo, e o fluxo continua (RF11);
  3. as válidas vão num _bulk com _id = id da questão: reprocessar regrava o mesmo
     documento em vez de criar outro (RF10);
  4. só depois de o ES confirmar o lote e a DLQ confirmar as rejeitadas o offset é
     commitado. Se o processo, o broker ou o ES caírem antes disso, o lote é relido
     do último offset confirmado (RF09) - nada se perde e nada duplica.
Se o Elasticsearch estiver fora, o consumidor pausa as partições e fica tentando com
recuo exponencial, sem avançar offset.
"""
from __future__ import annotations

import base64
import json
import signal
import socket
import time
from datetime import datetime, timezone

import redis
from kafka.errors import CommitFailedError, KafkaError
from prometheus_client import Counter, Gauge, Histogram, start_http_server
from pydantic import ValidationError

from .config import CFG, CHAVE_GERACAO_CACHE, CHAVE_STATUS_CONSUMIDOR
from .es import ClienteES, ErroES, ESIndisponivel
from .kafka_io import criar_consumidor, criar_produtor
from .registro import configurar, ev
from .schema import Questao

log = configurar("consumidor")
INSTANCIA = socket.gethostname()

M_INDEXADOS = Counter("enade_docs_indexados_total", "Documentos confirmados pelo Elasticsearch")
M_DLQ = Counter("enade_docs_dlq_total", "Mensagens desviadas para a DLQ", ["motivo"])
M_LOTE = Histogram("enade_bulk_segundos", "Duração de cada _bulk", buckets=(.05, .1, .25, .5, 1, 2.5, 5, 10))
M_LAG = Gauge("enade_consumidor_lag", "Mensagens ainda não processadas nas partições atribuídas")
M_RETENTATIVAS = Counter("enade_es_retentativas_total", "Retentativas por indisponibilidade do ES")


class Consumidor:
    def __init__(self) -> None:
        self.es = ClienteES(timeout=30)
        self.consumidor = criar_consumidor(CFG.topico_questoes, client_id=f"indexador-{INSTANCIA}")
        self.dlq = criar_produtor(client_id=f"dlq-{INSTANCIA}")
        self.redis = redis.Redis.from_url(CFG.redis_url, socket_timeout=2, decode_responses=True)
        self.rodando = True
        self.total_ok = 0
        self.total_dlq = 0

    # ------------------------------------------------------------------ DLQ
    def _para_dlq(self, msg, motivo: str, detalhe: str) -> None:
        try:
            original = msg.value.decode("utf-8")
        except UnicodeDecodeError:
            original = "base64:" + base64.b64encode(msg.value).decode()
        envelope = {
            "motivo": motivo,
            "detalhe": detalhe[:2000],
            "origem": {"topico": msg.topic, "particao": msg.partition, "offset": msg.offset},
            "rejeitada_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "consumidor": INSTANCIA,
            "original": original,
        }
        self.dlq.send(
            CFG.topico_dlq,
            key=msg.key,
            value=json.dumps(envelope, ensure_ascii=False).encode(),
            headers=[("motivo", motivo.encode())],
        )
        M_DLQ.labels(motivo).inc()
        self.total_dlq += 1
        ev(log, "mensagem desviada para a DLQ", 30, motivo=motivo, particao=msg.partition,
           offset=msg.offset, detalhe=detalhe[:200])

    # ------------------------------------------------------------- validação
    def _validar(self, msg) -> dict | None:
        try:
            bruto = json.loads(msg.value)
        except (ValueError, UnicodeDecodeError) as e:
            self._para_dlq(msg, "json_invalido", str(e))
            return None
        if not isinstance(bruto, dict):
            self._para_dlq(msg, "json_invalido", "a mensagem não é um objeto JSON")
            return None
        try:
            q = Questao.model_validate(bruto)
        except ValidationError as e:
            resumo = "; ".join(f"{'.'.join(map(str, er['loc']))}: {er['msg']}" for er in e.errors()[:6])
            self._para_dlq(msg, "contrato_violado", resumo)
            return None
        doc = q.model_dump(mode="json")
        doc["indexado_em"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        doc["kafka"] = {"topico": msg.topic, "particao": msg.partition, "offset": msg.offset}
        return doc

    # ------------------------------------------------------------ indexação
    def _manter_vivo(self) -> None:
        """Durante a espera pelo ES: pausa as partições e continua no grupo."""
        atribuicao = self.consumidor.assignment()
        if atribuicao:
            self.consumidor.pause(*atribuicao)
            self.consumidor.poll(timeout_ms=0)
            self.consumidor.resume(*atribuicao)

    def _indexar(self, pares: list[tuple[object, dict]]) -> int:
        """Devolve quantos documentos o ES confirmou. Não retorna enquanto o ES não aceitar o lote."""
        pendentes = pares
        espera = 1.0
        confirmados = 0
        while pendentes and self.rodando:
            try:
                t0 = time.monotonic()
                resp = self.es.bulk(({"index": {"_id": d["id"]}}, d) for _, d in pendentes)
                M_LOTE.observe(time.monotonic() - t0)
            except (ESIndisponivel, ErroES) as e:
                if isinstance(e, ErroES) and e.status not in (401, 403, 408, 429, 500, 502, 503, 504):
                    raise
                M_RETENTATIVAS.inc()
                ev(log, "Elasticsearch indisponível; novo intento sem avançar offset", 30,
                   espera_s=espera, erro=str(e)[:200])
                self._dormir(espera)
                espera = min(espera * 2, 30.0)
                continue

            tentar_de_novo = []
            for (msg, doc), item in zip(pendentes, resp.get("items", [])):
                r = item.get("index", {})
                status = r.get("status", 500)
                if status < 300:
                    confirmados += 1
                elif status in (429, 500, 502, 503, 504):
                    tentar_de_novo.append((msg, doc))  # shard ocupado/realocando
                else:
                    # rejeição definitiva (ex.: mapeamento estrito): não adianta repetir
                    self._para_dlq(msg, "rejeitada_pelo_indice", json.dumps(r.get("error", {}), ensure_ascii=False))
            pendentes = tentar_de_novo
            if pendentes:
                M_RETENTATIVAS.inc()
                self._dormir(espera)
                espera = min(espera * 2, 30.0)
        return confirmados

    def _dormir(self, segundos: float) -> None:
        fim = time.monotonic() + segundos
        while self.rodando and time.monotonic() < fim:
            self._manter_vivo()
            time.sleep(min(0.5, max(0.0, fim - time.monotonic())))

    # ------------------------------------------------------------- telemetria
    def _lag(self) -> int:
        try:
            atribuicao = list(self.consumidor.assignment())
            if not atribuicao:
                return 0
            fins = self.consumidor.end_offsets(atribuicao)
            return int(sum(max(0, fins[tp] - (self.consumidor.position(tp) or 0)) for tp in atribuicao))
        except KafkaError:
            return -1

    def _publicar_status(self, indexados: int, docs_s: float) -> None:
        lag = self._lag()
        M_LAG.set(max(lag, 0))
        try:
            if indexados:
                self.redis.incr(CHAVE_GERACAO_CACHE)  # invalida o cache de buscas (RF18)
            chave = f"{CHAVE_STATUS_CONSUMIDOR}:{INSTANCIA}"
            self.redis.hset(chave, mapping={
                "instancia": INSTANCIA,
                "indexados_total": self.total_ok,
                "dlq_total": self.total_dlq,
                "lag": lag,
                "docs_por_s_ultimo_lote": round(docs_s, 1),
                "particoes": ",".join(str(tp.partition) for tp in sorted(self.consumidor.assignment(),
                                                                         key=lambda t: t.partition)),
                "atualizado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            })
            self.redis.expire(chave, 60)
        except redis.RedisError as e:
            ev(log, "Redis indisponível (segue sem invalidar cache)", 30, erro=str(e)[:120])

    # ------------------------------------------------------------------ laço
    def executar(self) -> None:
        ev(log, "consumidor iniciado", topico=CFG.topico_questoes, grupo=CFG.grupo, instancia=INSTANCIA)
        ocioso_desde = time.monotonic()
        while self.rodando:
            lote = self.consumidor.poll(timeout_ms=1000, max_records=500)
            mensagens = [m for msgs in lote.values() for m in msgs]
            if not mensagens:
                if time.monotonic() - ocioso_desde > 10:
                    self._publicar_status(0, 0.0)
                    ocioso_desde = time.monotonic()
                continue

            t0 = time.monotonic()
            validos = [(m, d) for m in mensagens if (d := self._validar(m)) is not None]
            # a mesma questão pode aparecer 2x no lote (reenvio): vale a última
            unicos = list({d["id"]: (m, d) for m, d in validos}.values())
            confirmados = self._indexar(unicos) if unicos else 0
            if not self.rodando and confirmados < len(unicos):
                break  # desligando no meio de um lote: não commita; será relido
            self.dlq.flush(timeout=60)
            try:
                self.consumidor.commit()
            except CommitFailedError:
                # houve rebalanceamento: outra instância relê o lote; o _id garante que não duplica
                ev(log, "commit recusado por rebalanceamento; lote será relido", 30)
                continue

            dur = time.monotonic() - t0
            self.total_ok += confirmados
            M_INDEXADOS.inc(confirmados)
            docs_s = confirmados / dur if dur > 0 else 0.0
            self._publicar_status(confirmados, docs_s)
            ocioso_desde = time.monotonic()
            ev(log, "lote indexado", lidas=len(mensagens), indexadas=confirmados,
               dlq=len(mensagens) - len(validos), ms=round(dur * 1000), docs_por_s=round(docs_s, 1),
               total=self.total_ok)

        ev(log, "encerrando", total_indexado=self.total_ok, total_dlq=self.total_dlq)
        try:
            self.dlq.flush(timeout=30)
            self.dlq.close()
            self.consumidor.close()
        except KafkaError:
            pass

    def parar(self, *_):
        self.rodando = False


def main() -> None:
    try:
        start_http_server(9108)
    except OSError:
        pass
    c = Consumidor()
    signal.signal(signal.SIGTERM, c.parar)
    signal.signal(signal.SIGINT, c.parar)
    c.executar()


if __name__ == "__main__":
    main()
