# hq-home-server

My home server, as code. One Ubuntu box with an RTX 3060 Ti, reachable only over my Tailscale network. It runs
a personal assistant on a local language model, my web pages, monitoring, backups, game servers (Satisfactory and Minecraft), and a lab
where I train models for my other projects.

Everything here is set up by small, re-runnable install scripts, and most of it has tests.

## What runs on it

**A personal assistant you text** (`face/`, `stacks/chat/`)
- Talks over Matrix (Tuwunel server, Element on my phone), using Gemma 4 26B on the GPU through llama.cpp.
  No cloud model sees the conversation.
- Memory: notes pulled from my own texts with search by meaning (nomic embeddings). `!why` shows which notes a
  reply leaned on, and `!forget` deletes one.
- Does things through code, not by claiming to: calendar changes, a task list, reminders, food and weight logs,
  workout photos, turning the game servers on and off, voice memos (local Whisper on the CPU).
- Honesty checks: a reply that says she did something nothing did is thrown out and rewritten. Answers about the
  server are checked against the files she actually read.
- Texts first only when it's worth it. A few times a day she looks at what's due and decides whether anything
  deserves a message. Usually nothing does.

**Web pages** (`stacks/web-chat/`): chat, tasks and fitness pages behind the same Matrix login, served by a
hardened systemd service (no network but localhost, read-only system, its own user).

**Home page and monitoring** (`stacks/dashboard/`): Homepage, Uptime Kuma, a health feed, and an on/off switch
for each game server. The switch's container can't start anything itself: it drops a word in a folder and a root
job on the host does the work. Each server turns itself off when nobody's been on for a while (30 minutes for
Satisfactory, 3 days for Minecraft).

**Helpers that use Claude** (`setup/admin`, `setup/calendar`): a morning pass over my calendar, email and course
due dates, run headless with a narrow tool allowlist. Every change it makes is recorded and can be undone.

**Storage server** (`setup/vault/`): a second machine, vault, runs Jellyfin, photo backup (Immich), audiobooks
(Audiobookshelf) and the network drive.
Every night hq fetches its photos and files, keeping deleted ones for 90 days, and sends it a copy of hq's own backups.
hq's logins there can't do anything else, and vault has no login on hq.

**Drive** (`stacks/drive/`): the network drive as it was when hq ran it: Samba in a container over Tailscale. It has moved to
vault, so this isn't installed any more.

**Ops** (`setup/ops/`): nightly restic backups to a second disk, with a restore test on every run, plus status
checks, a GPU power limit, and a heartbeat.

**Project lab** (`lab/`): a `lab` command for my projects. Code lives in git, large training data syncs from my
laptop with Syncthing (the server never deletes what the laptop deletes), and long GPU training jobs run in the
background. The assistant pauses her model to free the GPU and texts me when a job finishes.

**Issues become pull requests** (`setup/github/`): opening an issue here starts Claude Code in a locked-down
container that sees only a copy of this repo. It makes the change, runs the tests, and opens a pull request for me
to review. After I merge, the assistant asks if she should install it, and a root job runs only the installers that change
needs.

## How it's built

- **Tailscale only.** No ports open to the internet. Docker skips the firewall, so every published port binds to
  the Tailscale address.
- **Root acts only on its own files.** Containers and web pages ask for things by writing a word or an id into a
  folder; root-owned scripts check it and act. Installed copies are root-owned, so nothing that runs as root can
  be changed without sudo.
- **Private data stays home.** Chats, fitness and calendar data never leave the server and aren't in this repo.
  Tests use made-up data.
- **Pinned and boring.** Images pinned by digest, Python standard library where possible, systemd timers and path
  units instead of daemons.

## Layout

    face/      the assistant (chat bot)
    stacks/    Docker Compose services, each with install.sh
    setup/     host jobs: admin, calendar, fitness, meals, look, jobs, ops, github
    lab/       the project lab
