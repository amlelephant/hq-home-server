#!/usr/bin/env bash
# hq on GitHub: sync, issues fixed by Claude Code in a sandbox, and one-tap installs through the assistant. Safe to re-run.
#   sudo bash /srv/hq/setup/github/install.sh
# Needs: the repo on GitHub with /srv/hq pushed to it, and gh logged in as amlelephant.
# Doesn't touch ufw, SSH or Tailscale. The sandbox has no access to hq beyond one throwaway copy of the repo.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
SRC=/srv/hq/setup/github
for f in hq-github hq-git-sync.service hq-git-sync.timer hq-issues.service hq-issues.timer hq-deploy.path hq-deploy.service \
         worker/Dockerfile; do
  if [ -L "$SRC/$f" ] || [ ! -f "$SRC/$f" ]; then echo "not a plain file: $SRC/$f"; exit 1; fi
done
as_me() { runuser -u amlelephant -- env HOME=/home/amlelephant "$@"; }

echo "== checks"
as_me git -C /srv/hq remote get-url origin | grep -q "github.com[:/]amlelephant/hq-home-server" \
  || { echo "/srv/hq has no GitHub remote yet (see the steps Claude gave you). Nothing was changed."; exit 1; }
as_me gh auth status >/dev/null 2>&1 || { echo "gh isn't logged in (gh auth login, as yourself). Nothing was changed."; exit 1; }

echo "== folders"
install -d -m 700 -o amlelephant -g amlelephant /srv/hq-work                # throwaway copies, one per issue
install -d -m 2750 -o amlelephant -g 10002 /srv/hq/shared/deploy            # install offers, for the assistant to read
install -d -m 700 -o 10002 -g 10002 /srv/hq/shared/deploy-in                # his yes, from the assistant: one commit id
install -d -m 755 /var/lib/hq-status
install -d -m 700 /var/lib/hq-github /etc/hq-github
touch /var/log/hq-deploy.log && chmod 600 /var/log/hq-deploy.log
# where installs start counting from: what's on hq now is taken as installed
[ -s /var/lib/hq-github/deployed ] || as_me git -C /srv/hq rev-parse HEAD > /var/lib/hq-github/deployed

echo "== Claude Code login for the sandbox (root-only)"
if [ ! -s /etc/hq-github/claude-token ]; then
  echo "  In another terminal, as yourself (not sudo), run:  claude setup-token"
  echo "  It opens a browser to log in and prints a long token. Paste it here (it won't show):"
  read -r -s token
  [[ "$token" =~ ^[A-Za-z0-9_-]{20,}$ ]] || { echo "  that doesn't look like a token. Nothing was saved."; exit 1; }
  (umask 077; printf '%s\n' "$token" > /etc/hq-github/claude-token)
  unset token
  echo "  saved to /etc/hq-github/claude-token"
fi

echo "== the sandbox image"
docker build -q -t hq-claude-worker:1 "$SRC/worker" >/dev/null
CLAUDE=$(readlink -f /home/amlelephant/.local/bin/claude)
docker run --rm --user 1000:1000 --read-only --tmpfs /home/worker:uid=1000,gid=1000 -e HOME=/home/worker \
  --cap-drop ALL --security-opt no-new-privileges -v "$CLAUDE:/usr/local/bin/claude:ro" hq-claude-worker:1 \
  claude --version >/dev/null && echo "  Claude Code runs in the sandbox" || { echo "  FAILED: Claude Code won't start in the sandbox"; exit 1; }

echo "== the script and its timers"
install -m 755 -o root -g root "$SRC/hq-github" /usr/local/sbin/hq-github
install -m 644 -o root -g root "$SRC"/hq-git-sync.{service,timer} "$SRC"/hq-issues.{service,timer} "$SRC"/hq-deploy.{path,service} \
  /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now hq-git-sync.timer hq-issues.timer hq-deploy.path
systemctl start hq-git-sync.service && echo "  sync ok" || echo "  sync FAILED: journalctl -u hq-git-sync -n 20"

echo "done. Open an issue on https://github.com/amlelephant/hq-home-server/issues and watch it:"
echo "  sudo journalctl -fu hq-issues"
