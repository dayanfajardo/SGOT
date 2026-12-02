#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.prod.yml}"
BACKUP_DIR="${BACKUP_DIR:-$ROOT/backups}"
mkdir -p "$BACKUP_DIR"

STAMP="$(date +%Y%m%d_%H%M%S)"
OUT="$BACKUP_DIR/aida_${STAMP}.sql.gz"

cleanup_partial() {
    rm -f "$OUT"
}
trap cleanup_partial ERR

docker compose -f "$COMPOSE_FILE" exec -T db \
    sh -c 'pg_dump --no-owner --no-acl -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
    | gzip > "$OUT"

trap - ERR

if [ -n "${BACKUP_RETENTION_DAYS:-}" ]; then
    find "$BACKUP_DIR" -type f -name 'aida_*.sql.gz' -mtime +"$BACKUP_RETENTION_DAYS" -delete
fi

echo "Backup escrito en $OUT"
