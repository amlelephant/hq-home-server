#!/usr/bin/env bash
# Turns the case lights off now and after every boot. Safe to re-run.
#   sudo bash /srv/hq/setup/lights/install.sh
# Installs OpenRGB from Ubuntu's own repositories. No ports are opened: it never runs as a server, and the
# service has no network at all. Doesn't touch ufw, SSH, Tailscale or Docker.
# To undo: sudo systemctl disable hq-lights-off; lights come back on the next power cycle.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
SRC=/srv/hq/setup/lights
for f in hq-lights-off hq-lights-off.service; do
  if [ -L "$SRC/$f" ] || [ ! -f "$SRC/$f" ]; then echo "not a plain file: $f"; exit 1; fi
done
echo "== openrgb"
DEBIAN_FRONTEND=noninteractive apt-get install -y -q openrgb >/dev/null
modprobe i2c-dev  # for the GPU's lights
echo i2c-dev > /etc/modules-load.d/hq-lights.conf
systemctl disable --now openrgb.service 2>/dev/null || true  # never as a network server
install -o root -g root -m 755 "$SRC/hq-lights-off" /usr/local/bin/hq-lights-off
install -o root -g root -m 644 "$SRC/hq-lights-off.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable hq-lights-off.service >/dev/null
echo "== lights off (takes about a minute)"
LIGHTS_WAIT=0 /usr/local/bin/hq-lights-off
echo
echo "== done. Anything still lit? Paste this output."
