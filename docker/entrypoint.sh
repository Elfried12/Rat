#!/bin/sh
# Génère le certificat TLS au premier démarrage, puis lance la commande.
set -e

if [ ! -f certificates/server.crt ] || [ ! -f certificates/server.key ]; then
  if [ -w certificates ]; then
    echo "[entrypoint] Certificat TLS absent : génération..."
    python generate_certificate.py
  else
    echo "[entrypoint] Certificat absent, dossier en lecture seule : attente du serveur."
  fi
fi

exec "$@"
