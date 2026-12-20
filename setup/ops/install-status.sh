#!/usr/bin/env bash
# Updates the status feed behind the dashboard's System section and Kuma's "hq health". Safe to re-run.
#   sudo bash /srv/hq/setup/ops/install-status.sh
# Restarts only the small status container. Doesn't touch the assistant, backups, ufw or SSH.
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
SRC=/srv/hq/setup/ops/hq-status
if [ -L "$SRC" ] || [ ! -f "$SRC" ]; then echo "not a plain file: $SRC"; exit 1; fi
. /srv/hq/setup/site.sh
hq_site
hq_env /srv/hq/stacks/dashboard   # compose reads the address from here
DASH=(docker compose -f /srv/hq/stacks/dashboard/compose.yaml)

echo "== status script"
hq_render "$SRC" /usr/local/sbin/hq-status 755
systemctl start hq-status.service
python3 -I -c '
import json
d = json.load(open("/var/lib/hq-status/status.json"))
print("  chat:", d["chat"]["text"])
raise SystemExit(d["chat"]["state"] != 1)' || { echo "FAILED: the check does not see the assistant as up. Paste this to Claude."; exit 1; }

echo "== health feed"
"${DASH[@]}" restart status
for i in $(seq 1 20); do
  "${DASH[@]}" exec -T status python -I -c '
import json, urllib.request
d = json.load(urllib.request.urlopen("http://localhost:8080/health", timeout=3))
assert d["chat"]["state"] == 1' >/dev/null 2>&1 && break
  [ "$i" -lt 20 ] || { echo "FAILED: the health feed is not OK"; cat /var/lib/hq-status/status.json; exit 1; }
  sleep 1
done
echo "  health OK, the assistant included"

echo
echo "== all done"
