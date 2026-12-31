#!/usr/bin/env bash
# Nightly copies between hq and vault (the storage server): photos and the network drive's files come here, hq's
# backups go there. Safe to re-run; run it twice the first time:
#   sudo bash /srv/hq/setup/vault/install.sh
#   1st run makes hq's two keys. Then vault gets the public halves (setup-hq-access.sh there).
#   2nd run checks both logins, makes the first copies and turns the timer on.
# Doesn't touch ufw, SSH settings, Tailscale or hq's own nightly backup.
# Undo: sudo systemctl disable --now hq-vault.timer   (copies already made stay)
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
HERE=$(cd "$(dirname "$0")" && pwd)
VAULT=${1:-vault}
ETC=/etc/hq-vault
PUB=/usr/local/share/hq-vault
mountpoint -q /srv/media || { echo "/srv/media is not mounted, stopping"; exit 1; }
[ -s /etc/hq-backup/password ] && [ -e /srv/media/backups/restic/config ] || { echo "hq's own backup isn't set up, stopping"; exit 1; }
for c in restic rsync ssh-keygen ssh-keyscan; do command -v $c >/dev/null || { echo "$c is missing, stopping"; exit 1; }; done
IP=$(tailscale ip -4 "$VAULT" | head -1)
[[ "$IP" =~ ^100\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$ ]] || { echo "can't find $VAULT on Tailscale, stopping"; exit 1; }

echo "== keys"
install -d -m 700 -o root -g root "$ETC" /var/lib/hq-vault
install -d -m 755 -o root -g root "$PUB"
for k in photos backup; do
  [ -s "$ETC/${k}_key" ] || ssh-keygen -q -t ed25519 -N "" -C "hq-$k" -f "$ETC/${k}_key"
  install -m 644 "$ETC/${k}_key.pub" "$PUB/$k.pub"
done
if [ ! -s "$ETC/known_hosts" ]; then
  # Tailscale already proves which machine answers here; from now on this exact key is required
  ssh-keyscan -T 10 -t ed25519 "$IP" 2>/dev/null > "$ETC/known_hosts.new"
  [ -s "$ETC/known_hosts.new" ] || { echo "vault didn't answer, stopping"; exit 1; }
  mv "$ETC/known_hosts.new" "$ETC/known_hosts"
fi
echo "vault's key: $(ssh-keygen -lf "$ETC/known_hosts" | awk '{print $2}')"

echo "== script and timer"
cat > "$ETC/config.json" <<JSON
{"address": "$IP", "keys": "$ETC", "mount": "/srv/media", "photos": "/srv/media/photos-from-vault", "files": "/srv/media/files-from-vault",
 "repo": "/srv/media/backups/restic", "password": "/etc/hq-backup/password",
 "state": "/var/lib/hq-vault", "log": "/var/log/hq-vault.log", "limit_gb": 500}
JSON
touch /var/log/hq-vault.log; chmod 600 /var/log/hq-vault.log
install -m 755 -o root -g root "$HERE/hq-vault" /usr/local/sbin/
install -m 644 -o root -g root "$HERE"/hq-vault.{service,timer} /etc/systemd/system/
systemctl daemon-reload

echo "== logins"
if ! /usr/local/sbin/hq-vault check; then
  echo
  echo "Not finished yet: vault needs hq's public keys, which are in $PUB."
  echo "Put them there, then run this again. The timer is still off."
  exit 0
fi

echo "== first copies (the first one can take a while)"
if [ ! -e /var/lib/hq-vault/backups.json ] && ! /usr/local/sbin/hq-vault backups; then
  echo "(expected the first time: vault has no backup repository yet, so making one)"
  /usr/local/sbin/hq-vault init || { tail -15 /var/log/hq-vault.log; exit 1; }
fi
systemctl start hq-vault.service || { echo "FAILED. Last lines of the log (may contain file names):"; tail -15 /var/log/hq-vault.log; exit 1; }
journalctl -u hq-vault.service -n 8 --no-pager -o cat | grep ' ok' || true
systemctl enable --now hq-vault.timer
echo "== all done. Runs every night at 4:30."
