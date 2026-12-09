#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

DOMAIN="${AIDA_CERT_DOMAIN:-aida.centineladeoccidente.com}"
EMAIL="${AIDA_CERT_EMAIL:-}"

if [ -z "$EMAIL" ]; then
    echo "Define el correo para Let's Encrypt, por ejemplo:" >&2
    echo "  AIDA_CERT_EMAIL=tu@empresa.com bash scripts/obtain-letsencrypt-cert.sh" >&2
    exit 1
fi

mkdir -p certbot/www certbot/conf

docker run --rm \
    -v "$ROOT/certbot/www:/var/www/certbot" \
    -v "$ROOT/certbot/conf:/etc/letsencrypt" \
    certbot/certbot certonly \
    --webroot -w /var/www/certbot \
    -d "$DOMAIN" \
    --email "$EMAIL" \
    --agree-tos \
    --no-eff-email \
    --non-interactive

echo "Certificado emitido para $DOMAIN en certbot/conf"