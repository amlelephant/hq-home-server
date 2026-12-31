#!/usr/bin/env bash
# the assistant, tasks, admin, fitness and audiobooks on the website: https://<hq's tailnet name>/chat, /tasks, /fitness,
# /audiobooks. Safe to re-run. The first time, it asks for a key to Audiobookshelf on vault (Enter skips it).
#   sudo bash /srv/hq/stacks/web-chat/install.sh
# Adds four paths to Tailscale Serve. Doesn't touch Matrix, Docker, ufw or SSH.
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
SRC=/srv/hq/stacks/web-chat
APP=/opt/hq/web-chat
SOCK=/run/hq-web-chat/web.sock
TASKS_SOCK=/run/hq-web-chat/tasks.sock
FITNESS_SOCK=/run/hq-web-chat/fitness.sock
BOOKS_SOCK=/run/hq-web-chat/books.sock
BOOKS_KEY=/etc/hq/audiobooks-key
DATA=/srv/hq/private/web
. /srv/hq/setup/site.sh
hq_site
URL=https://$HQ_NAME

echo "== checks"
funnel() { tailscale funnel status --json | grep -q '"AllowFunnel"'; }
if funnel; then echo "Funnel (public internet) is on. Nothing was changed."; exit 1; fi
for f in server.py tasks.py fitness.py books.py charts.py live.js books.js hq-web-chat.service; do
  if [ -L "$SRC/$f" ] || [ ! -f "$SRC/$f" ]; then echo "not a plain file: $f"; exit 1; fi
done
curl -fs -m 10 -o /dev/null "$URL/_matrix/client/versions" || { echo "Matrix isn't answering. Nothing was changed."; exit 1; }

echo "== audiobooks"
SHELF=https://vault.${HQ_NAME#*.}:8444
VAULT_IP=$(tailscale ip -4 vault 2>/dev/null | head -1 || true)
[[ "$VAULT_IP" =~ ^100\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$ ]] || VAULT_IP=
# asks Audiobookshelf who the key in file $1 belongs to. The key goes in through a pipe, so it never shows in the process list
key_works() { printf 'Authorization: Bearer %s\n' "$(cat "$1")" | curl -s -m 15 -o /dev/null -w '%{http_code}' -H @- "$SHELF/api/me" || true; }
if [ ! -s "$BOOKS_KEY" ] && [ -n "$VAULT_IP" ] && [ -t 0 ]; then
  echo "  Make a key in Audiobookshelf ($SHELF): Settings, API Keys, Add. Pick your own user, and no expiry."
  read -rsp "  Paste it here (it won't show), or press Enter to skip: " key; echo
  if [ -n "$key" ]; then
    [[ "$key" =~ ^[A-Za-z0-9._-]{20,2048}$ ]] || { echo "that doesn't look like a key. Nothing was changed."; exit 1; }
    install -d -o root -g root -m 755 /etc/hq
    (umask 077; printf '%s' "$key" > "$BOOKS_KEY.new")
    code=$(key_works "$BOOKS_KEY.new")
    [ "$code" = 200 ] || { rm -f "$BOOKS_KEY.new"; echo "Audiobookshelf didn't accept that key (got $code). Nothing was changed."; exit 1; }
    mv -f "$BOOKS_KEY.new" "$BOOKS_KEY"
  fi
  unset key
fi
# the page may reach this machine only, plus vault once there's a key for it
DROP=/etc/systemd/system/hq-web-chat.service.d
if [ -s "$BOOKS_KEY" ] && [ -n "$VAULT_IP" ]; then
  install -d -m 755 "$DROP"
  printf '[Service]\nIPAddressAllow=%s\nLoadCredential=audiobooks-key:%s\n' "$VAULT_IP" "$BOOKS_KEY" > "$DROP/audiobooks.conf"
  code=$(key_works "$BOOKS_KEY")
  case $code in 200) echo "  ok" ;; 401 | 403) echo "  Audiobookshelf refuses the saved key. To enter a new one: sudo rm $BOOKS_KEY, then run this again" ;;
    *) echo "  Audiobookshelf isn't answering right now (got $code). The page will work once it does" ;; esac
else
  rm -f "$DROP/audiobooks.conf"
  echo "  not set up, so the page says so. Run this again in a terminal to enter the key"
fi

echo "== page"
install -d -m 755 /etc/sysusers.d
printf 'u hq-web - "hq web pages" / /usr/sbin/nologin\n' > /etc/sysusers.d/hq-web.conf
systemd-sysusers /etc/sysusers.d/hq-web.conf
install -d -o root -g root -m 755 "$APP"
install -o root -g root -m 644 "$SRC/server.py" "$SRC/tasks.py" "$SRC/fitness.py" "$SRC/books.py" "$SRC/charts.py" "$SRC/live.js" "$SRC/books.js" "$APP/"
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
    curl -fs -m 3 -o /dev/null --unix-socket "$FITNESS_SOCK" http://localhost/ &&
    curl -fs -m 3 -o /dev/null --unix-socket "$BOOKS_SOCK" http://localhost/ && break
  [ "$i" -lt 20 ] || { echo "the page didn't start:"; journalctl -u hq-web-chat -n 15 --no-pager; exit 1; }
  sleep 1
done
echo "  running"

echo "== https on the tailnet"
undo() {
  for p in /chat /tasks /fitness /audiobooks; do tailscale serve --https=443 --set-path=$p off >/dev/null 2>&1 || true; done
  echo "FAILED: $1. /chat, /tasks, /fitness and /audiobooks were taken back down."; exit 1
}
tailscale serve --bg --https=443 --set-path=/chat "unix:$SOCK" >/dev/null || undo "tailscale serve refused"
tailscale serve --bg --https=443 --set-path=/tasks "unix:$TASKS_SOCK" >/dev/null || undo "tailscale serve refused /tasks"
tailscale serve --bg --https=443 --set-path=/fitness "unix:$FITNESS_SOCK" >/dev/null || undo "tailscale serve refused /fitness"
tailscale serve --bg --https=443 --set-path=/audiobooks "unix:$BOOKS_SOCK" >/dev/null || undo "tailscale serve refused /audiobooks"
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
html=$(curl -fs -m 15 "$URL/audiobooks") || undo "the audiobooks page doesn't answer"
case $html in *'action="/audiobooks/login"'*) ;; *) undo "wrong page at /audiobooks" ;; esac
code=$(curl -s -m 15 -o /dev/null -w '%{http_code}' "$URL/audiobooks/state/00000000-0000-0000-0000-000000000000" || true)
[ "$code" = 401 ] || undo "the audiobook player didn't ask for a login (got $code)"
curl -fs -m 15 -o /dev/null "$URL/_matrix/client/versions" || undo "Matrix stopped answering"
if funnel; then undo "Funnel is on"; fi
echo "  /chat, /tasks, /fitness and /audiobooks work and ask for a login, Matrix still works, tailnet only"

echo
echo "== all done: $URL/chat, $URL/tasks, $URL/fitness and $URL/audiobooks"
