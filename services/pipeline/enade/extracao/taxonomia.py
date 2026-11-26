"""Taxonomia própria de objetos de conhecimento e competências (RF05).

O INEP só publica o mapeamento oficial questão -> competência/objeto a partir
de 2025 ("Mapa de prova"). Para as demais edições a classificação é feita por
regras lexicais transparentes:

* ``TEMAS_FG``: temas da Formação Geral, alinhados à lista das portarias de
  diretrizes (ética e cidadania, meio ambiente, diversidade, tecnologia...).
* ``OBJETOS_COMPUTACAO``: objetos de conhecimento da área de Computação e TI.
* ``COMPETENCIAS``: competências transversais, identificadas pelo tipo de
  operação que o enunciado pede (interpretar, analisar dados, calcular...).

Os rótulos são curtos e estáveis de propósito: viram filtro na busca e eixo do
histograma por competência ao longo do tempo (RF12, RF15). Os termos estão sem
acento e em minúsculas; termina com "*" o que casa por prefixo.
"""
from __future__ import annotations

TEMAS_FG: dict[str, list[str]] = {
    "Ética, democracia, cidadania e direitos humanos": [
        "etic*", "moral", "cidadania", "cidada*", "democra*", "direitos humanos", "direitos fundamentais",
        "constituicao", "corrupcao", "justica", "liberdade de expressao", "estado de direito", "eleitor*",
        "participacao social", "dignidade",
    ],
    "Diversidade, gênero e relações étnico-raciais": [
        "racis*", "racial", "raciais", "etnic*", "indigena*", "quilombola*", "genero", "mulher*", "feminis*",
        "machis*", "lgbt*", "homofob*", "preconceito*", "discriminacao", "diversidade", "multicultural*",
        "sociodiversidade", "intolerancia", "afrodescendente*", "negr*", "tolerancia",
    ],
    "Educação e desenvolvimento humano": [
        "educacao", "escola*", "ensino", "aprendizagem", "analfabet*", "alfabetiza*", "professor*", "estudante*",
        "universidade*", "evasao", "idh", "desenvolvimento humano", "letramento",
    ],
    "Meio ambiente e sustentabilidade": [
        "ambient*", "sustentab*", "sustentavel", "desmatamento", "clima*", "aquecimento global", "efeito estufa",
        "biodiversidade", "poluicao", "residuo*", "reciclagem", "ecolog*", "agua", "hidric*", "amazonia",
        "energia renovavel", "carbono", "ecossistema*", "agrotoxico*", "saneamento",
    ],
    "Ciência, tecnologia e inovação": [
        "tecnolog*", "inovacao", "internet", "digital", "digitais", "redes sociais", "inteligencia artificial",
        "algoritmo*", "dados pessoais", "ciencia", "cientific*", "pesquisa", "biotecnolog*", "transgenic*",
        "nanotecnolog*", "automacao", "robo*", "fake news", "desinformacao", "privacidade",
    ],
    "Cultura, arte e comunicação": [
        "cultura*", "arte", "artes", "artist*", "literatura", "poema", "poesia", "musica", "cinema", "teatro",
        "patrimonio", "midia*", "jornal*", "publicidade", "charge", "linguagem", "obra", "pintura", "museu*",
    ],
    "Trabalho, economia e desigualdade social": [
        "trabalho", "trabalhador*", "emprego", "desemprego", "renda", "salario*", "pobreza", "desigualdade*",
        "economia", "economic*", "pib", "consumo", "inflacao", "empreendedor*", "previdencia", "aposentadoria",
        "informalidade", "mercado de trabalho", "fome", "inseguranca alimentar",
    ],
    "Globalização e política internacional": [
        "globalizacao", "internaciona*", "geopolitic*", "migra*", "imigrante*", "refugiado*", "fronteira*",
        "onu", "guerra*", "conflito*", "blocos economicos", "uniao europeia", "mercosul", "terrorismo",
    ],
    "Cidades, mobilidade e qualidade de vida": [
        "cidade*", "urban*", "mobilidade", "transporte", "ciclovia*", "bicicleta*", "habitacao", "moradia",
        "favela*", "metropole*", "transito", "qualidade de vida", "cidades inteligentes", "periferia*",
    ],
    "Saúde e bem-estar": [
        "saude", "doenca*", "vacina*", "epidemi*", "pandemia", "sus", "obesidade", "alimentacao", "nutric*",
        "saude mental", "depressao", "drogas", "tabagismo", "expectativa de vida", "mortalidade", "hospital*",
    ],
    "Acessibilidade e inclusão social": [
        "acessibilidade", "inclusao", "deficiencia", "pessoas com deficiencia", "inclusiv*", "libras",
        "idoso*", "envelhecimento", "vulnerab*", "exclusao social", "politicas afirmativas", "cotas",
    ],
    "Políticas públicas e gestão": [
        "politicas publicas", "politica publica", "gestao publica", "governo", "estado", "orcamento",
        "programa social", "bolsa familia", "municipio*", "planejamento", "governanca", "tribut*", "imposto*",
    ],
    "Segurança e violência": [
        "violencia", "seguranca publica", "crime*", "criminalidade", "homicidio*", "feminicidio", "prisao",
        "sistema prisional", "armas", "trafico", "abuso", "assedio", "bullying",
    ],
}

OBJETOS_COMPUTACAO: dict[str, list[str]] = {
    "Algoritmos e estruturas de dados": [
        "algoritmo*", "estrutura de dados", "estruturas de dados", "pilha*", "fila*", "arvore binaria", "arvore*",
        "grafo*", "ordenacao", "busca binaria", "complexidade", "recursiv*", "vetor*", "lista encadeada",
        "tabela hash", "quicksort", "mergesort", "heap",
    ],
    "Programação e linguagens": [
        "programa*", "linguagem de programacao", "orientacao a objetos", "orientada a objetos", "classe*",
        "heranca", "polimorfismo", "metodo*", "funcao", "variavel", "variaveis", "ponteiro*", "compilador*",
        "interpretador", "java", "python", "codigo", "laco", "paradigma*",
    ],
    "Banco de dados": [
        "banco de dados", "bancos de dados", "sql", "relacional", "normalizacao", "chave primaria",
        "chave estrangeira", "entidade-relacionamento", "consulta*", "sgbd", "transacao", "transacoes", "tabela*",
        "nosql", "data warehouse", "mineracao de dados", "tupla*",
    ],
    "Engenharia de software": [
        "engenharia de software", "requisito*", "caso de uso", "casos de uso", "uml", "teste de software",
        "testes", "scrum", "agil", "ageis", "ciclo de vida", "manutencao de software", "qualidade de software",
        "padroes de projeto", "arquitetura de software", "diagrama de classes", "versionamento", "refatoracao",
    ],
    "Redes de computadores e sistemas distribuídos": [
        "rede*", "tcp", "ip", "protocolo*", "roteador*", "roteamento", "camada de", "osi", "ethernet", "http",
        "dns", "sistemas distribuidos", "cliente-servidor", "nuvem", "cloud", "wireless", "sem fio", "switch*",
        "latencia", "largura de banda",
    ],
    "Sistemas operacionais e arquitetura de computadores": [
        "sistema operacional", "sistemas operacionais", "processo*", "thread*", "escalonamento", "memoria virtual",
        "memoria", "deadlock", "semaforo*", "processador*", "cache", "pipeline", "arquitetura de computadores",
        "barramento", "interrupc*", "registrador*", "circuito*", "logica digital",
    ],
    "Segurança da informação": [
        "seguranca da informacao", "criptograf*", "chave publica", "assinatura digital", "certificado digital",
        "autenticacao", "firewall", "ataque*", "vulnerabilidade*", "malware", "confidencialidade", "integridade",
        "lgpd", "backup", "phishing",
    ],
    "Inteligência artificial e ciência de dados": [
        "inteligencia artificial", "aprendizado de maquina", "machine learning", "rede neural", "redes neurais",
        "classificacao", "mineracao", "big data", "agente inteligente", "heuristica", "algoritmo genetico",
        "logica fuzzy", "busca em", "ciencia de dados",
    ],
    "Teoria da computação e matemática discreta": [
        "automato*", "linguagem formal", "linguagens formais", "gramatica*", "maquina de turing", "decidib*",
        "np-completo", "logica proposicional", "logica de predicados", "conjunto*", "combinatoria",
        "relacao de equivalencia", "inducao", "probabilidade", "matriz*", "calculo",
    ],
    "Gestão e governança de TI": [
        "governanca", "itil", "cobit", "gestao de projetos", "pmbok", "planejamento estrategico", "erp",
        "processo de negocio", "processos de negocio", "bpm", "sistemas de informacao", "tomada de decisao",
        "nivel de servico", "sla", "terceirizacao", "comercio eletronico", "empreendedorismo",
    ],
    "Interação humano-computador": [
        "interface*", "usabilidade", "interacao humano", "ihc", "experiencia do usuario", "acessibilidade",
        "prototip*", "design de interacao", "ergonomia",
    ],
}

# (rótulo, termos no enunciado, condição extra avaliada no classificador)
COMPETENCIAS: dict[str, list[str]] = {
    "Leitura e interpretação de textos": [
        "de acordo com o texto", "segundo o texto", "depreende-se", "infere-se", "o autor", "a autora",
        "no texto", "os textos", "fragmento", "trecho", "ideia central", "interpret*", "com base no texto",
    ],
    "Análise de gráficos, tabelas e imagens": [
        "grafico*", "tabela*", "figura*", "charge", "infografico", "mapa", "imagem", "diagrama*", "quadro",
        "ilustracao", "dados apresentados",
    ],
    "Raciocínio lógico e quantitativo": [
        "calcul*", "valor de", "probabilidade", "porcentagem", "percentual", "equacao", "numero de", "quantos",
        "quantas", "taxa de", "media", "resultado da expressao", "o valor", "funcao", "quantidade de",
    ],
    "Análise crítica e argumentação": [
        "avalie as afirmacoes", "avalie as assercoes", "assercoes", "porque", "justificativa", "argument*",
        "ponto de vista", "critic*", "relacao proposta entre elas", "analise as afirmativas", "julgue",
    ],
    "Resolução de problemas e tomada de decisão": [
        "situacao hipotetica", "nessa situacao", "problema", "solucao", "decisao", "conduta", "estrategia",
        "o que deve", "mais adequad*", "estudo de caso", "caso clinico", "proposta", "medida*",
    ],
    "Ética e responsabilidade social": [
        "etic*", "responsabilidade social", "codigo de etica", "direitos humanos", "cidadania", "sustentab*",
    ],
}
COMPETENCIA_DISCURSIVA = "Produção de texto e proposição de intervenção"
COMPETENCIA_TECNICA = "Aplicação de conhecimentos específicos da área"
