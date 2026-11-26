# Atalhos da plataforma ENADE Busca. `make ajuda` lista os alvos.
SHELL := /bin/bash
ANOS ?=
PIPE := docker compose run --rm --no-deps

.PHONY: ajuda env subir parar limpar estado logs coletar extrair publicar ingestao testes dlq dlq-teste latencia vazao resiliencia graficos numeros relatorio

ajuda: ## lista os alvos
	@grep -E '^[a-z_-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-13s %s\n", $$1, $$2}'

env: ## gera o .env com senhas aleatórias (não sobrescreve)
	@./scripts/gerar-env.sh

subir: env ## constrói e sobe toda a plataforma
	docker compose up -d --build

parar: ## para os contêineres (mantém os dados)
	docker compose stop

limpar: ## remove contêineres E volumes (apaga índice, tópicos, keytabs e usuários)
	docker compose down -v
	rm -f data/estado/publicados.json

estado: ## mostra a saúde de cada serviço
	@docker compose ps --format 'table {{.Service}}\t{{.Status}}'

logs: ## acompanha os logs do consumidor e da API
	docker compose logs -f consumidor api

coletar: ## baixa provas, gabaritos e diretrizes do INEP (ANOS="2021 2023" opcional)
	$(PIPE) produtor python -m enade.coleta --dados /dados $(if $(ANOS),--anos $(ANOS),)

extrair: ## extrai as questões dos PDFs baixados para data/processed
	$(PIPE) produtor python -m enade.extracao --dados /dados $(if $(ANOS),--anos $(ANOS),)

publicar: ## publica no Kafka o que ainda não foi publicado (FORCAR=1 republica; o índice não duplica)
	$(PIPE) produtor python -m enade.produtor $(if $(ANOS),--anos $(ANOS),) $(if $(FORCAR),--forcar,)

ingestao: coletar extrair publicar ## coleta + extração + publicação

testes: ## testes unitários do extrator e do contrato de dados
	$(PIPE) -v ./services/pipeline/tests:/app/tests produtor python -m pytest -q tests

dlq: ## lê as mensagens do tópico de erro (DLQ)
	docker compose run --rm --no-deps -e KRB5_CLIENT_KTNAME=/keytabs/svc-consumidor.keytab consumidor python -m enade.ferramentas.ver_dlq

dlq-teste: ## publica 3 mensagens inválidas de propósito (bench/invalidas.jsonl) para demonstrar a DLQ
	$(PIPE) -v ./bench:/bench:ro produtor python -m enade.produtor --arquivo /bench/invalidas.jsonl

latencia: ## RNF01: teste de carga da busca com k6 (sem e com cache)
	./bench/rodar_latencia.sh

vazao: ## RNF02: reindexa o acervo do zero medindo docs/s e lag
	./bench/vazao.sh

resiliencia: ## RNF04: derruba consumidor, broker e nó do ES durante a ingestão
	./bench/resiliencia.sh

graficos: ## gera as figuras do relatório a partir de bench/resultados
	.venv/bin/python bench/graficos.py

numeros: ## gera números e tabelas do relatório a partir dos dados e de bench/resultados
	.venv/bin/python bench/numeros.py

relatorio: numeros ## compila o relatório (docs/relatorio/relatorio.pdf)
	cd docs/relatorio && tectonic relatorio.tex
