#!/usr/bin/env bash
# The admin pass, Canvas due dates, and the task list copy it reads. Safe to re-run.
#   sudo bash /srv/hq/setup/admin/install.sh
# Each run writes a report, then a second run (the only one with calendar write tools) makes exactly the
# changes it lists. Automatic while /srv/hq/data/admin/auto exists; otherwise press Apply on the report.
# Nothing here can send email. Doesn't touch ufw, SSH or Docker.
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
SRC=/srv/hq/setup/admin
for f in hq-canvas hq-admin prompt.md prompt-apply.md prompt-undo.md hq-canvas.service hq-canvas.timer hq-admin.service hq-admin.timer \
         hq-admin-requests.service hq-admin-requests.path; do
  if [ -L "$SRC/$f" ] || [ ! -f "$SRC/$f" ]; then echo "not a plain file: $f"; exit 1; fi
done
[ -s /etc/hq-ut/canvas-feed ] || { echo "the Canvas link isn't saved in /etc/hq-ut/canvas-feed. Nothing was changed."; exit 1; }
[ -s /srv/hq/data/admin/policies.md ] || { echo "/srv/hq/data/admin/policies.md is missing. Nothing was changed."; exit 1; }

echo "== folders"
install -d -o root -g root -m 755 /srv/hq/shared
install -d -o amlelephant -g amlelephant -m 755 /srv/hq/shared/admin

echo "== scripts and timers"
install -o root -g root -m 755 "$SRC/hq-canvas" /usr/local/sbin/hq-canvas
install -o root -g root -m 755 "$SRC/hq-admin" /usr/local/bin/hq-admin
install -o root -g root -m 644 "$SRC"/hq-{canvas,admin}.{service,timer} "$SRC"/hq-admin-requests.{service,path} /etc/systemd/system/
systemctl daemon-reload

echo "== canvas"
systemctl start hq-canvas.service || { echo "FAILED. Last lines:"; journalctl -u hq-canvas -n 5 --no-pager -o cat; exit 1; }
journalctl -u hq-canvas -n 1 --no-pager -o cat
systemctl enable --now hq-canvas.timer hq-admin.timer

echo "== the web pages (re-runs the web installer)"
bash /srv/hq/stacks/web-chat/install.sh >/dev/null
[ -s /srv/hq/shared/tasks/tasks.json ] || { echo "FAILED: the task list copy wasn't written"; exit 1; }
systemctl enable --now hq-admin-requests.path
echo "  ok"

if [ ! -e /srv/hq/shared/admin/.first-run ]; then
  echo "== first admin run, in the background (takes a few minutes)"
  systemctl start --no-block hq-admin.service
  install -o amlelephant -g amlelephant -m 644 /dev/null /srv/hq/shared/admin/.first-run
fi
echo
echo "== all done. Reports: the website's /tasks/admin page (every morning at 7:30, or Run now)."
echo "   Each run makes its own calendar changes. To switch that off: rm /srv/hq/data/admin/auto"
