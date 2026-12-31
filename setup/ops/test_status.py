"""Tests for hq-status with made-up numbers.  python3 test_status.py"""
import importlib.machinery, importlib.util, json, os, sys, tempfile, time
from pathlib import Path

sys.dont_write_bytecode = True
loader = importlib.machinery.SourceFileLoader("hq_status", str(Path(__file__).with_name("hq-status")))
s = importlib.util.module_from_spec(importlib.util.spec_from_loader("hq_status", loader))
loader.exec_module(s)
fails = 0


def check(name, ok):
    global fails
    fails += not ok
    print("ok  " if ok else "FAIL", name)


tmp = Path(tempfile.mkdtemp())
s.PAUSED, s.COPIES, s.JOBS = tmp / "gpu.json", tmp / "copies", tmp / "jobs"
s.JOBS.mkdir()


def job(state, pid=os.getpid(), gpu=True):
    (s.JOBS / "a.json").write_text(json.dumps({"gpu": gpu, "state": state, "pid": pid}))


# the assistant
state = {"chat-model-1": "healthy", "chat-bot-1": "healthy"}
s.answers, s.health = lambda path: True, lambda container: state[container]
check("up", s.chat() == s.row("Up", True))
state["chat-model-1"] = ""
check("model down", s.chat() == s.row("Model down", False))
s.PAUSED.write_text('{"paused": true, "at": 1}')
check("paused with no job: it didn't come back", s.chat() == s.row("Model down", False))
job("done")
check("paused after the job ended: it didn't come back", s.chat() == s.row("Model down", False))
job("running", pid=2**22 + 1)
check("paused by a job that died", s.chat() == s.row("Model down", False))
job("running", gpu=False)
check("a job that doesn't use the graphics card doesn't count", s.chat() == s.row("Model down", False))
job("done")
s.PAUSED.write_text(json.dumps({"paused": True, "at": time.time()}))
check("only just paused, the job hasn't started yet", s.chat() == s.row("Paused for training", True))
s.PAUSED.write_text('{"paused": true, "at": 1}')
job("running")
check("paused for training isn't a problem", s.chat() == s.row("Paused for training", True))
state["chat-bot-1"] = ""
check("bot down still shows while paused", s.chat() == s.row("Bot down", False))
s.PAUSED.write_text("not json")
check("a broken pause file isn't trusted", s.chat() == s.row("Model down", False))

# vault
def there(**changes):
    d = {"time": time.time(), "drives": [{"ok": True, "temp": 34, "testing": False}, {"ok": True, "temp": 37, "testing": False}],
         "ssd": {"free": 9, "total": 10}, "places": {"media": None, "photos": {"mounted": True, "free": 500e9, "total": 999e9}},
         "services": {"media": "up", "photos": "off"}}
    return {**d, **changes}

check("vault up, photos not installed yet", s.vault(there()) == s.row("Up", True))
check("vault off", s.vault(None) == s.row("Not answering", False) and s.vault_drives(None)["state"] == -1)
check("media down", s.vault(there(services={"media": "down", "photos": "up"})) == s.row("Media down", False))
check("audiobooks down", s.vault(there(services={"media": "up", "photos": "up", "audiobooks": "down"})) == s.row("Audiobooks down", False))
check("network drive down", s.vault(there(services={"media": "up", "photos": "up", "drive": "down"})) == s.row("Drive down", False))
check("system disk nearly full", s.vault(there(ssd={"free": 1, "total": 20}))["state"] == -1)
check("drives healthy, hottest shown", s.vault_drives(there()) == s.row("Healthy, 37 °C", True))
check("testing", s.vault_drives(there(drives=[{"ok": True, "temp": 40, "testing": True}])) == s.row("Testing, 40 °C", True))
check("one bad drive", s.vault_drives(there(drives=[{"ok": True, "temp": 34, "testing": False}, {"ok": False, "temp": None, "testing": False}]))["state"] == -1)
check("too hot", s.vault_drives(there(drives=[{"ok": True, "temp": 60, "testing": False}]))["state"] == -1)
check("no drives at all", s.vault_drives(there(drives=[]))["state"] == -1)
check("place not set up yet", s.vault_place(there(), "media") == s.row("Not set up", True))
check("place with space", s.vault_place(there(), "photos") == s.row("500 GB free", True))
check("place gone", s.vault_place(there(places={"media": {"mounted": False}}), "media") == s.row("Not mounted", False))
check("copies not set up", s.copies() == s.row("Not set up", True))
check("nightly is fresh or late", s.nightly({"ok": True, "time": time.time()})["state"] == 1
      and s.nightly({"ok": True, "time": time.time() - 40 * 3600})["state"] == -1 and s.nightly({"ok": False, "time": time.time()})["state"] == -1)

print(f"\n{fails} failed")
sys.exit(bool(fails))
