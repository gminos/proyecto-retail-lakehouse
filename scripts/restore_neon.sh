#!/usr/bin/env bash
# Restaura el dump del docente en el Neon OLTP (proyecto 1).
# Uso: ./scripts/restore_neon.sh   (lee NEON_OLTP_URL y DRIVE_DIR de .env)
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; source .env; set +a

DUMP="${DRIVE_DIR}/base_inicial/retail_oltp.pgdump"
[[ -f "$DUMP" ]] || { echo "No existe $DUMP (descomprime drive_proyecto_retail.zip)"; exit 1; }
[[ "$NEON_OLTP_URL" == *"-pooler"* ]] && { echo "Usa el host SIN -pooler para restaurar"; exit 1; }

echo ">> Restaurando $(du -h "$DUMP" | cut -f1) en Neon..."
time pg_restore --no-owner --no-privileges --jobs=2 --verbose -d "$NEON_OLTP_URL" "$DUMP" 2>&1 \
  | grep -Ev '^pg_restore: (processing|creating|launching|finished)' || true

echo ">> Verificando conteos"
psql "$NEON_OLTP_URL" -f scripts/verificar_conteos.sql
