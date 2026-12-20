#!/usr/bin/env bash
# 125 W CPU limit + an alert when hq goes dark. Safe to re-run.
#   sudo bash /srv/hq/setup/ops/guard/install.sh
# Doesn't touch ufw, SSH, netplan, Tailscale or the BIOS.
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
HERE=$(cd "$(dirname "$0")" && pwd)
FILES=(hq-power-limit hq-heartbeat hq-power-limit.service hq-power-limit.timer hq-heartbeat.service hq-heartbeat.timer)
for f in "${FILES[@]}"; do
  if [ -L "$HERE/$f" ] || [ ! -f "$HERE/$f" ]; then echo "not a plain file: $f"; exit 1; fi
done

install -m 755 -o root -g root "$HERE/hq-power-limit" "$HERE/hq-heartbeat" /usr/local/sbin/
install -m 644 -o root -g root "$HERE"/hq-{power-limit,heartbeat}.{service,timer} /etc/systemd/system/
systemctl daemon-reload

echo "== CPU limit"
systemctl enable hq-power-limit.service
systemctl start hq-power-limit.service
# thermald has to start over, so that 125 W is what it restores to
systemctl try-restart thermald.service
systemctl enable hq-power-limit.timer
systemctl restart hq-power-limit.timer
sleep 5
cpu=ok
/usr/local/sbin/hq-power-limit --test || cpu=failed  # carry on: the alert matters either way

echo "== down alert"
install -d -m 700 -o root -g root /etc/hq-guard
URL_FILE=/etc/hq-guard/ping-url
if [ ! -s "$URL_FILE" ]; then
  while :; do
    echo "Paste the Healthchecks.io ping URL (it stays hidden), or press Enter to skip for now."
    read -rsp "URL: " url
    echo
    [ -n "$url" ] || break
    if [[ "$url" =~ ^https://hc-ping\.com/[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$ ]]; then
      (umask 077; printf '%s\n' "$url" > "$URL_FILE")
      break
    fi
    echo "that isn't a https://hc-ping.com/... URL"
  done
fi
if [ -s "$URL_FILE" ]; then
  systemctl start hq-heartbeat.service || {
    echo "first ping FAILED:"
    journalctl -u hq-heartbeat.service -n 5 --no-pager -o cat
    echo "Wrong URL? sudo rm $URL_FILE, then run this again."
    exit 1
  }
  systemctl enable --now hq-heartbeat.timer
  echo "  first ping sent"
else
  echo "  skipped. Re-run this when you have the URL."
fi

if [ "$cpu" = failed ]; then
  echo "== finished, but the CPU limit test FAILED. Paste the output to Claude."
  exit 1
fi
echo "== all done"
