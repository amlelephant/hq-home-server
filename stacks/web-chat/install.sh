#!/usr/bin/env bash
# the assistant, tasks, admin and fitness on the website: https://<hq's tailnet name>/chat, /tasks, /fitness. Safe to re-run.
#   sudo bash /srv/hq/stacks/web-chat/install.sh
# Adds three paths to Tailscale Serve. Doesn't touch Matrix, Docker, ufw or SSH.
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
SRC=/srv/hq/stacks/web-chat
APP=/opt/hq/web-chat
SOCK=/run/hq-web-chat/web.sock
TASKS_SOCK=/run/hq-web-chat/tasks.sock
FITNESS_SOCK=/run/hq-web-chat/fitness.sock
DATA=/srv/hq/private/web
. /srv/hq/setup/site.sh
hq_site
URL=https://$HQ_NAME

echo "== checks"
funnel() { tailscale funnel status --json | grep -q '"AllowFunnel"'; }
if funnel; then echo "Funnel (public internet) is on. Nothing was changed."; exit 1; fi
for f in server.py tasks.py fitness.py charts.py live.js hq-web-chat.service; do
  if [ -L "$SRC/$f" ] || [ ! -f "$SRC/$f" ]; then echo "not a plain file: $f"; exit 1; fi
done
curl -fs -m 10 -o /dev/null "$URL/_matrix/client/versions" || { echo "Matrix isn't answering. Nothing was changed."; exit 1; }

echo "== page"
install -d -m 755 /etc/sysusers.d
printf 'u hq-web - "hq web pages" / /usr/sbin/nologin\n' > /etc/sysusers.d/hq-web.conf
systemd-sysusers /etc/sysusers.d/hq-web.conf
install -d -o root -g root -m 755 "$APP"
install -o root -g root -m 644 "$SRC/server.py" "$SRC/tasks.py" "$SRC/fitness.py" "$SRC/charts.py" "$SRC/live.js" "$APP/"
install -d -o hq-web -g hq-web -m 700 "$DATA"
install -d -o root -g root -m 755 /srv/hq/shared
install -d -o hq-web -g hq-web -m 755 /srv/hq/shared/tasks
install -d -o amlelephant -g amlelephant -m 755 /srv/hq/shared/admin
# the page leaves "run" and "apply" requests here, the admin runner (group amlelephant) takes them
install -d -o hq-web -g amlelephant -m 2770 /srv/hq/shared/requests
# workout photos: the assistant (uid 10002) drops them in "in", the reader (amlelephant) takes them and writes "out"
install -d -o hq-web -g hq-web -m 755 /srv/hq/shared/fitness
install -d -o root -g root -m 755 /srv/hq/shared/workouts
install -d -o 10002 -g amlelephant -m 2770 /srv/hq/shared/workouts/in
install -d -o amlelephant -g amlelephant -m 755 /srv/hq/shared/workouts/out
# tasks the assistant adds: she (uid 10002) drops them here, the page (group hq-web) adds and removes them
install -d -o 10002 -g hq-web -m 2770 /srv/hq/shared/tasks-in
install -d -o 10002 -g hq-web -m 2770 /srv/hq/private/body-in  # weight the assistant was texted; private, never in a Claude worker
install -d -o hq-web -g 10002 -m 2750 /srv/hq/private/body-out  # today's food, for the assistant to read; private too
if [ ! -e "$DATA/tasks.db" ] && [ -f /srv/hq/inbox/task-queue.md ] && [ ! -L /srv/hq/inbox/task-queue.md ]; then
  install -o hq-web -g hq-web -m 600 /srv/hq/inbox/task-queue.md "$DATA/import.md"
  echo "  importing your old Task Queue"
fi
hq_render "$SRC/hq-web-chat.service" /etc/systemd/system/hq-web-chat.service 644   # fills in hq's name
systemctl daemon-reload
systemctl enable --quiet hq-web-chat.service
systemctl restart hq-web-chat.service
for i in $(seq 1 20); do
  curl -fs -m 3 -o /dev/null --unix-socket "$SOCK" http://localhost/ &&
    curl -fs -m 3 -o /dev/null --unix-socket "$TASKS_SOCK" http://localhost/ &&
    curl -fs -m 3 -o /dev/null --unix-socket "$FITNESS_SOCK" http://localhost/ && break
  [ "$i" -lt 20 ] || { echo "the page didn't start:"; journalctl -u hq-web-chat -n 15 --no-pager; exit 1; }
  sleep 1
done
echo "  running"

echo "== https on the tailnet"
undo() {
  for p in /chat /tasks /fitness; do tailscale serve --https=443 --set-path=$p off >/dev/null 2>&1 || true; done
  echo "FAILED: $1. /chat, /tasks and /fitness were taken back down."; exit 1
}
tailscale serve --bg --https=443 --set-path=/chat "unix:$SOCK" >/dev/null || undo "tailscale serve refused"
tailscale serve --bg --https=443 --set-path=/tasks "unix:$TASKS_SOCK" >/dev/null || undo "tailscale serve refused /tasks"
tailscale serve --bg --https=443 --set-path=/fitness "unix:$FITNESS_SOCK" >/dev/null || undo "tailscale serve refused /fitness"
sleep 1
html=$(curl -fs -m 15 "$URL/chat") || undo "the page doesn't answer"
case $html in *'action="/chat/login"'*) ;; *) undo "wrong page at /chat" ;; esac
code=$(curl -s -m 15 -o /dev/null -w '%{http_code}' "$URL/chat/log" || true)
[ "$code" = 401 ] || undo "messages didn't ask for a login (got $code)"
html=$(curl -fs -m 15 "$URL/tasks") || undo "the tasks page doesn't answer"
case $html in *'action="/tasks/login"'*) ;; *) undo "wrong page at /tasks" ;; esac
code=$(curl -s -m 15 -o /dev/null -w '%{http_code}' -X POST -d 'text=x' "$URL/tasks/add" || true)
[ "$code" = 403 ] || undo "adding a task didn't need this page (got $code)"
html=$(curl -fs -m 15 "$URL/fitness") || undo "the fitness page doesn't answer"
case $html in *'action="/fitness/login"'*) ;; *) undo "wrong page at /fitness" ;; esac
code=$(curl -s -m 15 -o /dev/null -w '%{http_code}' -X POST -d 'weight=1' "$URL/fitness/weight" || true)
[ "$code" = 403 ] || undo "logging weight didn't need this page (got $code)"
curl -fs -m 15 -o /dev/null "$URL/_matrix/client/versions" || undo "Matrix stopped answering"
if funnel; then undo "Funnel is on"; fi
echo "  /chat, /tasks and /fitness work and ask for a login, Matrix still works, tailnet only"

echo
echo "== all done: $URL/chat, $URL/tasks and $URL/fitness"
