#!/usr/bin/env bash
# Copia consistente de la base (API backup de SQLite) para llevarla al servidor.
# Copiar el fichero a mano puede dejar la base inconsistente si el collector
# esta escribiendo (modo WAL), por eso se usa la API de backup.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p data logs
python3 - <<'PY'
import sqlite3
src = sqlite3.connect('data/ine.sqlite')
dst = sqlite3.connect('data/ine-snapshot.sqlite')
src.backup(dst)
dst.close(); src.close()
print('snapshot OK')
PY
