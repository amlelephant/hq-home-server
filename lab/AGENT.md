# Working in Aiden's project lab (for Claude Code)

Aiden is a student with limited time. Explain what you're about to do in plain language, keep
answers short, and prefer boring, well-known tools. He wants to understand the system well enough
to fix it himself.

## The machines

- **hq**: Ubuntu home server, the place projects live, run, get tested and get backed up.
  - Hardware: 24 cores, 30 GB RAM, RTX 3060 Ti with 8 GB.
  - Reachable only over Tailscale. SSH in with `ssh amlelephant@hq`.
- **Laptop**: Windows, RTX 5070 Ti laptop GPU (12 GB), webcam.
  - A window into hq, plus the things only it can do: the webcam, the Bluetooth smart cube, and models too big for 8 GB.
- Code moves between them through git (GitHub) only. Never copy code by hand.

## Where things are on hq

- `~/lab` is a link to `/srv/hq/lab`. It holds:
  - `projects.yaml`: the list of projects.
  - `lab`: the command, a readable Python script.
  - `README.md`: what runs, where config lives, how to undo each piece.
- `/srv/projects/<name>`: each project's git clone.
- `/srv/data/<name>`: its big files that aren't in git (recordings, datasets, checkpoints, logs).
  - Inside the clone, those folders are links into `/srv/data`, so scripts find files where they always did.
  - The links are hidden from git in that clone only (`.git/info/exclude`).
  - Never commit them, never replace a link with a real folder, and never delete anything under `/srv/data` without asking.
- Projects today: **cube-solver** (github.com/amlelephant/Cube-Solver) in `/srv/projects/cube-solver`.
  - These are links into `/srv/data/cube-solver`:
    - `ble/training_data`
    - `ble/move_detector/checkpoints`
    - `ble/move_detector/results`
    - `ble/move_detector/logs`
    - `ble/move_detector/cache`
  - Read the repo's own CLAUDE.md first. Scripts run from inside their own subfolder.

## The lab command

    lab ls               projects, last commit, data size
    lab status           disk space, GPU, last backup, sync, running jobs
    lab setup <name>     clone + data folder + links (safe to re-run; never moves data)
    lab new <name>       new private GitHub repo, set up here, added to projects.yaml

From the laptop: `ssh amlelephant@hq lab status`.

## Long jobs (training, big preprocessing)

Never run a long job in the foreground of your session. Use `hq-job`, which survives disconnects,
runs one job at a time, and gets the assistant on hq to text him on his phone when it ends.

    cd /srv/projects/cube-solver/ble/move_detector
    hq-job run --gpu --name train-onset -- ../../.venv/bin/python train.py --sessions ../training_data/solve_*/
    hq-job list          # waiting / running / done / failed
    hq-job log <id>      # its output (logs are in ~/jobs)
    hq-job stop <id>

- `--gpu` is for anything that uses CUDA.
  - It pauses the assistant's language model, which holds about 6 GB of the 8 GB, and brings it back when the job ends.
  - While it runs, the assistant tells Aiden she's resting. Keep GPU jobs to what's needed.
- The job runs in the folder you start it from.
- If a model won't fit in 8 GB, say so. Suggest running it on the laptop instead of shrinking it silently.

## Python on hq

- hq has Python 3.14 and no venv for cube-solver yet. The project pins Python 3.13 and torch 2.13 + CUDA 13 (the driver supports it).
- Never `pip install` into the system Python, and don't use sudo.
- If you need an environment, propose it first: where it goes (`/srv/projects/<name>/.venv`, which git ignores), how it's made, and what it costs in disk. Then wait for Aiden.

## Git and GitHub

- `gh` is logged in as amlelephant and plain `git push` works over HTTPS.
- Work goes through issues and PRs:
  - "work on issue N" means read the issue, make a branch (`issue-N-short-name`), commit, push the branch, and open a PR that says `Closes #N`.
  - Never push to `main`. Never merge. Never force-push someone else's branch. Aiden reviews and merges.
- Issues labeled `claude` are the ones meant for you.
- End commit messages with your Co-Authored-By line.

## Ground rules on hq (these protect his server)

- **No sudo.** If something needs root, write the exact command and why, and Aiden runs it.
- **Nothing public.** No port forwarding and no public tunnels; reachable on Tailscale only.
  - Docker skips the firewall, so any published port binds to hq's Tailscale address (`tailscale ip -4`), never `0.0.0.0`.
  - Never change Tailscale, SSH or ufw.
- **Don't touch the server's own setup** in `/srv/hq` unless asked: the assistant, the website, backups, the dashboard and the Satisfactory server live there. `~/lab` is the exception, and it's for the lab only.
- **Never read** `/srv/hq/private`, the assistant's chats, or his fitness, body or food data. Test with made-up data only.
- **Secrets** live in root-only `.env` files, never in git and never in your output.
- **Ask first** before deleting or moving data, opening ports, deploying, or spending money.

## Not built yet (don't assume these exist)

- **Phase 2:**
  - Syncthing from the laptop. Recordings made on the laptop (`ble/record_training.py`, webcam + cube) will land in `/srv/data/cube-solver/ble/training_data` on their own, and checkpoints will flow back.
  - Data folders joining the nightly backup.
  - Until then, data moves by hand with `scp`, and only when Aiden asks.
- **Phase 3:** `lab run`, and a checked PyTorch CUDA setup on hq.
- **Phase 4:** a `claude` label in every repo, and protection on `main`.
- **Phase 5:** test copies of apps at fixed Tailscale ports (`lab up|down|logs`). Nothing of his is hosted live, so this is a development server.
- **Phase 6:** a read-only /lab page on his hq website.

If something here turns out to be wrong, say so and update this file (`/srv/hq/lab/AGENT.md`) in a PR-sized, explained change.
