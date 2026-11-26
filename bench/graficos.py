"""Gera as figuras do relatório a partir dos CSV em bench/resultados.

    .venv/bin/python bench/graficos.py        ->  docs/relatorio/figuras/*.pdf

Convenções: um eixo y por painel (medidas de escalas diferentes ficam em painéis empilhados),
eixos com unidade, paleta categórica validada para daltonismo e marcadores/traços distintos
para que as séries também se distingam em impressão P&B.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
RES = RAIZ / "bench" / "resultados"
FIG = RAIZ / "docs" / "relatorio" / "figuras"
FIG.mkdir(parents=True, exist_ok=True)

AZUL, LARANJA, VERDE = "#2a78d6", "#eb6834", "#1baf7a"
TINTA, TINTA2, GRADE = "#0b0b0b", "#52514e", "#e4e2dc"
LARGURA = 15 / 2.54  # largura do texto no modelo SBC (15 cm)

plt.rcParams.update({
    "font.family": "serif", "font.serif": ["Times New Roman", "Times", "DejaVu Serif"],
    "font.size": 9, "axes.titlesize": 9.5, "axes.labelsize": 9, "legend.fontsize": 8.5,
    "xtick.labelsize": 8.5, "ytick.labelsize": 8.5,
    "axes.edgecolor": TINTA2, "axes.labelcolor": TINTA, "text.color": TINTA,
    "xtick.color": TINTA2, "ytick.color": TINTA2,
    "axes.spines.top": False, "axes.spines.right": False, "axes.linewidth": 0.6,
    "axes.grid": True, "grid.color": GRADE, "grid.linewidth": 0.6, "axes.axisbelow": True,
    "lines.linewidth": 1.6, "lines.markersize": 5, "legend.frameon": False,
    "figure.dpi": 150, "savefig.bbox": "tight", "savefig.pad_inches": 0.03,
})

milhar = FuncFormatter(lambda v, _: f"{v:,.0f}".replace(",", "."))


def ler(nome: str) -> list[dict]:
    with (RES / nome).open() as f:
        return list(csv.DictReader(f))


def salvar(fig, nome: str) -> None:
    fig.savefig(FIG / f"{nome}.pdf")
    fig.savefig(FIG / f"{nome}.png", dpi=200)
    plt.close(fig)
    print("figura:", FIG / f"{nome}.pdf")


def latencia() -> None:
    linhas = ler("latencia.csv")
    series = {"sem_cache": ("Sem cache (Elasticsearch)", AZUL, "o", "-"),
              "com_cache": ("Com cache (Redis)", LARANJA, "s", "--")}
    metas = {"p95_ms": {"sem_cache": 500, "com_cache": 50}}
    fig, eixos = plt.subplots(1, 3, figsize=(LARGURA, 2.05), sharey=True)
    for ax, (campo, titulo) in zip(eixos, [("p50_ms", "p50 (mediana)"), ("p95_ms", "p95"), ("p99_ms", "p99")]):
        for modo, (rotulo, cor, marca, traco) in series.items():
            pts = sorted(((int(r["vus"]), float(r[campo])) for r in linhas if r["modo"] == modo))
            ax.plot([p[0] for p in pts], [p[1] for p in pts], color=cor, marker=marca, linestyle=traco,
                    label=rotulo, markeredgecolor="white", markeredgewidth=0.8)
        for modo, meta in metas.get(campo, {}).items():
            ax.axhline(meta, color=series[modo][1], linewidth=0.8, linestyle=":", alpha=0.9)
            ax.annotate(f"meta {meta} ms", xy=(1, meta), xycoords=("axes fraction", "data"), xytext=(-2, 2),
                        textcoords="offset points", ha="right", fontsize=7.5, color=TINTA2)
        ax.set_yscale("log")
        ax.set_title(titulo)
        ax.set_xlabel("Usuários simultâneos (nº)")
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}"))
    eixos[0].set_ylabel("Latência da busca (ms, escala log)")
    eixos[2].legend(loc="lower right", handlelength=2.6, fontsize=7.5)
    salvar(fig, "latencia")


def _serie_tempo(nome: str):
    """epoca, t_s, documentos no índice e lag. O lag vem dos brokers (lag_kafka) quando a coluna existe;
    valores negativos (índice ou brokers sem resposta naquele instante) viram lacunas no gráfico."""
    linhas = ler(nome)
    nan = float("nan")
    lag = [float(r.get("lag_kafka") or r["lag"]) for r in linhas]
    return ([float(r["epoca"]) for r in linhas], [float(r["t_s"]) for r in linhas],
            [int(r["docs_indice"]) if int(r["docs_indice"]) >= 0 else nan for r in linhas],
            [x if x >= 0 else nan for x in lag])


def ingestao() -> None:
    _, t, docs, lag = _serie_tempo("ingestao.csv")
    ini = next(x for x, d in zip(t, docs) if d > 0) - 1
    t = [x - ini for x in t]
    fig, (a, b) = plt.subplots(2, 1, figsize=(LARGURA, 2.5), sharex=True, height_ratios=[1.25, 1])
    a.plot(t, docs, color=AZUL)
    a.set_ylabel("Documentos no\níndice (nº)")
    a.yaxis.set_major_formatter(milhar)
    b.plot(t, lag, color=LARANJA)
    b.set_ylabel("Lag do grupo\n(mensagens)")
    b.yaxis.set_major_formatter(milhar)
    b.set_xlabel("Tempo desde o início da publicação (s)")
    b.set_xlim(left=0)
    salvar(fig, "ingestao")


def resiliencia() -> None:
    ep, _, docs, lag = _serie_tempo("resiliencia.csv")
    eventos = [(float(r["epoca"]), r["evento"]) for r in ler("resiliencia_eventos.csv")]
    esperado = json.loads((RES / "resiliencia.json").read_text())["esperado"]
    t0 = eventos[0][0]
    t = [e - t0 for e in ep]
    fig, (a, b) = plt.subplots(2, 1, figsize=(LARGURA, 2.6), sharex=True, height_ratios=[1.2, 1])
    a.plot(t, docs, color=AZUL)
    a.axhline(esperado, color=TINTA2, linewidth=0.8, linestyle=":")
    a.annotate(f"esperado: {esperado:,}".replace(",", "."), xy=(0, esperado), xytext=(3, -10),
               textcoords="offset points", fontsize=7.5, color=TINTA2)
    a.set_ylabel("Documentos no\níndice (nº)")
    a.yaxis.set_major_formatter(milhar)
    b.plot(t, lag, color=LARANJA)
    b.set_ylabel("Lag do grupo\n(mensagens)")
    b.yaxis.set_major_formatter(milhar)
    b.set_xlabel("Tempo desde o início da publicação (s)")
    marcados = [(e - t0, nome) for e, nome in eventos if "SIGKILL" in nome or "religados" in nome]
    for n, (x, _) in enumerate(marcados, 1):
        for ax in (a, b):
            ax.axvline(x, color=TINTA2, linewidth=0.7, linestyle="--", alpha=0.7)
        a.annotate(str(n), xy=(x, 1.0), xycoords=("data", "axes fraction"), xytext=(0, 3),
                   textcoords="offset points", ha="center", fontsize=8, fontweight="bold")
    a.set_xlim(left=min(0, t[0]))
    legenda = "\n".join(f"{n}: {nome}" for n, (_, nome) in enumerate(marcados, 1))
    (RES / "resiliencia_legenda.txt").write_text(legenda + "\n", encoding="utf-8")
    salvar(fig, "resiliencia")



if __name__ == "__main__":
    for nome, fn in (("latencia.csv", latencia), ("ingestao.csv", ingestao), ("resiliencia.csv", resiliencia)):
        if (RES / nome).exists():
            fn()
        else:
            print("pulando (sem dados):", nome)
