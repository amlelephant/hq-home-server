# Restoring hq

Backups are on the 2 TB drive at `/srv/media/backups/restic`, encrypted.
You need the password saved off hq (on hq: `/etc/hq-backup/password`).
They do not survive losing the whole machine. Off-site backup is still to do.

On hq, or on any Linux machine with restic and that drive mounted:

    sudo restic -r /srv/media/backups/restic snapshots
    sudo restic -r /srv/media/backups/restic restore latest --target /tmp/restore
    sudo restic -r /srv/media/backups/restic restore latest --target /tmp/restore --include /srv/hq/stacks

It asks for the password. Files come back under the target with their full paths.

SQLite databases are saved as consistent copies under
`var/lib/hq-backup/staging/db/<original path>`. Stop the service, copy that file to
the original path, delete any `-wal` and `-shm` next to it, then start the service.

Not backed up: media.
