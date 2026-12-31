# Web pages: the assistant, tasks, fitness, audiobooks, photos and media

`sudo bash /srv/hq/stacks/web-chat/install.sh` installs or updates it. Re-run it after editing `server.py`.

https://hq.<your-tailnet>.ts.net/chat is the same room as Element, and https://hq.<your-tailnet>.ts.net/tasks is the task list.
One sign-in covers both. Who gets in:

1. The device has to be allowed onto hq by Tailscale.
2. It asks for the Matrix password of `aiden`. Matrix checks the login on every request.

The chat stores nothing and logs no text. Deleting a text is done in Element.

- Test after editing: `python3 -I -B /srv/hq/stacks/web-chat/test_web.py` and `test_dates.py`
- Tasks live in `/srv/hq/private/web/tasks.db` (backed up nightly). Dates: `fri 5pm`, `tmrw`, `next tue`, `12/3`, `in 3 days`, `jan 15`. `CS314H`, `[[CS314H]]` or `#cs314h` sets the course; one already in use matches however it's typed (`cs 314h`).
- Take them down: `sudo tailscale serve --https=443 --set-path=/chat off` (and `/tasks`)
- Audiobooks: `books.py` (pages) and `books.js` (player) over Audiobookshelf on vault, which keeps the books and his place in
  each. The browser only talks to hq. Its key is in `/etc/hq/audiobooks-key`; to change it, delete that file and re-run `install.sh`.
- Photos: `photos.py` (pages) and `photos.js` (grid, full-screen view, downloads) over Immich on vault. It only looks and downloads:
  `install.sh` refuses a key that could add, change or delete anything. The key is in `/etc/hq/photos-key`; to change it, delete
  that file and re-run `install.sh`. A download is always the original file, and several come as one zip.
- Media: `watch.py` (pages) and `watch.js` (player) over Jellyfin on vault, which keeps the library and the place in each movie.
  It uses an ordinary Jellyfin account; `install.sh` asks for its name and password once, keeps only the login Jellyfin gives back
  (`/etc/hq/watch-key`), and refuses an administrator. Sign in to the TV app with the same account to share the place. Browsers play
  H.264 in MP4; anything they can't play gets an "Open in Jellyfin" button.
- `vault.py` is the connection to vault that these three use.
- Sign out everywhere: Element's device list shows each browser as "hq website".
