#!/usr/bin/env python3
"""Captura telas REAIS do cliente web (http://localhost:8080) para o vídeo de demonstração.
Usa o Chrome sem janela pelo mesmo cliente CDP do motor de render. As senhas de demonstração são lidas do
.env e digitadas no formulário de login; não são impressas nem gravadas nas imagens (campo do tipo senha)."""
import base64, json, socket, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path.home() / ".claude/skills/super-editor/scripts"))
from motor_render import MiniCDPClient, find_chrome

RAIZ = Path(__file__).resolve().parent.parent
SAIDA = RAIZ / "video" / "telas"; SAIDA.mkdir(parents=True, exist_ok=True)
ENV = dict(l.strip().split("=", 1) for l in (RAIZ / ".env").read_text().splitlines() if "=" in l and not l.startswith("#"))
W, H, DPR = 1440, 810, 4 / 3
BASE = "http://localhost:8080"

with socket.socket() as s:
    s.bind(("127.0.0.1", 0)); porta = s.getsockname()[1]
perfil = tempfile.mkdtemp(prefix="enade_captura_")
proc = subprocess.Popen([find_chrome(), "--headless=new", f"--remote-debugging-port={porta}", "--remote-allow-origins=*",
                         f"--user-data-dir={perfil}", f"--window-size={W},{H}", "--hide-scrollbars", "--no-first-run",
                         "--no-default-browser-check", BASE], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
ws = None
for _ in range(150):
    try:
        alvos = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{porta}/json", timeout=1).read())
        ws = next(t["webSocketDebuggerUrl"] for t in alvos if t.get("type") == "page")
        break
    except Exception:
        time.sleep(0.1)
cdp = MiniCDPClient(ws)
cdp.call("Page.enable"); cdp.call("Runtime.enable")
cdp.call("Emulation.setDeviceMetricsOverride", {"width": W, "height": H, "deviceScaleFactor": DPR, "mobile": False})

def js(expr, espera=0.0):
    r = cdp.call("Runtime.evaluate", {"expression": expr, "awaitPromise": True, "returnByValue": True})
    if espera: time.sleep(espera)
    res = r.get("result", {})
    if r.get("exceptionDetails"): print("   !! JS:", str(r["exceptionDetails"])[:200])
    return res.get("value")

def foto(nome):
    d = cdp.call("Page.captureScreenshot", {"format": "png"})
    (SAIDA / f"{nome}.png").write_bytes(base64.b64decode(d["data"]))
    print("  tela:", nome)

def ir(url=BASE, espera=2.0):
    cdp.call("Page.navigate", {"url": url}); time.sleep(espera)

def esperar(cond, limite=15):
    fim = time.time() + limite
    while time.time() < fim:
        if js(cond): return True
        time.sleep(0.25)
    print("   !! tempo esgotado:", cond[:80]); return False

def login(usuario, senha, foto_nome=None):
    ir(); esperar("!!document.querySelector('#login-usuario')")
    js(f"document.querySelector('#login-usuario').value = {json.dumps(usuario)}; document.querySelector('#login-senha').value = {json.dumps(senha)}; true")
    if foto_nome: foto(foto_nome)
    js("document.querySelector('#form-login').requestSubmit(); true")
    esperar("document.querySelector('#tela-app') && !document.querySelector('#tela-app').hidden && document.querySelector('#resumo').textContent.length > 5")
    time.sleep(1.2)

def sair():
    js("document.querySelector('#botao-sair').click(); true", 1.2)

def buscar(q, espera=2.2):
    js(f"document.querySelector('#busca-q').value = {json.dumps(q)}; document.querySelector('#form-busca').requestSubmit(); true", espera)
    esperar("!document.querySelector('#resumo').classList.contains('carregando')")
    time.sleep(0.5)

def aba(nome, espera=2.0):
    js(f"document.querySelector('.aba[data-aba=\"{nome}\"]').click(); true", espera)

def clicar_texto(seletor, texto, espera=1.5):
    return js(f"(() => {{ const e=[...document.querySelectorAll({json.dumps(seletor)})].find(x => x.textContent.trim().includes({json.dumps(texto)})); if(!e) return false; e.click(); return true; }})()", espera)

def caixa(expr):
    """Retângulo (em px da imagem final) de um elemento: usado depois para destaques/zoom na edição."""
    r = js(f"(() => {{ const e = {expr}; if(!e) return null; const b = e.getBoundingClientRect(); return [b.x, b.y, b.width, b.height]; }})()")
    return [round(v * DPR) for v in r] if r else None

REG = {}
def marca(nome, **caixas):
    REG[nome] = {k: caixa(v) for k, v in caixas.items()}

# ============================================================= ESTUDANTE
print("estudante")
login("joao.silva", ENV["LDAP_SENHA_ESTUDANTE"], "e00_login")
js("fetch('/api/carrinho', {method:'DELETE'}).then(()=>true)", 0.5)
foto("e01_inicio")
buscar("ética"); foto("e02_etica")
marca("e02_etica", resumo="document.querySelector('#resumo')", busca="document.querySelector('#busca-q')", destaque="document.querySelector('#lista-resultados mark')",
      curso="document.querySelector('#filtros')", r1="document.querySelector('#lista-resultados > *')")
js("document.querySelector('#busca-agrupar').click(); true", 2.5); esperar("!document.querySelector('#resumo').classList.contains('carregando')"); time.sleep(.6)
foto("e03_agrupado")
marca("e03_agrupado", resumo="document.querySelector('#resumo')", agrupar="document.querySelector('#busca-agrupar').closest('label')", r1="document.querySelector('#lista-resultados > *')")
js("document.querySelector('#busca-agrupar').click(); true", 2.0)
buscar("moral"); foto("e04_moral"); marca("e04_moral", resumo="document.querySelector('#resumo')", busca="document.querySelector('#busca-q')", destaque="document.querySelector('#lista-resultados mark')")
buscar("éticos"); foto("e05_eticos"); marca("e05_eticos", resumo="document.querySelector('#resumo')", busca="document.querySelector('#busca-q')", destaque="document.querySelector('#lista-resultados mark')")
# filtros + questão com diagrama
buscar("integração SAMU hospitais diagrama de sequência")
for nome, valor in (("ano", "2021"), ("tipo_questao", "objetiva")):
    js(f"(() => {{ const d=[...document.querySelectorAll('.filtro')].find(x => x.dataset.nome==={json.dumps(nome)}); if(d) d.open=true; const i=[...document.querySelectorAll('#filtros input[type=checkbox]')].find(x => x.value==={json.dumps(valor)} || (x.closest('label')||x).textContent.trim().toLowerCase().startsWith({json.dumps(valor)})); if(i) i.click(); return !!i; }})()", 2.0)
esperar("!document.querySelector('#resumo').classList.contains('carregando')"); time.sleep(.6)
foto("e06_filtros"); marca("e06_filtros", filtros="document.querySelector('#filtros')", resumo="document.querySelector('#resumo')", r1="document.querySelector('#lista-resultados > *')")
js("document.querySelector('[data-abrir]').click(); true", 3.0)
esperar("!!document.querySelector('#modal-corpo .midia svg')", 12); time.sleep(.8)
foto("e07_questao_topo")
js("(() => { const m=[...document.querySelectorAll('#modal-corpo .midia')].find(c=>c.querySelector('svg')); m.scrollIntoView({block:'start'}); document.querySelector('#modal-corpo').scrollTop -= 12; return true; })()", 0.8)
foto("e08_mermaid"); marca("e08_mermaid", svg="document.querySelector('#modal-corpo .midia svg')", rotulo="[...document.querySelectorAll('#modal-corpo .midia')].find(c=>c.querySelector('svg')).querySelector('.midia-rotulo')")
js("(() => { const c=document.querySelector('#modal-corpo'); c.scrollTop = c.scrollHeight; return true; })()", 0.8)
foto("e09_origem")
# 403: gabarito
js("(() => { const c=document.querySelector('#modal-corpo'); c.scrollTop = 0; return true; })()", 0.3)
ok = clicar_texto("#modal button, #modal a", "gabarito", 1.8)
js("(() => { const e=[...document.querySelectorAll('#modal-corpo *')].find(x => /403|Acesso negado/.test(x.textContent) && x.children.length < 3); if(e) e.scrollIntoView({block:'center'}); return !!e; })()", 0.8)
foto("e10_gabarito_403"); marca("e10_gabarito_403", erro="[...document.querySelectorAll('#modal-corpo *')].find(x => /Acesso negado/.test(x.textContent) && x.children.length < 3)")
js("document.querySelector('#modal-fechar').click(); true", 0.8)
aba("paineis", 2.2); foto("e11_paineis_403"); marca("e11_paineis_403", erro="[...document.querySelectorAll('#aba-paineis *')].find(x => /Acesso negado/.test(x.textContent) && x.children.length < 3)")
# cache MISS -> HIT (consulta que ninguém fez ainda nesta geração)
aba("buscar", 1.0); js("document.querySelector('#limpar-filtros').click(); true", 1.5)
buscar("sustentabilidade"); foto("e12_cache_miss"); marca("e12_cache_miss", resumo="document.querySelector('#resumo')")
REG["e12_cache_miss"]["texto"] = js("document.querySelector('#resumo').textContent.replace(/\\s+/g,' ').trim()")
buscar("sustentabilidade"); foto("e13_cache_hit"); marca("e13_cache_hit", resumo="document.querySelector('#resumo')")
REG["e13_cache_hit"]["texto"] = js("document.querySelector('#resumo').textContent.replace(/\\s+/g,' ').trim()")
# lista
js("[...document.querySelectorAll('[data-lista]')].slice(0,3).forEach(b => b.click()); true", 1.8)
foto("e14_lista_marcada"); marca("e14_lista_marcada", contador="document.querySelector('#lista-contador')", b1="document.querySelector('[data-lista]')")
aba("lista", 2.0); foto("e15_lista")
ir(BASE, 2.5); esperar("!document.querySelector('#tela-app').hidden"); aba("lista", 2.0); foto("e16_lista_recarregada")
marca("e16_lista_recarregada", itens="document.querySelector('#lista-itens')", contador="document.querySelector('#lista-contador')")
# token do estudante para o curl do terminal (fica só em arquivo local ignorado pelo Git)
sair()

# ============================================================= PROFESSORA
print("professora")
login("ana.souza", ENV["LDAP_SENHA_PROFESSOR"])
foto("p01_inicio")
buscar("integração SAMU hospitais diagrama de sequência")
js("document.querySelector('[data-abrir]').click(); true", 3.0)
esperar("!!document.querySelector('#modal-corpo .midia svg')", 12)
clicar_texto("#modal button, #modal a", "gabarito", 2.0)
js("(() => { const e=[...document.querySelectorAll('#modal-corpo *')].find(x => /Gabarito/.test(x.textContent) && x.children.length < 4 && x.offsetHeight < 200); if(e) e.scrollIntoView({block:'center'}); return !!e; })()", 0.8)
foto("p02_gabarito")
js("document.querySelector('#modal-fechar').click(); true", 0.8)
aba("paineis", 4.5); esperar("!!document.querySelector('#graf-competencias')", 10); time.sleep(2.0); foto("p03_paineis")
js("document.querySelector('#graf-cursos').scrollIntoView({block:'center'}); true", 1.0); foto("p04_paineis_cursos")
aba("buscar", 1.0); buscar("ética")
js("[...document.querySelectorAll('[data-lista]')].slice(0,4).forEach(b => b.click()); true", 1.8)
aba("lista", 2.0); foto("p05_lista"); marca("p05_lista", pdf="document.querySelector('#exp-pdf')")
pdf = js("fetch('/api/carrinho/exportar?formato=pdf&com_gabarito=true').then(r => r.arrayBuffer()).then(b => { let s=''; const u=new Uint8Array(b); for (let i=0;i<u.length;i+=8192) s+=String.fromCharCode.apply(null,u.subarray(i,i+8192)); return btoa(s); })")
if pdf: (SAIDA / "simulado.pdf").write_bytes(base64.b64decode(pdf)); print("  simulado.pdf", len(pdf))
aba("saude", 4.0); time.sleep(1.5); foto("p06_saude")
marca("p06_saude", cache="document.querySelector('#saude-cache')", comp="document.querySelector('#saude-componentes')")
js("document.querySelector('#saude-cache').scrollIntoView({block:'center'}); true", 0.8); foto("p07_saude_cache")
marca("p07_saude_cache", cache="document.querySelector('#saude-cache')")
sair()
(SAIDA / "regioes.json").write_text(json.dumps(REG, ensure_ascii=False, indent=1))
cdp.close(); proc.terminate()
print("fim")
