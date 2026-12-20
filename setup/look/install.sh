#!/usr/bin/env bash
# the assistant can look around the server (read-only, secrets hidden) and propose file changes that apply only after
# Aiden replies yes. Everything stays on hq: her own model does the looking. Safe to re-run.
#   sudo bash /srv/hq/setup/look/install.sh
# Doesn't touch ufw, SSH, Tailscale or Docker beyond re-running the assistant's installer.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
SRC=/srv/hq/setup/look
for f in hq-look hq-edit hq-look.service hq-edit.path hq-edit.service; do
  if [ -L "$SRC/$f" ] || [ ! -f "$SRC/$f" ]; then echo "not a plain file: $f"; exit 1; fi
done

echo "== reader (read-only, its own user)"
id hq-look >/dev/null 2>&1 || useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin hq-look
install -d -m 755 -o root -g root /var/lib/hq-chat
install -d -m 2750 -o hq-look -g 10002 /var/lib/hq-chat/look
install -o root -g root -m 755 "$SRC/hq-look" "$SRC/hq-edit" /usr/local/bin/
install -o root -g root -m 644 "$SRC/hq-look.service" "$SRC/hq-edit.path" "$SRC/hq-edit.service" /etc/systemd/system/

echo "== changes he approves (applied as amlelephant, never root)"
install -d -m 755 -o root -g root /srv/hq/shared /srv/hq/shared/edits
install -d -m 2770 -o 10002 -g amlelephant /srv/hq/shared/edits/in
install -d -m 2750 -o amlelephant -g 10002 /srv/hq/shared/edits/out
systemctl daemon-reload
systemctl enable --now hq-look.service hq-edit.path
systemctl restart hq-look.service
sleep 1
[ -S /var/lib/hq-chat/look/look.sock ] || { echo "the reader didn't start: journalctl -u hq-look"; exit 1; }
echo "  ok"

echo "== the assistant (re-runs her installer so she can see; takes a few minutes)"
bash /srv/hq/stacks/chat/install.sh | tail -4

echo
echo "== all done. Ask the assistant something like: how does the calendar helper work?"
