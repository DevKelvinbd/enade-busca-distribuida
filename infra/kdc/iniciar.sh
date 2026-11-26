#!/bin/bash
# Sobe o KDC do realm ENADE.LOCAL.
# Na primeira execução cria a base, os principals de serviço (chave aleatória,
# ninguém conhece a senha) e exporta um keytab por serviço em /keytabs/<servico>/.
# Cada contêiner monta somente a sua subpasta (privilégio mínimo).
set -euo pipefail

REALM="${KRB_REALM:-ENADE.LOCAL}"
: "${KDC_MASTER_PASSWORD:?defina KDC_MASTER_PASSWORD no .env}"
UID_SERVICOS="${UID_SERVICOS:-1000}"

# principal -> subpasta do keytab
PRINCIPAIS=(
  "kafka/kafka1:kafka1"
  "kafka/kafka2:kafka2"
  "kafka/kafka3:kafka3"
  "HTTP/es01:es01"
  "HTTP/es02:es02"
  "HTTP/es03:es03"
  "svc-admin:svc-admin"
  "svc-produtor:svc-produtor"
  "svc-consumidor:svc-consumidor"
  "svc-api:svc-api"
)

if [ ! -f /var/lib/krb5kdc/principal ]; then
  echo "[kdc] criando base do realm ${REALM}"
  kdb5_util create -s -r "${REALM}" -P "${KDC_MASTER_PASSWORD}" >/dev/null
fi

for item in "${PRINCIPAIS[@]}"; do
  principal="${item%%:*}"
  pasta="${item##*:}"
  keytab="/keytabs/${pasta}/${pasta}.keytab"
  if [ ! -f "${keytab}" ]; then
    mkdir -p "/keytabs/${pasta}"
    kadmin.local -q "addprinc -randkey ${principal}@${REALM}" >/dev/null 2>&1 || true
    kadmin.local -q "ktadd -k ${keytab} ${principal}@${REALM}" >/dev/null
    chown -R "${UID_SERVICOS}:0" "/keytabs/${pasta}"
    chmod 550 "/keytabs/${pasta}"
    chmod 440 "${keytab}"
    echo "[kdc] principal ${principal}@${REALM} -> ${keytab}"
  fi
done

touch /keytabs/.pronto
echo "[kdc] principals existentes:"
kadmin.local -q "listprincs" | grep -v "Authenticating"

exec krb5kdc -n
