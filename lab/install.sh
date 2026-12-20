#!/usr/bin/env bash
# Project lab: folders for code and data, the `lab` command, GitHub's `gh` tool, and Syncthing. Safe to re-run.
#   sudo bash /srv/hq/lab/install.sh
# Doesn't touch ufw, SSH, Tailscale or the website.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }

echo "== folders (yours, on the main disk: backups to the second disk are then a real second copy)"
install -d -m 755 -o amlelephant -g amlelephant /srv/projects /srv/data

echo "== the lab command (a link to ~/lab/lab, so fixing it there fixes it everywhere)"
ln -sfn /srv/hq/lab/lab /usr/local/bin/lab

echo "== gh, GitHub's own command line tool (from Ubuntu)"
command -v gh >/dev/null || apt-get install -y gh

echo "== python3-venv (so each project can have its own Python environment, made by lab env)"
python3 -c "import ensurepip" 2>/dev/null || apt-get install -y python3-venv

echo "== Syncthing (from Ubuntu), running as you, set to tailnet only"
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l
command -v syncthing >/dev/null || apt-get install -y syncthing
systemctl enable --now syncthing@amlelephant
out=""
for i in $(seq 1 30); do  # its first start writes its config and key, then lab sets it up
  if out=$(sudo -u amlelephant -H /srv/hq/lab/lab sync 2>&1); then break; fi
  sleep 2
done
echo "$out"

echo "done. Then: lab ls, lab status, and the laptop steps in ~/lab/README.md"
