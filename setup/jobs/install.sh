#!/usr/bin/env bash
# hq-job: long project jobs, one at a time, with the assistant texting when they finish. Safe to re-run.
#   sudo bash /srv/hq/setup/jobs/install.sh
# Doesn't touch ufw, SSH or the network. Re-run the chat installer after it, so the assistant can see the jobs.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
SRC=/srv/hq/setup/jobs
for f in hq-job hq-gpu-switch hq-gpu-switch.path hq-gpu-switch.service hq-gpu-guard.service hq-gpu-guard.timer; do
  if [ -L "$SRC/$f" ] || [ ! -f "$SRC/$f" ]; then echo "not a plain file: $SRC/$f"; exit 1; fi
done

echo "== folders"
install -d -m 755 /srv/hq/shared /var/lib/hq-status
install -d -m 2750 -o amlelephant -g 10002 /srv/hq/shared/jobs   # job states; the assistant's group reads them
install -d -m 700 -o amlelephant -g amlelephant /srv/hq/shared/gpu  # "pause" / "resume", from hq-job only
[ -f /var/lib/hq-status/gpu.json ] || { printf '{"paused": false, "at": 0}' > /var/lib/hq-status/gpu.json; chmod 644 /var/lib/hq-status/gpu.json; }

echo "== commands and watchers"
install -m 755 -o root -g root "$SRC/hq-job" /usr/local/bin/hq-job
install -m 755 -o root -g root "$SRC/hq-gpu-switch" /usr/local/sbin/hq-gpu-switch
install -m 644 -o root -g root "$SRC"/hq-gpu-switch.{path,service} "$SRC"/hq-gpu-guard.{service,timer} /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now hq-gpu-switch.path hq-gpu-guard.timer
echo "done. Try: hq-job run --name test -- sleep 5   then   hq-job list"
