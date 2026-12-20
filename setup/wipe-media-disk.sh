#!/usr/bin/env bash
# hq Phase 1 step 5: erase the old Windows HDD and mount it at /srv/media.
# One-shot: refuses to run once the Windows partition is gone, so it can't erase media later.
#   bash wipe-media-disk.sh --check     read-only checks
#   sudo bash wipe-media-disk.sh        checks, confirmation, then wipe
set -euo pipefail

SERIAL=ZFL263V3
ID=/dev/disk/by-id/ata-ST2000DM008-2FR102_ZFL263V3
WINDOWS_PARTUUID=102f0faf-af07-4fa9-ad72-852b4efd7222
MNT=/srv/media

die() { echo "REFUSING: $*" >&2; exit 1; }

# ---- checks (read-only)
[ -b "$ID" ] || die "drive $ID not found"
DISK=$(readlink -f "$ID")
[ "$(lsblk -dno TYPE "$DISK")" = disk ] || die "$DISK is not a whole disk"

for m in / /boot /boot/efi; do
  src=$(findmnt -vnro SOURCE --mountpoint "$m") || die "can't resolve $m"
  parents=$(lsblk -srnpo NAME "$src") || die "can't resolve disk behind $m"
  if grep -qxF "$DISK" <<<"$parents"; then die "$DISK holds $m"; fi
done

[ "$(lsblk -dno SERIAL "$DISK")" = "$SERIAL" ] || die "serial mismatch"
uuids=$(lsblk -rnpo PARTUUID "$DISK")
grep -qxF "$WINDOWS_PARTUUID" <<<"$uuids" || die "old Windows partition not found (already wiped?)"
mounts=$(lsblk -rnpo MOUNTPOINTS "$DISK" | tr -d '[:space:]')
[ -z "$mounts" ] || die "$DISK is mounted or used as swap: $mounts"
types=$(lsblk -rnpo TYPE "$DISK")
if grep -qvxE 'disk|part' <<<"$types"; then die "$DISK is used by LVM, RAID or encryption"; fi
if grep -qE "^[^#][^[:space:]]*[[:space:]]+$MNT[[:space:]]" /etc/fstab; then die "$MNT is already in fstab"; fi
if [ -d "$MNT" ] && [ -n "$(ls -A "$MNT")" ]; then die "$MNT is not empty"; fi

echo "All checks passed. This drive would be erased:"
lsblk -o NAME,SIZE,FSTYPE,MODEL,SERIAL "$DISK"
[ "${1:-}" != --check ] || exit 0
# ---- end of checks

[ "$(id -u)" -eq 0 ] || die "run with sudo"
read -rp "Type the serial number to erase it permanently: " answer
[ "$answer" = "$SERIAL" ] || die "serial not typed, nothing changed"

echo "== erase"
mapfile -t parts < <(lsblk -rnpo NAME,TYPE "$DISK" | awk '$2=="part"{print $1}')
for p in "${parts[@]}"; do
  blockdev --setrw "$p"
  wipefs -q -a "$p"
done
wipefs -q -a "$DISK"
sgdisk --zap-all "$DISK"

echo "== partition and format"
sgdisk -n 1:0:0 -t 1:8300 -c 1:hq-media "$DISK"
blockdev --rereadpt "$DISK" || true
udevadm settle
PART=$(readlink -f "$ID-part1")
[ "$(lsblk -dno PKNAME "$PART")" = "$(basename "$DISK")" ] || die "unexpected new partition $PART"
mkfs.ext4 -q -F -L media -m 1 "$PART"
udevadm settle
UUID_NEW=$(blkid -p -s UUID -o value "$PART")
[ -n "$UUID_NEW" ] || die "no UUID on the new filesystem"

echo "== mount"
mkdir -p "$MNT"
chattr +i "$MNT"   # when the drive is absent, writes here fail instead of filling the SSD
cp -a /etc/fstab "/etc/fstab.bak-$(date +%Y%m%d-%H%M%S)"
[ -z "$(tail -c1 /etc/fstab)" ] || echo >> /etc/fstab
echo "UUID=$UUID_NEW $MNT ext4 defaults,noatime,nofail,x-systemd.device-timeout=10s 0 2" >> /etc/fstab
systemctl daemon-reload
mount "$MNT"
chown amlelephant:amlelephant "$MNT"

findmnt "$MNT"
df -h "$MNT"
findmnt --verify || echo "WARNING: fstab check reported a problem, don't reboot; show Claude"
rmdir /mnt/win 2>/dev/null || true
echo "== all done"
