#!/usr/bin/env bash
# Pune la loc versiunea de dinainte de ultima actualizare și repornește site-ul (ca root):
#
#   bash /opt/aura/clipping-bot/deploy/revino_server.sh            # cea ținută minte de actualizeaza_server.sh
#   bash /opt/aura/clipping-bot/deploy/revino_server.sh a1b2c3d    # sau o versiune anume (commit de pe GitHub)
#
# Se schimbă doar codul. Baza de date rămâne cum e (clienții, minutele și plățile de după
# actualizare nu se pierd). Copia făcută înainte de actualizare e în
# /var/lib/aura/copii/inainte-de-actualizare/ și se pune la loc doar de mână, dacă e nevoie.
set -euo pipefail
COD=/opt/aura/clipping-bot
VENV=/opt/aura/venv
DATE=/var/lib/aura

python_aura() {
  (cd "$COD" && set -a && . /etc/aura/aura.env && set +a && runuser -u aura -- "$VENV/bin/python" "$@")
}

TINTA="${1:-}"
if [[ -z "$TINTA" ]]; then
  [[ -f "$DATE/versiunea_anterioara" ]] \
    || { echo "Nu știu la ce versiune să revin: dă-o ca argument (vezi git -C $COD log --oneline)." >&2; exit 1; }
  TINTA=$(cat "$DATE/versiunea_anterioara")
fi
git -C "$COD" fetch -q origin || true
COMMIT=$(git -C "$COD" rev-parse -q --verify "$TINTA^{commit}") \
  || { echo "Nu găsesc versiunea $TINTA." >&2; exit 1; }
ACUM=$(git -C "$COD" rev-parse HEAD)

git -C "$COD" reset -q --hard "$COMMIT"
"$VENV/bin/pip" install -q -r "$COD/web/requirements.txt"
if ! python_aura -c "import web.app"; then
  echo "Versiunea $TINTA nu se încarcă; pun la loc ce era. Site-ul rămâne cum era." >&2
  git -C "$COD" reset -q --hard "$ACUM"
  "$VENV/bin/pip" install -q -r "$COD/web/requirements.txt"
  exit 1
fi
echo "$ACUM" > "$DATE/versiunea_anterioara"   # ca să poți reveni și la versiunea de dinainte de revenire
systemctl restart aura-web
sleep 2
systemctl --no-pager --lines=10 status aura-web
echo "Site-ul rulează acum: $(git -C "$COD" log -1 --format='%h %s')"
echo "Atenție: actualizeaza_server.sh aduce din nou ultima versiune de pe GitHub; rulează-l după reparație."
