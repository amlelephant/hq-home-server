# The project lab

hq is where projects live, run, get tested and get backed up. The laptop is a window into it,
plus the things only the laptop can do (webcam, the Bluetooth cube, its bigger GPU).

## What's where

| what | where |
|---|---|
| list of projects | `~/lab/projects.yaml` (edit by hand, or `lab new`) |
| the `lab` command | `~/lab/lab` (Python, read it); `/usr/local/bin/lab` is a link to it |
| code (git clones) | `/srv/projects/<name>` |
| big data (not in git) | `/srv/data/<name>`, linked into the clone where the project expects it |
| long jobs | `lab run`, built on `hq-job` (`/srv/hq/setup/jobs`); logs in `/srv/data/<name>/jobs/<time>/`; the assistant texts when one ends |
| Python per project | `<clone>/.venv`, made by `lab env <name>` from its requirements.txt (not backed up: rebuildable) |
| sync with the laptop | Syncthing, running as you (`syncthing@amlelephant`); folders come from `sync:` in projects.yaml |
| backups | the nightly restic run in `/srv/hq/setup/ops`, which includes `/srv/projects` and `/srv/data` |

`~/lab` is a link to `/srv/hq/lab`, so all of this is in the hq git repo and gets backed up.

## Commands

    lab ls               every project, and whether its code and data are here
    lab status           disks, GPU, last backup, sync, running jobs
    lab setup <name>     clone it, make its data folder, link data folders in (safe to re-run)
    lab new <name>       new private GitHub repo + set up here + added to projects.yaml
    lab sync             set Syncthing up on hq and make the folders (safe to re-run)
    lab sync laptop ID   let the laptop in and share the folders with it
    lab env <name>       make the project's Python environment from its requirements.txt
    lab run <name> [--cpu] [--in FOLDER] [--name LABEL] -- COMMAND...
    lab jobs [name]      recent jobs and how they went
    lab logs ID [-f]     a job's output (-f follows it live)
    lab issues [name]    open issues, `claude`-labeled ones first (marked *)
    lab work <name>      tmux + Claude Code in the project folder (Ctrl-b d to leave; same command to return)
    lab protect <name>   main only changes through pull requests

From the laptop (PowerShell): `ssh amlelephant@hq lab status`. To type just `lab status`, add this
to your PowerShell profile (`notepad $PROFILE`):

    function lab { ssh -t amlelephant@hq lab @args }

(`-t` lets `lab work` open tmux from the laptop.)

## How data folders work

Cube Solver expects its recordings in `ble/training_data` and its checkpoints in
`ble/move_detector/checkpoints`. On hq those folders are links into `/srv/data/cube-solver/...`,
so the scripts work unchanged, while the data sits outside the clone: `git clean` or a fresh
clone can't touch it, and backups can treat it separately. The links are hidden from git in that
clone only (`.git/info/exclude`), so the repo itself isn't changed.

`lab setup` never moves or deletes data. If a folder it wants to link already has files, it
stops and tells you.

## Long jobs

    lab run cube-solver --in ble/move_detector --name onset -- python train.py --sessions '../training_data/solve_*/'

- Runs in the background: close the laptop, log out, it keeps going.
- Put globs like `'../training_data/solve_*/'` in single quotes, so your shell doesn't expand them in
  the folder you typed in; the script expands them itself, in its own folder.
- `--in` is the folder it runs in (Cube Solver's scripts expect their own folder). `python` is the
  project's `.venv`. Output is written as it happens to `/srv/data/<name>/jobs/<time>/output.log`,
  next to `command.txt` (what ran, and where).
- Uses the GPU unless you add `--cpu`. The card has 8 GB and the assistant's model holds about 6 GB, so
  while a GPU job runs her model is paused (she tells you she's resting) and comes back after.
  If a job dies badly, a 10-minute guard brings her back.
- One job at a time; others wait their turn. The assistant texts you when each one finishes or fails,
  with its last few lines. Stop one: `hq-job stop ID`.

## Issues are the work queue

1. Write an issue on GitHub. Add the `claude` label if Claude Code should do it.
2. `lab work cube-solver` (from the laptop too). Claude Code starts in tmux, in the project folder.
3. Tell it "work on issue N". It makes a branch, commits, pushes the branch and opens a pull
   request that says `Closes #N`. Each repo's CLAUDE.md spells this out for it.
4. You review the PR on GitHub and merge it; the issue closes itself.
5. Leave tmux with Ctrl-b d; Claude keeps working. `lab work cube-solver` takes you back.

Two guards keep `main` yours, since Claude Code pushes with your login:
- On GitHub, `main` only changes through pull requests, for you too (`lab protect`). From the
  laptop: `git switch -c my-change`, push, open the PR, merge it. Undo:
  `gh api -X DELETE repos/amlelephant/Cube-Solver/branches/main/protection`.
- On hq, Claude Code's settings (`~/.claude/settings.json`, permissions > deny) block it from
  `gh pr merge`, force-pushes and pushing to main.

Commits from hq show as yours on GitHub, using GitHub's private address for your account, so
your real email stays out of public history. No automatic `@claude` triggers: work starts only
when you ask in a session.

## Sync with the laptop (Syncthing)

Recording happens on the laptop (webcam + cube). Syncthing sends every new session to hq by
itself, and checkpoints, results and logs go both ways, so the newest model is on whichever machine
you're using. Code never goes through Syncthing: only git.

How it's set up, on hq:
- It talks only over Tailscale (hq listens on its Tailscale address, port 22000), with no relays, no discovery
  servers and no LAN broadcasts. Its web page is on hq itself only.
- **hq never deletes a file because the laptop deleted it.** Clear old sessions off the laptop
  whenever you like; hq keeps them.
- If a file is changed or replaced, hq keeps the old one in `.stversions` in that folder for a year.
- `from-laptop` folders (recordings) are Send Only on the laptop: the laptop never downloads
  what hq makes in them (like the `detector_stream.npz` files training writes).

### Laptop steps (once, Windows)

1. Install **Syncthing Windows Setup** (linked from syncthing.net/downloads; it starts Syncthing with
   Windows). Open its page: http://127.0.0.1:8384
2. Actions > Settings > Connections:
   - Sync Protocol Listen Addresses: `tcp://<laptop's Tailscale address>:22000` (`tailscale ip -4` on the laptop)
   - Untick: Enable NAT traversal, Global Discovery, Local Discovery, Enable Relaying. Save.
3. Actions > Show ID. Copy it, and on hq run: `lab sync laptop <that ID>`. (`~/lab/local.yaml`, kept out of
   git, holds the laptop's Tailscale name: `laptop: <name>`.)
4. On the laptop: Add Remote Device. Device ID: hq's ID (`lab sync` prints it). Name: `hq`.
   Advanced tab, Addresses: `tcp://<hq's Tailscale address>:22000` (`lab sync` prints it). Save.
5. hq offers its folders; the laptop shows "hq wants to share folder ...". For each, click Add and:
   - Folder Path: the same folder in your Cube-Solver clone on the laptop, e.g.
     `C:\...\Cube-Solver\ble\training_data`
   - Advanced tab, Folder Type: **Send Only** for `ble/training_data`, **Send & Receive** for the
     others (`lab sync` prints which is which).
   - File Versioning tab (Send & Receive folders): Trash Can, 30 days. Then a delete coming from hq
     can be undone on the laptop too.
6. Wait for "Up to Date". The first one sends everything you have (20 GB+ takes a while, over
   your home network when you're home). Check from either side: `lab status`.

Undo: on hq `sudo systemctl disable --now syncthing@amlelephant`. Files already synced stay.
Its config is `~/.local/state/syncthing/config.xml`; change it with `lab sync` or the web page
through SSH: `ssh -L 8385:127.0.0.1:8384 amlelephant@hq`, then http://127.0.0.1:8385 on the laptop.

## Backups

The nightly backup (3:30 am, `hq-backup`, root) copies `/srv/projects` and `/srv/data` along
with the rest of hq to the second disk (`/srv/media/backups/restic`), keeping 7 daily, 4 weekly
and 6 monthly snapshots. `.venv`, `node_modules` and `__pycache__` are skipped (rebuildable).
`lab status` shows when the last good one ran.

Restore one file and check it matches (as root, cleans up after itself):

    sudo bash -c 'F=/srv/data/cube-solver/ble/training_data/SOME/FILE; rm -rf /root/restore-test; restic -r /srv/media/backups/restic --password-file /etc/hq-backup/password restore latest --host hq --include "$F" --target /root/restore-test -q && cmp "/root/restore-test$F" "$F" && echo SAME; rm -rf /root/restore-test'

To get a file back for real, use the same restore line with a `--target` you choose, then copy
the file from there. Tested 2026-12-18: a training recording came back identical.

**The weak spot:** both copies are in your house. A fire, theft or power surge could take both.
An off-site copy: restic can also send the same backups to Backblaze B2, about $6.95 per TB a
month (first 10 GB free), so roughly $0.35 a month for 50 GB. Not set up; ask if you want it.

## GitHub access

`gh auth login` (as yourself, not sudo): GitHub.com, HTTPS, "Login with a web browser", then
`gh auth setup-git` so plain `git push` works too. The login is saved in `~/.config/gh`.
Anything running as you (including Claude Code) can then push to your repos, so protect
`main` on GitHub (Phase 4).

Undo: `gh auth logout`.

## Install, restart, undo

- Install: `sudo bash /srv/hq/lab/install.sh` (folders, the command, gh, Syncthing)
- Backups: `sudo bash /srv/hq/setup/ops/install.sh` after changing `setup/ops/hq-backup`
- Running in the background: Syncthing. Restart: `sudo systemctl restart syncthing@amlelephant`
- Undo: `sudo rm /usr/local/bin/lab`; the folders in /srv/projects and /srv/data are your files
  and are left alone.

## Phases

0. Look first, 1. registry and `lab`, 2. sync and backups, 3. `lab run`, 4. issues: all done.
Test hosting and a /lab page were dropped: the lab is for backup and training.
