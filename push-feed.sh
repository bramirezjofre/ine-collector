#!/usr/bin/env bash
# Envia el feed de series al sitio de Pulso Publico por HTTP.
#
# El sitio es autonomo: el recolector (que corre en el telefono) le empuja
# los datos y el sitio los guarda y los sirve. Asi funciona igual en la red
# local que cuando el sitio se despliegue en un VPS.
#
#   PULSO_INGEST_URL   URL del endpoint de ingesta (fichero .ingest-url)
#   PULSO_INGEST_TOKEN token de ingesta        (fichero .ingest-token)
#
# Los dos ficheros van con permisos 600 y NO se versionan.
set -uo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
DB="${INE_COLLECTOR_DB:-$DIR/data/ine.sqlite}"
URL_FILE="${PULSO_URL_FILE:-$DIR/.ingest-url}"
TOKEN_FILE="${PULSO_TOKEN_FILE:-$DIR/.ingest-token}"
REINTENTOS="${PULSO_REINTENTOS:-3}"

log() { echo "$(date -u +%FT%TZ) $*"; }

if [ ! -f "$URL_FILE" ] || [ ! -f "$TOKEN_FILE" ]; then
  log "falta $URL_FILE o $TOKEN_FILE: no se envia nada"
  exit 1
fi
URL="$(tr -d '\n\r' < "$URL_FILE")"
TOKEN="$(tr -d '\n\r' < "$TOKEN_FILE")"

if [ ! -f "$DB" ]; then
  log "no existe la base $DB"
  exit 1
fi

TMP="$(mktemp "$DIR/data/push-feed.XXXXXX.json")"
trap 'rm -f "$TMP" "$TMP.respuesta"' EXIT
cd "$DIR"
if ! INE_COLLECTOR_DB="$DB" python3 collector.py export --format json --out "$TMP" >/dev/null 2>&1; then
  log "fallo al exportar el feed"
  exit 1
fi

for intento in $(seq 1 "$REINTENTOS"); do
  CODIGO=$(curl -sS --max-time 60 -o "$TMP.respuesta" -w '%{http_code}' \
    -X POST "$URL" \
    -H "Authorization: Bearer $TOKEN" \
    -H 'Content-Type: application/json' \
    --data-binary "@$TMP" 2>/dev/null)
  if [ "$CODIGO" = "200" ]; then
    log "feed enviado (HTTP $CODIGO): $(head -c 200 "$TMP.respuesta")"
    exit 0
  fi
  log "intento $intento/$REINTENTOS: HTTP $CODIGO $(head -c 120 "$TMP.respuesta" 2>/dev/null)"
  sleep $((intento * 10))
done

log "NO se pudo enviar el feed tras $REINTENTOS intentos"
exit 1
