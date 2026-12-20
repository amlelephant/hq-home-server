# The hq drive

A network drive for File Explorer: `\\hq\drive`, over Tailscale only. One login (aiden). Samba in a small container
built from Debian (`Dockerfile`), with SMB3 only, no guest access, and the port bound to hq's Tailscale address.

## Places

The drive is a set of places, each a folder in it. The list is `/etc/hq-drive/places.conf` (root-only; the first
install copies `places.example.conf`):

    hq       /srv/media/drive               local

`hq-drive-places` turns each line into a systemd mount at `/srv/drive/<name>`, and the container shares `/srv/drive`.

### Adding a NAS

1. Add a line, for an NFS export or an SMB share:

       nas      nas.local:/volume1/drive       nfs
       nas      //nas.local/drive              smb

   For `smb`, put its login in `/etc/hq-drive/nas.login` (`chmod 600`), two lines: `username=...` and `password=...`.
2. `sudo bash /srv/hq/stacks/drive/install.sh`

It shows up as `\\hq\drive\nas`; nothing changes on the laptop. A NAS that's off doesn't stop hq booting (`nofail`),
and the other places keep working. Taking a line out unmounts that place and leaves its files alone.

## Not backed up

The drive's files aren't in the nightly backup (by choice, for now). Once a NAS or second disk is around, that can
change.
