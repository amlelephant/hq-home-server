#!/usr/bin/env bash
# Meals texted to the assistant: only the food words go to Claude (no tools) for an estimate, then into his food log on hq.
# Safe to re-run.   sudo bash /srv/hq/setup/meals/install.sh
# Doesn't touch ufw, SSH or Docker beyond re-running the assistant's installer.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
SRC=/srv/hq/setup/meals
for f in hq-meals hq-meals.path hq-meals.service prompt.md; do
  if [ -L "$SRC/$f" ] || [ ! -f "$SRC/$f" ]; then echo "not a plain file: $f"; exit 1; fi
done

echo "== meal helper"
install -d -m 755 -o root -g root /srv/hq/shared /srv/hq/shared/meals
install -d -m 2770 -o 10002 -g amlelephant /srv/hq/shared/meals/in
install -d -m 2750 -o amlelephant -g 10002 /srv/hq/shared/meals/out
install -o root -g root -m 755 "$SRC/hq-meals" /usr/local/bin/hq-meals
install -o root -g root -m 644 "$SRC/hq-meals.path" "$SRC/hq-meals.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now hq-meals.path
echo "  ok"

echo "== web pages (so meals she logs reach the fitness page)"
bash /srv/hq/stacks/web-chat/install.sh | tail -2
echo "== the assistant (re-runs her installer; takes a few minutes)"
bash /srv/hq/stacks/chat/install.sh | tail -4

echo
echo "== all done. Text the assistant something like: had a chicken burrito and a coke for lunch"
