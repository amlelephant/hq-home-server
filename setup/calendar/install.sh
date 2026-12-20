#!/usr/bin/env bash
# Calendar requests texted to the assistant, done right away by Claude on hq with calendar tools only. Safe to re-run.
#   sudo bash /srv/hq/setup/calendar/install.sh
# Only the request itself goes to Claude, never the rest of the chat (Aiden's call, 2026-11-22).
# Doesn't touch ufw, SSH or Docker beyond re-running the assistant's installer.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
SRC=/srv/hq/setup/calendar
for f in hq-calendar hq-calendar.path hq-calendar.service prompt.md; do
  if [ -L "$SRC/$f" ] || [ ! -f "$SRC/$f" ]; then echo "not a plain file: $f"; exit 1; fi
done
[ -f /srv/hq/data/admin/policies.md ] || { echo "missing /srv/hq/data/admin/policies.md (his calendar rules)"; exit 1; }

echo "== calendar helper"
install -d -m 755 -o root -g root /srv/hq/shared /srv/hq/shared/calendar
install -d -m 2770 -o 10002 -g amlelephant /srv/hq/shared/calendar/in
install -d -m 2750 -o amlelephant -g 10002 /srv/hq/shared/calendar/out
install -o root -g root -m 755 "$SRC/hq-calendar" /usr/local/bin/hq-calendar
install -o root -g root -m 644 "$SRC/hq-calendar.path" "$SRC/hq-calendar.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now hq-calendar.path
echo "  ok"

echo "== the assistant (re-runs her installer so she can hand requests over; takes a few minutes)"
bash /srv/hq/stacks/chat/install.sh | tail -4

echo
echo "== all done. Text the assistant something like: add gym tomorrow at 6pm"
