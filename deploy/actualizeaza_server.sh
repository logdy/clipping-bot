#!/usr/bin/env bash
# Aduce ultima versiune de pe GitHub și repornește site-ul (ca root):  bash deploy/actualizeaza_server.sh
set -euo pipefail
COD=/opt/aura/clipping-bot
VENV=/opt/aura/venv
git -C "$COD" pull --ff-only
"$VENV/bin/pip" install -q -r "$COD/web/requirements.txt"
runuser -u aura -- "$VENV/bin/python" -c "import sys; sys.path.insert(0, '$COD'); import web.app" \
  || { echo "Codul nou nu se încarcă; site-ul vechi rămâne pornit." >&2; exit 1; }
systemctl restart aura-web
sleep 2
systemctl --no-pager --lines=10 status aura-web
