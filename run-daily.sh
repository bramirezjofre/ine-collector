#!/usr/bin/env bash
# Job diario: verifica los periodos recientes, guarda lo que cambio y deja una
# copia consistente lista para que el servidor la recoja.
set -uo pipefail
cd "$(dirname "$0")"
mkdir -p data logs
echo "===== $(date -u +%FT%TZ) verificacion diaria =====" >> logs/daily.log
python3 collector.py run >> logs/daily.log 2>&1
python3 collector.py status >> logs/daily.log 2>&1
./snapshot.sh >> logs/daily.log 2>&1
# El sitio se queda al dia solo: le empujamos el feed nada mas recolectar.
./push-feed.sh >> logs/push.log 2>&1
