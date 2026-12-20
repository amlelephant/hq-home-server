# Chat

`sudo bash /srv/hq/stacks/chat/install.sh` installs or updates everything. Re-run it after editing `face/`.

- **matrix**: Tuwunel. 127.0.0.1:8008, shared on the tailnet as https://hq.<your-tailnet>.ts.net
- **model**: llama-server on a unix socket. No network, no logs.
- **The assistant**: `face/bot.py`. No internet. Logs events, never text.

Where things are (none of it readable without sudo, Claude on hq included):

| What | Where | Backed up |
|---|---|---|
| The assistant's archive and memory | `/srv/hq/private/chat/<her account>/<her account>.db` | nightly, restore-tested |
| Matrix database copy | `/srv/hq/private/chat/matrix-backup` | nightly |
| Live Matrix database | `/var/lib/hq-chat/matrix` | through the copy above |
| Secrets | `/etc/hq-chat` | nightly |

In chat: `!memory`, `!forget N`, `!help`. Deleting a text makes her forget it.

Stop (with `docker compose stop` they return at the next boot, with `down` they don't): `sudo docker compose -f /opt/hq/chat/compose.yaml down`
Restart: `sudo docker compose -f /opt/hq/chat/compose.yaml up -d`
Off the tailnet: `sudo tailscale serve --https=443 off`
