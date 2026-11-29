"""Abertura (problema + arquitetura + docker compose up) e fechamento (números) — narração do Kelvin."""
import json, random
from pathlib import Path
import plano as P

V = Path(__file__).resolve().parent
CSS = ('<style>.rot{font-size:26px;color:#9fb0c5;font-weight:600;letter-spacing:.5px;text-transform:uppercase}'
       '.pdfs{display:grid;grid-template-columns:repeat(34,1fr);gap:7px;margin-top:30px}.pdf{height:38px;border-radius:5px;background:#22355a;border:1px solid #33507f;opacity:0;position:relative}'
       '.pdf::after{content:"";position:absolute;left:5px;right:5px;top:8px;height:3px;background:#5d7fb3;box-shadow:0 7px 0 #48648f,0 14px 0 #48648f}.pdf.q{background:#5a2f1d;border-color:#eb6834}.pdf.q::after{background:#ffb38f;box-shadow:0 7px 0 #eb6834,0 14px 0 #eb6834}'
       '.frase{font-size:46px;font-weight:800;margin-top:44px;line-height:1.15;opacity:0}.frase em{font-style:normal;color:#ff9466}'
       '.cam{display:grid;grid-template-columns:repeat(5,1fr);gap:20px;margin-top:70px}.cx{background:#14223b;border:2px solid #2c416a;border-radius:20px;padding:48px 16px 46px;text-align:center;opacity:0;position:relative}'
       '.cx .n{font-size:20px;font-weight:800;color:#9fb0c5;letter-spacing:2px}.cx .t{font-size:37px;font-weight:800;margin-top:10px;line-height:1.1}.cx .d{font-size:22px;color:#c5d2e6;margin-top:12px;line-height:1.3}'
       '.cx.lz{border-color:#eb6834;background:#2a1d1c}.cx.az{border-color:#2a78d6;background:#13254a}.cx.vd{border-color:#1baf7a;background:#11302a}.cx.rx{border-color:#e5484d;background:#2e1a22}.cx.cz{border-color:#8a99b3}'
       '.seta{position:absolute;right:-19px;top:50%;font-size:30px;color:#9fb0c5;transform:translateY(-50%);z-index:2}'
       '.faixa{margin-top:34px;border-radius:16px;padding:26px 30px;font-size:34px;font-weight:700;display:flex;align-items:center;gap:16px;opacity:0}.faixa small{font-size:24px;font-weight:500;color:#e8d9a8;margin-left:auto}'
       '.f1{background:#3d3212;border:2px solid #f2c94c;color:#ffe08a}.f2{background:#1d2c4a;border:2px solid #7db6ff;color:#cfe3ff}.f2 small{color:#b9c7dc}'
       '.kp{display:grid;grid-template-columns:1fr 1fr;gap:28px;margin-top:40px}.k{background:#14223b;border:2px solid #2c416a;border-radius:22px;padding:40px 40px;opacity:0}'
       '.k .a{font-size:21px;color:#9fb0c5;font-weight:700;letter-spacing:.5px;text-transform:uppercase}.k .v{font-size:92px;font-weight:800;letter-spacing:-2px;line-height:1.05;font-variant-numeric:tabular-nums}.k .s{font-size:24px;color:#c5d2e6;margin-top:4px}'
       '.k.lz{border-color:#eb6834}.k.lz .v{color:#ff9466}.k.az{border-color:#2a78d6}.k.az .v{color:#7db6ff}.k.vd{border-color:#1baf7a}.k.vd .v{color:#5fe0b0}'
       '.repo{margin-top:34px;font-family:"SF Mono",Menlo,monospace;font-size:30px;color:#fff;background:#0c1220;border:1px solid #33486e;border-radius:14px;padding:18px 26px;opacity:0;display:flex;align-items:center}'
       '.repo b{font-family:-apple-system,"Helvetica Neue",sans-serif;font-size:34px;margin-left:auto;color:#ffb38f}</style>')


def kelvin1():
    dur, w = P.carregar("kelvin1"); T = lambda i: w[i]["s"]
    rnd = random.Random(7); n = 34 * 9
    quentes = set(rnd.sample(range(n), 26))
    problema = (CSS + '<div style="padding:54px 70px"><div class="rot">Acervo do ENADE publicado pelo INEP · 2004 a 2025</div><div class="pdfs">'
                + "".join(f'<div class="pdf{" q" if i in quentes else ""}" data-i="{i}"></div>' for i in range(n))
                + '</div><div class="frase">“Todas as questões sobre <em>ética</em>, em <em>todos os cursos</em>?”</div></div>')
    cams = [("lz", "1", "Ingestão", "coleta e extrai as questões dos PDFs"), ("az", "2", "Kafka", "transporta · 3 brokers"), ("vd", "3", "Elasticsearch", "indexa · 3 nós"),
            ("rx", "4", "API + Redis", "serve as buscas, com cache e sessão"), ("cz", "5", "Cliente web", "entrega ao usuário")]
    arq = (CSS + '<div style="padding:54px 60px"><div class="rot">ENADE Busca · cinco camadas</div><div class="cam">'
           + "".join(f'<div class="cx {c} c{i}"><div class="n">CAMADA {n}</div><div class="t">{t}</div><div class="d">{d}</div>{"<div class=seta>→</div>" if i < 4 else ""}</div>' for i, (c, n, t, d) in enumerate(cams))
           + '</div><div class="faixa f1">Kerberos<small>autentica os serviços entre si · SASL/GSSAPI e SPNEGO</small></div>'
             '<div class="faixa f2">LDAP<small>autentica as pessoas · perfis Estudante e Professor</small></div></div>')
    est = [l.replace("Up ", "Up  ") for l in (V / "term" / "estado.txt").read_text().splitlines()]
    grupos = {"kafka": (T(82), T(85)), "es0": (T(85), T(89)), "kdc": (T(89), T(90)), "ldap": (T(90), T(91)), "redis": (T(91), T(92)),
              "consumidor": (T(92), T(94)), "api": (T(94), T(95) + .2), "web": (T(96), T(98))}
    linhas = [(T(75) + .1, "cmd", "docker compose up -d", 1.4), (T(79), "cmd", "make estado", .5), (T(81), "out", est[0])]
    for i, l in enumerate(est[1:]):
        foco = next((v for k, v in grupos.items() if l.startswith(k)), None)
        linhas.append((T(81) + .12 + i * .07, "out", l, foco, None, "bom" if "healthy" in l else ""))
    jan = [
        {"tipo": "html", "t0": 0, "t1": T(30) + .1, "titulo": "download.inep.gov.br — provas, gabaritos, padrões de resposta e diretrizes", "html": problema,
         "anim": [{"sel": ".pdf", "t0": .25, "passo": .012, "d": .3, "dy": 14}, {"sel": ".frase", "t0": T(15)}]},
        {"tipo": "html", "t0": T(30), "t1": T(75) + .1, "titulo": "Arquitetura da plataforma", "html": arq,
         "anim": [{"sel": ".c0", "t0": T(38)}, {"sel": ".c1", "t0": T(45)}, {"sel": ".c2", "t0": T(48)}, {"sel": ".c3", "t0": T(51)}, {"sel": ".c4", "t0": T(58)},
                  {"sel": ".f1", "t0": T(64), "dy": 0, "dx": -60}, {"sel": ".f2", "t0": T(70), "dy": 0, "dx": -60}]},
        P.term(T(75), dur, linhas, fonte=25),
    ]
    chips = [
        P.chip(T(12), T(15), P.DIR, 520, "1.948 PDFs", "Espalhado em", "3,3 GB · 20 edições", "azul"),
        P.chip(T(23), T(30), P.DIR, 560, "112 cursos", "Inviável à mão", cor="laranja"),
        P.chip(T(77), T(82), P.DIR, 430, "1 comando", "Tudo sobe com", "docker compose up", "verde"),
        P.chip(T(98), dur, P.DIR, 500, "3 nós", "Por cluster", "o mínimo para perder um e continuar", "laranja"),
    ]
    troca = {1: "ENADE", 31: "ENADE", 51: "uma", 56: "as", 60: "cliente web", 80: "Compose", 81: "up:", 83: "brokers", 93: "consumidores,", 94: "a API", 97: "cliente."}
    return dict(id="kelvin1", dur=dur, falante="Kelvin Dias", papel="Arquitetura e ingestão", capitulo=0, titulo="ENADE<br>Busca", rotulo="Big Data · Trabalho prático AP2",
                janelas=jan, chips=chips, legendas=P.legendas(w, dur, troca))


def kelvin2():
    dur, w = P.carregar("kelvin2"); T = lambda i: w[i - 111]["s"]
    fim = (CSS + '<div style="padding:46px 60px"><div class="rot">ENADE Busca em números · medidos nos experimentos</div><div class="kp">'
           '<div class="k lz k0"><div class="a">Acervo indexado</div><div class="v">20.106</div><div class="s">questões de 20 edições · 112 cursos</div></div>'
           '<div class="k az k1"><div class="a">Vazão de ingestão</div><div class="v">718 docs/s</div><div class="s">lag máximo de 577 mensagens</div></div>'
           '<div class="k vd k2"><div class="a">Latência p95 · 10 usuários</div><div class="v">223 → 25 ms</div><div class="s">sem cache → com cache · 97,5 % de acerto</div></div>'
           '<div class="k vd k3"><div class="a">Falha induzida</div><div class="v">0 perdas</div><div class="s">0 duplicatas, conferido id a id</div></div></div>'
           '<div class="repo">github.com/DevKelvinbd/enade-busca-distribuida<b>Obrigado!</b></div></div>')
    jan = [{"tipo": "html", "t0": 0, "t1": dur, "titulo": "Resultados", "html": fim,
            "anim": [{"sel": ".k0", "t0": T(112) - .05, "modo": "escala"}, {"sel": ".k1", "t0": T(118), "modo": "escala"}, {"sel": ".k2", "t0": T(126), "modo": "escala"},
                     {"sel": ".k3", "t0": T(136), "modo": "escala"}, {"sel": ".repo", "t0": T(143)}]}]
    troca = {0: "Fechando:"}
    return dict(id="kelvin2", dur=dur, falante="Kelvin Dias", papel="Fechamento", capitulo=5, titulo="", semTitulo=True, janelas=jan, chips=[], legendas=P.legendas(w, dur, troca))
