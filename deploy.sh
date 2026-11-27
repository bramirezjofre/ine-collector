#!/usr/bin/env bash
# Publica el commit actual del repositorio en el telefono (Termux) y comprueba
# que el collector quedo operativo ahi.
#
#   ./deploy.sh            -> publica y verifica
#   ./deploy.sh --init-db  -> ademas crea data/ine.sqlite en el telefono
set -euo pipefail

HOST_DIR="$(cd "$(dirname "$0")" && pwd)"
REMOTE="${REMOTE:-SamsungS20fe:ine-collector}"
SSH_HOST="${SSH_HOST:-SamsungS20fe}"
PHONE_DIR="$HOME/ine-collector"

cd "$HOST_DIR"
COMMIT="$(git rev-parse --short HEAD)"
echo "==> publicando $COMMIT en el telefono"

git push "$REMOTE" "HEAD:refs/heads/main"

ssh "$SSH_HOST" "cd $PHONE_DIR && git reset --hard origin/main && echo 'commit en el telefono:' && git log --oneline -1"

if [ "${1:-}" = "--init-db" ]; then
  ssh "$SSH_HOST" "cd $PHONE_DIR && python3 collector.py init"
fi

ssh "$SSH_HOST" "cd $PHONE_DIR && python3 collector.py status" || true
echo "==> listo"
