# CLAUDE.md

The code for hq, a home server: a personal assistant you text over Matrix (running on a local model), the web
pages, the home page, backups, and helper jobs. This repo is public. The live copy is /srv/hq on the server.

## Layout

- `face/`: the assistant, a chat bot (Python, stdlib only). Runs in a container from `stacks/chat`.
- `stacks/<name>/`: Docker Compose services (chat, web-chat, dashboard, satisfactory, minecraft, drive), each with an `install.sh`.
  `stacks/games/` is what both game servers share: the on/off switch and turning off when nobody's on.
- `setup/<name>/`: host jobs and helpers (admin pass, calendar, fitness, meals, look, jobs, ops/backups, vault, github).
- `lab/`: the project lab (`lab` command): project clones, data sync, long training jobs.

## How code becomes live

- Each area has an `install.sh`, run with sudo. It copies files into root-owned places (`/opt/hq/...`,
  `/usr/local/sbin`, `/etc/systemd/system`), so nothing root runs can be edited without sudo.
- Real tailnet names are never in the repo. Write `@HQ_IP@` / `@HQ_NAME@` in files an installer copies (it fills
  them in via `setup/site.sh`), `${HQ_IP}` / `${HQ_NAME}` in compose files, or read `BOT_SITE` / `HQ_NAME` from the
  environment in code. Use `hq.example.ts.net` in tests.
- The assistant's name, persona, sample exchanges and first self-description stay on the server; the repo has `*.example.*`
  versions, and `face/own.py` uses them when the real ones aren't there (like in a fresh clone). Her name is never
  in the repo: prompts say `$NAME` (filled in by `face/llm.py`), code uses `own.NAME` / `own.USER`, and host files
  use `@BOT_NAME@` / `${BOT_NAME}` like the tailnet names. In prose she's "the assistant".

## Tests (made-up data only, never real chats, fitness, calendar or food)

    cd face && python3 ../stacks/chat/test_chat.py        # every stacks/chat/test_*.py runs from face/
    cd stacks/web-chat && python3 test_web.py && python3 test_dates.py
    cd setup/<area> && python3 test_<name>.py              # admin, calendar, fitness, look, meals
    cd stacks/games && python3 test_games.py
    cd stacks/drive && python3 test_drive.py
    cd setup/ops && python3 test_status.py
    cd setup/vault && python3 test_vault.py               # needs rsync

Run the tests for what you changed. Each prints its checks and exits non-zero on a failure.

## Rules

- Never commit secrets, real personal data, or anything under `private/`, `shared/` or `data/`.
- Ports bind to hq's Tailscale address only (`${HQ_IP}:port`), never `0.0.0.0`: Docker skips the firewall.
- Don't change SSH, ufw, Tailscale, backups or `setup/github/` from an issue: those need a person on the server.
- Root only acts on its own files; anything a container or user can write is input to check, never trust.
- Plain, readable Python; no new dependencies without a reason. Comments say why, not what.
- The assistant's texts are short, lowercase, plain words, and she never says she did something unless code did it.

## Work from issues

Issues are worked by Claude Code in a sandbox on hq (`setup/github/hq-github`): a branch `issue-N`, a pull request
that says `Closes #N`, and Aiden reviews and merges. Never push to `main`, never merge.
