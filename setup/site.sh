# Where this server is on the tailnet, read from Tailscale itself, so the repo holds no real names.
# Installers source this, then:
#   hq_site                    sets HQ_IP (e.g. 100.x.y.z) and HQ_NAME (e.g. hq.something.ts.net), or stops;
#                              also BOT_NAME and BOT_USER, the assistant's name and Matrix account (face/identity.json)
#   hq_render SRC DEST MODE    copies SRC to DEST (root-owned), filling in @HQ_IP@, @HQ_NAME@, @BOT_NAME@, @BOT_USER@
#   hq_env DIR                 writes DIR/.env, which docker compose reads for ${HQ_IP}, ${HQ_NAME}, ${HQ_NET}, ${BOT_NAME}, ${BOT_USER}

hq_site() {
  HQ_IP=$(tailscale ip -4 2>/dev/null | head -1)
  HQ_NAME=$(tailscale status --json 2>/dev/null | python3 -I -B -c \
    'import json, sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))' 2>/dev/null)
  # strict shapes: these end up in config files and URLs
  [[ "$HQ_IP" =~ ^100\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$ ]] || { echo "can't read hq's Tailscale address (is Tailscale up?). Nothing was changed."; exit 1; }
  [[ "$HQ_NAME" =~ ^[a-z0-9-]+\.[a-z0-9-]+\.ts\.net$ ]] || { echo "can't read hq's Tailscale name. Nothing was changed."; exit 1; }
  # the assistant's name stays on hq (face/identity.json); a fresh clone uses the example
  local who=/srv/hq/face/identity.json
  [ -f "$who" ] && [ ! -L "$who" ] || who=/srv/hq/face/identity.example.json
  BOT_NAME=$(python3 -I -B -c 'import json, sys; print(json.load(open(sys.argv[1]))["name"])' "$who" 2>/dev/null)
  BOT_USER=$(python3 -I -B -c 'import json, sys; d = json.load(open(sys.argv[1])); print(d.get("user") or d["name"].lower())' "$who" 2>/dev/null)
  [[ "$BOT_NAME" =~ ^[A-Za-z][A-Za-z0-9]{0,30}$ ]] || { echo "the name in $who should be one plain word. Nothing was changed."; exit 1; }
  [[ "$BOT_USER" =~ ^[a-z][a-z0-9]{0,30}$ ]] || { echo "the user in $who should be one lowercase word. Nothing was changed."; exit 1; }
  export HQ_IP HQ_NAME BOT_NAME BOT_USER
}

hq_render() {
  local src=$1 dest=$2 mode=$3
  [ -f "$src" ] && [ ! -L "$src" ] || { echo "not a plain file: $src"; exit 1; }
  local tmp
  tmp=$(mktemp "$(dirname "$dest")/.render.XXXXXX")
  sed -e "s/@HQ_IP@/$HQ_IP/g" -e "s/@HQ_NAME@/$HQ_NAME/g" -e "s/@BOT_NAME@/$BOT_NAME/g" -e "s/@BOT_USER@/$BOT_USER/g" "$src" > "$tmp"
  chown root:root "$tmp"; chmod "$mode" "$tmp"
  mv -f "$tmp" "$dest"
}

hq_env() {
  local dir=$1 tmp
  tmp=$(mktemp "$dir/.env.XXXXXX")  # a fresh file, never one someone left there
  printf '# written by the installer (Tailscale, face/identity.json); not in git\nHQ_IP=%s\nHQ_NAME=%s\nHQ_NET=%s\nBOT_NAME=%s\nBOT_USER=%s\n' \
    "$HQ_IP" "$HQ_NAME" "${HQ_NAME#*.}" "$BOT_NAME" "$BOT_USER" > "$tmp"
  chown root:root "$tmp"; chmod 644 "$tmp"
  mv -f "$tmp" "$dir/.env"
}
