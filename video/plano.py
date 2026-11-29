#!/usr/bin/env python3
"""Plano de edição do vídeo: para cada bloco, o que aparece na tela em cada instante, ancorado nas PALAVRAS da
narração (índices de video/proc/<bloco>.json). Gera video/build/plano_<bloco>.js e cena_<bloco>.html.

    python3 video/plano.py            # todos os blocos que já têm áudio preparado
"""
import html, json, re, sys
from pathlib import Path

V = Path(__file__).resolve().parent
BUILD = V / "build"; BUILD.mkdir(exist_ok=True)
REG = json.loads((V / "telas" / "regioes.json").read_text())
CAPITULOS = ["Arquitetura", "Ingestão", "Busca", "Cache", "Segurança"]
TUDO = [0, 0, 1920, 1080]
ORDEM = ["kelvin1", "ester", "julio", "micael", "kaike", "kelvin2"]


def carregar(b):
    d = json.loads((V / "proc" / f"{b}.json").read_text())
    return d["dur"], d["words"]


def legendas(words, dur, troca):
    """Agrupa as palavras em linhas curtas. `troca`: índice -> texto corrigido (None = omitir a palavra)."""
    itens = [(troca.get(i, w["w"]), w["s"]) for i, w in enumerate(words) if troca.get(i, w["w"]) is not None]
    linhas, atual = [], []
    for txt, s in itens:
        tam = sum(len(x[0]) + 1 for x in atual)
        if atual and (tam + len(txt) > 36 or (re.search(r"[.!?:;]$", atual[-1][0]) and tam > 8) or (atual[-1][0].endswith(",") and tam > 22)):
            linhas.append(atual); atual = []
        atual.append((txt, s))
    if atual: linhas.append(atual)
    saida = []
    for n, l in enumerate(linhas):
        fim = linhas[n + 1][0][1] if n + 1 < len(linhas) else dur
        saida.append({"t0": round(l[0][1], 3), "t1": round(min(fim, l[-1][1] + 2.2), 3), "pal": [html.escape(x[0]) for x in l], "ts": [round(x[1], 3) for x in l]})
    return saida


def tela(t0, t1, camadas, cam, marcas=(), cursor=None, titulo="localhost:8080"):
    return {"tipo": "tela", "t0": t0, "t1": t1, "titulo": titulo, "camadas": [{"src": f"telas/{s}.png", "t0": t} for s, t in camadas],
            "cam": [{"t": t, "box": b} for t, b in cam], "marcas": [{"t0": a, "t1": b, "box": c} for a, b, c in marcas], "cursor": cursor}


def term(t0, t1, linhas, titulo="zsh — enade-busca", fonte=22):
    out = []
    for l in linhas:
        d = {"t": l[0], "tipo": l[1], "txt": l[2], "html": html.escape(l[2]) if len(l) < 5 or l[4] is None else l[4]}
        if l[1] == "cmd": d["dur"] = l[3] if len(l) > 3 and l[3] else 0.9
        elif len(l) > 3 and l[3]: d["foco"] = l[3]
        if len(l) > 5: d["cls"] = l[5]
        out.append(d)
    return {"tipo": "term", "t0": t0, "t1": t1, "titulo": titulo, "linhas": out, "fonte": fonte}


def chip(t0, t1, x, y, va, ti=None, su=None, cor=""):
    return {"t0": t0, "t1": t1, "x": x, "y": y, "va": va, "ti": ti, "su": su, "cor": cor}


def ampliar(b, mx=60, my=40):
    return [max(0, b[0] - mx), max(0, b[1] - my), b[2] + 2 * mx, b[3] + 2 * my]


DIR, ESQ = 1300, 50   # x dos chips à direita / à esquerda da janela


# ============================================================================ ESTER — ingestão
def ester():
    dur, w = carregar("ester"); T = lambda i: w[i]["s"]
    q = json.loads((V / "term" / "questao.txt").read_text())
    alt = q["alternativas"]
    js = [
        ('{', None),
        (f'  "id": "{q["id"]}",', None),
        (f'  "ano": {q["ano"]},  "curso": "{q["curso"]}",', (T(24), T(26))),
        (f'  "componente": "{q["componente"]}",  "tipo_questao": "{q["tipo_questao"]}",', (T(20), T(21))),
        (f'  "competencias": ["{q["competencias"][0]}", …],', (T(26), T(27))),
        ('  "texto_base": "No desenvolvimento do módulo de integração do sistema do SAMU…",', (T(15), T(17))),
        (f'  "enunciado": "{q["enunciado"][:74]}…",', (T(17), T(18))),
        ('  "alternativas": [', (T(18), T(19))),
        (f'    {{"letra": "A", "texto": "{alt[0]["texto"]}"}},', (T(18), T(19))),
        (f'    {{"letra": "B", "texto": "{alt[1]["texto"]}"}}, …', (T(18), T(19))),
        ('  ],', None),
        (f'  "gabarito": "{q["gabarito"]}",', (T(19), T(20))),
        (f'  "anulada": {str(q["anulada"]).lower()},', (T(21), T(24))),
        (f'  "origem": {{"pdf": "{q["origem"]["pdf"]}", "pagina_inicial": {q["origem"]["pagina_inicial"]}}}', (T(28), T(37) + .4)),
        ('}', None),
    ]
    t_json = T(7)
    pub = (V / "term" / "publicar.txt").read_text().strip()
    cons = (V / "term" / "consumidor.txt").read_text().strip().splitlines()[:3]
    dlq = [l for l in (V / "term" / "dlq.txt").read_text().splitlines() if l.startswith("[")][-3:]
    dlq = [re.sub(r"^\[[^\]]*\] ", "", l)[:96] for l in dlq]
    jan = [
        term(0, T(7) + .1, [(0.25, "cmd", "find data/raw -name '*.pdf' | wc -l", 1.3), (1.9, "out", "    1948"),
                           (2.5, "cmd", "du -sh data/raw", .6), (3.5, "out", "3,1G    data/raw"),
                           (4.3, "cmd", "ls data/raw/2021 | head -4", .7), (5.2, "out", "2021_GB_sistemas_de_informacao_bacharelado.pdf   (gabarito)"),
                           (5.3, "out", "2021_PR_sistemas_de_informacao_bacharelado.pdf   (padrão de resposta)"),
                           (5.4, "out", "2021_PV_sistemas_de_informacao_bacharelado.pdf   (prova)"), (5.5, "out", "2021_DZ_sistemas_de_informacao_bacharelado.html  (diretriz)")], fonte=24),
        term(t_json, T(44) + .1, [(t_json + .15, "cmd", "grep q32 data/processed/2021/sistemas-de-informacao-bacharelado.jsonl | python3 -m json.tool", 1.3)]
             + [(t_json + 1.5 + i * .09, "out", l, f) for i, (l, f) in enumerate(js)], fonte=20),
        tela(T(44), T(60) + .1, [("e01_inicio", 0)], [(T(44), TUDO), (T(45) + .2, [470, 215, 1100, 420]), (T(50), [300, 180, 1400, 700])],
             marcas=[(T(45) + .3, T(50), [555, 261, 560, 37])]),
        term(T(60), T(87) + .1, [(T(60) + .2, "cmd", "make publicar ANOS=2021 FORCAR=1", 1.2),
                                 (T(64) + .3, "out", pub[:96] + ",", (T(65), T(73))), (T(64) + .4, "out", "  " + pub[96:].lstrip(' ,')),
                                 (T(73) - .1, "cmd", "docker compose logs -f consumidor", .8)]
             + [(T(74) + .4 + i * .9, "out", l[:98], (T(78), T(87))) for i, l in enumerate(cons)], fonte=22),
        tela(T(87), T(106) + .1, [("e01_inicio", 0)], [(T(87), [300, 150, 1400, 780]), (T(92), [470, 215, 1100, 420])],
             marcas=[(T(95), T(106), [555, 261, 560, 37])]),
        term(T(106), T(118) + .1, [(T(106) + .15, "cmd", "make dlq", .5)] + [(T(109) + i * .5, "out", l, None, None, "ruim") for i, l in enumerate(dlq)]
             + [(T(112) + .8, "out", "total na DLQ: 3   por motivo: {'json_invalido': 1, 'contrato_violado': 2}", (T(113), T(118)))], fonte=21),
        tela(T(118), dur, [("fig_resiliencia", 0)], [(T(118), TUDO), (T(123), [60, 60, 1500, 844]), (T(136), [420, 60, 1500, 844]), (T(145), TUDO)],
             titulo="bench/resultados — falha induzida durante a ingestão"),
    ]
    chips = [
        chip(T(3), T(7), DIR, 170, "1.948 PDFs", "Coletados do INEP", "provas, gabaritos, padrões e diretrizes", "azul"),
        chip(T(37), T(40) + .2, DIR, 560, "Markdown", "Tabelas →", cor="azul"),
        chip(T(41), T(44), DIR, 720, "LaTeX", "Fórmulas →", cor="azul"),
        chip(T(45) + .4, T(50), DIR, 480, "20.106", "Questões extraídas", "de 20 edições (2004 a 2025)", "laranja"),
        chip(T(53), T(60), DIR, 480, "73 %", "Amostra independente", "com todos os campos corretos", "verde"),
        chip(T(67), T(73), DIR, 520, "chave = id", "Mensagem no Kafka", "a mesma questão cai sempre na mesma partição", "azul"),
        chip(T(82), T(87), DIR, 520, "commit depois", "Offset", "só confirma após o Elasticsearch gravar o lote", "verde"),
        chip(T(95), T(106), DIR, 500, "20.106", "Republiquei 1.200 mensagens", "o índice não ganhou nenhuma duplicata", "verde"),
        chip(T(123), T(136), ESQ, 610, "SIGKILL", "1 consumidor · 2 broker · 3 nó de busca · 4 consumidor", cor="vermelho"),
        chip(T(145), dur, DIR, 420, "0 perdidos", cor="verde"),
        chip(T(147), dur, DIR, 560, "0 duplicados", cor="verde"),
    ]
    troca = {39: "Markdown", 43: "LaTeX.", 92: "_id", 107: "malformada", 108: None}
    return dict(id="ester", dur=dur, falante="Ester", papel="Coleta, extração e ingestão", capitulo=1, titulo="Do PDF<br>ao índice",
                janelas=jan, chips=chips, legendas=legendas(w, dur, troca))


# ============================================================================ JÚLIO — busca
def julio():
    dur, w = carregar("julio"); T = lambda i: w[i]["s"]
    r2, r3, r4, r5, r6, r8 = (REG[k] for k in ("e02_etica", "e03_agrupado", "e04_moral", "e05_eticos", "e06_filtros", "e08_mermaid"))
    busca = [165, 100, 1590, 210]
    t_et, t_ag, t_mo, t_es, t_fi, t_me, t_or = T(5) + .45, T(52) + .1, T(76) + .35, T(87) + .45, T(96), T(107), T(121) + .2
    jan = [tela(0, dur, [("e01_inicio", 0), ("e02_etica", t_et), ("e03_agrupado", t_ag), ("e04_moral", t_mo), ("e05_eticos", t_es),
                         ("e06_filtros", t_fi), ("e08_mermaid", t_me), ("e10_gabarito_403", t_or)],
                [(0, [900, 0, 1020, 574]), (T(3), busca), (T(6) + .1, [470, 215, 1100, 420]), (T(12), [520, 250, 1280, 720]), (T(18) + .2, ampliar(r2["r1"], 30, 60)),
                 (T(22) + .3, [150, 90, 1300, 731]), (T(37), [520, 250, 1280, 720]), (T(50), [150, 150, 900, 506]),
                 (T(53), [470, 215, 1300, 420]), (T(59), ampliar(r3["r1"], 30, 60)), (T(72), busca), (T(78), [470, 215, 1300, 500]),
                 (T(86), busca), (T(90), [470, 215, 1300, 500]), (T(96) + .2, [150, 200, 1250, 703]), (T(106), TUDO),
                 (T(109), [330, 40, 1260, 709]), (T(116), [330, 330, 1260, 709]), (T(122), [330, 880, 1260, 200])],
                marcas=[(.3, T(3), [1600, 10, 200, 46]), (T(6) + .4, T(12), [555, 261, 560, 37]), (T(18) + .6, T(22) + .3, r2["destaque"]),
                        (T(27), T(37), [165, 440, 360, 300]), (T(53) + .4, T(59), [555, 261, 900, 37]),
                        (T(78) + .3, T(86), r4["destaque"]), (T(90) + .3, T(95), r5["destaque"]), (T(97), T(106), [165, 330, 360, 330]),
                        (T(118), T(121), r8["rotulo"]), (T(123), dur, [385, 918, 1130, 62])],
                cursor=[{"t": T(3), "x": 1100, "y": 420}, {"t": T(4) + .2, "x": 520, "y": 143}, {"t": T(5) + .3, "x": 1668, "y": 143, "clique": True},
                        {"t": T(18), "x": 1000, "y": 420}, {"t": T(50), "x": 700, "y": 520}, {"t": T(52), "x": 180, "y": 216, "clique": True},
                        {"t": T(72), "x": 520, "y": 143}, {"t": T(76) + .25, "x": 1668, "y": 143, "clique": True},
                        {"t": T(86), "x": 620, "y": 143}, {"t": T(87) + .35, "x": 1668, "y": 143, "clique": True},
                        {"t": T(96) + .3, "x": 190, "y": 470}, {"t": T(102), "x": 190, "y": 470, "clique": True}, {"t": T(103), "x": 190, "y": 548, "clique": True},
                        {"t": T(106) + .3, "x": 1640, "y": 610}, {"t": T(107) - .1, "x": 1640, "y": 610, "clique": True}])]
    chips = [
        chip(T(0) + .3, T(3), ESQ, 420, "Estudante", "Perfil da sessão", "joao.silva · grupo LDAP estudantes", "azul"),
        chip(T(7), T(12), DIR, 500, "1.701 questões", "Busca por “ética”", "em 112 cursos diferentes", "laranja"),
        chip(T(26), T(37), DIR, 520, "1 índice", "Busca interdisciplinar", "o curso é apenas um filtro", "azul"),
        chip(T(55), T(59), DIR, 500, "1.701 → 658", "Agrupando equivalentes", "questões distintas, com a lista de cursos", "verde"),
        chip(T(81), T(86), DIR, 540, "moral ⇄ ética", "Dicionário de sinônimos", cor="azul"),
        chip(T(92), T(95) + .6, DIR, 540, "éticos → ética", "Radicalização (stemming)", cor="azul"),
        chip(T(99), T(106), DIR, 480, "Filtros combináveis", su="área · curso · ano · tipo · competência", cor="laranja"),
        chip(T(114), T(121), ESQ, 560, "Mermaid", "Diagrama do PDF renderizado", "a partir de texto estruturado", "verde"),
        chip(T(128), dur, DIR, 600, "PDF + página", "Rastreabilidade", "2021_PV_sistemas_de_informacao… · pág. 35", "laranja"),
    ]
    troca = {5: "“ética”:", 26: "interdisciplinar:", 30: "em que", 33: "é", 42: "nas", 50: "ligando", 51: "o", 76: "“moral”", 87: "“éticos”,",
             94: "radicalização.", 98: None, 100: None, 101: "curso,", 119: "código", 120: "Mermaid,", 124: None, 125: None, 126: None, 127: None}
    return dict(id="julio", dur=dur, falante="Júlio Henrique", papel="Índice, busca e cliente web", capitulo=2, titulo="Busca em<br>português",
                janelas=jan, chips=chips, legendas=legendas(w, dur, troca))


# ============================================================================ MICAEL — cache
def micael():
    dur, w = carregar("micael"); T = lambda i: w[i]["s"]
    res = [470, 215, 1100, 420]
    chave = ('<div style="padding:70px 80px"><div style="font-size:26px;color:#9fb0c5;font-weight:600;letter-spacing:.5px;text-transform:uppercase">Chave de cache no Redis</div>'
             '<div class="k" style="font-family:\'SF Mono\',Menlo,monospace;font-size:50px;font-weight:700;margin-top:34px;display:flex;gap:6px;align-items:center;flex-wrap:wrap">'
             '<span class="p p0">cache</span><i>:</i><span class="p p1">busca</span><i>:</i><span class="p p2">g<b class="g1">42</b><b class="g2">43</b></span><i>:</i><span class="p p3">estudante</span><i>:</i><span class="p p4">9f3a…c1</span></div>'
             '<div style="display:grid;grid-template-columns:1fr 1fr;gap:34px;margin-top:70px">'
             '<div class="c c1"><div class="h">Perfil na chave</div><div class="d">A resposta da professora, que tem gabarito, fica em outra chave: nunca chega a um estudante.</div>'
             '<div class="l"><span class="p3x">…:professor:9f3a…c1</span> ≠ <span class="p3x">…:estudante:9f3a…c1</span></div></div>'
             '<div class="c c2"><div class="h">Geração do índice</div><div class="d">O consumidor incrementa a geração a cada lote indexado. As chaves antigas deixam de ser lidas e expiram sozinhas (TTL de 300 s).</div>'
             '<div class="l">INCR cache:geracao &nbsp;→&nbsp; <b>g42</b> ⟶ <b style="color:#5fe0b0">g43</b></div></div></div>'
             '<style>.k i{font-style:normal;color:#5d7396}.p{padding:6px 14px;border-radius:12px;border:2px solid transparent;transition:none}'
             '.p.on3{background:rgba(235,104,52,.25);border-color:#eb6834;color:#ffb38f}.p.on2{background:rgba(27,175,122,.22);border-color:#1baf7a;color:#7fe0b7}'
             '.g2{display:none}.viro .g1{display:none}.viro .g2{display:inline}'
             '.c{background:#14223b;border:1px solid #2c416a;border-radius:20px;padding:30px 34px;opacity:0}.c .h{font-size:32px;font-weight:800}.c .d{font-size:24px;color:#c5d2e6;margin-top:12px;line-height:1.35}'
             '.c .l{font-family:"SF Mono",Menlo,monospace;font-size:21px;margin-top:22px;color:#9fb0c5}.c1{border-color:#eb6834}.c2{border-color:#1baf7a}</style></div>')
    t_hit = T(23) + .1
    jan = [
        tela(0, T(35) + .1, [("e12_cache_miss", 0), ("e13_cache_hit", t_hit)],
             [(0, [150, 90, 1500, 844]), (T(8), res), (T(20), [150, 90, 1500, 844]), (T(24), res)],
             marcas=[(T(9), T(20), [555, 261, 620, 37]), (T(26), T(35), [555, 261, 620, 37])],
             cursor=[{"t": T(20), "x": 1200, "y": 500}, {"t": T(22) + .2, "x": 1668, "y": 143, "clique": True}]),
        tela(T(35), T(55) + .1, [("fig_latencia", 0)], [(T(35), TUDO), (T(41), [560, 80, 900, 506]), (T(51), TUDO)],
             titulo="bench/resultados — latência da busca (k6, 10 usuários simultâneos)"),
        {"tipo": "html", "t0": T(55), "t1": T(92) + .1, "titulo": "Redis — política de cache", "html": chave,
         "anim": [{"sel": ".p3", "modo": "classe", "cls": "on3", "t0": T(59), "t1": T(74)}, {"sel": ".c1", "t0": T(61) + .2},
                  {"sel": ".p2", "modo": "classe", "cls": "on2", "t0": T(74)}, {"sel": ".c2", "t0": T(76) + .2},
                  {"sel": ".p2", "modo": "classe", "cls": "viro", "t0": T(84)}]},
        tela(T(92), T(109) + .1, [("e14_lista_marcada", 0), ("e15_lista", T(97)), ("e16_lista_recarregada", T(103) + .5)],
             [(T(92), [520, 250, 1280, 720]), (T(97), [150, 90, 1500, 844]), (T(104), [150, 150, 1400, 788])],
             marcas=[(T(93), T(97), [1560, 572, 180, 52]), (T(105), T(109), REG["e16_lista_recarregada"]["itens"])],
             cursor=[{"t": T(95), "x": 1640, "y": 600}, {"t": T(96) + .6, "x": 512, "y": 42, "clique": True},
                     {"t": T(102), "x": 520, "y": 120}, {"t": T(103) + .4, "x": 520, "y": 120, "clique": True}]),
        tela(T(109), dur, [("p06_saude", 0)], [(T(109), TUDO), (T(113), [150, 560, 1620, 420]), (T(119) + .2, [150, 180, 1620, 440])],
             marcas=[(T(114), T(119), REG["p06_saude"]["cache"]), (T(120), dur, REG["p06_saude"]["comp"])]),
    ]
    chips = [
        chip(T(10), T(20), DIR, 500, "648,9 ms", "cache MISS", "a API consultou o Elasticsearch", "laranja"),
        chip(T(26), T(35), DIR, 500, "3,75 ms", "cache HIT", "a resposta veio do Redis", "verde"),
        chip(T(44), T(55), ESQ, 520, "223 → 25 ms", "p95 com 10 usuários", "sem cache → com cache", "verde"),
        chip(T(52), T(55), DIR, 560, "97,5 %", "Taxa de acerto", cor="azul"),
        chip(T(98), T(103), DIR, 560, "Redis", "Lista presa à sessão", "carrinho:&lt;token&gt; · conjunto ordenado", "azul"),
        chip(T(105), T(109), DIR, 560, "F5", "Recarreguei a página", "a lista continua aqui", "verde"),
    ]
    troca = {8: None, 9: None, 10: "cache MISS:", 11: "a API", 14: "Elasticsearch", 17: "milissegundos.", 18: None, 19: None, 24: None, 25: "cache",
             26: "HIT:", 27: "milissegundos.", 28: None, 29: None, 33: "do", 48: "milissegundos,", 49: None, 50: None, 73: "estudante.", 74: "E inclui",
             77: "do", 78: "índice.", 100: None, 101: "presa", 102: "à sessão.", 103: "Recarrego", 105: "página:", 120: "o", 121: "estado", 123: "cada"}
    return dict(id="micael", dur=dur, falante="Micael", papel="Cache, sessão e testes de carga", capitulo=3, titulo="Cache<br>no Redis",
                janelas=jan, chips=chips, legendas=legendas(w, dur, troca))


# ============================================================================ KAIKE — segurança
def kaike():
    dur, w = carregar("kaike"); T = lambda i: w[i]["s"]
    curl = (V / "term" / "curl403.txt").read_text().strip().splitlines()
    auth = (V / "term" / "auth.txt").read_text().strip()
    kafka = (V / "term" / "kafka.txt").read_text().strip()
    kerb = ('<div style="padding:60px 70px"><div style="font-size:26px;color:#9fb0c5;font-weight:600;letter-spacing:.5px;text-transform:uppercase">Kerberos entre os serviços · realm ENADE.LOCAL</div>'
            '<div style="display:flex;align-items:center;gap:60px;margin-top:60px">'
            '<div class="kdc">KDC<small>emite os tickets</small></div>'
            '<div style="flex:1;display:grid;gap:22px">'
            + "".join(f'<div class="sv"><span class="kt">keytab</span><b>{n}</b><small>{d}</small></div>' for n, d in (
                ("svc-produtor", "publica no Kafka (SASL/GSSAPI)"), ("svc-consumidor", "lê do Kafka e indexa no Elasticsearch"),
                ("svc-api", "consulta o Elasticsearch (SPNEGO) — só leitura"), ("kafka/kafka1…3 · HTTP/es01…03", "brokers e nós também têm principal próprio")))
            + '</div></div><div class="rod">Nenhuma senha entre serviços: cada contêiner monta apenas o seu arquivo de chave.</div>'
            '<style>.kdc{width:300px;height:300px;border-radius:50%;background:#3d3212;border:3px solid #f2c94c;display:flex;flex-direction:column;align-items:center;justify-content:center;font-size:64px;font-weight:800;color:#ffe08a;opacity:0}'
            '.kdc small{font-size:22px;font-weight:500;color:#e8d9a8;margin-top:6px}'
            '.sv{background:#14223b;border:1px solid #2c416a;border-radius:16px;padding:20px 26px;display:flex;align-items:center;gap:20px;opacity:0}.sv b{font-family:"SF Mono",Menlo,monospace;font-size:30px}'
            '.sv small{font-size:22px;color:#b9c7dc;margin-left:auto}.kt{font-size:18px;font-weight:700;background:#f2c94c;color:#3d3212;border-radius:8px;padding:5px 12px;text-transform:uppercase;letter-spacing:.5px}'
            '.rod{font-size:28px;color:#c5d2e6;margin-top:48px;opacity:0}</style></div>')
    g403 = REG["e10_gabarito_403"]["erro"]
    jan = [
        tela(0, T(41) + .1, [("e00_login", 0), ("e01_inicio", T(17) + .1), ("e10_gabarito_403", T(26) + .3), ("e11_paineis_403", T(31) + .1)],
             [(0, [560, 230, 800, 450]), (T(17) + .2, [900, 0, 1020, 574]), (T(21), [300, 150, 1400, 788]), (T(26) + .5, ampliar(g403, 60, 170)), (T(31) + .3, [300, 100, 1320, 742]),
              (T(36), [420, 170, 1080, 608])],
             marcas=[(.5, T(6), [723, 425, 470, 160]), (T(17) + .5, T(21), [1600, 10, 200, 46]), (T(27) + .2, T(31), g403), (T(34), T(41), [560, 220, 800, 190])],
             cursor=[{"t": 2.0, "x": 1020, "y": 540}, {"t": T(16), "x": 960, "y": 662, "clique": True}]),
        term(T(41), T(76) + .1, [(T(41) + .3, "cmd", 'curl -i -H "Authorization: Bearer $TOKEN_ESTUDANTE" \\', 2.2), (T(48), "out", "       http://localhost:8000/carrinho/exportar"),
                                 (T(57) - .2, "out", ""), (T(57), "out", curl[0], (T(59), T(76)), None, "ruim"), (T(57) + .1, "out", curl[1]), (T(57) + .2, "out", curl[2]), (T(57) + .3, "out", ""),
                                 (T(57) + .5, "out", curl[-1][:80]), (T(57) + .55, "out", " " + curl[-1][80:])], fonte=24),
        tela(T(76), T(107) + .1, [("p02_gabarito", 0), ("p03_paineis", T(92) + .2), ("p05_lista", T(96) + .1), ("fig_simulado1", T(100) + .2), ("fig_simulado2", T(103) + .2)],
             [(T(76), [330, 40, 1260, 709]), (T(84), [380, 380, 1180, 420]), (T(92) + .3, [300, 60, 1400, 788]), (T(96) + .2, [150, 90, 1500, 600]),
              (T(100) + .3, [540, 30, 840, 472]), (T(103) + .3, [540, 30, 840, 472])],
             marcas=[(T(77), T(84), [1590, 10, 215, 46]), (T(86), T(92), [385, 690, 1150, 80]), (T(97), T(100), ampliar(REG["p05_lista"]["pdf"], 4, 4))],
             cursor=[{"t": T(96) + .4, "x": 900, "y": 420}, {"t": T(99), "x": 1360, "y": 158, "clique": True}]),
        {"tipo": "html", "t0": T(107), "t1": T(125) + .1, "titulo": "Autenticação entre serviços", "html": kerb,
         "anim": [{"sel": ".kdc", "modo": "escala", "t0": T(107) + .3}, {"sel": ".sv", "t0": T(116), "passo": .45, "dx": 40, "dy": 0}, {"sel": ".rod", "t0": T(120)}]},
        term(T(125), dur, [(T(125) + .2, "cmd", "docker compose exec api python -c \"…ClienteES().req('GET','/_security/_authenticate')…\"", 1.6),
                          (T(128), "out", auth[:auth.index("} ") + 1], (T(131), T(141)), None, "bom"), (T(128) + .1, "out", auth[auth.index("} ") + 2:]),
                          (T(141), "cmd", 'docker compose logs kafka1 | grep -m1 "Successfully logged in"', 1.4),
                          (T(145), "out", kafka[:kafka.index(" (")], (T(147), dur), None, "bom"), (T(145) + .1, "out", "   " + kafka[kafka.index(" (") + 1:])], fonte=23),
    ]
    chips = [
        chip(T(5), T(16), DIR, 470, "LDAP", "Login", "o grupo do usuário define o perfil", "azul"),
        chip(T(36), T(41), DIR, 560, "403", "Acesso negado", "sessão válida, mas sem permissão", "vermelho"),
        chip(T(61), T(76), DIR, 520, "403 Forbidden", "A própria API recusa", "não é só a tela que esconde o botão", "vermelho"),
        chip(T(79), T(84), ESQ, 420, "Professora", "Perfil da sessão", "ana.souza · grupo LDAP professores", "verde"),
        chip(T(88), T(92), DIR, 480, "Gabarito: C", "Liberado para Professor", cor="verde"),
        chip(T(104), T(107), DIR, 560, "PDF", "Simulado exportado", "com folha de respostas", "verde"),
        chip(T(132), T(141), DIR, 540, "svc-api", "Identidade vista pelo Elasticsearch", "realm Kerberos · papel só de leitura", "verde"),
        chip(T(150), dur, DIR, 560, "SASL/GSSAPI", "Brokers Kafka", "autenticados por Kerberos", "azul"),
    ]
    troca = {16: "acessar.", 111: "autenticação", 112: "é", 122: "chave", 124: "keytab.", 132: "svc-api,", 133: None, 151: "por", 152: "GSSAPI.", 153: None, 100: "simulado"}
    return dict(id="kaike", dur=dur, falante="Kaike", papel="Kerberos, LDAP e perfis de acesso", capitulo=4, titulo="Segurança<br>e perfis",
                janelas=jan, chips=chips, legendas=legendas(w, dur, troca))


BLOCOS = {"ester": ester, "julio": julio, "micael": micael, "kaike": kaike}
try:
    from plano_kelvin import kelvin1, kelvin2   # criado quando o áudio do Kelvin estiver disponível
    BLOCOS.update(kelvin1=kelvin1, kelvin2=kelvin2)
except ImportError:
    pass

if __name__ == "__main__":
    quais = [b for b in ORDEM if b in BLOCOS and (V / "proc" / f"{b}.json").exists() and (not sys.argv[1:] or b in sys.argv[1:])]
    todos = [b for b in ORDEM if b in BLOCOS and (V / "proc" / f"{b}.json").exists()]
    durs = {b: carregar(b)[0] for b in todos}
    total, t0 = sum(durs.values()), {}
    acc = 0.0
    for b in todos: t0[b] = acc; acc += durs[b]
    modelo = (V / "cena.html").read_text()
    for b in quais:
        p = BLOCOS[b]()
        p.update(capitulos=CAPITULOS, globalT0=round(t0[b], 3), globalDur=round(total, 3))
        (BUILD / f"plano_{b}.js").write_text("window.PLANO = " + json.dumps(p, ensure_ascii=False) + ";\n")
        (BUILD / f"cena_{b}.html").write_text(modelo.replace("PLANO_JS", f"plano_{b}.js"))
        print(f"{b}: {p['dur']:.1f}s, {len(p['janelas'])} janelas, {len(p['chips'])} chips, {len(p['legendas'])} legendas")
    print(f"total: {total:.1f}s = {int(total // 60)}:{total % 60:04.1f}")
