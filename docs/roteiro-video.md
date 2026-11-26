# Roteiro do vídeo de demonstração — ENADE Busca

**Duração-alvo: 4 min 45 s** (limite do edital: 5 min; o que passar é desconsiderado).
**Formato:** gravação de tela com narração; cada integrante narra o próprio bloco.
**O edital exige mostrar:** o fluxo de dados, a busca interdisciplinar, o cache e os perfis de acesso,
incluindo o **erro 403** do Estudante em rota restrita (RF25).

Troque `Integrante 1…5` pelos nomes. As falas somam cerca de 640 palavras: em ritmo normal de leitura
(140 a 150 palavras por minuto) cabem em 4 min 30 s, deixando folga para as ações na tela.

| # | Tempo | Quem | Bloco | O que prova |
|---|---|---|---|---|
| 1 | 0:00 – 0:45 | Integrante 1 | Problema e arquitetura | 5 camadas, topologia, `docker compose up` |
| 2 | 0:45 – 1:45 | Integrante 2 | Ingestão: extração → Kafka → Elasticsearch | fluxo, DLQ, idempotência, resiliência |
| 3 | 1:45 – 2:45 | Integrante 3 | Busca | PT-BR, sinônimos, destaque, **interdisciplinar**, mídia renderizada |
| 4 | 2:45 – 3:35 | Integrante 4 | Cache e lista | **cache** MISS → HIT, taxa de acerto, carrinho no Redis |
| 5 | 3:35 – 4:45 | Integrante 5 | Segurança e fechamento | **perfis**, **403**, Kerberos, números finais |

---

## Antes de gravar (preparação, fora do vídeo)

1. `docker compose up -d` e aguarde `make estado` mostrar tudo *healthy*; acervo já indexado (`make publicar`).
2. Abra o arquivo `.env` em uma janela **que não será gravada** para copiar as senhas de demonstração.
   Nunca mostre o `.env` nem digite a senha com o campo visível.
3. Deixe prontas **três abas** do navegador (zoom 125 %):
   - A: http://localhost:8080 já logada como **`joao.silva`** (Estudante);
   - B: janela anônima em http://localhost:8080 já logada como **`ana.souza`** (Professor);
   - C: http://localhost:8000/docs (Swagger).
4. Deixe prontos **dois terminais** com fonte grande, na raiz do repositório, e os comandos abaixo no histórico.
5. Como Professor, na aba **Saúde**, clique em **Invalidar cache agora** logo antes de gravar (o bloco 4
   precisa começar com *MISS*).
6. Faça um ensaio cronometrado. Se estourar, corte primeiro as frases marcadas com *(opcional)*.

---

## Bloco 1 — Problema e arquitetura (0:00 – 0:45) · Integrante 1

**Tela:** slide único com o diagrama da arquitetura (Figura 1 do relatório); aos 0:25, terminal com `make estado`.

> **Integrante 1:** "O ENADE publica provas desde 2004, mas esse acervo está espalhado em mais de {{N_PDFS}}
> PDFs. Achar todas as questões sobre um tema, em todos os cursos, é inviável à mão. Nossa plataforma, a
> ENADE Busca, resolve isso em cinco camadas: a ingestão coleta e extrai as questões dos PDFs; o Kafka
> transporta; o Elasticsearch indexa; uma API com Redis serve as buscas; e um cliente web entrega ao usuário.
> Por cima de tudo, Kerberos autentica os serviços entre si e LDAP autentica as pessoas."

*(ação: mostrar o terminal)*

```bash
make estado
```

> **Integrante 1:** "Tudo sobe com um `docker compose up`: três brokers Kafka em KRaft, três nós de
> Elasticsearch, o KDC Kerberos, o OpenLDAP, o Redis, dois consumidores, a API e o cliente. Três nós em cada
> cluster é o mínimo para perder um e continuar funcionando."

---

## Bloco 2 — Ingestão: do PDF ao índice (0:45 – 1:45) · Integrante 2

**Tela:** terminal 1 (arquivo extraído) → terminal 2 (logs do consumidor) → DLQ.

*(ação: mostrar uma questão extraída, com a origem)*

```bash
head -1 data/processed/2021/sistemas-de-informacao-bacharelado.jsonl | python3 -m json.tool | head -40
```

> **Integrante 2:** "O coletor baixou {{N_PDFS}} PDFs do INEP, entre provas, gabaritos, padrões de resposta e
> diretrizes. O extrator transforma cada questão em um documento: texto-base, enunciado, alternativas,
> gabarito, se é objetiva ou discursiva, se foi anulada, área, curso, ano, competências — e a rastreabilidade:
> o PDF e a página de onde ela saiu. Tabelas viram Markdown e fórmulas viram LaTeX. No total são
> {{N_QUESTOES}} questões, e numa amostra de {{N_AMOSTRA}} conferidas a segmentação acertou {{ACERTO}}."

*(ação: publicar e mostrar os consumidores indexando)*

```bash
make publicar ANOS=2021
docker compose logs -f --tail 5 consumidor
```

> **Integrante 2:** "O produtor publica no Kafka com `acks=all` e a chave é o identificador da questão. Os
> consumidores validam cada mensagem contra o contrato, indexam em lote e só então confirmam o offset. Como o
> identificador vira o `_id` no Elasticsearch, reprocessar o mesmo arquivo não duplica nada."

*(ação: mostrar a fila de erro)*

```bash
make dlq
```

> **Integrante 2:** "Mensagem malformada não para o fluxo: vai para o tópico de erro com o motivo. E no
> experimento de falha, matamos um consumidor, um broker e um nó do Elasticsearch durante a carga: ao religar,
> o índice fechou com as {{N_QUESTOES}} questões — zero perda, zero duplicata."

---

## Bloco 3 — Busca (1:45 – 2:45) · Integrante 3

**Tela:** aba A do navegador (Estudante `joao.silva`).

*(ação: digitar **ética** e buscar; apontar o contador de cursos e os termos destacados)*

> **Integrante 3:** "Entrei como estudante. Busco por 'ética': o resultado traz questões de
> {{N_CURSOS_ETICA}} cursos diferentes — Direito, Enfermagem, Engenharia, Computação — com o termo destacado
> no trecho. Essa é a busca interdisciplinar: um índice único, em que o curso é só um filtro."

*(ação: marcar **Agrupar questões equivalentes entre cursos**)*

> **Integrante 3:** "As questões de Formação Geral são iguais nas provas de todos os cursos do mesmo ano.
> Ligando o agrupamento, cada questão aparece uma vez, com a lista de cursos em que foi aplicada."

*(ação: desmarcar o agrupamento; buscar **moral**; depois **éticos**)*

> **Integrante 3:** "A busca entende português. 'Moral' encontra questões de ética pelo dicionário de
> sinônimos, e 'éticos', no plural, encontra 'ética' pela radicalização."

*(ação: filtrar Ano = 2021 e Tipo = Objetiva; abrir uma questão com tabela — sugestão: buscar
**mobilidade urbana** e clicar em "Ver questão")*

> **Integrante 3:** "Os filtros combinam área, curso, ano, tipo e competência. No detalhe, a tabela que estava
> desenhada no PDF aparece renderizada a partir do Markdown, e no rodapé está a origem: o arquivo e a página."

---

## Bloco 4 — Cache e lista de questões (2:45 – 3:35) · Integrante 4

**Tela:** aba A (Estudante), depois aba B (Professor) na aba **Saúde**.

*(ação: buscar **sustentabilidade** — apontar o selo "cache MISS" e o tempo; clicar em Buscar de novo —
apontar "cache HIT" e o novo tempo)*

> **Integrante 4:** "Primeira vez que essa consulta é feita: cache MISS, a API foi ao Elasticsearch e levou
> {{MS_MISS}} milissegundos. Repito a mesma busca: cache HIT, {{MS_HIT}} milissegundos — a resposta veio do
> Redis. No teste de carga, o p95 caiu de {{P95_SEM}} para {{P95_COM}} milissegundos."

> **Integrante 4:** "A chave do cache inclui o perfil, então a resposta do professor, que tem gabarito, nunca é
> servida a um estudante. E inclui a geração do índice: quando o consumidor indexa algo novo, a geração muda e
> o cache antigo deixa de valer, além de expirar sozinho em cinco minutos."

*(ação: clicar em **+ Lista** em três questões; abrir **Minha lista**; recarregar a página com F5)*

> **Integrante 4:** "A lista de questões também fica no Redis, presa à sessão: recarrego a página e ela
> continua aqui."

*(ação: aba B, aba **Saúde** — apontar a taxa de acerto e os cartões verdes)*

> **Integrante 4:** "Na aba Saúde vemos a taxa de acerto do cache e o estado de cada dependência:
> Elasticsearch, Redis, LDAP e o lag dos consumidores Kafka."

---

## Bloco 5 — Segurança, perfis e fechamento (3:35 – 4:45) · Integrante 5

**Tela:** aba A (Estudante) → terminal → aba B (Professor) → terminal.

*(ação: na aba A, abrir uma questão e clicar em **Ver gabarito**; depois abrir a aba **Painéis**)*

> **Integrante 5:** "O login é feito no LDAP, e o grupo do usuário define o perfil. O estudante busca, mas não
> recebe gabarito. Se ele tenta: 403, acesso negado. O mesmo nos painéis analíticos: 403."

*(ação: terminal — a mesma negação direto na API; `$TOKEN_ESTUDANTE` já está em variável)*

```bash
curl -i -H "Authorization: Bearer $TOKEN_ESTUDANTE" http://localhost:8000/carrinho/exportar
```

> **Integrante 5:** "E não é só a tela que esconde: a API responde `403 Forbidden` na rota de exportação."

*(ação: aba B, Professor — abrir a mesma questão mostrando o gabarito em verde; aba **Painéis**; em
**Minha lista**, clicar em **Exportar PDF** e abrir o arquivo)*

> **Integrante 5:** "Já a professora vê o gabarito, os painéis — competências ao longo das edições e
> distribuição por curso — e exporta a lista como um simulado em PDF, com folha de respostas."

*(ação: terminal — identidade Kerberos da API vista pelo Elasticsearch)*

```bash
docker compose exec api python -c "from enade.es import ClienteES; a=ClienteES().req('GET','/_security/_authenticate'); print(a['username'], a['authentication_realm'])"
docker compose logs kafka1 | grep -m1 "Successfully logged in"
```

> **Integrante 5:** "Entre os serviços não existe senha: cada um tem um keytab Kerberos. A API aparece para o
> Elasticsearch como `svc-api` no realm Kerberos, só com permissão de leitura, e os brokers Kafka se
> autenticam por GSSAPI."

*(ação: slide final com os números)*

> **Integrante 5:** "Fechando: {{N_QUESTOES}} questões de {{N_ANOS}} edições, indexadas a {{DOCS_S}}
> documentos por segundo, busca com p95 de {{P95_SEM}} milissegundos sem cache e {{P95_COM}} com cache, e
> nenhuma perda no teste de falha. O código e o relatório estão no repositório. Obrigado!"

---

## Comandos de apoio (deixar no histórico do terminal)

```bash
# token do estudante para o curl do bloco 5 (a senha vem do .env, sem aparecer na tela)
set -a; . ./.env; set +a
TOKEN_ESTUDANTE=$(curl -s -X POST http://localhost:8000/auth/login -H 'Content-Type: application/json' \
  -d "{\"usuario\":\"joao.silva\",\"senha\":\"$LDAP_SENHA_ESTUDANTE\"}" | python3 -c "import sys,json; print(json.load(sys.stdin)['token'])")
clear
```

## Checklist do que o vídeo precisa conter

- [ ] Fluxo completo: PDF → questão estruturada → Kafka → consumidor → Elasticsearch → API → web (blocos 1 e 2)
- [ ] Busca interdisciplinar: mesma busca com questões de cursos diferentes + agrupamento (bloco 3)
- [ ] Cache: MISS seguido de HIT, com os tempos na tela (bloco 4)
- [ ] Perfis: Estudante sem gabarito; Professor com gabarito, painéis e exportação (bloco 5)
- [ ] **Erro 403** do Estudante em rota restrita, na interface e no `curl` (bloco 5)
- [ ] Duração final ≤ 5:00 e link acessível (YouTube "não listado" ou Drive com acesso por link)
- [ ] Nenhuma senha, `.env` ou token legível na gravação
