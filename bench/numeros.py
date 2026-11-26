#!/usr/bin/env python3
"""Gera os números do relatório a partir dos dados e dos resultados dos experimentos.

    .venv/bin/python bench/numeros.py            # lê data/, docs/validacao, bench/resultados e a API local

Saídas (todas derivadas; nada é digitado à mão no relatório):
  docs/relatorio/numeros.tex        macros \\nQuestoes, \\pNoventaCincoSem ...
  docs/relatorio/tab-acervo.tex     tabela de volume por edição
  docs/relatorio/tab-qualidade.tex  linhas da tabela de qualidade da extração
  docs/relatorio/tab-latencia.tex   linhas da tabela de latência
  bench/resultados/numeros.json     os mesmos valores, para o roteiro do vídeo

O que ainda não foi medido sai como "??" (o LaTeX compila e a lacuna fica visível).
"""
from __future__ import annotations

import csv
import json
import math
import os
import subprocess
import urllib.request
from collections import Counter, defaultdict
from http.cookiejar import CookieJar
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
DADOS, RES, REL, VAL = RAIZ / "data", RAIZ / "bench" / "resultados", RAIZ / "docs" / "relatorio", RAIZ / "docs" / "validacao"
N: dict[str, str] = {}     # macro -> texto
J: dict[str, object] = {}  # valores crus para o roteiro


def milhar(n: int | float) -> str:
    return f"{int(round(n)):,}".replace(",", ".")


def dec(x: float, casas: int = 1) -> str:
    return f"{x:.{casas}f}".replace(".", ",")


def pct(a: float, b: float, casas: int = 1) -> str:
    return dec(100 * a / b, casas) + r"\,\%" if b else "??"


def ms(x: float) -> str:
    return dec(x, 1) if x < 10 else milhar(x)


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    p = k / n
    centro = (p + z * z / (2 * n)) / (1 + z * z / n)
    meia = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return centro - meia, centro + meia


# ------------------------------------------------------------------ coleta
def coleta() -> None:
    linhas = [json.loads(l) for l in (DADOS / "manifesto.jsonl").open()]
    tipos = Counter(d["tipo_doc"] for d in linhas)
    arquivos = {d["arquivo"]: d for d in linhas if d["bytes"]}  # o que foi de fato baixado
    N["nVariantes"] = milhar(sum(1 for d in linhas if not d["bytes"]))
    N["nLinks"] = milhar(len(linhas))
    N["nPdfs"] = milhar(sum(1 for a in arquivos if a.endswith(".pdf")))
    N["nHtml"] = milhar(sum(1 for a in arquivos if a.endswith(".html")))
    N["tamAcervo"] = dec(sum(d["bytes"] or 0 for d in arquivos.values()) / 1e9, 1) + "~GB"
    N["nLinksProva"], N["nGabaritos"] = milhar(tipos["prova"]), milhar(tipos["gabarito"])
    N["nPadroes"], N["nDiretrizes"] = milhar(tipos["padrao_resposta"]), milhar(tipos["diretriz"])
    N["nProvas"] = milhar(len({(d["ano"], d["curso_slug"]) for d in linhas if d["tipo_doc"] == "prova"}))
    J["pdfs"] = len([a for a in arquivos if a.endswith(".pdf")])


# ---------------------------------------------------------------- extração
def extracao() -> None:
    rel = json.loads((DADOS / "processed" / "_relatorio_extracao.json").read_text())
    por_ano: dict[int, Counter] = defaultdict(Counter)
    cursos, hashes, total = set(), set(), 0
    for arq in sorted((DADOS / "processed").glob("*/*.jsonl")):
        tem = False
        for linha in arq.open():
            q = json.loads(linha)
            tem = True
            c = por_ano[q["ano"]]
            c["questoes"] += 1
            c[q["tipo_questao"]] += 1
            c["anuladas"] += bool(q["anulada"])
            c["midia"] += bool(q["midias"])
            c["gabarito"] += bool(q.get("gabarito"))
            cursos.add(q["curso"])
            hashes.add(q["hash_conteudo"])
            total += 1
        por_ano[int(arq.parent.name)]["provas"] += tem
    for p in rel["por_pdf"]:
        por_ano[p["ano"]]["provas_pdf"] += 1
    soma = Counter()
    for c in por_ano.values():
        soma.update(c)
    N["nQuestoes"], N["nAnos"], N["nCursos"] = milhar(total), str(len(por_ano)), str(len(cursos))
    N["nProvasComQuestoes"] = milhar(soma["provas"])
    N["nObjetivas"], N["nDiscursivas"] = milhar(soma["objetiva"]), milhar(soma["discursiva"])
    N["nAnuladas"], N["nHashes"] = milhar(soma["anuladas"]), milhar(len(hashes))
    N["nComMidia"], N["pctComMidia"] = milhar(soma["midia"]), pct(soma["midia"], total, 0)
    N["nImagens"], N["nTabelas"], N["nFormulas"] = milhar(rel["imagens"]), milhar(rel["tabelas"]), milhar(rel["formulas"])
    N["nGabEsperadas"] = milhar(rel["objetivas_esperadas_pelo_gabarito"])
    N["nGabEncontradas"] = milhar(rel["objetivas_do_gabarito_encontradas"])
    N["cobGabarito"] = pct(rel["objetivas_do_gabarito_encontradas"], rel["objetivas_esperadas_pelo_gabarito"])
    N["nSemAlt"] = milhar(rel["objetivas_sem_alternativas"])
    N["pctSemAlt"] = pct(rel["objetivas_sem_alternativas"], rel["objetivas"])
    N["nPdfsSemQuestoes"] = str(len(rel["pdfs_sem_questoes"]))
    N["nPaginas"], N["nPaginasOcr"] = milhar(rel["paginas"]), milhar(rel["paginas_com_ocr"])
    N["nQuestoesOcr"] = milhar(rel.get("questoes_com_ocr", 0))
    ex = rel.get("execucao_completa") or {}
    N["extracaoSeg"] = milhar(ex["segundos"]) if ex else "??"
    N["extracaoQps"] = dec(ex["questoes_por_segundo"], 1) if ex else "??"
    J.update(questoes=total, anos=len(por_ano), cursos=len(cursos))

    anos = sorted(por_ano)
    meio = (len(anos) + 1) // 2
    cab = r"Ed. & Provas & Questões & Obj. & Disc. & Anul. & Mídia"
    def cel(a: int | None) -> str:
        if a is None:
            return " & & & & & & "
        c = por_ano[a]
        return (f"{a} & {c['provas']}/{c['provas_pdf']} & {milhar(c['questoes'])} & {milhar(c['objetiva'])} & "
                f"{milhar(c['discursiva'])} & {c['anuladas']} & {milhar(c['midia'])}")
    linhas = [cel(anos[i]) + " & " + cel(anos[meio + i] if meio + i < len(anos) else None) + r" \\" for i in range(meio)]
    tot = (rf"\textbf{{Total}} & {soma['provas']}/{soma['provas_pdf']} & {milhar(total)} & {milhar(soma['objetiva'])} & "
           rf"{milhar(soma['discursiva'])} & {soma['anuladas']} & {milhar(soma['midia'])}")
    (REL / "tab-acervo.tex").write_text(
        "\\begin{table}[!htb]\n\\centering\n"
        "\\caption{Volume do acervo extraído por edição. Provas: com questões extraídas/coletadas. Mídia: questões "
        "com tabela, fórmula ou figura.}\n\\label{tab:acervo}\n\\footnotesize\\setlength{\\tabcolsep}{2.4pt}\n"
        "\\begin{tabular}{@{}lrrrrrr@{\\hspace{9pt}}lrrrrrr@{}}\n\\toprule\n"
        f"{cab} & {cab} \\\\\n\\midrule\n" + "\n".join(linhas) + "\n\\midrule\n"
        f" & & & & & & & {tot} \\\\\n\\bottomrule\n\\end{{tabular}}\n\\end{{table}}\n")


# -------------------------------------------------------------- validação
def validacao() -> None:
    campos = [("Enunciado completo e legível", "enunciado_ok"), ("Alternativas", "alternativas_ok"),
              ("Gabarito", "gabarito_ok"), ("Tipo e componente", "tipo_componente_ok"),
              ("Mídia capturada", "midia_ok"), ("Divisão texto-base/enunciado", "divisao_base_enunciado_ok")]
    tabelas = [list(csv.DictReader((VAL / f).open())) for f in ("resultado_rodada1.csv", "resultado.csv", "resultado_b.csv")]

    def razao(linhas: list[dict], col: str, bom: str = "1") -> str:
        aplic = [r for r in linhas if r[col] != "NA"]
        return f"{sum(r[col] == bom for r in aplic)}/{len(aplic)}"

    def tudo(linhas: list[dict]) -> int:
        return sum(all(r[c] in ("1", "NA") for _, c in campos) for r in linhas)

    saida = [f"{rot} & " + " & ".join(razao(t, col) for t in tabelas) + r" \\" for rot, col in campos]
    saida.append("Sem texto estranho (ruído) & " + " & ".join(razao(t, "ruido", "0") for t in tabelas) + r" \\")
    saida.append(r"\midrule")
    saida.append(r"\textbf{Todos os campos corretos} & " + " & ".join(
        rf"{tudo(t)}/{len(t)} ({100 * tudo(t) / len(t):.0f}\,\%)" for t in tabelas) + r" \\")
    (REL / "tab-qualidade.tex").write_text(
        "\\begin{table}[!htb]\n\\centering\n"
        "\\caption{Qualidade da extração em amostras conferidas (acertos/questões aplicáveis).}\n"
        "\\label{tab:qualidade}\n\\small\n\\begin{tabular}{@{}lccc@{}}\n\\toprule\n"
        "Campo & A, antes das correções & A, depois & B (independente) \\\\\n\\midrule\n"
        + "\n".join(saida) + "\n\\bottomrule\n\\end{tabular}\n\\end{table}\n")
    b = tabelas[2]
    k, n = tudo(b), len(b)
    lo, hi = wilson(k, n)
    N["acertoB"] = rf"{100 * k / n:.0f}\,\%"
    N["erroB"] = rf"{100 * (n - k) / n:.0f}\,\%"
    N["acertoBic"] = rf"{100 * lo:.0f}\,\% a {100 * hi:.0f}\,\%"
    N["nAmostra"] = str(sum(len(t) for t in tabelas[1:]))
    J.update(amostra=sum(len(t) for t in tabelas[1:]), acerto_b=f"{k} de {n}")


TAB_LAT_INI = (
    "\\begin{table}[!htb]\n\\centering\n"
    "\\caption{Latência da busca (ms) e vazão (requisições/s) por nível de concorrência. Acerto: taxa de acerto "
    "do cache no nível.}\n\\label{tab:latencia}\n\\small\n\\begin{tabular}{@{}r rrrr rrrr r@{}}\n\\toprule\n"
    " & \\multicolumn{4}{c}{Sem cache} & \\multicolumn{4}{c}{Com cache} & \\\\\n"
    "\\cmidrule(lr){2-5}\\cmidrule(lr){6-9}\n"
    "Usuários & req/s & p50 & p95 & p99 & req/s & p50 & p95 & p99 & Acerto (\\%) \\\\\n\\midrule\n")
TAB_LAT_FIM = "\\bottomrule\n\\end{tabular}\n\\end{table}\n"


# ------------------------------------------------------------ experimentos
def experimentos() -> None:
    faltam = ["vazaoDocs", "vazaoProdutor", "vazaoIndexacao", "vazaoSegundos", "lagMaximo", "resEsperado",
              "resNoIndice", "resPerdidos", "resDuplicados", "resSegundos", "pCinquentaSem", "pNoventaCincoSem",
              "pNoventaNoveSem", "pCinquentaCom", "pNoventaCincoCom", "pNoventaNoveCom", "taxaAcerto", "vusRef",
              "rpsSem", "rpsCom", "ganhoCache", "pCinquentaHit", "pNoventaCincoHit", "pNoventaNoveHit",
              "pNoventaCincoMiss"]
    for m in faltam:
        N.setdefault(m, "??")
    if (RES / "vazao.json").exists():
        v = json.loads((RES / "vazao.json").read_text())
        N["vazaoDocs"] = milhar(v["documentos"])
        N["vazaoProdutor"] = milhar(v["produtor_msgs_por_s"])
        N["vazaoIndexacao"] = milhar(v["indexacao_docs_por_s"])
        N["vazaoSegundos"] = dec(v["indexacao_segundos"], 1)
        N["lagMaximo"] = milhar(v["lag_maximo"])
        J.update(docs_s=v["indexacao_docs_por_s"])
    if (RES / "resiliencia.json").exists():
        r = json.loads((RES / "resiliencia.json").read_text())
        N["resEsperado"], N["resNoIndice"] = milhar(r["esperado"]), milhar(r["no_indice"])
        N["resPerdidos"], N["resDuplicados"] = str(r["perdidos"]), str(r["duplicados"])
        ev = list(csv.DictReader((RES / "resiliencia_eventos.csv").open()))
        N["resSegundos"] = milhar(float(ev[-1]["epoca"]) - float(ev[0]["epoca"]))
    if (RES / "latencia.csv").exists():
        lat = list(csv.DictReader((RES / "latencia.csv").open()))
        ref = os.environ.get("VUS_REF", "10")
        linhas = []
        for vus in sorted({int(r["vus"]) for r in lat}):
            s = next((r for r in lat if r["modo"] == "sem_cache" and int(r["vus"]) == vus), None)
            c = next((r for r in lat if r["modo"] == "com_cache" and int(r["vus"]) == vus), None)
            if not s or not c:
                continue
            linhas.append(f"{vus} & {milhar(float(s['rps']))} & {ms(float(s['p50_ms']))} & {ms(float(s['p95_ms']))} & "
                          f"{ms(float(s['p99_ms']))} & {milhar(float(c['rps']))} & {ms(float(c['p50_ms']))} & "
                          f"{ms(float(c['p95_ms']))} & {ms(float(c['p99_ms']))} & {dec(100 * float(c['taxa_acerto']), 1)} \\\\")
            if str(vus) == ref:
                N["vusRef"] = ref
                N["pCinquentaSem"], N["pNoventaCincoSem"], N["pNoventaNoveSem"] = (ms(float(s[k])) for k in ("p50_ms", "p95_ms", "p99_ms"))
                N["pCinquentaCom"], N["pNoventaCincoCom"], N["pNoventaNoveCom"] = (ms(float(c[k])) for k in ("p50_ms", "p95_ms", "p99_ms"))
                N["taxaAcerto"] = dec(100 * float(c["taxa_acerto"]), 1) + r"\,\%"
                if c.get("hit_p95_ms"):
                    N["pCinquentaHit"], N["pNoventaCincoHit"], N["pNoventaNoveHit"] = (ms(float(c[k])) for k in ("hit_p50_ms", "hit_p95_ms", "hit_p99_ms"))
                    N["pNoventaCincoMiss"] = ms(float(c["miss_p95_ms"]))
                N["rpsSem"], N["rpsCom"] = milhar(float(s["rps"])), milhar(float(c["rps"]))
                N["ganhoCache"] = dec(float(s["p95_ms"]) / max(float(c["p95_ms"]), 0.001), 0)
                J.update(p95_sem=float(s["p95_ms"]), p95_com=float(c["p95_ms"]), taxa_acerto=float(c["taxa_acerto"]))
        (REL / "tab-latencia.tex").write_text(TAB_LAT_INI + "\n".join(linhas) + "\n" + TAB_LAT_FIM)
    else:
        (REL / "tab-latencia.tex").write_text(TAB_LAT_INI + "?? & ?? & ?? & ?? & ?? & ?? & ?? & ?? & ?? & ?? \\\\\n" + TAB_LAT_FIM)


# ------------------------------------------------- plataforma em execução
def plataforma() -> None:
    for m in ("nCursosEtica", "nResEtica", "nGruposEtica", "nRotas", "tamIndice", "nDocsIndice"):
        N.setdefault(m, "??")
    regras = [l for l in (RAIZ / "infra/elasticsearch/sinonimos.txt").read_text().splitlines() if l.strip() and not l.startswith("#")]
    N["nSinonimos"] = str(len(regras))
    N["nContainers"] = "13"  # kdc, ldap, 3 kafka, 3 es, redis, 2 consumidores, api, web
    env = dict(l.strip().split("=", 1) for l in (RAIZ / ".env").read_text().splitlines() if "=" in l and not l.startswith("#"))
    base = "http://127.0.0.1:8000"
    abre = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))

    def api(caminho: str, corpo: dict | None = None) -> dict:
        req = urllib.request.Request(base + caminho, data=json.dumps(corpo).encode() if corpo else None,
                                     headers={"Content-Type": "application/json"})
        return json.loads(abre.open(req, timeout=30).read())

    try:
        api("/auth/login", {"usuario": "ana.souza", "senha": env["LDAP_SENHA_PROFESSOR"]})
        r = api("/questoes?q=%C3%A9tica&tamanho=1")
        g = api("/questoes?q=%C3%A9tica&tamanho=1&agrupar=true")
        N["nResEtica"], N["nGruposEtica"] = milhar(r["total"]), milhar(g["grupos"])
        N["nCursosEtica"] = str(r["cursos_distintos"])
        J.update(etica_total=r["total"], etica_grupos=g["grupos"], etica_cursos=r["cursos_distintos"])
        rotas = api("/openapi.json")["paths"]
        N["nRotas"] = str(sum(len([m for m in v if m in ("get", "post", "put", "delete", "patch")]) for v in rotas.values()))
    except Exception as e:  # noqa: BLE001
        print("!! API indisponível, números da plataforma ficam como estão:", e)
    try:
        cat = subprocess.run(["curl", "-sS", "-u", f"elastic:{env['ELASTIC_PASSWORD']}",
                              "http://127.0.0.1:9200/_cat/indices/enade-questoes-v1?format=json&bytes=b"],
                             capture_output=True, text=True, timeout=30)
        i = json.loads(cat.stdout)[0]
        N["tamIndice"] = dec(int(i["pri.store.size"]) / 1e6, 0) + "~MB"
        N["nDocsIndice"] = milhar(int(i["docs.count"]))
        J.update(indice_mb=int(i["pri.store.size"]) / 1e6, docs_indice=int(i["docs.count"]))
    except Exception as e:  # noqa: BLE001
        print("!! Elasticsearch indisponível:", e)


def main() -> None:
    anterior = {}
    if (RES / "numeros.json").exists():  # mantém o que foi medido antes se a plataforma estiver desligada
        anterior = json.loads((RES / "numeros.json").read_text())
        N.update(anterior.get("macros", {}))
        J.update(anterior.get("valores", {}))
    coleta()
    extracao()
    validacao()
    experimentos()
    plataforma()
    (REL / "numeros.tex").write_text(
        "% GERADO por bench/numeros.py -- não edite à mão\n"
        + "".join(f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in sorted(N.items())))
    RES.mkdir(parents=True, exist_ok=True)
    (RES / "numeros.json").write_text(json.dumps({"macros": N, "valores": J}, ensure_ascii=False, indent=1))
    print(json.dumps(N, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
