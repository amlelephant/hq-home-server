#!/usr/bin/env bash
# The Satisfactory on/off button on the hq home page. Safe to re-run.
#   sudo bash /srv/hq/stacks/satisfactory/install-switch.sh
# Doesn't start or stop the game server, and doesn't touch ufw, SSH or the assistant.
# Restarts only the dashboard's small containers (home page, status, switch).
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
SRC=/srv/hq/stacks/satisfactory
for f in hq-satisfactory-switch hq-satisfactory-switch.path hq-satisfactory-switch.service switch.py \
         hq-satisfactory-idle hq-satisfactory-idle.service hq-satisfactory-idle.timer; do
  if [ -L "$SRC/$f" ] || [ ! -f "$SRC/$f" ]; then echo "not a plain file: $SRC/$f"; exit 1; fi
done
[ -f /opt/hq/satisfactory/compose.yaml ] || { echo "install the server first: sudo bash $SRC/install.sh"; exit 1; }

echo "== request folder (the switch container writes one word here)"
install -d -m 755 /srv/hq/shared
install -d -m 770 -o root -g 65534 /srv/hq/shared/satisfactory
install -d -m 700 -o 10002 -g 10002 /srv/hq/shared/satisfactory-chat   # the assistant's, when he texts her to flip it

echo "== root job and its watcher"
install -m 755 -o root -g root "$SRC/hq-satisfactory-switch" /usr/local/sbin/hq-satisfactory-switch
. /srv/hq/setup/site.sh; hq_site
hq_render "$SRC/hq-satisfactory-idle" /usr/local/sbin/hq-satisfactory-idle 755   # fills in hq's address
install -m 644 -o root -g root "$SRC"/hq-satisfactory-switch.{service,path} "$SRC"/hq-satisfactory-idle.{service,timer} /etc/systemd/system/
systemctl daemon-reload
systemctl enable hq-satisfactory-switch.path
systemctl restart hq-satisfactory-switch.path   # picks up the assistant's folder too
systemctl enable --now hq-satisfactory-idle.timer   # off after 30 minutes with nobody on

echo "== status script (adds the server's on/off)"
bash /srv/hq/setup/ops/install-status.sh
python3 -I -c 'import json; d = json.load(open("/var/lib/hq-status/status.json")); print("  server is", d["satisfactory"]["text"])'

echo "== dashboard (home page, switch)"
bash /srv/hq/stacks/dashboard/install.sh restart homepage switch  # pick up the new button and switch code
sleep 3
. /srv/hq/setup/site.sh; hq_site
curl -fs -m 5 "http://$HQ_IP:8091/satisfactory" && echo || { echo "FAILED: the switch doesn't answer"; exit 1; }
echo "done. Open http://hq and the Satisfactory row has On or Off on the right."
