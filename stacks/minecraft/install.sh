#!/usr/bin/env bash
# Minecraft Java server (Paper). Safe to re-run.
#   sudo bash /srv/hq/stacks/minecraft/install.sh
# Tailscale only: no public ports, no Funnel. Doesn't touch ufw, SSH or netplan.
# On/off from the home page and the assistant, and off after 3 days with nobody on: sudo bash /srv/hq/stacks/games/install.sh
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
SRC=/srv/hq/stacks/minecraft
APP=/opt/hq/minecraft
. /srv/hq/setup/site.sh
hq_site

echo "== checks"
if tailscale funnel status --json | grep -q '"AllowFunnel"'; then
  echo "Tailscale Funnel (public internet) is on. Stopping, nothing was changed."; exit 1
fi
for f in compose.yaml hq-minecraft-save; do
  [ ! -L "$SRC/$f" ] && [ -f "$SRC/$f" ] || { echo "not a plain file: $SRC/$f"; exit 1; }
done

echo "== Minecraft's EULA"
install -d -m 755 /opt/hq "$APP"
if [ ! -e "$APP/eula-accepted" ]; then
  [ -t 0 ] || { echo "  the first install has to be run by hand, to answer the EULA question. Nothing was changed."; exit 1; }
  echo "  Running a Minecraft server means agreeing to Mojang's EULA: https://aka.ms/MinecraftEULA"
  read -r -p "  Do you agree to it? [y/N] " yes
  [[ "$yes" =~ ^[Yy] ]] || { echo "  Not installed. Nothing was changed."; exit 1; }
  date -Is > "$APP/eula-accepted"
fi

echo "== folders"
install -m 644 "$SRC/compose.yaml" "$APP/"
hq_env "$APP"                                   # compose reads the address from here
echo "MINECRAFT_EULA=TRUE" >> "$APP/.env"       # agreed to above
install -d -m 750 -o 1000 -g 1000 /srv/hq/data/minecraft

echo "== the world saves cleanly around the nightly backup"
install -m 755 -o root -g root "$SRC/hq-minecraft-save" /usr/local/sbin/hq-minecraft-save
install -d -m 755 /etc/systemd/system/hq-backup.service.d
printf '[Service]\nExecStartPre=-/usr/local/sbin/hq-minecraft-save off\nExecStopPost=-/usr/local/sbin/hq-minecraft-save on\n' \
  > /etc/systemd/system/hq-backup.service.d/minecraft.conf
systemctl daemon-reload

echo "== server (the first start downloads Paper and makes the world, a few minutes)"
docker compose -f "$APP/compose.yaml" pull -q
docker compose -f "$APP/compose.yaml" up -d
for i in $(seq 1 60); do
  [ "$(docker inspect -f '{{.State.Running}}' minecraft-minecraft-1)" = true ] || {
    echo "The server stopped. Last log lines:"; docker compose -f "$APP/compose.yaml" logs --tail 30; exit 1; }
  docker compose -f "$APP/compose.yaml" logs --tail 50 2>/dev/null | grep -q 'Done (' && break
  [ "$i" -lt 60 ] || { echo "Still starting after 10 minutes. Watch it: sudo docker compose -f $APP/compose.yaml logs -f"; exit 1; }
  sleep 10
done
echo "  running"
echo "done. In Minecraft (Java): Multiplayer -> Add Server -> $HQ_IP"
echo "  friends need Tailscale with hq shared to them. Cleetus__ is an operator."
[ -x /usr/local/sbin/hq-game-switch ] || echo "  next: sudo bash /srv/hq/stacks/games/install.sh (on/off buttons and the 3-day shutoff)"
