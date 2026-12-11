#!/usr/bin/env bash
# Aduce ultima versiune de pe GitHub și repornește site-ul (ca root):  bash deploy/actualizeaza_server.sh
# Înainte face o copie a bazei de date și ține minte versiunea de acum, ca
# deploy/revino_server.sh să poată pune la loc versiunea veche dacă cea nouă nu merge.
set -euo pipefail
COD=/opt/aura/clipping-bot
VENV=/opt/aura/venv
DATE=/var/lib/aura

python_aura() {  # rulează ca utilizatorul aura, cu variabilele site-ului (fișierul e doar al lui root)
  (cd "$COD" && set -a && . /etc/aura/aura.env && set +a && runuser -u aura -- "$VENV/bin/python" "$@")
}

python_aura -m web copie --folder "$DATE/copii/inainte-de-actualizare"
ACUM=$(git -C "$COD" rev-parse HEAD)
git -C "$COD" pull --ff-only
NOU=$(git -C "$COD" rev-parse HEAD)
"$VENV/bin/pip" install -q -r "$COD/web/requirements.txt"
if ! python_aura -c "import web.app"; then
  echo "Codul nou nu se încarcă; pun la loc versiunea de dinainte. Site-ul vechi rămâne pornit." >&2
  git -C "$COD" reset -q --hard "$ACUM"
  "$VENV/bin/pip" install -q -r "$COD/web/requirements.txt"
  exit 1
fi
if [[ "$ACUM" != "$NOU" ]]; then
  echo "$ACUM" > "$DATE/versiunea_anterioara"
fi
systemctl restart aura-web
sleep 2
systemctl --no-pager --lines=10 status aura-web
echo "Versiunea de acum: $(git -C "$COD" log -1 --format='%h %s')"
