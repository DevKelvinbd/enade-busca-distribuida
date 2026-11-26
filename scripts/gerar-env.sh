#!/bin/bash
# Gera o .env com senhas aleatórias. Não sobrescreve um .env existente.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ -f .env ]; then
  echo ".env já existe; nada a fazer (apague-o para gerar outro)."
  exit 0
fi

senha() { LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c "${1:-24}"; }

umask 077
cat > .env <<ENV
KDC_MASTER_PASSWORD=$(senha 32)
ELASTIC_PASSWORD=$(senha 24)
REDIS_PASSWORD=$(senha 24)
LDAP_ADMIN_PASSWORD=$(senha 24)
LDAP_API_PASSWORD=$(senha 24)
LDAP_SENHA_PROFESSOR=$(senha 12)
LDAP_SENHA_ESTUDANTE=$(senha 12)
CONSUMIDORES=2
API_WORKERS=2
CACHE_TTL_S=300
SESSAO_TTL_S=28800
LOG_NIVEL=INFO
ENV

echo ".env criado. Usuários de demonstração (senhas no .env):"
echo "  professor: ana.souza, carlos.lima   -> LDAP_SENHA_PROFESSOR"
echo "  estudante: joao.silva, maria.santos -> LDAP_SENHA_ESTUDANTE"
