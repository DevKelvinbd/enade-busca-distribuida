#!/bin/bash
# Popula a árvore LDAP (idempotente). As senhas vêm do .env e são gravadas como hash SSHA.
set -euo pipefail

BASE="dc=enade,dc=local"
ADMIN="cn=admin,${BASE}"
URI="ldap://ldap:389"
: "${LDAP_ADMIN_PASSWORD:?}" "${LDAP_SENHA_PROFESSOR:?}" "${LDAP_SENHA_ESTUDANTE:?}"

until ldapsearch -x -H "$URI" -D "$ADMIN" -w "$LDAP_ADMIN_PASSWORD" -b "$BASE" -s base >/dev/null 2>&1; do sleep 2; done

HASH_PROF="$(slappasswd -s "$LDAP_SENHA_PROFESSOR")"
HASH_EST="$(slappasswd -s "$LDAP_SENHA_ESTUDANTE")"

pessoa() { # uid nome sobrenome hash
  cat <<LDIF
dn: uid=$1,ou=pessoas,${BASE}
objectClass: inetOrgPerson
uid: $1
cn: $2 $3
givenName: $2
sn: $3
mail: $1@enade.local
userPassword: $4

LDIF
}

{
cat <<LDIF
dn: ou=pessoas,${BASE}
objectClass: organizationalUnit
ou: pessoas

dn: ou=grupos,${BASE}
objectClass: organizationalUnit
ou: grupos

LDIF
pessoa ana.souza Ana Souza "$HASH_PROF"
pessoa carlos.lima Carlos Lima "$HASH_PROF"
pessoa joao.silva João Silva "$HASH_EST"
pessoa maria.santos Maria Santos "$HASH_EST"
cat <<LDIF
dn: cn=professores,ou=grupos,${BASE}
objectClass: groupOfNames
cn: professores
description: Perfil Professor - gabaritos, paineis analiticos e exportacao
member: uid=ana.souza,ou=pessoas,${BASE}
member: uid=carlos.lima,ou=pessoas,${BASE}

dn: cn=estudantes,ou=grupos,${BASE}
objectClass: groupOfNames
cn: estudantes
description: Perfil Estudante - busca sem gabarito
member: uid=joao.silva,ou=pessoas,${BASE}
member: uid=maria.santos,ou=pessoas,${BASE}
LDIF
} > /tmp/arvore.ldif

# -c: continua se a entrada já existir (código 68)
ldapadd -c -x -H "$URI" -D "$ADMIN" -w "$LDAP_ADMIN_PASSWORD" -f /tmp/arvore.ldif 2>&1 | grep -v "^$" || true

echo "[ldap-seed] árvore:"
ldapsearch -x -LLL -H "$URI" -D "$ADMIN" -w "$LDAP_ADMIN_PASSWORD" -b "$BASE" dn | grep "^dn:"
