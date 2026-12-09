#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

DOMAIN="${AIDA_CERT_DOMAIN:-aida.centineladeoccidente.com}"
CERT_DIR="$ROOT/certbot/conf/live/$DOMAIN"

if [ ! -f "$CERT_DIR/fullchain.pem" ]; then
    echo "No existe el certificado en $CERT_DIR" >&2
    echo "Ejecuta primero: AIDA_CERT_EMAIL=... bash scripts/obtain-letsencrypt-cert.sh" >&2
    exit 1
fi

cp "$ROOT/deploy/nginx/default-ssl.conf" "$ROOT/deploy/nginx/default.conf"

echo "Nginx apunta a default-ssl.conf. Reinicia el proxy:"
echo "  docker compose -f docker-compose.prod.yml up -d proxy"