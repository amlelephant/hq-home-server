#!/usr/bin/env bash
# Satisfactory dedicated server. Safe to re-run.
#   sudo bash /srv/hq/stacks/satisfactory/install.sh
# Tailscale only: no public ports, no Funnel. Doesn't touch ufw, SSH or netplan.
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
SRC=/srv/hq/stacks/satisfactory
APP=/opt/hq/satisfactory
. /srv/hq/setup/site.sh
hq_site
TSIP=$HQ_IP

echo "== checks"
tailscale ip -4 | grep -qx "$TSIP" || { echo "Tailscale IP is not $TSIP. Nothing was changed."; exit 1; }
if tailscale funnel status --json | grep -q '"AllowFunnel"'; then
  echo "Tailscale Funnel (public internet) is on. Stopping, nothing was changed."; exit 1
fi
[ ! -L "$SRC/compose.yaml" ] && [ -f "$SRC/compose.yaml" ] || { echo "compose.yaml is not a plain file"; exit 1; }

echo "== folders"
install -d -m 755 /opt/hq "$APP"
install -m 644 "$SRC/compose.yaml" "$APP/"
hq_env "$APP"   # compose reads the address from here
install -d -m 750 -o 1000 -g 1000 /var/lib/satisfactory /var/lib/satisfactory/saved
install -d -m 750 -o 1000 -g 1000 /srv/hq/data/satisfactory /srv/hq/data/satisfactory/saved

echo "== server (first start downloads ~8 GB, takes a few minutes)"
docker compose -f "$APP/compose.yaml" pull
docker compose -f "$APP/compose.yaml" up -d

sleep 30
if [ "$(docker inspect -f '{{.State.Running}}' satisfactory-satisfactory-1)" = true ]; then
  echo "running. The game download continues in the background (5-15 min). Watch it with:"
  echo "  sudo docker compose -f $APP/compose.yaml logs -f"
  echo "Then in Satisfactory: Server Manager -> Add Server -> $TSIP, port 7777"
else
  echo "The server stopped. Last log lines:"
  docker compose -f "$APP/compose.yaml" logs --tail 30
  exit 1
fi
