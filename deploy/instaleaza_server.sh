#!/usr/bin/env bash
# Instalează site-ul AuraClipping pe un server Linux nou (Ubuntu 24.04 sau Debian 12), ca root:
#
#   git clone https://github.com/logdy/clipping-bot.git /opt/aura/clipping-bot
#   bash /opt/aura/clipping-bot/deploy/instaleaza_server.sh auraclipping.ro
#
# Se poate rula din nou oricând (nu suprascrie /etc/aura/aura.env deja completat).
# Procesarea video NU rulează aici: rulează pe calculatorul cu placa video (9_NOD_PROCESARE.bat).
set -euo pipefail

DOMENIU="${1:-}"
if [[ -z "$DOMENIU" || "$DOMENIU" == *"/"* ]]; then
  echo "Folosire: bash $0 domeniul-tau.ro" >&2
  exit 1
fi
if [[ $EUID -ne 0 ]]; then
  echo "Rulează ca root (sudo bash $0 $DOMENIU)." >&2
  exit 1
fi

COD=/opt/aura/clipping-bot
VENV=/opt/aura/venv
DATE=/var/lib/aura
AICI="$(cd "$(dirname "$0")" && pwd)"
[[ -d "$COD/web" ]] || { echo "Codul nu e în $COD (vezi comanda git clone de sus)." >&2; exit 1; }

apt-get update -q
apt-get install -y -q python3 python3-venv git caddy

id aura >/dev/null 2>&1 || useradd --system --home-dir "$DATE" --shell /usr/sbin/nologin aura
install -d -o aura -g aura -m 750 "$DATE"

[[ -d "$VENV" ]] || python3 -m venv "$VENV"
"$VENV/bin/pip" install -q --upgrade pip
"$VENV/bin/pip" install -q -r "$COD/web/requirements.txt"

install -d -m 700 /etc/aura
if [[ ! -f /etc/aura/aura.env ]]; then
  sed "s/DOMENIU/$DOMENIU/g" "$AICI/aura.env.exemplu" > /etc/aura/aura.env
  chmod 600 /etc/aura/aura.env
  NOU_ENV=1
fi

install -m 644 "$AICI/aura-web.service" "$AICI/aura-zilnic.service" "$AICI/aura-zilnic.timer" \
  /etc/systemd/system/
install -d -o caddy -g caddy /var/log/caddy
sed "s/DOMENIU/$DOMENIU/g" "$AICI/Caddyfile" > /etc/caddy/Caddyfile
caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile

if command -v ufw >/dev/null 2>&1 && ufw status | grep -q "Status: active"; then
  ufw allow 80/tcp && ufw allow 443/tcp
fi

systemctl daemon-reload
systemctl enable --now aura-zilnic.timer
systemctl reload-or-restart caddy
systemctl enable aura-web
if [[ "${NOU_ENV:-0}" == 1 ]]; then
  echo
  echo "Gata instalarea. Completează cheile în /etc/aura/aura.env (nano /etc/aura/aura.env),"
  echo "apoi: systemctl restart aura-web  și  journalctl -u aura-web -n 30"
else
  systemctl restart aura-web
  sleep 2
  systemctl --no-pager --lines=15 status aura-web || true
fi
