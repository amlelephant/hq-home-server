#!/usr/bin/env bash
# Step 4: the assistant's chat. Safe to re-run, and re-run it after editing anything in face/.
#   sudo bash /srv/hq/stacks/chat/install.sh
# Reached over Tailscale only: no public ports, no Funnel. Doesn't touch ufw, SSH or netplan.
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
REPO=/srv/hq
SRC=$REPO/stacks/chat
APP=/opt/hq/chat
. "$REPO/setup/site.sh"
hq_site            # HQ_IP and HQ_NAME, from Tailscale
NAME=$HQ_NAME
COMPOSE=(docker compose -f "$APP/compose.yaml")

echo "== checks"
tailscale status --json | python3 -I -c '
import json, sys
sys.exit(sys.argv[1] not in (json.load(sys.stdin).get("CertDomains") or []))' "$NAME" || {
  echo "Tailscale HTTPS is off. Turn it on, then re-run:"
  echo "  https://login.tailscale.com/admin/dns -> HTTPS Certificates -> Enable HTTPS"
  echo "Nothing was changed."
  exit 1
}
if tailscale funnel status --json | grep -q '"AllowFunnel"'; then
  echo "Tailscale Funnel (public internet) is on. Stopping, nothing was changed."; exit 1
fi
[ -f /home/amlelephant/models/gemma-4-26B_q4_0-it.gguf ] || { echo "model file is missing"; exit 1; }
echo "3e24342164b3d94991ba9692fdc0dd08e3fd7362e0aacc396a9a5c54a544c3b7  /home/amlelephant/models/nomic-embed-text-v1.5.Q8_0.gguf" |
  sha256sum -c --quiet - || { echo "the search model file is missing or changed"; exit 1; }
# root must not follow a link out of the repo
# her own words (persona, sample exchanges, first self-description) live only on hq, out of git;
# without them she uses the plain .example versions (face/own.py)
OWN=()
for f in identity.json persona.md persona-short.md portrait-seed.md wheelhouse.txt; do
  [ -e "$REPO/face/$f" ] && OWN+=("$REPO/face/$f")
done
for f in "$REPO"/face/*.py "$REPO"/face/abilities.md "$REPO"/face/*.example.* "${OWN[@]}" "$SRC"/* "$SRC"/whisper/*; do
  [ "$f" = "$SRC/whisper" ] && [ -d "$f" ] && [ ! -L "$f" ] && continue
  if [ -L "$f" ] || [ ! -f "$f" ]; then echo "not a plain file: $f"; exit 1; fi
done
WHISPER=/home/amlelephant/models/faster-whisper-small.en
(cd "$WHISPER" && sha256sum -c --quiet - <<'SUMS') || { echo "the voice memo model is missing or changed"; exit 1; }
666a9605530ac1f61fa8177f3702b4dacec9966749e42610839fcc32661d5fae  config.json
62b2a45b05ee59acb4a5341b33ee35e041395d378d418a18acfe4c9e768ee37a  model.bin
929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df  tokenizer.json
ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf  vocabulary.txt
SUMS

echo "== code (root-owned copies)"
install -d -m 755 /opt/hq "$APP" "$APP/bot"
install -m 644 "$REPO"/face/*.py "$REPO/face/abilities.md" "$REPO"/face/*.example.* "${OWN[@]}" "$SRC/selftest.py" "$APP/bot/"
# the code folder used to be named after her; the bot folder replaces it
[ -f "$APP/$BOT_USER/bot.py" ] && [ "$BOT_USER" != bot ] && rm -rf "${APP:?}/${BOT_USER:?}"
install -m 644 "$SRC/compose.yaml" "$SRC/accounts.py" "$APP/"
hq_render "$SRC/tuwunel.toml" "$APP/tuwunel.toml" 644   # the server's real name goes in here, not in git
hq_env "$APP"                                           # and here, for compose
install -d -m 755 "$APP/whisper"
install -m 644 "$SRC"/whisper/Dockerfile "$SRC"/whisper/listen.py "$APP/whisper/"
install -m 755 "$SRC/hq-chat-snapshot" /usr/local/sbin/hq-chat-snapshot

echo "== private folders"
install -d -m 711 /etc/hq-chat /var/lib/hq-chat "$REPO/private/chat"
install -d -m 700 -o 10001 -g 10001 /etc/hq-chat/matrix /var/lib/hq-chat/matrix "$REPO/private/chat/matrix-backup"
install -d -m 700 -o 10002 -g 10002 "/etc/hq-chat/$BOT_USER" /var/lib/hq-chat/sock "$REPO/private/chat/$BOT_USER"
getent passwd hq-web >/dev/null || { echo "run the web installer first: sudo bash $REPO/stacks/web-chat/install.sh"; exit 1; }
install -d -m 2770 -o 10002 -g hq-web /srv/hq/private/body-in  # weight he texts her, for the fitness page
install -d -m 2750 -o hq-web -g 10002 /srv/hq/private/body-out  # today's food from the fitness page, for her to read
install -d -m 2750 -o 10002 -g hq-web /var/lib/hq-chat/memory  # the Memory page connects through this
# her read-only view of the server, and changes he approves (setup/look/install.sh sets these up fully)
[ -d /var/lib/hq-chat/look ] || install -d -m 2750 -o root -g 10002 /var/lib/hq-chat/look
install -d -m 755 -o root -g root /srv/hq/shared/edits
install -d -m 2770 -o 10002 -g amlelephant /srv/hq/shared/edits/in
install -d -m 2750 -o amlelephant -g 10002 /srv/hq/shared/edits/out
install -d -m 755 -o root -g root /srv/hq/shared/meals
install -d -m 2770 -o 10002 -g amlelephant /srv/hq/shared/meals/in
install -d -m 2750 -o amlelephant -g 10002 /srv/hq/shared/meals/out
# calendar requests: the assistant drops them in "in", the helper (amlelephant) answers in "out", which only the assistant's group can read
install -d -m 755 -o root -g root /srv/hq/shared /srv/hq/shared/calendar
install -d -m 2770 -o 10002 -g amlelephant /srv/hq/shared/calendar/in
install -d -m 2750 -o amlelephant -g 10002 /srv/hq/shared/calendar/out
install -d -m 700 -o 10002 -g 10002 /srv/hq/shared/satisfactory-chat /srv/hq/shared/minecraft-chat  # "turn minecraft on": one word, for the root switch
install -d -m 2750 -o amlelephant -g 10002 /srv/hq/shared/deploy     # install offers from hq-github sync; she reads them
install -d -m 700 -o 10002 -g 10002 /srv/hq/shared/deploy-in         # his yes to an install: one commit id, for root
install -d -m 755 /var/lib/hq-status  # the server status she reads (whether the game servers are on)
install -d -m 2750 -o amlelephant -g 10002 /srv/hq/shared/jobs  # hq-job states, for her to read
secret() {
  [ -s "$1" ] || (umask 077; openssl rand -hex 32 > "$1")
  chown "$2:$2" "$1"
  chmod 400 "$1"
}
secret /etc/hq-chat/matrix/registration 10001
secret "/etc/hq-chat/$BOT_USER/${BOT_USER}_password" 10002

echo "== matrix"
"${COMPOSE[@]}" up -d --force-recreate matrix
for i in $(seq 1 60); do
  curl -fs -m 3 http://127.0.0.1:8008/_matrix/client/versions >/dev/null && break
  [ "$i" -lt 60 ] || { echo "Matrix didn't start:"; "${COMPOSE[@]}" logs --tail 20 matrix; exit 1; }
  sleep 2
done
if [ ! -e /etc/hq-chat/accounts-made ]; then
  python3 -I "$APP/accounts.py" "$BOT_USER" "$BOT_NAME"
  touch /etc/hq-chat/accounts-made
fi

echo "== the assistant (the model takes a minute to load)"
"${COMPOSE[@]}" up -d model
"${COMPOSE[@]}" up -d embed
# the bot service used to be named after her: stop that container first, two copies must never answer at once
if [ "$BOT_USER" != bot ] && ! "${COMPOSE[@]}" config --services | grep -qx "$BOT_USER"; then
  docker ps -aq --filter label=com.docker.compose.project=chat --filter "label=com.docker.compose.service=$BOT_USER" | xargs -r docker rm -f >/dev/null
fi
"${COMPOSE[@]}" up -d --remove-orphans --force-recreate bot
for service in model embed bot; do
  id=$("${COMPOSE[@]}" ps -q "$service")
  for i in $(seq 1 100); do
    [ "$(docker inspect -f '{{.State.Health.Status}}' "$id")" = healthy ] && break
    [ "$i" -lt 100 ] || { echo "$service didn't start"; "${COMPOSE[@]}" logs --tail 20 "$service"; exit 1; }
    sleep 3
  done
  echo "  $service healthy"
done
"${COMPOSE[@]}" exec -T bot python -B /app/selftest.py
if "${COMPOSE[@]}" exec -T bot python -c 'import socket; socket.create_connection(("1.1.1.1", 443), 4)' >/dev/null 2>&1; then
  echo "FAILED: the assistant can reach the internet. Stopping the assistant."; "${COMPOSE[@]}" stop bot; exit 1
fi
echo "  the assistant has no internet"

echo "== voice memos (builds once, a few minutes the first time)"
if "${COMPOSE[@]}" build whisper && "${COMPOSE[@]}" up -d whisper; then
  cat > "$APP/whisper/check.py" <<'PY'
import http.client, io, json, math, socket, struct, wave
buf = io.BytesIO()
with wave.open(buf, "wb") as w:  # one second of a quiet tone: proves the service loads and answers
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
    w.writeframes(b"".join(struct.pack("<h", int(3000 * math.sin(2 * math.pi * 440 * n / 16000))) for n in range(16000)))
class U(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX); self.sock.settimeout(120); self.sock.connect("/sock/whisper.sock")
c = U("x", timeout=120); c.request("POST", "/transcribe", buf.getvalue()); r = c.getresponse(); body = r.read()
assert r.status == 200 and "text" in json.loads(body), (r.status, body[:200])
PY
  ok="" problem=""
  for i in $(seq 1 40); do
    if problem=$("${COMPOSE[@]}" exec -T whisper python -I - < "$APP/whisper/check.py" 2>&1); then ok=1; break; fi
    [ "$("${COMPOSE[@]}" ps -q --status running whisper)" ] || break  # it crashed: no point waiting
    sleep 3
  done
  if [ -n "$ok" ]; then echo "  voice memos work"; else
    echo "  voice memos FAILED (the assistant still works, she'll say she can't listen). Paste this to Claude:"
    echo "$problem" | tail -15
    "${COMPOSE[@]}" ps -a whisper
    "${COMPOSE[@]}" logs --tail 30 whisper
  fi
else
  echo "  voice memos FAILED to build (the assistant still works). Paste the lines above to Claude."
fi

echo "== https on the tailnet"
tailscale serve --bg --https=443 http://127.0.0.1:8008 >/dev/null
if tailscale funnel status --json | grep -q '"AllowFunnel"'; then echo "FAILED: Funnel is on"; exit 1; fi
for i in $(seq 1 24); do
  curl -fs -m 15 "https://$NAME/.well-known/matrix/client" >/dev/null && break
  [ "$i" -lt 24 ] || { echo "https isn't answering"; tailscale serve status; exit 1; }
  sleep 5
done
echo "  https works"

echo "== backups"
install -d -m 755 /etc/systemd/system/hq-backup.service.d
printf '[Service]\nExecStartPre=-/usr/local/sbin/hq-chat-snapshot\n' > /etc/systemd/system/hq-backup.service.d/chat.conf
systemctl daemon-reload
marker=$(mktemp)
trap 'rm -f "$marker"' EXIT
systemctl start hq-backup.service || { echo "backup FAILED. See: sudo tail -15 /var/log/hq-backup.log"; exit 1; }
if [ -n "$(find "$REPO/private/chat/matrix-backup" -newer "$marker" -print -quit)" ]; then
  echo "  backup ok, chat included"
else
  echo "FAILED: Matrix made no new database copy for the backup"; exit 1
fi
curl -fs -m 5 http://127.0.0.1:8008/_matrix/client/versions >/dev/null || {
  echo "FAILED: Matrix isn't answering after the backup"; exit 1
}

echo
echo "== all done. On your iPhone, with Tailscale on:"
echo "  Element X -> sign in manually -> change server -> $NAME"
echo "  user: aiden, password: the one you picked"
echo "  accept the invite from the assistant"
