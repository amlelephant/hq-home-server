#!/usr/bin/env bash
# The game servers' on/off switches (home page buttons and the assistant), and the idle shutoff:
# Satisfactory after 30 minutes with nobody on, Minecraft after 3 days. Safe to re-run.
#   sudo bash /srv/hq/stacks/games/install.sh
# Doesn't start or stop any game server, and doesn't touch ufw, SSH or the assistant.
# Restarts only the dashboard's small containers (home page, switch).
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
SRC=/srv/hq/stacks/games
for f in hq-game-switch hq-game-switch.path hq-game-switch.service switch.py \
         hq-game-idle hq-game-idle.service hq-game-idle.timer; do
  if [ -L "$SRC/$f" ] || [ ! -f "$SRC/$f" ]; then echo "not a plain file: $SRC/$f"; exit 1; fi
done
. /srv/hq/setup/site.sh
hq_site

echo "== request folders (one word each: the home page's button, and the assistant)"
install -d -m 755 /srv/hq/shared
for game in satisfactory minecraft; do
  install -d -m 770 -o root -g 65534 "/srv/hq/shared/$game"         # the switch container (nobody)
  install -d -m 700 -o 10002 -g 10002 "/srv/hq/shared/$game-chat"   # the assistant's
done

echo "== the old Satisfactory-only switch, replaced by this one"
for unit in hq-satisfactory-switch.path hq-satisfactory-switch.service hq-satisfactory-idle.timer hq-satisfactory-idle.service; do
  systemctl disable --now "$unit" 2>/dev/null || true
  rm -f "/etc/systemd/system/$unit"
done
rm -f /usr/local/sbin/hq-satisfactory-switch /usr/local/sbin/hq-satisfactory-idle

echo "== root jobs and their watchers"
install -m 755 -o root -g root "$SRC/hq-game-switch" /usr/local/sbin/hq-game-switch
hq_render "$SRC/hq-game-idle" /usr/local/sbin/hq-game-idle 755   # fills in hq's address
install -m 644 -o root -g root "$SRC"/hq-game-switch.{service,path} "$SRC"/hq-game-idle.{service,timer} /etc/systemd/system/
systemctl daemon-reload
systemctl enable hq-game-switch.path
systemctl restart hq-game-switch.path
systemctl enable --now hq-game-idle.timer

echo "== status script (each server's on/off)"
bash /srv/hq/setup/ops/install-status.sh
python3 -I -c 'import json; d = json.load(open("/var/lib/hq-status/status.json"))
print("  satisfactory is", d["satisfactory"]["text"]); print("  minecraft is", d["minecraft"]["text"])'

echo "== dashboard (home page, switch)"
bash /srv/hq/stacks/dashboard/install.sh restart homepage switch  # pick up the new buttons and switch code
sleep 3
for game in satisfactory minecraft; do
  curl -fs -m 5 "http://$HQ_IP:8091/$game" >/dev/null || { echo "FAILED: the $game switch doesn't answer"; exit 1; }
done
echo "done. Open http://hq: the Satisfactory and Minecraft rows have On or Off on the right."
