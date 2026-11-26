#!/bin/bash
# Configuração inicial do cluster (idempotente). Único ponto que usa o usuário
# "elastic" com senha; em operação os serviços entram só por Kerberos.
set -euo pipefail

ES="http://es01:9200"
AUTH="elastic:${ELASTIC_PASSWORD:?}"
INDICE="${ES_INDICE:-enade-questoes-v1}"
ALIAS="${ES_ALIAS:-enade-questoes}"
DIR="/setup"

req() { # metodo caminho [arquivo-json | json-inline]
  local metodo="$1" caminho="$2" corpo="${3:-}"
  if [ -n "$corpo" ] && [ -f "$corpo" ]; then
    curl -sS -u "$AUTH" -X "$metodo" "$ES$caminho" -H 'Content-Type: application/json' --data-binary "@$corpo"
  elif [ -n "$corpo" ]; then
    curl -sS -u "$AUTH" -X "$metodo" "$ES$caminho" -H 'Content-Type: application/json' -d "$corpo"
  else
    curl -sS -u "$AUTH" -X "$metodo" "$ES$caminho"
  fi
  echo
}

echo "[es-setup] aguardando cluster..."
until curl -sS -u "$AUTH" "$ES/_cluster/health?wait_for_status=yellow&timeout=5s" 2>/dev/null | grep -q '"status":"\(green\|yellow\)"'; do sleep 3; done

echo "[es-setup] papéis e mapeamento dos principals Kerberos"
# Consumidor: só escreve no índice de questões. API: só lê.
req PUT /_security/role/enade_indexador '{
  "cluster": ["monitor"],
  "indices": [{"names": ["enade-questoes*"], "privileges": ["create_doc","create","index","write","view_index_metadata","monitor"]}]
}'
req PUT /_security/role/enade_leitor '{
  "cluster": ["monitor"],
  "indices": [{"names": ["enade-questoes*"], "privileges": ["read","view_index_metadata","monitor"]}]
}'
req PUT /_security/role_mapping/krb_consumidor '{
  "roles": ["enade_indexador"], "enabled": true,
  "rules": {"all": [{"field": {"realm.name": "enade_krb"}}, {"field": {"username": "svc-consumidor@ENADE.LOCAL"}}]}
}'
req PUT /_security/role_mapping/krb_api '{
  "roles": ["enade_leitor"], "enabled": true,
  "rules": {"all": [{"field": {"realm.name": "enade_krb"}}, {"field": {"username": "svc-api@ENADE.LOCAL"}}]}
}'
req PUT /_security/role_mapping/krb_admin '{
  "roles": ["superuser"], "enabled": true,
  "rules": {"all": [{"field": {"realm.name": "enade_krb"}}, {"field": {"username": "svc-admin@ENADE.LOCAL"}}]}
}'

echo "[es-setup] conjunto de sinônimos"
awk 'BEGIN{printf "{\"synonyms_set\":["} !/^#/ && NF {gsub(/"/,"\\\""); printf "%s{\"id\":\"regra-%d\",\"synonyms\":\"%s\"}", (n?",":""), n, $0; n++} END{printf "]}"}' "$DIR/sinonimos.txt" > /tmp/sinonimos.json
req PUT /_synonyms/enade-sinonimos /tmp/sinonimos.json

echo "[es-setup] índice ${INDICE} e alias ${ALIAS}"
if [ "$(curl -sS -o /dev/null -w '%{http_code}' -u "$AUTH" -I "$ES/$INDICE")" != "200" ]; then
  req PUT "/$INDICE" "$DIR/indice.json"
  req POST /_aliases "{\"actions\":[{\"add\":{\"index\":\"$INDICE\",\"alias\":\"$ALIAS\",\"is_write_index\":true}}]}"
else
  echo "índice já existe (mantido)"
fi

req GET "/_cluster/health?filter_path=status,number_of_nodes,active_shards,unassigned_shards"
req GET "/_license?filter_path=license.type,license.status"
echo "[es-setup] concluído"
