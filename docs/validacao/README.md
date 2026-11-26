# Qualidade da extração — amostras conferidas (RNF03)

O edital pede a qualidade da extração medida em uma amostra manual de pelo menos 50 questões.
Conferimos **90 questões** em duas amostras estratificadas por edição (mesma cota por ano, sorteio com
semente fixa, reproduzível com `python -m enade.extracao.amostra`).

| Arquivo | O que é |
|---|---|
| `amostra.csv` | Amostra A: 60 questões (3 por edição), com o que foi extraído e os nomes dos recortes de página |
| `resultado_rodada1.csv` | Conferência da amostra A **antes** das correções do extrator |
| `resultado.csv` | Conferência da amostra A **depois** das correções (mesmas 60 questões) |
| `amostra_b.csv` | Amostra B: 30 questões novas, sorteadas depois da última correção (nenhuma em comum com a A) |
| `resultado_b.csv` | Conferência da amostra B |

## Método

Para cada questão sorteada, o recorte da página original (PNG gerado direto do PDF) foi comparado com o JSON
extraído, campo a campo:

| Coluna | Critério para marcar 1 |
|---|---|
| `enunciado_ok` | texto-base + enunciado completos e legíveis, sem trecho faltando nem palavra corrompida |
| `alternativas_ok` | cinco alternativas, na letra certa, com o texto correto (`NA` em discursiva) |
| `gabarito_ok` | gabarito igual a uma releitura independente do PDF de gabarito (`NA` em discursiva) |
| `tipo_componente_ok` | objetiva/discursiva e Formação Geral/Componente Específico corretos |
| `midia_ok` | figuras, tabelas e fórmulas capturadas, sem mídia falsa |
| `divisao_base_enunciado_ok` | separação razoável entre o contexto (texto-base) e o comando (enunciado) |
| `ruido` | **1 = há** texto estranho à questão (rótulos de gráfico, resto de tabela, trecho vizinho) |

## Resultado

| Campo | Amostra A, rodada 1 | Amostra A, rodada 2 | **Amostra B (independente)** |
|---|---|---|---|
| Enunciado | 52/60 | 56/60 | **25/30** |
| Alternativas | 50/54 | 52/54 | **26/29** |
| Gabarito | 54/54 | 54/54 | **29/29** |
| Tipo e componente | 60/60 | 60/60 | **30/30** |
| Mídia | 49/60 | 57/60 | **27/30** |
| Divisão base/enunciado | 42/60 | 55/60 | **28/30** |
| Sem ruído | 49/60 | 50/60 | **24/30** |
| **Todos os campos corretos** | 33/60 (55 %) | 51/60 (85 %) | **22/30 (73 %)** |

**Qual número usar.** A rodada 1 revelou os erros, o extrator foi corrigido e a mesma amostra foi conferida de
novo (rodada 2). Como as correções foram guiadas por essas 60 questões, a rodada 2 é otimista. A amostra B foi
sorteada depois e nunca influenciou o código: é ela a estimativa honesta — **73 % das questões com todos os
campos corretos** (intervalo de Wilson de 95 %: 56 % a 86 %, pois são só 30 questões).

## Como a conferência foi feita (uso de IA)

A comparação recorte × JSON foi feita com assistência de IA (modelo Claude, da Anthropic, lendo a imagem do
recorte), e não por dupla digitação humana. Os critérios acima e as observações de cada linha estão nos CSVs
para que qualquer integrante refaça a conferência abrindo o recorte (gerado em `data/validacao/` pelo comando
acima) ao lado do JSON. Recomendamos que a equipe reconfira ao menos as linhas marcadas com 0.

## Erros típicos encontrados

- alternativas que são linhas de tabela, fórmulas ou gráficos (texto embaralhado ou repetido);
- expoentes, índices e símbolos matemáticos perdidos ou deslocados;
- palavras curtas perdidas no fim da linha em páginas de duas colunas;
- figura vetorial ao lado do texto não recortada, ou recorte sem legenda e eixos;
- rótulos de gráficos e restos de tabela misturados ao texto-base.
