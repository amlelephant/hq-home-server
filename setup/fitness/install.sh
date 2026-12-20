#!/usr/bin/env bash
# Fitness: pages at /fitness on the website, the one-time spreadsheet import, and workout photos
# sent to the assistant, read by Claude on hq. Safe to re-run: the import only happens while the store is empty.
#   sudo bash /srv/hq/setup/fitness/install.sh
# Weight, measurements and food stay on hq. Only workout photos go to Claude (Aiden's call, 2026-11-22).
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
SRC=/srv/hq/setup/fitness
for f in hq-workout hq-workout.path hq-workout.service prompt-workout.md import.py; do
  if [ -L "$SRC/$f" ] || [ ! -f "$SRC/$f" ]; then echo "not a plain file: $f"; exit 1; fi
done

echo "== web pages (re-runs the web installer)"
bash /srv/hq/stacks/web-chat/install.sh | tail -1

echo "== spreadsheet"
if ls /srv/hq/private/fitness/*.xlsx >/dev/null 2>&1; then
  python3 -I "$SRC/import.py" || echo "  (skipped)"
else
  echo "  no spreadsheet in /srv/hq/private/fitness, skipped"
fi

echo "== workout photo reader"
install -o root -g root -m 755 "$SRC/hq-workout" /usr/local/bin/hq-workout
install -o root -g root -m 644 "$SRC/hq-workout.path" "$SRC/hq-workout.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now hq-workout.path
echo "  ok"

echo "== the assistant (re-runs the chat installer so she can hand photos over; takes a few minutes)"
bash /srv/hq/stacks/chat/install.sh | tail -3

echo
echo "== all done. Send the assistant a photo of your log with the caption 'workout'."
echo "   It shows on the website at /fitness/dashboard"
