#!/usr/bin/env bash
# Envia el feed de series al servidor donde corre Pulso Publico.
#
# Cadena: el recolector corre en el telefono y su copia de la base llega a este
# servidor cada dia (10:40). A las 10:45 este script exporta el feed JSON y lo
# copia al directorio de datos de Pulso, que lo tiene montado en solo lectura.
set -euo pipefail

COLLECTOR_DIR="/home/bramirezj/ine-collector"
DB_COPY="$COLLECTOR_DIR/data/phone-ine.sqlite"
TARGET_HOST="${PULSO_HOST:-server-agentes}"
TARGET_PATH="${PULSO_PATH:-/mnt/data/proyectosGIT/pulso-publico/data/series.json}"
TMP="$(mktemp -t series.XXXXXX.json)"
trap 'rm -f "$TMP"' EXIT

if [ ! -f "$DB_COPY" ]; then
  echo "$(date -u +%FT%TZ) no hay copia de la base: nada que enviar" >&2
  exit 1
fi

cd "$COLLECTOR_DIR"
INE_COLLECTOR_DB="$DB_COPY" python3 collector.py export --format json --out "$TMP" >/dev/null

scp -q "$TMP" "$TARGET_HOST:$TARGET_PATH"
SIZE=$(stat -c%s "$TMP")
echo "$(date -u +%FT%TZ) feed enviado a $TARGET_HOST ($SIZE bytes)"
