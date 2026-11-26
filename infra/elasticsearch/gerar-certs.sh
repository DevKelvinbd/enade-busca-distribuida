#!/bin/bash
# Gera a CA e um certificado por nó para o TLS do transporte. Roda uma única vez.
set -euo pipefail
cd /usr/share/elasticsearch
if [ ! -f config/certs/ca/ca.crt ]; then
  bin/elasticsearch-certutil ca --silent --pem -out config/certs/ca.zip
  unzip -q config/certs/ca.zip -d config/certs
  cat > config/certs/instances.yml <<YML
instances:
  - {name: es01, dns: [es01, localhost]}
  - {name: es02, dns: [es02, localhost]}
  - {name: es03, dns: [es03, localhost]}
YML
  bin/elasticsearch-certutil cert --silent --pem -out config/certs/certs.zip \
    --in config/certs/instances.yml --ca-cert config/certs/ca/ca.crt --ca-key config/certs/ca/ca.key
  unzip -q config/certs/certs.zip -d config/certs
  rm -f config/certs/*.zip
fi
chown -R 1000:0 config/certs
find config/certs -type d -exec chmod 750 {} \;
find config/certs -type f -exec chmod 640 {} \;
echo "[es-certs] certificados prontos"
