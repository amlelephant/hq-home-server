# Working in Aiden's project lab on hq

Aiden is a student with limited time. Say what you're about to do in plain language, keep answers
short, and prefer boring, well-known tools.

## Machines
- hq: Ubuntu home server. 24 cores, 30 GB RAM, RTX 3060 Ti (8 GB). Reachable only over Tailscale.
  Projects live, train, and get backed up here.
- Laptop: Windows, RTX 5070 Ti laptop GPU (12 GB), webcam, Bluetooth cube. Recording happens here.
- If you are running on the laptop, run every lab command through ssh:
  `ssh amlelephant@hq lab status` (use `ssh -t` for anything interactive).
- Code moves only through git/GitHub. Never copy code by hand.

## Where things are on hq
- /srv/projects/<name>: the git clone. Today there's one project, cube-solver
  (github.com/amlelephant/Cube-Solver), at /srv/projects/cube-solver.
- /srv/data/<name>: big files that aren't in git (recordings, datasets, checkpoints, logs, runs).
  Inside the clone, folders like ble/training_data, ble/move_detector/{checkpoints,results,logs,cache}
  and cv/detection/{face_dataset,cube_dataset,merged_dataset,merged_dataset_mblur,runs} are symlinks
  into /srv/data/cube-solver, so scripts find their files in the usual place.
  Never commit them, never replace a link with a real folder, and never delete anything under
  /srv/data without asking.
- /srv/projects/cube-solver/.venv: the project's Python (3.14, torch 2.13 + CUDA 13, CUDA works).
  It's rebuilt from requirements.txt with `lab env cube-solver`. Never pip install into the system
  Python, and never use sudo.
- ~/lab (= /srv/hq/lab): projects.yaml, the `lab` command, README.md.
- Read the repo's own CLAUDE.md first. Its scripts expect to run from inside their own subfolder.

## Commands
    lab status           disks, GPU, last backup, laptop sync, running jobs
    lab ls               projects and whether code and data are present
    lab run <name> [--cpu] [--in FOLDER] [--name LABEL] -- COMMAND...
    lab jobs [name]      recent jobs: waiting / running / done / failed, with duration
    lab logs ID [-f]     a job's output (-f follows it live)
    hq-job stop ID       stop a job
    lab env <name>       (re)build the .venv from requirements.txt
    lab issues [name]    open GitHub issues, claude-labeled ones first
    lab setup <name> / lab new <name> / lab sync / lab protect <name> / lab work <name>

## Training and other long jobs: always use `lab run`
Never run training or long preprocessing in the foreground of your session.

Example:
    lab run cube-solver --in ble/move_detector --name onset -- python train.py --sessions '../training_data/solve_*/'

- `--in` is the folder (relative to the clone) the command runs in.
- `python` automatically means the project's .venv.
- Put globs in single quotes so the script expands them in its own folder.
- `--name` is a short label for the job; it shows in `lab jobs` and in the text he gets.
- It runs in the background and survives disconnects. Jobs run one at a time; the rest wait in a queue.
- Output goes live to /srv/data/<name>/jobs/<timestamp>/output.log, with command.txt next to it.
  Have the script save checkpoints and results into the linked folders (checkpoints/, results/,
  runs/), never somewhere else in the clone.
- GPU by default. The 8 GB card normally holds hq's chat model (~6 GB), which is paused for the job
  and comes back afterwards. Add `--cpu` for anything that doesn't need CUDA, and keep GPU jobs to
  what's needed.
- When the job finishes or fails, Aiden gets a text on his phone with the last few lines. You don't
  need to babysit it. After starting a job, tell him the job ID and the log path, then check
  progress with `lab logs ID` when asked.
- Budget about 7 GB of VRAM. If a model or batch won't fit, say so and suggest running it on the
  laptop instead of shrinking it silently.
- Before a long run, do a quick smoke test as a short `lab run` (one epoch or a few batches) to
  catch errors early.

## Data from the laptop
Syncthing (Tailscale only) moves recordings from the laptop into /srv/data/cube-solver/ble/training_data
automatically. Checkpoints, results, logs and the cv/detection folders sync both ways. hq never
deletes a file because the laptop deleted it. `lab status` shows whether the laptop is connected and
when the last file arrived. Code never goes through Syncthing.

## Backups
Every night (3:30 am) /srv/projects and /srv/data are backed up to hq's second disk (.venv, caches and
__pycache__ are skipped). Both copies are in his house, so nothing is off-site.

## Git and GitHub
- gh is logged in as amlelephant, and plain `git push` works.
- "work on issue N": read the issue, make a branch issue-N-short-name, commit, push the branch, and
  open a PR that says "Closes #N". Issues labeled `claude` are meant for you.
- Never push to main, never merge, never force-push. Aiden reviews and merges (main is protected).
- End commit messages with your Co-Authored-By line.

## Ground rules (they protect his server)
- No sudo. If something needs root, write the exact command and why, and Aiden runs it.
- Nothing public: no port forwarding, no public tunnels. Any Docker port binds to hq's Tailscale IP
  (`tailscale ip -4`), never 0.0.0.0. Never touch Tailscale, SSH or ufw.
- Don't touch /srv/hq (the server's own setup) apart from ~/lab, and only when asked.
- Never read /srv/hq/private, the chat assistant's data, or his fitness, body or food data.
- Secrets stay out of git and out of your output.
- Ask first before deleting or moving data, opening ports, deploying, or spending money.

If something here turns out to be wrong, say so and update this file (/srv/hq/lab/AGENT.md) in a
small, explained change.
