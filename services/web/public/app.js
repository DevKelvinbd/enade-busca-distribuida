/* Cliente web da plataforma ENADE Busca (camada 5).
   Sem framework: uma página, quatro abas e chamadas à API em /api (mesma origem, cookie HttpOnly). */
"use strict";

const API = "/api";
const $ = (s, raiz = document) => raiz.querySelector(s);
const $$ = (s, raiz = document) => [...raiz.querySelectorAll(s)];

const estado = {
  usuario: null,
  filtros: { area: [], curso: [], ano: [], tipo: [], componente: [], competencia: [] },
  pagina: 1,
  tamanho: 10,
  lista: new Set(),
  graficos: {},
};

const NOMES_FILTRO = {
  area: "Área", curso: "Curso", ano: "Ano", tipo: "Tipo de questão", componente: "Componente", competencia: "Competência",
};
const FACETA_DO_FILTRO = { tipo: "tipo_questao", competencia: "competencias" };
const ROTULOS = { FG: "Formação Geral", CE: "Componente Específico", objetiva: "Objetiva", discursiva: "Discursiva" };

mermaid.initialize({ startOnLoad: false, securityLevel: "strict", theme: "neutral" });

// ------------------------------------------------------------------ utilidades
class ErroApi extends Error {
  constructor(status, detalhe) { super(detalhe); this.status = status; }
}

async function api(caminho, opcoes = {}) {
  const resp = await fetch(API + caminho, {
    credentials: "same-origin",
    headers: opcoes.body ? { "Content-Type": "application/json" } : undefined,
    ...opcoes,
  });
  if (resp.status === 401 && !caminho.startsWith("/auth/login")) {
    mostrarLogin();
    throw new ErroApi(401, "Sessão expirada. Entre novamente.");
  }
  if (!resp.ok) {
    let detalhe = resp.statusText;
    try { const j = await resp.json(); detalhe = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* sem corpo */ }
    throw new ErroApi(resp.status, detalhe);
  }
  if (opcoes.bruto) return resp;
  return resp.status === 204 ? null : resp.json();
}

const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (n) => Number(n ?? 0).toLocaleString("pt-BR");

/** Markdown (texto extraído do PDF) -> HTML higienizado, com fórmulas LaTeX renderizadas. */
function renderizarTexto(alvo, markdown) {
  alvo.innerHTML = DOMPurify.sanitize(marked.parse(markdown || "", { breaks: true, gfm: true }));
  renderMathInElement(alvo, {
    delimiters: [
      { left: "$$", right: "$$", display: true }, { left: "\\[", right: "\\]", display: true },
      { left: "$", right: "$", display: false }, { left: "\\(", right: "\\)", display: false },
    ],
    throwOnError: false,
  });
}

let temporizadorAviso;
function avisar(mensagem, { status = null, ok = false } = {}) {
  const el = $("#aviso");
  el.className = "aviso" + (ok ? " ok" : "");
  el.innerHTML = (status ? `<strong>${status}</strong>` : "") + `<span>${esc(mensagem)}</span>`;
  el.hidden = false;
  clearTimeout(temporizadorAviso);
  temporizadorAviso = setTimeout(() => { el.hidden = true; }, 9000);
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function tratarErro(e) {
  if (e.status === 401) return;
  avisar(e.message || "Falha inesperada", { status: e.status });
}

// ------------------------------------------------------------------ sessão
function mostrarLogin() {
  estado.usuario = null;
  $("#tela-app").hidden = true;
  $("#tela-login").hidden = false;
  if ($("#modal").open) $("#modal").close();
}

async function entrar(usuario) {
  estado.usuario = usuario;
  $("#tela-login").hidden = true;
  $("#tela-app").hidden = false;
  $("#usuario-nome").textContent = usuario.nome;
  const selo = $("#usuario-perfil");
  selo.textContent = usuario.perfil;
  selo.className = "selo " + usuario.perfil;
  trocarAba("buscar");
  await carregarLista();
  await buscar();
}

$("#form-login").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const erro = $("#login-erro");
  erro.hidden = true;
  try {
    const r = await api("/auth/login", {
      method: "POST",
      body: JSON.stringify({ usuario: $("#login-usuario").value, senha: $("#login-senha").value }),
    });
    $("#login-senha").value = "";
    await entrar(r.usuario);
  } catch (e) {
    erro.textContent = `${e.status ? e.status + " — " : ""}${e.message}`;
    erro.hidden = false;
  }
});

$("#botao-sair").addEventListener("click", async () => {
  try { await api("/auth/logout", { method: "POST" }); } catch { /* já sem sessão */ }
  estado.lista.clear();
  mostrarLogin();
});

// ------------------------------------------------------------------ abas
function trocarAba(nome) {
  $$(".aba").forEach((b) => b.classList.toggle("ativa", b.dataset.aba === nome));
  $$(".pagina").forEach((p) => { p.hidden = p.id !== "aba-" + nome; });
  if (nome === "lista") mostrarLista();
  if (nome === "paineis") carregarPaineis();
  if (nome === "saude") carregarSaude();
}
$$(".aba").forEach((b) => b.addEventListener("click", () => trocarAba(b.dataset.aba)));

// ------------------------------------------------------------------ busca
function parametrosBusca() {
  const p = new URLSearchParams();
  const q = $("#busca-q").value.trim();
  if (q) p.set("q", q);
  for (const [nome, valores] of Object.entries(estado.filtros)) {
    if (nome === "tipo" || nome === "componente") { if (valores.length === 1) p.set(nome, valores[0]); }
    else valores.forEach((v) => p.append(nome, v));
  }
  p.set("pagina", estado.pagina);
  p.set("tamanho", estado.tamanho);
  p.set("ordenar", $("#busca-ordenar").value);
  if ($("#busca-agrupar").checked) p.set("agrupar", "true");
  return p;
}

let buscaAtual = 0;
async function buscar() {
  const esta = ++buscaAtual;
  $("#resumo").classList.add("carregando");
  try {
    const r = await api("/questoes?" + parametrosBusca());
    if (esta !== buscaAtual) return; // chegou uma resposta antiga: vale só a da última busca
    $("#resumo").classList.remove("carregando");
    desenharResumo(r);
    desenharFiltros(r.facetas);
    desenharResultados(r);
    desenharPaginacao(r);
  } catch (e) { if (esta === buscaAtual) { $("#resumo").classList.remove("carregando"); tratarErro(e); } }
}

function desenharResumo(r) {
  const agrupado = r.grupos != null;
  const classe = r.cache.toLowerCase();
  $("#resumo").innerHTML = `
    <span><b>${fmt(r.total)}</b> ${r.total === 1 ? "questão" : "questões"}
      ${agrupado ? ` em <b>${fmt(r.grupos)}</b> grupos de questões equivalentes` : ""}
      · <b>${fmt(r.cursos_distintos)}</b> ${r.cursos_distintos === 1 ? "curso" : "cursos"}</span>
    <span>resposta em <b>${r.tempo_ms.toLocaleString("pt-BR")} ms</b></span>
    <span class="etiqueta ${classe}" title="HIT = veio do Redis; MISS = consultou o Elasticsearch e gravou no Redis">cache ${esc(r.cache)}</span>`;
}

function desenharFiltros(facetas) {
  const abertos = new Set($$(".filtro[open]").map((d) => d.dataset.nome));
  const primeiraVez = !$(".filtro");
  const termos = Object.fromEntries($$(".filtro-busca").map((i) => [i.dataset.nome, i.value]));
  $("#filtros").innerHTML = Object.keys(NOMES_FILTRO).map((nome) => {
    const baldes = facetas[FACETA_DO_FILTRO[nome] || nome] || [];
    const marcados = estado.filtros[nome];
    // valores marcados continuam visíveis mesmo que a faceta atual não os traga
    const extras = marcados.filter((m) => !baldes.some((b) => String(b.valor) === String(m))).map((m) => ({ valor: m, total: 0 }));
    const opcoes = [...extras, ...baldes].map((b) => `
      <label data-texto="${esc(String(b.valor).toLowerCase())}">
        <input type="checkbox" data-filtro="${nome}" value="${esc(b.valor)}" ${marcados.includes(String(b.valor)) ? "checked" : ""}>
        <span class="nome">${esc(ROTULOS[b.valor] || b.valor)}</span><span class="qtd">${fmt(b.total)}</span>
      </label>`).join("");
    const aberto = primeiraVez ? ["area", "ano", "tipo", "componente"].includes(nome) : abertos.has(nome);
    const comBusca = baldes.length > 12;
    return `<details class="filtro" data-nome="${nome}" ${aberto || marcados.length ? "open" : ""}>
      <summary>${NOMES_FILTRO[nome]}${marcados.length ? ` (${marcados.length})` : ""}</summary>
      ${comBusca ? `<input class="filtro-busca" data-nome="${nome}" placeholder="filtrar…" value="${esc(termos[nome] || "")}">` : ""}
      <div class="filtro-opcoes">${opcoes || '<span class="qtd">sem valores</span>'}</div>
    </details>`;
  }).join("");
  $$(".filtro-busca").forEach((i) => filtrarOpcoes(i));
}

function filtrarOpcoes(campo) {
  const termo = campo.value.trim().toLowerCase();
  $$("label", campo.parentElement).forEach((l) => { l.hidden = termo && !l.dataset.texto.includes(termo); });
}

$("#filtros").addEventListener("input", (ev) => {
  if (ev.target.classList.contains("filtro-busca")) filtrarOpcoes(ev.target);
});
$("#filtros").addEventListener("change", (ev) => {
  const caixa = ev.target.closest("input[data-filtro]");
  if (!caixa) return;
  const lista = estado.filtros[caixa.dataset.filtro];
  if (caixa.checked) lista.push(caixa.value); else lista.splice(lista.indexOf(caixa.value), 1);
  estado.pagina = 1;
  buscar();
});

function etiquetas(q) {
  return `
    <span class="etiqueta ano">${q.ano}</span>
    <span class="etiqueta curso">${esc(q.curso)}</span>
    <span class="etiqueta ${q.componente.toLowerCase()}">${ROTULOS[q.componente]}</span>
    <span class="etiqueta tipo">${ROTULOS[q.tipo_questao]} · ${esc(q.rotulo)}</span>
    ${q.anulada ? '<span class="etiqueta anulada">Anulada</span>' : ""}
    ${q.gabarito ? `<span class="etiqueta gabarito" title="Visível só para Professor">Gabarito ${esc(q.gabarito)}</span>` : ""}`;
}

function botaoLista(id) {
  const dentro = estado.lista.has(id);
  return `<button class="botao pequeno ${dentro ? "ativo" : ""}" data-lista="${esc(id)}">${dentro ? "Na lista ✓" : "+ Lista"}</button>`;
}

function desenharResultados(r) {
  const alvo = $("#lista-resultados");
  if (!r.itens.length) {
    alvo.innerHTML = `<div class="vazio"><b>Nenhuma questão encontrada.</b><br>Tente outros termos ou remova algum filtro.</div>`;
    return;
  }
  alvo.innerHTML = r.itens.map((q) => {
    const d = q.destaques || {};
    // o destaque vem do Elasticsearch já com HTML escapado e <mark> em volta do termo
    const trecho = (d.enunciado || []).join(" … ") || esc((q.enunciado || "").slice(0, 260));
    const extra = (d.texto_base || d["alternativas.texto"] || [])[0];
    const outros = (q.equivalentes || []).filter((e) => e.id !== q.id);
    return `<article class="resultado">
      <div class="resultado-topo">${etiquetas(q)}</div>
      <p class="resultado-trecho" data-abrir="${esc(q.id)}">${trecho}</p>
      ${extra ? `<p class="resultado-extra">… ${extra} …</p>` : ""}
      <div class="resultado-topo">${(q.competencias || []).slice(0, 3).map((c) => `<span class="etiqueta comp">${esc(c)}</span>`).join("")}</div>
      ${outros.length ? `<div class="equivalentes">Mesma questão aplicada em <b>${q.total_equivalentes}</b> provas:
          ${[q, ...outros].map((e) => `<span class="etiqueta curso">${esc(e.curso)}</span>`).join("")}</div>` : ""}
      <div class="resultado-base">
        <span class="origem">Origem: <a href="${esc(q.origem.url)}" target="_blank" rel="noopener">${esc(q.origem.pdf)}</a>, pág. ${q.origem.pagina_inicial}${q.origem.pagina_final > q.origem.pagina_inicial ? "–" + q.origem.pagina_final : ""}</span>
        <span class="acoes"><button class="botao pequeno" data-abrir="${esc(q.id)}">Ver questão</button>${botaoLista(q.id)}</span>
      </div>
    </article>`;
  }).join("");
}

function desenharPaginacao(r) {
  const alvo = $("#paginacao");
  if (r.paginas <= 1) { alvo.innerHTML = ""; return; }
  const ultima = Math.min(r.paginas, Math.floor(10000 / r.tamanho));
  alvo.innerHTML = `
    <button class="botao pequeno" data-pagina="${r.pagina - 1}" ${r.pagina <= 1 ? "disabled" : ""}>← Anterior</button>
    <span>página <b>${r.pagina}</b> de ${fmt(ultima)}</span>
    <button class="botao pequeno" data-pagina="${r.pagina + 1}" ${r.pagina >= ultima ? "disabled" : ""}>Próxima →</button>`;
}

$("#paginacao").addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-pagina]");
  if (!b) return;
  estado.pagina = Number(b.dataset.pagina);
  buscar().then(() => window.scrollTo({ top: 0 }));
});
$("#form-busca").addEventListener("submit", (ev) => { ev.preventDefault(); estado.pagina = 1; buscar(); });
$("#busca-agrupar").addEventListener("change", () => { estado.pagina = 1; buscar(); });
$("#busca-ordenar").addEventListener("change", () => { estado.pagina = 1; buscar(); });
$("#limpar-filtros").addEventListener("click", () => {
  Object.values(estado.filtros).forEach((l) => { l.length = 0; });
  estado.pagina = 1;
  buscar();
});

document.addEventListener("click", (ev) => {
  const abrir = ev.target.closest("[data-abrir]");
  if (abrir) return abrirQuestao(abrir.dataset.abrir);
  const lista = ev.target.closest("[data-lista]");
  if (lista) return alternarLista(lista.dataset.lista);
});

// ------------------------------------------------------------------ detalhe da questão
async function abrirQuestao(id) {
  let q;
  try { q = await api("/questoes/" + encodeURIComponent(id)); } catch (e) { return tratarErro(e); }
  $("#modal-titulo").innerHTML = etiquetas(q) + botaoLista(q.id);
  const corpo = $("#modal-corpo");
  const professor = estado.usuario.perfil === "professor";
  corpo.innerHTML = `
    ${q.texto_base ? '<div class="secao"><h4>Texto-base</h4><div class="texto" id="m-base"></div></div>' : ""}
    ${q.midias?.length ? '<div class="secao"><h4>Fórmulas, tabelas e figuras convertidas</h4><div id="m-midias"></div></div>' : ""}
    <div class="secao"><h4>Enunciado</h4><div class="texto" id="m-enunciado"></div></div>
    ${q.alternativas?.length ? `<div class="secao"><h4>Alternativas</h4><ul class="alternativas">
      ${q.alternativas.map((a, i) => `<li class="${q.gabarito === a.letra ? "correta" : ""}"><span class="letra">${a.letra}</span><span class="texto" id="m-alt-${i}"></span></li>`).join("")}
    </ul></div>` : ""}
    <div class="secao"><h4>Gabarito</h4><div id="m-gabarito"></div></div>
    <div class="secao"><h4>Metadados</h4>
      <div class="resultado-topo">
        <span class="etiqueta tipo">Área: ${esc(q.area)}</span>
        ${(q.competencias || []).map((c) => `<span class="etiqueta comp">Competência: ${esc(c)}</span>`).join("")}
        ${(q.objetos_conhecimento || []).map((c) => `<span class="etiqueta comp">Objeto: ${esc(c)}</span>`).join("")}
      </div>
    </div>
    <div class="rastro">Rastreabilidade: extraída de
      <a href="${esc(q.origem.url)}" target="_blank" rel="noopener">${esc(q.origem.pdf)}</a>,
      página ${q.origem.pagina_inicial}${q.origem.pagina_final > q.origem.pagina_inicial ? " a " + q.origem.pagina_final : ""}
      · identificador <code>${esc(q.id)}</code> · extrator ${esc(q.extrator_versao)}</div>`;

  if (q.texto_base) renderizarTexto($("#m-base"), q.texto_base);
  renderizarTexto($("#m-enunciado"), q.enunciado);
  (q.alternativas || []).forEach((a, i) => renderizarTexto($("#m-alt-" + i), a.texto));
  if (q.midias?.length) await desenharMidias($("#m-midias"), q.midias);

  const g = $("#m-gabarito");
  if (professor) {
    desenharGabarito(g, q);
  } else {
    g.innerHTML = `<button class="botao" id="m-ver-gabarito">Ver gabarito</button>
      <span class="sub"> Disponível apenas para o perfil Professor.</span>`;
    $("#m-ver-gabarito").addEventListener("click", async () => {
      try {
        desenharGabarito(g, await api(`/questoes/${encodeURIComponent(q.id)}/gabarito`));
      } catch (e) {
        g.innerHTML = `<div class="caixa-negado"><b>${e.status} — acesso negado.</b> ${esc(e.message)}</div>`;
      }
    });
  }
  if (!$("#modal").open) $("#modal").showModal();
  corpo.scrollTop = 0;
}

function desenharGabarito(alvo, q) {
  if (q.anulada) {
    alvo.innerHTML = '<div class="caixa-negado"><b>Questão anulada</b> pelo INEP — mantida no acervo e sinalizada.</div>';
  } else if (q.tipo_questao === "discursiva") {
    alvo.innerHTML = `<div class="caixa-gabarito"><b>Padrão de resposta</b><div class="texto" id="m-padrao"></div></div>`;
    renderizarTexto($("#m-padrao"), q.padrao_resposta || "_Padrão de resposta não disponível para esta questão._");
  } else {
    alvo.innerHTML = `<div class="caixa-gabarito">Alternativa correta: <b>${esc(q.gabarito || "não disponível")}</b>
      ${q.gabarito_origem ? ` <span class="sub">— ${esc(q.gabarito_origem.pdf)}, pág. ${q.gabarito_origem.pagina}</span>` : ""}</div>`;
  }
}

async function desenharMidias(alvo, midias) {
  alvo.innerHTML = "";
  let n = 0;
  for (const m of midias) {
    const caixa = document.createElement("div");
    caixa.className = "midia";
    const rotulo = `<div class="midia-rotulo"><span class="etiqueta tipo">${esc(m.tipo)} → ${esc(m.formato)}</span>
      <span>pág. ${m.pagina} · método: ${esc(m.metodo)}</span></div>`;
    caixa.innerHTML = rotulo + '<div class="conteudo"></div>';
    const c = $(".conteudo", caixa);
    alvo.appendChild(caixa);
    if (m.formato === "imagem") {
      c.innerHTML = `<img loading="lazy" alt="${esc(m.descricao || "Figura da questão")}" src="${API}/media/${m.conteudo.split("/").map(encodeURIComponent).join("/")}">`;
      $("img", c).addEventListener("error", () => {
        c.innerHTML = '<span class="sub">Recorte da figura indisponível neste ambiente (gerado pela etapa de extração em data/media).</span>';
      });
    } else if (m.formato === "markdown") {
      renderizarTexto(c, m.conteudo);
    } else if (m.formato === "latex") {
      try { katex.render(m.conteudo, c, { displayMode: true, throwOnError: true }); }
      catch { c.innerHTML = `<pre>${esc(m.conteudo)}</pre>`; }
    } else if (m.formato === "mermaid") {
      try { c.innerHTML = (await mermaid.render(`diagrama-${Date.now()}-${n++}`, m.conteudo)).svg; }
      catch { c.innerHTML = `<pre>${esc(m.conteudo)}</pre>`; }
    }
  }
}

$("#modal-fechar").addEventListener("click", () => $("#modal").close());
$("#modal").addEventListener("click", (ev) => { if (ev.target === $("#modal")) $("#modal").close(); });

// ------------------------------------------------------------------ lista (carrinho)
async function carregarLista() {
  try {
    const r = await api("/carrinho");
    estado.lista = new Set(r.ids);
    atualizarContador();
    return r;
  } catch (e) { tratarErro(e); return { itens: [], ids: [] }; }
}

function atualizarContador() {
  $("#lista-contador").textContent = estado.lista.size;
  $$("[data-lista]").forEach((b) => { b.outerHTML = botaoLista(b.dataset.lista); });
}

async function alternarLista(id) {
  try {
    if (estado.lista.has(id)) {
      await api("/carrinho/itens/" + encodeURIComponent(id), { method: "DELETE" });
      estado.lista.delete(id);
    } else {
      await api("/carrinho/itens", { method: "POST", body: JSON.stringify({ id }) });
      estado.lista.add(id);
    }
    atualizarContador();
    if (!$("#aba-lista").hidden) mostrarLista();
  } catch (e) { tratarErro(e); }
}

async function mostrarLista() {
  const r = await carregarLista();
  const alvo = $("#lista-itens");
  if (!r.itens.length) {
    alvo.innerHTML = '<div class="vazio"><b>Sua lista está vazia.</b><br>Use o botão “+ Lista” nos resultados da busca.</div>';
    return;
  }
  alvo.innerHTML = r.itens.map((q, i) => `
    <div class="item-lista">
      <div class="n">${i + 1}</div>
      <div class="corpo">
        <div class="resultado-topo">${etiquetas(q)}</div>
        <p>${esc(q.enunciado)}${q.enunciado.length >= 240 ? "…" : ""}</p>
      </div>
      <div class="acoes">
        <button class="botao pequeno" data-abrir="${esc(q.id)}">Ver</button>
        <button class="botao pequeno fantasma" data-lista="${esc(q.id)}">Remover</button>
      </div>
    </div>`).join("");
}

async function exportar(formato) {
  try {
    const p = new URLSearchParams({ formato, com_gabarito: $("#exp-gabarito").checked });
    const resp = await api("/carrinho/exportar?" + p, { bruto: true });
    const nome = /filename="([^"]+)"/.exec(resp.headers.get("Content-Disposition") || "")?.[1] || `simulado.${formato}`;
    const url = URL.createObjectURL(await resp.blob());
    const a = Object.assign(document.createElement("a"), { href: url, download: nome });
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
    avisar(`Arquivo ${nome} gerado.`, { ok: true });
  } catch (e) { tratarErro(e); }
}
$("#exp-pdf").addEventListener("click", () => exportar("pdf"));
$("#exp-json").addEventListener("click", () => exportar("json"));
$("#lista-esvaziar").addEventListener("click", async () => {
  try { await api("/carrinho", { method: "DELETE" }); estado.lista.clear(); atualizarContador(); mostrarLista(); }
  catch (e) { tratarErro(e); }
});

// ------------------------------------------------------------------ painéis (somente Professor)
const CORES = ["#16283f", "#c8791b", "#2f7d57", "#2c62a8", "#8a4fa3", "#b23a2e", "#1d6470", "#7a6a3a"];

function bloqueio(e) {
  return `<div class="cartao bloqueio"><div class="codigo">${e.status}</div>
    <h3>Acesso negado</h3><p>${esc(e.message)}</p></div>`;
}

const HTML_PAINEIS = $("#paineis-conteudo").innerHTML;

async function carregarPaineis() {
  const alvo = $("#paineis-conteudo");
  const curso = $("#painel-curso").value;
  const p = curso ? "?" + new URLSearchParams({ curso }) : "";
  let comp, dist;
  try {
    [comp, dist] = await Promise.all([api("/analises/competencias-por-ano" + p), api("/analises/distribuicao-cursos" + p)]);
  } catch (e) {
    if (e.status === 403) { alvo.innerHTML = bloqueio(e); return; }
    return tratarErro(e);
  }
  if (!$("#graf-competencias")) alvo.innerHTML = HTML_PAINEIS;

  const sel = $("#painel-curso");
  if (sel.options.length <= 1) {
    const f = await api("/filtros");
    f.curso.forEach((c) => sel.add(new Option(c.valor, c.valor)));
  }

  Object.values(estado.graficos).forEach((g) => g.destroy());
  estado.graficos.comp = new Chart($("#graf-competencias"), {
    type: "bar",
    data: {
      labels: comp.anos,
      datasets: comp.series.map((s, i) => ({ label: s.competencia, data: s.valores, backgroundColor: CORES[i % CORES.length] })),
    },
    options: {
      maintainAspectRatio: false,
      scales: {
        x: { stacked: true, title: { display: true, text: "Edição do ENADE (ano)" } },
        y: { stacked: true, title: { display: true, text: "Questões (nº)" }, beginAtZero: true },
      },
      plugins: { legend: { position: "bottom", labels: { boxWidth: 12 } } },
    },
  });

  const top = dist.cursos.slice(0, 25);
  estado.graficos.cursos = new Chart($("#graf-cursos"), {
    type: "bar",
    data: {
      labels: top.map((c) => c.curso),
      datasets: [
        { label: "Objetivas", data: top.map((c) => c.objetivas), backgroundColor: "#16283f" },
        { label: "Discursivas", data: top.map((c) => c.discursivas), backgroundColor: "#c8791b" },
      ],
    },
    options: {
      indexAxis: "y",
      maintainAspectRatio: false,
      scales: {
        x: { stacked: true, title: { display: true, text: "Questões indexadas (nº)" }, beginAtZero: true },
        y: { stacked: true, ticks: { autoSkip: false, font: { size: 11 } } },
      },
      plugins: { legend: { position: "bottom", labels: { boxWidth: 12 } } },
    },
  });
}
$("#painel-curso").addEventListener("change", carregarPaineis);

// ------------------------------------------------------------------ saúde
const NOMES_COMPONENTE = {
  elasticsearch: "Elasticsearch", redis: "Redis", ldap: "LDAP", kafka_consumidores: "Kafka → consumidores",
};

function linhasDeDetalhe(c) {
  const ignorar = new Set(["componente", "ok", "instancias"]);
  let html = Object.entries(c).filter(([k]) => !ignorar.has(k))
    .map(([k, v]) => `<dt>${esc(k.replaceAll("_", " "))}</dt><dd>${esc(typeof v === "number" ? fmt(v) : v)}</dd>`).join("");
  (c.instancias || []).forEach((i) => {
    html += `<dt>${esc(i.instancia)}</dt><dd>partições ${esc(i.particoes || "—")} · lag ${fmt(i.lag)} · ${fmt(i.indexados_total)} indexados · ${fmt(i.dlq_total)} na DLQ</dd>`;
  });
  return html;
}

async function carregarSaude() {
  const alvo = $("#saude-componentes");
  let s;
  try {
    const resp = await fetch(API + "/health/detalhado", { credentials: "same-origin" });
    if (resp.status === 401) return mostrarLogin();
    s = await resp.json(); // 503 também traz o detalhamento
  } catch (e) { return tratarErro(e); }
  alvo.innerHTML = s.componentes.map((c) => `
    <div class="saude-cartao ${c.ok ? "" : "falha"}">
      <h3>${NOMES_COMPONENTE[c.componente] || esc(c.componente)}
        <span class="etiqueta ${c.ok ? "hit" : "anulada"}">${c.ok ? "ok" : "falha"}</span></h3>
      <dl>${linhasDeDetalhe(c)}</dl>
    </div>`).join("");

  const cache = $("#saude-cache");
  try {
    const e = await api("/cache/estatisticas");
    const taxa = e.taxa_acerto == null ? "—" : (e.taxa_acerto * 100).toLocaleString("pt-BR", { maximumFractionDigits: 1 }) + " %";
    cache.innerHTML = `<div class="cartao"><h3>Cache de consultas (Redis)</h3>
      <p class="sub">Cada resposta fica ${e.ttl_s} s no Redis; toda indexação nova muda a geração do índice e invalida as respostas antigas.</p>
      <div class="numeros">
        <div class="numero"><div class="v">${taxa}</div><div class="r">taxa de acerto</div></div>
        <div class="numero"><div class="v">${fmt(e.acertos)}</div><div class="r">acertos (HIT)</div></div>
        <div class="numero"><div class="v">${fmt(e.faltas)}</div><div class="r">faltas (MISS)</div></div>
        <div class="numero"><div class="v">${fmt(e.chaves_de_cache)}</div><div class="r">respostas guardadas</div></div>
        <div class="numero"><div class="v">${fmt(e.geracao_indice)}</div><div class="r">geração do índice</div></div>
      </div>
      <div class="acoes" style="margin-top:14px"><button class="botao" id="cache-invalidar">Invalidar cache agora</button></div></div>`;
    $("#cache-invalidar").addEventListener("click", async () => {
      try { const r = await api("/cache/invalidar", { method: "POST" }); avisar(`Cache invalidado (geração ${r.geracao_indice}).`, { ok: true }); carregarSaude(); }
      catch (err) { tratarErro(err); }
    });
  } catch (e) {
    cache.innerHTML = e.status === 403
      ? `<div class="cartao"><h3>Cache de consultas (Redis)</h3><div class="caixa-negado" style="margin-top:10px"><b>403 — acesso negado.</b> ${esc(e.message)}</div></div>`
      : "";
  }
}
$("#saude-atualizar").addEventListener("click", carregarSaude);

// ------------------------------------------------------------------ início
(async function iniciar() {
  try {
    const resp = await fetch(API + "/auth/eu", { credentials: "same-origin" });
    if (resp.ok) return entrar(await resp.json());
  } catch { /* API fora do ar: mostra o login */ }
  mostrarLogin();
})();
