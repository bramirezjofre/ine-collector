#!/usr/bin/env bash
# Verifica de punta a punta que los datos nuevos llegan al sitio:
#
#   telefono (base)  ->  servidor (copia de la base)  ->  feed en server-agentes  ->  API de Pulso
#
# Compara una huella del CONTENIDO (sin el sello de tiempo) en los cuatro
# eslabones: un feed truncado, un fichero vacio o una API que sirve otra cosa
# se detectan. Entre el telefono y la copia del servidor solo se admite el
# retardo de la copia, y se informa.
set -uo pipefail

FALLOS=0
COLLECTOR_DIR="$(cd "$(dirname "$0")" && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

ok()    { echo "   OK     $*"; }
fallo() { echo "   FALLO  $*"; FALLOS=$((FALLOS + 1)); }
info()  { echo "   info   $*"; }

# --- huella del contenido: series + observaciones, sin marcas de tiempo ---
huella() {
  python3 - "$1" <<'PY'
import hashlib, json, sys
with open(sys.argv[1], encoding='utf-8') as fh:
    d = json.load(fh)
h = hashlib.sha256()
for s in d.get('series', []):
    h.update(s['fuente'].encode())
    h.update(s.get('sha256', '').encode())
    for o in s.get('observaciones', []):
        # Normaliza los numeros: Python escribe 9350997.0 y JavaScript 9350997,
        # y sin normalizar la huella parecerian ficheros distintos.
        valor = o['valor']
        texto = '' if valor is None else f"{float(valor):.10g}"
        h.update(f"{o['periodo_idx']}|{o['fila']}|{o['columna']}|{texto}".encode())
print(h.hexdigest()[:16])
PY
}

resumen() {
  python3 - "$1" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding='utf-8'))
series = d.get('series', [])
obs = sum(len(s.get('observaciones', [])) for s in series)
todos = [(o['periodo_idx'], o['periodo']) for s in series for o in s.get('observaciones', [])]
periodos = [t for _, t in sorted(todos)]
print(f"{len(series)} series, {obs} observaciones, ultimo periodo '{periodos[-1] if periodos else '-'}'")
PY
}

# --- 1) el telefono: su propia base ---
H_TEL=""
# OJO: Termux no tiene /tmp; el export va al home del telefono.
if ssh -o BatchMode=yes -o ConnectTimeout=15 SamsungS20fe 'cd ~/ine-collector && python3 collector.py export --format json --out "$HOME/verifica-feed.json" >/dev/null 2>&1 && cat "$HOME/verifica-feed.json"' > "$TMP/telefono.json" 2>/dev/null; then
  H_TEL="$(huella "$TMP/telefono.json")"
  ok "telefono: base legible ($(resumen "$TMP/telefono.json"))"
else
  fallo "telefono: no se pudo exportar la base"
fi

# --- 2) la copia en el servidor ---
H_SRV=""
DB="/home/bramirezj/ine-collector/data/phone-ine.sqlite"
if [ -f "$DB" ]; then
  if (cd /home/bramirezj/ine-collector && INE_COLLECTOR_DB="$DB" python3 collector.py export --format json --out "$TMP/servidor.json" >/dev/null 2>&1); then
    H_SRV="$(huella "$TMP/servidor.json")"
    ok "servidor: copia de la base ($(resumen "$TMP/servidor.json"), copiada $(date -u -r "$DB" +%FT%TZ))"
  else
    fallo "servidor: la copia de la base no se pudo exportar"
  fi
else
  fallo "servidor: no hay copia de la base"
fi

# --- 3) el feed en server-agentes (lo que guardo el sitio) ---
H_FEED=""
if scp -q server-agentes:/mnt/data/proyectosGIT/pulso-publico/data/series.json "$TMP/feed.json" 2>/dev/null; then
  H_FEED="$(huella "$TMP/feed.json")"
  ok "server-agentes: feed del sitio ($(resumen "$TMP/feed.json"), generado $(python3 -c "import json;print(json.load(open('$TMP/feed.json'))['generado_en'])"))"
else
  H_FEED=""; fallo "server-agentes: no se pudo descargar el feed"
fi

# --- 3b) el push funciona: se reenvia la copia local (es idempotente) ---
if [ -n "$H_SRV" ] && [ -f "$COLLECTOR_DIR/.ingest-token" ] && [ -f "$COLLECTOR_DIR/.ingest-url" ]; then
  CODIGO_PUSH=$(curl -sS --max-time 60 -o /dev/null -w '%{http_code}' -X POST \
    "$(tr -d '\n\r' < "$COLLECTOR_DIR/.ingest-url")" \
    -H "Authorization: Bearer $(tr -d '\n\r' < "$COLLECTOR_DIR/.ingest-token")" \
    -H 'Content-Type: application/json' \
    --data-binary "@$TMP/servidor.json" 2>/dev/null)
  [ "$CODIGO_PUSH" = "200" ] && ok "el push al sitio funciona (HTTP 200, es idempotente)" \
    || fallo "el push al sitio fallo (HTTP $CODIGO_PUSH)"
else
  info "sin credenciales de push en este servidor: no se prueba el push"
fi

# --- 4) lo que sirve la API ---
H_API=""
# La API no es publica: hay que llevar el token de lectura.
API_TOKEN_FILE="$COLLECTOR_DIR/.api-token"
if [ ! -f "$API_TOKEN_FILE" ]; then
  fallo "no hay token de lectura ($API_TOKEN_FILE): no se puede consultar la API"
elif curl -fsS --max-time 30 http://192.168.1.5:4321/api/series \
  -H "Authorization: Bearer $(tr -d '\n\r' < "$API_TOKEN_FILE")" -o "$TMP/api.json" 2>/dev/null; then
  H_API="$(huella "$TMP/api.json")"
  ok "API de Pulso: responde 200 ($(resumen "$TMP/api.json"))"
else
  fallo "API de Pulso: no responde"
fi

# --- invariantes ---
echo
if [ -n "$H_SRV" ] && [ -n "$H_FEED" ]; then
  [ "$H_SRV" = "$H_FEED" ] && ok "el feed que guarda el sitio coincide con la copia del servidor" \
    || fallo "el feed del sitio NO coincide con la copia del servidor ($H_SRV vs $H_FEED)"
fi
if [ -n "$H_FEED" ] && [ -n "$H_API" ]; then
  [ "$H_FEED" = "$H_API" ] && ok "la API sirve exactamente el feed desplegado" \
    || fallo "la API NO sirve el feed desplegado ($H_FEED vs $H_API)"
fi
if [ -n "$H_TEL" ] && [ -n "$H_SRV" ]; then
  [ "$H_TEL" = "$H_SRV" ] && ok "la copia del servidor esta al dia con el telefono" \
    || info "la copia del servidor va por detras del telefono (se actualiza a las 10:40)"
fi

# --- antiguedad del feed ---
if [ -f "$TMP/feed.json" ]; then
  EDAD=$(python3 -c "
import datetime, json
g = json.load(open('$TMP/feed.json'))['generado_en']
print(f\"{(datetime.datetime.now(datetime.timezone.utc) - datetime.datetime.fromisoformat(g)).total_seconds() / 3600:.1f}\")")
  if python3 -c "import sys; sys.exit(0 if float('$EDAD') < 48 else 1)"; then
    ok "el feed tiene $EDAD horas"
  else
    fallo "el feed lleva $EDAD horas: el recolector puede no estar corriendo"
  fi
fi

echo
if [ "$FALLOS" -eq 0 ]; then
  echo "   RESULTADO: cadena verificada"
  exit 0
fi
echo "   RESULTADO: $FALLOS comprobacion(es) fallida(s)"
exit 1
