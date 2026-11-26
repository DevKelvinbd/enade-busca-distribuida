FROM python:3.12-slim-bookworm

# gssapi (Kerberos) precisa do MIT krb5 para compilar e executar; krb5-user traz kinit/klist para diagnóstico
RUN apt-get update \
 && apt-get install -y --no-install-recommends gcc libc6-dev libkrb5-dev krb5-user fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY enade ./enade

RUN useradd --uid 1000 --create-home app && mkdir -p /dados && chown app /dados
USER 1000
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
