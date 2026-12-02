#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.prod.yml}"
FILE="${1:-}"

if [ "${AIDA_RESTORE_CONFIRM:-}" != "YES" ]; then
    echo "Restauración cancelada. Ejecuta: AIDA_RESTORE_CONFIRM=YES scripts/restore_postgres.sh <archivo.sql.gz>" >&2
    exit 1
fi

if [ -z "$FILE" ] || [ ! -f "$FILE" ]; then
    echo "Indica un archivo .sql.gz existente." >&2
    exit 1
fi

if docker compose -f "$COMPOSE_FILE" ps --status running --services | grep -qx "web"; then
    echo "Detén el servicio web antes de restaurar: docker compose -f $COMPOSE_FILE stop web" >&2
    exit 1
fi

gunzip -c "$FILE" | docker compose -f "$COMPOSE_FILE" exec -T db \
    sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'

echo "Restauración aplicada en la base actual. Este script no borra la base."
