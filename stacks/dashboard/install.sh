#!/usr/bin/env bash
# The home page (http://hq), uptime checks, the health feed and the game servers' switches. Safe to re-run.
#   sudo bash /srv/hq/stacks/dashboard/install.sh [restart SERVICE...]
# Writes .env here with hq's Tailscale address and name (read from Tailscale, kept out of git), then starts it.
# Ports bind to the Tailscale address only. Doesn't touch ufw, SSH or Tailscale.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
DIR=/srv/hq/stacks/dashboard
. /srv/hq/setup/site.sh
hq_site
hq_env "$DIR"
# the switch container's drop folders, one per game (it can write one word there; hq-game-switch reads it)
install -d -m 755 /srv/hq/shared
for game in satisfactory minecraft; do install -d -m 770 -o root -g 65534 "/srv/hq/shared/$game"; done
docker compose -f "$DIR/compose.yaml" up -d
if [ "${1:-}" = restart ] && [ $# -gt 1 ]; then
  shift
  docker compose -f "$DIR/compose.yaml" restart "$@"
fi
