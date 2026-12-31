#!/usr/bin/env bash
# Phase 1 step 6 (local half) + System section of the dashboard. Safe to re-run.
#   sudo bash /srv/hq/setup/ops/install.sh
# Doesn't touch ufw, SSH, netplan, Tailscale or partitions.
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=/srv/media/backups/restic
PW=/etc/hq-backup/password
mountpoint -q /srv/media || { echo "/srv/media is not mounted, stopping"; exit 1; }

echo "== restic"
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l
apt-get install -y restic

echo "== repository"
# The drive's top folder becomes root-owned, so nothing running as amlelephant
# (Claude included) can move or replace the backups. Media folders inside can be yours.
chown root:root /srv/media
chmod 755 /srv/media
install -d -m 700 -o root -g root /etc/hq-backup /srv/media/backups /var/lib/hq-backup /var/cache/hq-backup
install -d -m 755 -o root -g root /var/lib/hq-status
if [ -e "$REPO/config" ] && [ ! -s "$PW" ]; then
  echo "backups exist but $PW is missing. Put the saved password there first."; exit 1
fi
[ -s "$PW" ] || (umask 077; openssl rand -hex 16 > "$PW")
[ -e "$REPO/config" ] || restic --repo "$REPO" --password-file "$PW" --cache-dir /var/cache/hq-backup init
touch /var/log/hq-backup.log
chmod 600 /var/log/hq-backup.log

echo "== scripts and timers"
# root runs these copies, not the user-editable ones in the repo
. /srv/hq/setup/site.sh
hq_site
install -m 755 -o root -g root "$HERE/hq-backup" /usr/local/sbin/
hq_render "$HERE/hq-status" /usr/local/sbin/hq-status 755
install -m 644 -o root -g root "$HERE"/hq-{backup,status}.{service,timer} /etc/systemd/system/
systemctl daemon-reload

# kernel and graphics driver updates wait for a person, since they need a restart
install -m 644 -o root -g root "$HERE/52-hq-drivers" /etc/apt/apt.conf.d/52-hq-drivers

echo "== first backup and restore test"
systemctl start hq-backup.service || {
  echo "FAILED. Last lines of the log (may contain file names):"
  tail -15 /var/log/hq-backup.log
  exit 1
}
journalctl -u hq-backup.service -n 8 --no-pager -o cat | grep 'backup ok' || true
systemctl start hq-status.service
systemctl enable --now hq-backup.timer hq-status.timer

echo "== dashboard"
bash /srv/hq/stacks/dashboard/install.sh

echo "== all done"
echo "Now save the backup password off hq. Show it with: sudo cat $PW"
echo "Don't paste it to Claude."
