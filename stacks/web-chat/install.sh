#!/usr/bin/env bash
# the assistant, tasks, admin, fitness, audiobooks, photos and media on the website: https://<hq's tailnet name>/chat, /tasks,
# /fitness, /audiobooks, /photos, /watch. Safe to re-run. The first time, it asks for keys to Audiobookshelf and Immich and a login
# for Jellyfin, all on vault (Enter skips one).
#   sudo bash /srv/hq/stacks/web-chat/install.sh
# Adds six paths to Tailscale Serve. Doesn't touch Matrix, Docker, ufw or SSH.
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
SRC=/srv/hq/stacks/web-chat
APP=/opt/hq/web-chat
SOCK=/run/hq-web-chat/web.sock
TASKS_SOCK=/run/hq-web-chat/tasks.sock
FITNESS_SOCK=/run/hq-web-chat/fitness.sock
BOOKS_SOCK=/run/hq-web-chat/books.sock
PHOTOS_SOCK=/run/hq-web-chat/photos.sock
WATCH_SOCK=/run/hq-web-chat/watch.sock
DATA=/srv/hq/private/web
. /srv/hq/setup/site.sh
hq_site
URL=https://$HQ_NAME

echo "== checks"
funnel() { tailscale funnel status --json | grep -q '"AllowFunnel"'; }
if funnel; then echo "Funnel (public internet) is on. Nothing was changed."; exit 1; fi
for f in server.py tasks.py fitness.py books.py photos.py watch.py vault.py charts.py live.js books.js photos.js watch.js hq-web-chat.service; do
  if [ -L "$SRC/$f" ] || [ ! -f "$SRC/$f" ]; then echo "not a plain file: $f"; exit 1; fi
done
curl -fs -m 10 -o /dev/null "$URL/_matrix/client/versions" || { echo "Matrix isn't answering. Nothing was changed."; exit 1; }

DROP=/etc/systemd/system/hq-web-chat.service.d
VAULT=https://vault.${HQ_NAME#*.}
VAULT_IP=$(tailscale ip -4 vault 2>/dev/null | head -1 || true)
[[ "$VAULT_IP" =~ ^100\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$ ]] || VAULT_IP=
# These two print the status of asking a service on vault about the key in file $1. The key goes in through a pipe, so it never
# shows in the process list
audiobooks_works() { printf 'Authorization: Bearer %s\n' "$(cat "$1")" | curl -s -m 15 -o /dev/null -w '%{http_code}' -H @- "$VAULT:8444/api/me" || true; }
# "too strong" for a key that can do more than look and download, "too weak" for one that lacks something the page needs
photos_works() {
  local got code
  got=$(printf 'x-api-key: %s\n' "$(cat "$1")" | curl -s -m 15 -w '\n%{http_code}' -H @- "$VAULT:8443/api/api-keys/me") || true
  code=${got##*$'\n'}
  if [ "$code" != 200 ]; then echo "$code"; return; fi
  printf '%s' "${got%$'\n'*}" | python3 -I -c '
import json, sys
need = {"asset.read", "asset.view", "asset.download", "album.read", "memory.read", "person.read"}
have = set(json.load(sys.stdin)["permissions"])
print("too strong" if have - need else "too weak" if need - have else 200)' || echo "an odd answer"
}
# "too strong" for an administrator, or an account that may delete movies
watch_works() {
  local got code
  got=$(printf 'Authorization: MediaBrowser Token="%s"\nAccept: application/json;profile="PascalCase"\n' "$(cat "$1")" |
    curl -s -m 15 -w '\n%{http_code}' -H @- "$VAULT/Users/Me") || true
  code=${got##*$'\n'}
  if [ "$code" != 200 ]; then echo "$code"; return; fi
  printf '%s' "${got%$'\n'*}" | python3 -I -c '
import json, sys
may = json.load(sys.stdin)["Policy"]
print("too strong" if may["IsAdministrator"] or may["EnableContentDeletion"] or may["EnableContentDeletionFromFolders"] else 200)' || echo "an odd answer"
}
# Jellyfin's own keys can do everything, so this signs in as an ordinary account instead and keeps the login it gets back.
# Prints the login. The password isn't kept, and goes through pipes so it never shows in the process list
watch_login() {
  local name password
  read -rp "  Its name, or press Enter to skip: " name
  [ -n "$name" ] || return 0
  read -rsp "  Its password (it won't show): " password; echo >&2
  printf '%s\0%s' "$name" "$password" | python3 -I -c '
import json, sys
name, password = sys.stdin.read().split("\0", 1)
print(json.dumps({"Username": name, "Pw": password}))' |
    curl -s -m 20 -H 'Content-Type: application/json' -H 'Accept: application/json;profile="PascalCase"' --data-binary @- \
      -H 'Authorization: MediaBrowser Client="hq website", Device="hq", DeviceId="hq-website", Version="1"' "$VAULT/Users/AuthenticateByName" |
    python3 -I -c '
import json, sys
try:
    print(json.load(sys.stdin)["AccessToken"])
except (ValueError, KeyError, TypeError):
    print("refused")' || true  # no answer at all also ends up as refused
}
# key_step <page> <service> <how to make a key>: asks for the key once, checks it, and lets the page reach vault with it
key_step() {
  local page=$1 service=$2 how=$3 file=/etc/hq/$1-key key code
  echo "== $page"
  if [ ! -s "$file" ] && [ -n "$VAULT_IP" ] && [ -t 0 ]; then
    echo "  $how"
    if [ "$page" = watch ]; then
      key=$(watch_login)
      [ "$key" != refused ] || { echo "Jellyfin didn't accept that name and password. Nothing was changed."; exit 1; }
    else
      read -rsp "  Paste it here (it won't show), or press Enter to skip: " key; echo
    fi
    if [ -n "$key" ]; then
      [[ "$key" =~ ^[A-Za-z0-9._-]{20,2048}$ ]] || { echo "that doesn't look like a key. Nothing was changed."; exit 1; }
      install -d -o root -g root -m 755 /etc/hq
      (umask 077; printf '%s' "$key" > "$file.new")
      code=$("${page}_works" "$file.new")
      [ "$code" = 200 ] || { rm -f "$file.new"; echo "That one won't do for $service ($code). Nothing was changed."; exit 1; }
      mv -f "$file.new" "$file"
    fi
    unset key
  fi
  # the pages may reach this machine only, plus vault once there's a key for it
  if [ -s "$file" ] && [ -n "$VAULT_IP" ]; then
    code=$("${page}_works" "$file")
    if [ "$code" = "too strong" ]; then
      rm -f "$DROP/$page.conf"
      echo "  the saved key can change things, so it isn't used. To enter another: sudo rm $file, then run this again"
      return
    fi
    install -d -m 755 "$DROP"
    printf '[Service]\nIPAddressAllow=%s\nLoadCredential=%s-key:%s\n' "$VAULT_IP" "$page" "$file" > "$DROP/$page.conf"
    case $code in 200) echo "  ok" ;; 401 | 403 | "too weak") echo "  $service refuses the saved key ($code). To enter a new one: sudo rm $file, then run this again" ;;
      *) echo "  $service isn't answering right now (got $code). The page will work once it does" ;; esac
  else
    rm -f "$DROP/$page.conf"
    echo "  not set up, so the page says so. Run this again in a terminal to enter the key"
  fi
}
key_step audiobooks Audiobookshelf "Make a key in Audiobookshelf ($VAULT:8444): Settings, API Keys, Add. Pick your own user, and no expiry."
key_step photos Immich "Make a key in Immich ($VAULT:8443): your picture, Account Settings, API Keys, New API Key. Tick only these six:
  asset.read, asset.view, asset.download, album.read, memory.read, person.read"
key_step watch Jellyfin "The Media page needs an ordinary Jellyfin account, not the administrator. To make one, open $VAULT
  and go to Dashboard, Users, +. Give it a password and both libraries, and leave deleting off."

echo "== page"
install -d -m 755 /etc/sysusers.d
printf 'u hq-web - "hq web pages" / /usr/sbin/nologin\n' > /etc/sysusers.d/hq-web.conf
systemd-sysusers /etc/sysusers.d/hq-web.conf
install -d -o root -g root -m 755 "$APP"
install -o root -g root -m 644 "$SRC/server.py" "$SRC/tasks.py" "$SRC/fitness.py" "$SRC/books.py" "$SRC/photos.py" "$SRC/watch.py" "$SRC/vault.py" \
  "$SRC/charts.py" "$SRC/live.js" "$SRC/books.js" "$SRC/photos.js" "$SRC/watch.js" "$APP/"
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
    curl -fs -m 3 -o /dev/null --unix-socket "$BOOKS_SOCK" http://localhost/ &&
    curl -fs -m 3 -o /dev/null --unix-socket "$PHOTOS_SOCK" http://localhost/ &&
    curl -fs -m 3 -o /dev/null --unix-socket "$WATCH_SOCK" http://localhost/ && break
  [ "$i" -lt 20 ] || { echo "the page didn't start:"; journalctl -u hq-web-chat -n 15 --no-pager; exit 1; }
  sleep 1
done
echo "  running"

echo "== https on the tailnet"
undo() {
  for p in /chat /tasks /fitness /audiobooks /photos /watch; do tailscale serve --https=443 --set-path=$p off >/dev/null 2>&1 || true; done
  echo "FAILED: $1. /chat, /tasks, /fitness, /audiobooks, /photos and /watch were taken back down."; exit 1
}
tailscale serve --bg --https=443 --set-path=/chat "unix:$SOCK" >/dev/null || undo "tailscale serve refused"
tailscale serve --bg --https=443 --set-path=/tasks "unix:$TASKS_SOCK" >/dev/null || undo "tailscale serve refused /tasks"
tailscale serve --bg --https=443 --set-path=/fitness "unix:$FITNESS_SOCK" >/dev/null || undo "tailscale serve refused /fitness"
tailscale serve --bg --https=443 --set-path=/audiobooks "unix:$BOOKS_SOCK" >/dev/null || undo "tailscale serve refused /audiobooks"
tailscale serve --bg --https=443 --set-path=/photos "unix:$PHOTOS_SOCK" >/dev/null || undo "tailscale serve refused /photos"
tailscale serve --bg --https=443 --set-path=/watch "unix:$WATCH_SOCK" >/dev/null || undo "tailscale serve refused /watch"
sleep 1
for f in audiobooks/books.js photos/photos.js watch/watch.js; do
  curl -fs -m 15 "$URL/$f" | cmp -s - "$SRC/${f#*/}" || undo "the script $f doesn't load"
done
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
html=$(curl -fs -m 15 "$URL/photos") || undo "the photos page doesn't answer"
case $html in *'action="/photos/login"'*) ;; *) undo "wrong page at /photos" ;; esac
code=$(curl -s -m 15 -o /dev/null -w '%{http_code}' "$URL/photos/small/00000000-0000-0000-0000-000000000000" || true)
[ "$code" = 401 ] || undo "a photo didn't ask for a login (got $code)"
html=$(curl -fs -m 15 "$URL/watch") || undo "the media page doesn't answer"
case $html in *'action="/watch/login"'*) ;; *) undo "wrong page at /watch" ;; esac
code=$(curl -s -m 15 -o /dev/null -w '%{http_code}' "$URL/watch/video/00000000000000000000000000000000" || true)
[ "$code" = 401 ] || undo "a movie didn't ask for a login (got $code)"
curl -fs -m 15 -o /dev/null "$URL/_matrix/client/versions" || undo "Matrix stopped answering"
if funnel; then undo "Funnel is on"; fi
echo "  /chat, /tasks, /fitness, /audiobooks, /photos and /watch work and ask for a login, Matrix still works, tailnet only"

echo
echo "== all done: $URL/chat, $URL/tasks, $URL/fitness, $URL/audiobooks, $URL/photos and $URL/watch"
