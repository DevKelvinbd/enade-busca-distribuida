# ENADE Busca — plataforma distribuída de busca e indexação do acervo do ENADE

Trabalho prático (AP2) da disciplina **Big Data** — Sistemas de Informação, UniCatólica de Quixadá.
Prof. Me. Décio Aguiar.

A plataforma coleta as provas, gabaritos e diretrizes do ENADE publicados pelo INEP, transforma cada
questão em um documento estruturado, publica no **Kafka**, indexa no **Elasticsearch** e oferece busca
em português por uma **API** com cache e sessão em **Redis** e um **cliente web**. Serviços se autenticam
entre si por **Kerberos**; pessoas entram por **LDAP**.

```
[1. Ingestão] ──► [2. Kafka] ──► [3. Elasticsearch] ──► [4. API / Redis] ──► [5. Cliente web]
 coleta+extração   3 brokers      3 nós, 3 shards        FastAPI              HTML/JS + nginx
                   KRaft          1 réplica
        └────────────── Kerberos (SASL/GSSAPI e SPNEGO) ──────────────┘   LDAP (usuário final)
```

## Subir tudo

Pré-requisitos: Docker com Compose v2 e cerca de 6 GB de memória disponíveis para o Docker.

```bash
./scripts/gerar-env.sh          # cria o .env com senhas aleatórias (nunca versionado)
docker compose up -d --build    # primeira vez: ~5 min (constrói imagens, cria realm, tópicos e índice)
```

| O quê | Onde |
|---|---|
| Cliente web | http://localhost:8080 |
| Documentação da API (Swagger/OpenAPI) | http://localhost:8000/docs |
| Saúde | http://localhost:8000/health (liveness) · aba **Saúde** do cliente (readiness) |
| Métricas Prometheus | http://localhost:8000/metrics |

A plataforma já sobe com uma **amostra** de 240 questões reais (seis provas de 2021 a 2023, com as figuras,
na pasta `amostra/`) publicada pelo serviço `produtor`, para que a busca funcione sem baixar o acervo. Usuários de demonstração (grupos LDAP):

| Usuário | Perfil | Senha |
|---|---|---|
| `ana.souza`, `carlos.lima` | Professor | `LDAP_SENHA_PROFESSOR` no `.env` |
| `joao.silva`, `maria.santos` | Estudante | `LDAP_SENHA_ESTUDANTE` no `.env` |

## Processar o acervo completo

```bash
make coletar      # baixa provas, gabaritos, padrões de resposta e diretrizes do INEP para data/raw
make extrair      # PDFs -> data/processed/<ano>/<curso>.jsonl (uma questão por linha)
make publicar     # publica no Kafka; os consumidores indexam no Elasticsearch
```

`make publicar FORCAR=1` republica tudo (seguro: o índice não duplica).

O acervo completo tem cerca de 3 GB e a extração leva de 25 minutos a algumas horas, conforme a máquina (as
provas de 2009 publicadas sem camada de texto passam por OCR). Para um recorte: `make ingestao ANOS="2021 2023"`. Reexecutar qualquer etapa é seguro: o coletor pula o
que já baixou, o produtor pula arquivos já publicados e o índice usa o identificador determinístico da
questão (`<ano>-<curso>-<rótulo>`) como `_id`, então nada duplica.

## Componentes

| Serviço (compose) | Papel | Autenticação |
|---|---|---|
| `kdc` | MIT Kerberos, realm `ENADE.LOCAL`; gera um keytab por serviço num volume | — |
| `ldap`, `ldap-seed` | OpenLDAP com `ou=pessoas` e `ou=grupos` (`professores`, `estudantes`) | bind |
| `kafka1..3`, `kafka-init` | Kafka 3.9 em modo KRaft; tópicos `enade.questoes.v1` (6 partições) e `enade.questoes.dlq`, RF 3, min ISR 2, ACLs | SASL/GSSAPI |
| `es01..03`, `es-certs`, `es-setup` | Elasticsearch 8.19; índice `enade-questoes-v1` (3 shards, 1 réplica), analisador PT-BR, sinônimos | Kerberos/SPNEGO no HTTP, TLS entre nós |
| `redis` | cache de consultas, sessão e lista de questões | senha |
| `produtor` | lê `data/processed` e publica no Kafka (`svc-produtor`) | Kerberos |
| `consumidor` ×2 | valida, indexa em lote, desvia inválidas para a DLQ (`svc-consumidor`) | Kerberos |
| `api` | FastAPI: busca, filtros, agregações, lista, exportação, saúde (`svc-api`) | Kerberos → ES; LDAP → usuários |
| `web` | nginx + página única (KaTeX, Mermaid, Chart.js servidos localmente) | cookie de sessão |

Opcionais: `docker compose --profile obs up -d` sobe Prometheus (`:9090`) e Redis Insight (`:5540`).

## Estrutura do repositório

```
docker-compose.yml          toda a topologia
infra/                      KDC, Kafka (JAAS, tópicos, ACLs), Elasticsearch (mapping, sinônimos), LDAP
services/pipeline/enade/    código Python (uma imagem, quatro processos)
  schema.py                 contrato de dados da questão (validação do consumidor)
  coleta/  extracao/        camada 1: coletor do INEP e extrator de PDFs
  produtor.py consumidor.py camadas 2 e 3
  api/                      camada 4
services/web/               camada 5
bench/                      testes de carga (k6), vazão, experimento de falha e gráficos
docs/relatorio/             relatório técnico no modelo SBC (LaTeX)
docs/roteiro-video.md       roteiro da demonstração em vídeo
docs/validacao/             amostra de questões conferida para medir a qualidade da extração
amostra/                    questões de exemplo publicadas na primeira subida
```

## Operação

```bash
make estado        # saúde de cada contêiner
make logs          # logs JSON do consumidor e da API
make dlq           # mensagens rejeitadas e o motivo
make dlq-teste     # publica 3 mensagens inválidas de propósito, para ver a DLQ funcionando
make testes        # testes unitários
```

Experimentos do relatório (resultados em `bench/resultados/`). Os scripts de apoio usam um ambiente Python
local: `python3 -m venv .venv && .venv/bin/pip install -r services/pipeline/requirements.txt matplotlib`.

```bash
make latencia      # RNF01 – p50/p95/p99 da busca sem e com cache (k6)
make vazao         # RNF02 – reindexa do zero medindo docs/s e lag do consumidor
make resiliencia   # RNF04 – SIGKILL em consumidor, broker e nó do ES durante a ingestão
make graficos      # figuras do relatório
make numeros       # tabelas e números do relatório, lidos dos resultados (nada é digitado à mão)
make relatorio     # compila docs/relatorio/relatorio.pdf (requer tectonic)
```

## Resultados medidos

Detalhes, método e discussão estão no [relatório](docs/relatorio/relatorio.pdf); os dados brutos, em
`bench/resultados/`. Ambiente: um notebook Apple M4 (10 núcleos, 16 GB), Docker com 7,75 GB.

| Métrica | Valor |
|---|---|
| Acervo | 1.948 PDFs coletados (3,3 GB); 20.106 questões de 497 provas, 112 cursos e 20 edições |
| Qualidade da extração | amostra independente de 30 questões: 73 % com todos os campos corretos; tipo, componente e gabarito corretos nas 90 conferidas ([docs/validacao](docs/validacao/README.md)) |
| Vazão de ingestão | 718 documentos/s indexados; lag máximo do grupo: 577 mensagens |
| Latência sem cache (10 usuários) | p50 104 ms · p95 223 ms · p99 329 ms |
| Latência com cache (10 usuários) | p50 10 ms · p95 25 ms · p99 76 ms; taxa de acerto 97,5 % |
| Falha induzida | `SIGKILL` em consumidor, broker e nó do Elasticsearch durante a carga: 0 perdidos, 0 duplicados |

## Segurança

- **Nenhum segredo no Git** (RNF08): senhas ficam no `.env` (ignorado); keytabs Kerberos e certificados TLS
  são gerados em tempo de execução dentro de volumes Docker. `.env.example` documenta as variáveis.
- **Kerberos** (RF22): brokers, quórum KRaft, produtor e consumidor usam SASL/GSSAPI; consumidor e API falam
  com o Elasticsearch por SPNEGO com autenticação mútua. Cada serviço tem principal próprio e monta apenas o
  seu keytab; ACLs do Kafka e papéis do Elasticsearch dão a cada um só o que precisa (a API, por exemplo,
  não consegue escrever no índice).
- **LDAP** (RF23/RF24): a API localiza o usuário, valida a senha com *bind* e define o perfil pelo grupo.
  Estudante não recebe gabarito nem padrão de resposta e leva **403** em gabarito, painéis, exportação e
  estatísticas de cache (RF25).

Limitações conhecidas: o realm Kerberos do Elasticsearch exige licença *trial* (30 dias); o tráfego Kafka e
HTTP interno é autenticado mas não cifrado (rede Docker de laboratório); o transporte entre nós do
Elasticsearch usa TLS, pois o produto não oferece Kerberos nessa camada.

## Uso de IA generativa

Declarado no relatório (seções de Engenharia de Dados e Divisão de Tarefas): assistente Claude (Anthropic),
via Claude Code, usado no desenvolvimento do código e na conferência assistida das amostras de extração
(critérios, recortes e observações em [docs/validacao](docs/validacao/README.md)). Nenhum modelo generativo
participa do pipeline de dados: a extração é feita por regras.
