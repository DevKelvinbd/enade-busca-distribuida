// Teste de carga da busca (RNF01) com k6.
//   MODO=sem_cache : toda requisição vai ao Elasticsearch (parâmetro sem_cache, só Professor)
//   MODO=com_cache : consultas seguem distribuição de Zipf (poucas muito repetidas), como no uso real
// Rodar com ./bench/rodar_latencia.sh
import http from "k6/http";
import { check } from "k6";
import { Counter, Trend } from "k6/metrics";

const BASE = __ENV.BASE || "http://api:8000";
const MODO = __ENV.MODO || "sem_cache";
const VUS = parseInt(__ENV.VUS || "10", 10);

const latencia = new Trend("latencia_busca_ms", true);
const latHit = new Trend("latencia_hit_ms", true);    // só respostas servidas do cache
const latMiss = new Trend("latencia_miss_ms", true);  // só respostas calculadas no Elasticsearch
const acertos = new Counter("cache_hit");
const faltas = new Counter("cache_miss");

export const options = {
  vus: VUS,
  duration: __ENV.DURACAO || "40s",
  summaryTrendStats: ["min", "med", "p(90)", "p(95)", "p(99)", "max", "avg", "count"],
};

const TERMOS = [
  "ética", "sustentabilidade", "democracia", "direitos humanos", "meio ambiente", "cidadania",
  "tecnologia", "inovação", "desigualdade social", "políticas públicas", "globalização", "violência",
  "educação inclusiva", "saúde pública", "racismo", "gênero", "trabalho", "cultura", "diversidade",
  "algoritmo", "banco de dados", "rede de computadores", "engenharia de software", "segurança da informação",
  "inteligência artificial", "estatística", "probabilidade", "gestão de projetos", "custos", "contabilidade",
  "direito constitucional", "contrato", "responsabilidade civil", "energia renovável", "resíduos sólidos",
  "mudanças climáticas", "urbanização", "mobilidade urbana", "vacinação", "epidemia", "sistema único de saúde",
  "avaliação da aprendizagem", "currículo", "formação de professores", "alfabetização", "língua portuguesa",
  "literatura", "história do Brasil", "geografia", "economia", "mercado", "empreendedorismo", "marketing",
  "logística", "qualidade", "estrutura de dados", "programação orientada a objetos", "sistemas operacionais",
  "concreto armado", "circuito elétrico",
];
const FILTROS = ["", "&tipo=objetiva", "&componente=FG", "&componente=CE", "&ano_de=2015", "&tipo=discursiva"];
const PAGINAS = [1, 2];

const CONSULTAS = [];
for (const t of TERMOS) for (const f of FILTROS) for (const p of PAGINAS) {
  CONSULTAS.push(`q=${encodeURIComponent(t)}${f}&pagina=${p}&tamanho=10`);
}

// Zipf (s = 1,1): a consulta de posto r é sorteada com probabilidade proporcional a 1/r^s
const S = 1.1;
const PESOS = CONSULTAS.map((_, i) => 1 / Math.pow(i + 1, S));
const TOTAL = PESOS.reduce((a, b) => a + b, 0);
const ACUM = [];
PESOS.reduce((a, p, i) => (ACUM[i] = a + p / TOTAL), 0);

function sortear() {
  if (MODO === "sem_cache") return CONSULTAS[Math.floor(Math.random() * CONSULTAS.length)] + "&sem_cache=true";
  const u = Math.random();
  let lo = 0, hi = ACUM.length - 1;
  while (lo < hi) { const m = (lo + hi) >> 1; if (ACUM[m] < u) lo = m + 1; else hi = m; }
  return CONSULTAS[lo];
}

export function setup() {
  const r = http.post(`${BASE}/auth/login`, JSON.stringify({ usuario: __ENV.USUARIO, senha: __ENV.SENHA }),
    { headers: { "Content-Type": "application/json" } });
  if (r.status !== 200) throw new Error(`login falhou: ${r.status}`);
  const cab = { Authorization: `Bearer ${r.json("token")}` };
  if (MODO === "com_cache") http.post(`${BASE}/cache/invalidar?zerar_contadores=true`, null, { headers: cab });
  return { cab };
}

export default function (dados) {
  const r = http.get(`${BASE}/questoes?${sortear()}`, { headers: dados.cab });
  check(r, { "status 200": (x) => x.status === 200 });
  latencia.add(r.timings.duration);
  const c = r.headers["X-Cache"];
  if (c === "HIT") { acertos.add(1); latHit.add(r.timings.duration); }
  else if (c === "MISS") { faltas.add(1); latMiss.add(r.timings.duration); }
}

export function handleSummary(d) {
  const v = d.metrics.latencia_busca_ms.values;
  const hit = d.metrics.cache_hit ? d.metrics.cache_hit.values.count : 0;
  const miss = d.metrics.cache_miss ? d.metrics.cache_miss.values.count : 0;
  const resumo = {
    modo: MODO, vus: VUS, duracao: options.duration,
    requisicoes: v.count, rps: d.metrics.http_reqs.values.rate,
    falhas: d.metrics.http_req_failed.values.passes,
    p50_ms: v.med, p90_ms: v["p(90)"], p95_ms: v["p(95)"], p99_ms: v["p(99)"], max_ms: v.max, media_ms: v.avg,
    cache_hit: hit, cache_miss: miss, taxa_acerto: hit + miss ? hit / (hit + miss) : null,
  };
  for (const [nome, chave] of [["hit", "latencia_hit_ms"], ["miss", "latencia_miss_ms"]]) {
    const t = d.metrics[chave] ? d.metrics[chave].values : null;
    resumo[`${nome}_p50_ms`] = t ? t.med : null;
    resumo[`${nome}_p95_ms`] = t ? t["p(95)"] : null;
    resumo[`${nome}_p99_ms`] = t ? t["p(99)"] : null;
  }
  return { [`/bench/saida/latencia-${MODO}-${VUS}vus.json`]: JSON.stringify(resumo, null, 1), stdout: JSON.stringify(resumo) + "\n" };
}
