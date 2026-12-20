#!/usr/bin/env python3
"""One-tap install: her offer, his yes or no, and the result, with temp folders and a made-up commit."""
import sys; sys.dont_write_bytecode = True  # noqa: E702
import json
import os
import re
import tempfile
import time
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ.update(BOT_DEPLOY=str(TMP / "offer.json"), BOT_DEPLOY_IN=str(TMP / "in"), BOT_DEPLOY_RESULT=str(TMP / "result.json"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "face"))
import deploy  # noqa: E402

YES = re.compile(r"^\W*(?:yes|yeah|yep|do it|go ahead)\W*$", re.I)
failed = []


def check(what, ok):
    print(("ok   " if ok else "FAIL ") + what)
    ok or failed.append(what)


class Store(dict):
    def get(self, key):
        return super().get(key)

    def put(self, key, value):
        self[key] = value


SHA = "ab" * 20
store, now = Store(), time.time()
check("nothing offered, nothing said", deploy.news(store, now) is None)
(TMP / "offer.json").write_text(json.dumps({"sha": "not a sha", "installers": ["stacks/web-chat/install.sh"]}))
check("a malformed offer is ignored", deploy.news(store, now) is None)
(TMP / "offer.json").write_text(json.dumps({"sha": SHA, "installers": ["stacks/web-chat/install.sh", "rm -rf /"],
                                            "merged": ["#3 made up: bigger buttons"]}))
said = deploy.news(store, now)
check("she offers once, naming what changes", said and "#3 made up" in said and "web pages" in said and "rm" not in said)
check("and only once", deploy.news(store, now + 60) is None)
check("small talk isn't an answer", deploy.followup(store, "how was your day", now, YES) is None)
check("yes asks root, with only the commit id", deploy.followup(store, "yes", now + 5, YES).startswith("okay, installing")
      and (TMP / "in" / "want").read_text() == SHA)
check("no result yet, nothing to say", deploy.outcome(store) is None)
(TMP / "result.json").write_text(json.dumps({"sha": SHA, "at": now + 100, "ok": True, "ran": ["stacks/web-chat/install.sh"]}))
check("she reports it went fine", "installed: the web pages" in deploy.outcome(store))
check("once", deploy.outcome(store) is None)

SHA2 = "cd" * 20
(TMP / "offer.json").write_text(json.dumps({"sha": SHA2, "installers": ["stacks/chat/install.sh"], "merged": []}))
deploy.news(store, now)
check("no drops it", "won't install" in deploy.followup(store, "not now", now, YES) and deploy.followup(store, "yes", now, YES) is None)
SHA3 = "ef" * 20
(TMP / "offer.json").write_text(json.dumps({"sha": SHA3, "installers": ["setup/meals/install.sh"], "merged": []}))
deploy.news(store, now)
check("a yes a day later doesn't count", deploy.followup(store, "yes", now + 25 * 3600, YES) is None)
(TMP / "offer.json").write_text(json.dumps({"sha": "12" * 20, "installers": ["setup/meals/install.sh"], "merged": []}))
deploy.news(store, now)
deploy.followup(store, "go ahead", now, YES)
(TMP / "result.json").write_text(json.dumps({"sha": "12" * 20, "at": now + 9, "ok": False, "why": "made up: the meal installer failed",
                                             "ran": ["setup/meals/install.sh"]}))
check("a failure says why and where to look", "didn't finish: made up" in deploy.outcome(store))
(TMP / "offer.json").write_text(json.dumps({"sha": "34" * 20, "installers": [], "manual": ["setup/github/install.sh", "x; rm -rf /"],
                                            "merged": ["#9 made up"]}))
said = deploy.news(store, now)
check("a by-hand-only change is told, not offered", "sudo bash /srv/hq/setup/github/install.sh" in said and "rm" not in said
      and "reply yes" not in said and deploy.followup(store, "yes", now, YES) is None)

# what the assistant can name and what root may run are the same list
import importlib.machinery, importlib.util  # noqa: E401,E402
loader = importlib.machinery.SourceFileLoader("hqgithub", str(Path(__file__).resolve().parents[2] / "setup/github/hq-github"))
spec = importlib.util.spec_from_loader("hqgithub", loader)
hg = importlib.util.module_from_spec(spec)
loader.exec_module(hg)
check("the assistant's names match root's one-tap list", set(deploy.NAMES) == hg.ONE_TAP)
check("tests and docs need no install", hg.installers_for(["face/test_x.py", "lab/README.md", "stacks/chat/test_deploy.py"]) == [])
check("a the assistant change needs the chat installer, last", hg.installers_for(["face/voice.py", "stacks/web-chat/server.py"])
      == ["stacks/web-chat/install.sh", "stacks/chat/install.sh"])
check("this script's own installer is never one-tap", "setup/github/install.sh" in hg.installers_for(["setup/github/hq-github"])
      and "setup/github/install.sh" not in hg.ONE_TAP)
check("private files never go public", all(hg.PRIVATE_PATH.search(p) for p in
      ("face/persona.md", "face/wheelhouse.txt", "private/x", "stacks/chat/.env", "setup/bakeoff/run.sh", "lab/local.yaml"))
      and not any(hg.PRIVATE_PATH.search(p) for p in ("face/persona.example.md", "face/voice.py", "stacks/chat/compose.yaml")))
check("secret-shaped text is caught", hg.SECRET.search("token = ghp_" + "a" * 36) and not hg.SECRET.search("no secrets here"))

print("deploy", "FAILED" if failed else "ok")
sys.exit(1 if failed else 0)
