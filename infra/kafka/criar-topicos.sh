#!/bin/bash
# Cria tópicos e ACLs autenticando como svc-admin (superusuário do Kafka) via Kerberos.
set -euo pipefail

BOOTSTRAP="kafka1:9092,kafka2:9092,kafka3:9092"
TOPICO="${KAFKA_TOPICO_QUESTOES:-enade.questoes.v1}"
DLQ="${KAFKA_TOPICO_DLQ:-enade.questoes.dlq}"
GRUPO="${KAFKA_GRUPO:-enade-indexador}"
PARTICOES="${KAFKA_PARTICOES:-6}"

cat > /tmp/admin.properties <<CFG
security.protocol=SASL_PLAINTEXT
sasl.mechanism=GSSAPI
sasl.kerberos.service.name=kafka
sasl.jaas.config=com.sun.security.auth.module.Krb5LoginModule required useKeyTab=true storeKey=true keyTab="/keytabs/svc-admin.keytab" principal="svc-admin@ENADE.LOCAL";
CFG

K="/opt/kafka/bin"
CMD="--bootstrap-server ${BOOTSTRAP} --command-config /tmp/admin.properties"

echo "[kafka-init] aguardando o quórum..."
for i in $(seq 1 60); do
  if $K/kafka-topics.sh $CMD --list >/dev/null 2>&1; then break; fi
  sleep 3
done

# Tópico principal: 6 partições (paralelismo de até 6 consumidores), RF=3 e min ISR=2:
# com acks=all tolera a queda de 1 broker sem perder nem recusar escrita.
$K/kafka-topics.sh $CMD --create --if-not-exists --topic "$TOPICO" \
  --partitions "$PARTICOES" --replication-factor 3 \
  --config min.insync.replicas=2 --config retention.ms=604800000 --config compression.type=producer

# DLQ: volume baixo; retenção de 30 dias para dar tempo de inspecionar e reprocessar.
$K/kafka-topics.sh $CMD --create --if-not-exists --topic "$DLQ" \
  --partitions 3 --replication-factor 3 \
  --config min.insync.replicas=2 --config retention.ms=2592000000

# ACLs (allow.everyone.if.no.acl.found=false): cada serviço só faz o que precisa.
$K/kafka-acls.sh $CMD --add --allow-principal User:svc-produtor --producer --topic "$TOPICO" >/dev/null
$K/kafka-acls.sh $CMD --add --allow-principal User:svc-consumidor --consumer --topic "$TOPICO" --group "$GRUPO" >/dev/null
$K/kafka-acls.sh $CMD --add --allow-principal User:svc-consumidor --producer --topic "$DLQ" >/dev/null
$K/kafka-acls.sh $CMD --add --allow-principal User:svc-consumidor --operation Describe --operation Read --topic "$DLQ" >/dev/null
# a API só observa: descreve o tópico e o grupo para medir o lag (saúde e experimentos); não lê nem escreve
$K/kafka-acls.sh $CMD --add --allow-principal User:svc-api --operation Describe --topic "$TOPICO" --group "$GRUPO" >/dev/null
# leitura da DLQ para inspeção/reprocessamento pelo administrador já é coberta por super.users

echo "[kafka-init] tópicos:"
$K/kafka-topics.sh $CMD --describe --topic "$TOPICO" | head -8
$K/kafka-topics.sh $CMD --describe --topic "$DLQ" | head -5
echo "[kafka-init] ACLs:"
$K/kafka-acls.sh $CMD --list | grep -E "ResourcePattern|principal" | head -30
echo "[kafka-init] concluído"
