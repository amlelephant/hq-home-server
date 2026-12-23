#!/usr/bin/env bash
# The hq drive: a network drive for File Explorer (\\hq\drive), over Tailscale only. Safe to re-run.
#   sudo bash /srv/hq/stacks/drive/install.sh              re-run after adding a place (a NAS) to /etc/hq-drive/places.conf
#   sudo bash /srv/hq/stacks/drive/install.sh password     to change the drive's password
# Doesn't touch ufw, SSH, Tailscale or any disk's partitions. The files are not in the nightly backup.
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
SRC=/srv/hq/stacks/drive
APP=/opt/hq/drive
. /srv/hq/setup/site.sh
hq_site
COMPOSE=(docker compose -f "$APP/compose.yaml")

echo "== checks"
if tailscale funnel status --json | grep -q '"AllowFunnel"'; then
  echo "Tailscale Funnel (public internet) is on. Stopping, nothing was changed."; exit 1
fi
for f in Dockerfile compose.yaml smb.conf places.example.conf hq-drive-places; do
  [ ! -L "$SRC/$f" ] && [ -f "$SRC/$f" ] || { echo "not a plain file: $SRC/$f"; exit 1; }
done

echo "== places (each is a folder in the drive)"
install -d -m 700 /etc/hq-drive /var/lib/hq-drive /var/lib/hq-drive/samba
# Samba keeps its login database in private/ and won't make that folder itself (the image's copy is hidden by this mount)
install -d -m 700 /var/lib/hq-drive/samba/private
if [ ! -e /etc/hq-drive/places.conf ]; then
  install -m 600 "$SRC/places.example.conf" /etc/hq-drive/places.conf
  install -d -m 775 -o 1000 -g 1000 /srv/media/drive   # the first place: hq's hard drive
fi
# a NAS needs its mount tools; only installed once a place uses them
if grep -qE '^[^#]*[[:space:]]nfs[[:space:]]*$' /etc/hq-drive/places.conf; then apt-get install -y -qq nfs-common >/dev/null; fi
if grep -qE '^[^#]*[[:space:]]smb[[:space:]]*$' /etc/hq-drive/places.conf; then apt-get install -y -qq cifs-utils >/dev/null; fi
install -m 755 -o root -g root "$SRC/hq-drive-places" /usr/local/sbin/hq-drive-places
/usr/local/sbin/hq-drive-places || { echo "FAILED: a place didn't mount (above). The rest of the drive still works."; PLACES_FAILED=1; }

echo "== file server (builds once, a minute the first time)"
install -d -m 755 /opt/hq "$APP"
install -m 644 "$SRC/Dockerfile" "$SRC/compose.yaml" "$SRC/smb.conf" "$APP/"
hq_env "$APP"
"${COMPOSE[@]}" build -q
"${COMPOSE[@]}" up -d
sleep 5
# running and not crash-looping (a restarting container looks "running" for a moment)
[ "$(docker inspect -f '{{.State.Running}} {{.State.Restarting}}' drive-drive-1)" = "true false" ] || {
  echo "FAILED: the file server won't stay up. Its last words:"; "${COMPOSE[@]}" logs --tail 30; exit 1; }
"${COMPOSE[@]}" exec -T drive testparm -s >/dev/null 2>&1 || {
  echo "FAILED: smb.conf has a problem (or the server stopped):"; "${COMPOSE[@]}" exec -T drive testparm -s; "${COMPOSE[@]}" logs --tail 30; exit 1; }

echo "== your login (user: aiden)"
if [ "${1:-}" = password ] || ! "${COMPOSE[@]}" exec -T drive pdbedit -L 2>/dev/null | grep -q '^aiden:'; then
  [ -t 0 ] || { echo "  setting the password has to be done by hand (it asks). The drive is installed otherwise."; exit 1; }
  while true; do
    read -r -s -p "  pick a password for the drive (12+ characters): " pw; echo
    read -r -s -p "  again: " pw2; echo
    [ "$pw" = "$pw2" ] && [ ${#pw} -ge 12 ] && break
    echo "  those didn't match, or it's too short"
  done
  printf '%s\n%s\n' "$pw" "$pw" | "${COMPOSE[@]}" exec -T drive smbpasswd -s -a aiden >/dev/null
  # prove it works end to end: write, read back and delete a file through the share itself
  # (-e PASSWD with no value passes it through the environment, so it never shows in the process list)
  if PASSWD="$pw" "${COMPOSE[@]}" exec -T -e PASSWD drive sh -c \
      'cd /tmp && echo ok > hq-check && smbclient -q //127.0.0.1/drive -U aiden -c "put hq-check .hq-check; get .hq-check back; del .hq-check" >/dev/null && grep -qx ok back'; then
    echo "  login works: wrote, read back and deleted a test file"
  else
    echo "  FAILED: couldn't use the drive with that login"; exit 1
  fi
  unset pw pw2
else
  echo "  already set (to change it: sudo bash $SRC/install.sh password)"
fi
timeout 5 bash -c "</dev/tcp/$HQ_IP/445" || { echo "FAILED: nothing answers on $HQ_IP port 445"; exit 1; }

echo
echo "done. On your laptop, with Tailscale on: File Explorer -> This PC -> Map network drive"
echo "  Drive: any letter.  Folder: \\\\$HQ_IP\\drive  (or \\\\hq\\drive)"
echo "  tick 'Reconnect at sign-in' and 'Connect using different credentials'; user: aiden, the password above"
echo "  iPhone: Files -> ... -> Connect to Server -> smb://$HQ_IP/drive"
[ -z "${PLACES_FAILED:-}" ] || exit 1
