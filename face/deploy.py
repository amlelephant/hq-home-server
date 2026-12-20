"""One-tap install after a merge.

hq-git-sync (setup/github) brings merged code from GitHub onto hq. When it changes something that only an installer
run as root makes live, it writes /deploy/offer.json: the commit, the merged pull requests, and which installers.
She tells him and asks. His clear yes drops that commit id in /deploy-in/want; the root job hq-deploy checks hq is
exactly at that commit, runs only those installers, and writes /status/deploy.json, which she reports back.
She never decides to install on her own, and she only ever passes a commit id: root works out the rest itself.
"""
import json
import os
import re
import time
from pathlib import Path

OFFER = Path(os.environ.get("BOT_DEPLOY", "/deploy/offer.json"))
WANT = Path(os.environ.get("BOT_DEPLOY_IN", "/deploy-in"))
RESULT = Path(os.environ.get("BOT_DEPLOY_RESULT", "/status/deploy.json"))
SHA = re.compile(r"^[0-9a-f]{40}$")
OPEN_FOR = 24 * 3600  # his yes counts for a day after she asks
NAMES = {  # installer -> what it is, in plain words
    "stacks/chat/install.sh": "the chat (that's me: i'll be gone for a few minutes)",
    "stacks/web-chat/install.sh": "the web pages",
    "stacks/dashboard/install.sh": "the home page",
    "stacks/satisfactory/install.sh": "the satisfactory server",
    "stacks/minecraft/install.sh": "the minecraft server",
    "stacks/games/install.sh": "the game server switches",
    "setup/admin/install.sh": "the morning admin pass",
    "setup/calendar/install.sh": "the calendar helper",
    "setup/fitness/install.sh": "the fitness helpers",
    "setup/meals/install.sh": "the meal helper",
    "setup/look/install.sh": "the server look-around",
    "setup/jobs/install.sh": "hq-job",
    "setup/lights/install.sh": "the lights",
    "setup/ops/install-status.sh": "the status feed",
    "setup/ops/guard/install.sh": "the power guard",
    "lab/install.sh": "the lab tools",
}


def read(path):
    try:
        got = json.loads(path.read_text())
        return got if isinstance(got, dict) else None
    except (OSError, ValueError):
        return None


def offer():
    """The waiting offer, or None. Only well-formed ones: it's written outside her container."""
    got = read(OFFER)
    if not got or not SHA.match(str(got.get("sha", ""))):
        return None
    installers = [i for i in got.get("installers") or [] if i in NAMES]
    manual = [str(i) for i in got.get("manual") or [] if re.fullmatch(r"[a-z0-9/_-]+\.sh", str(i))][:5]
    if not installers and not manual:
        return None
    titles = [str(t)[:80] for t in got.get("merged") or []][:5]
    return {"sha": got["sha"], "installers": installers, "manual": manual, "merged": titles}


def news(store, now):
    """New merged code that needs installing: the facts to tell him, once per commit. None if nothing new."""
    got = offer()
    if not got or store.get("deploy_offered") == got["sha"]:
        return None
    store.put("deploy_offered", got["sha"])
    what = "; ".join(got["merged"]) or "new code"
    by_hand = ("" if not got["manual"] else
               " this part needs you at hq, by hand: " + ", ".join(f"sudo bash /srv/hq/{m}" for m in got["manual"]) + ".")
    if not got["installers"]:
        return f"merged on github: {what}.{by_hand}"
    store.put("deploy_open", json.dumps({"sha": got["sha"], "at": now}))
    parts = ", ".join(NAMES[i] for i in got["installers"])
    return f"merged on github: {what}. to make it live i'd install {parts}.{by_hand} want me to? reply yes"


def followup(store, text, now, yes):
    """His answer to her offer. A clear yes asks root to install; a no drops it. None if no offer is open."""
    try:
        open_ = json.loads(store.get("deploy_open") or "null")
    except ValueError:
        open_ = None
    if not open_ or now - open_.get("at", 0) > OPEN_FOR:
        return None
    if yes.match(text.strip()):
        store.put("deploy_open", "")
        try:
            WANT.mkdir(exist_ok=True)
            part = WANT / ".want.part"
            part.write_text(open_["sha"])
            part.replace(WANT / "want")
        except OSError:
            return "i couldn't ask for the install just now, so nothing changed"
        store.put("deploy_waiting", json.dumps({"sha": open_["sha"], "at": now}))
        return "okay, installing it. i'll tell you how it goes"
    if re.match(r"^\W*(?:no|nope|nah|not now|don'?t|cancel|later)\b", text.strip(), re.I):
        store.put("deploy_open", "")
        return "okay, i won't install it. it'll be there whenever you want: sudo runs the installers too"
    return None


def outcome(store):
    """How the install she asked for went, once. None until root has written the result."""
    try:
        waiting = json.loads(store.get("deploy_waiting") or "null")
    except ValueError:
        waiting = None
    if not waiting:
        return None
    got = read(RESULT)
    if not got or got.get("sha") != waiting["sha"] or got.get("at", 0) < waiting["at"]:
        if time.time() - waiting["at"] > 2 * 3600:
            store.put("deploy_waiting", "")
            return "the install i asked for never reported back. the log is in /var/log/hq-deploy.log"
        return None
    store.put("deploy_waiting", "")
    ran = ", ".join(NAMES.get(i, i) for i in got.get("ran") or [])
    if got.get("ok"):
        return f"installed: {ran or 'nothing needed it'}. it's live"
    why = str(got.get("why") or "an installer failed")[:200]
    return f"the install didn't finish: {why}. what ran: {ran or 'nothing'}. details: sudo tail -40 /var/log/hq-deploy.log"
