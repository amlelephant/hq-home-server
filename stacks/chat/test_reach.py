"""The assistant texting first: the timing rules, what she finds to say, and that her text is about it. Temp folders,
a throwaway store, a made-up task list and report, and a stand-in model.

  python3 -I -B test_reach.py
"""
import sys; sys.dont_write_bytecode = True  # no __pycache__ next to the code: install.sh copies only plain files
import datetime as dt
import json
import os
import random
import tempfile
from pathlib import Path
from zoneinfo import ZoneInfo

folder = tempfile.mkdtemp()
os.environ["BOT_REPORTS"], os.environ["BOT_TASKS"] = folder, f"{folder}/tasks.json"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "face"))
import reach  # noqa: E402
import store as storage  # noqa: E402
import voice  # noqa: E402

failed = []


def check(what, ok):
    if not ok:
        failed.append(what)
        print("FAIL", what)


ZONE = ZoneInfo("America/Chicago")
noon = dt.datetime(2026, 11, 23, 12, 0, tzinfo=ZONE).timestamp()
db = storage.Store(f"{folder}/bot.db")
check("never before they've talked", not reach.allowed(db, noon))
db.heard("$1", "!r", "made up hello", noon - 4 * 3600)
check("daytime, quiet for 4 hours: may", reach.allowed(db, noon))
check("not at night", not reach.allowed(db, dt.datetime(2026, 11, 23, 23, 0, tzinfo=ZONE).timestamp()))
check("not early", not reach.allowed(db, dt.datetime(2026, 11, 23, 8, 0, tzinfo=ZONE).timestamp()))
check("not mid-conversation", not reach.allowed(db, noon - 3 * 3600))
reach.set_quiet(db, True)
check("!quiet turns it off", not reach.allowed(db, noon))
reach.set_quiet(db, False)

Path(folder, "tasks.json").write_text(json.dumps({"open": [
    {"title": "Made up lab report", "course": "CH 999", "due": "2026-11-24", "time": "09:00"},
    {"title": "Made up far away essay", "due": "2026-12-20"},
    {"title": "No date thing"}]}))
Path(folder, "2026-11-23-0700.md").write_text(
    "## Proposed calendar changes\n1. Create a made up block\n\n## Flags for Aiden\n"
    "- **Made up zebra form** is still not submitted.\n- Made up second flag.\n\n## Other\n- not a flag\n")
Path(folder, "2026-11-22-0700.md").write_text("## Flags for Aiden\n- Made up old flag from yesterday\n")
check("the flag reader works", any("zebra" in f and "**" not in f for f in reach.flags(dt.date(2026, 11, 23))))
check("a task due tomorrow is on his plate", [t[2] for t in reach.tasks(dt.date(2026, 11, 23))] == ["CH 999 Made up lab report"])
reach.sent(db, "x", noon)
check("not again within 4 hours", not reach.allowed(db, noon + 3600))
db.answer([], ["made up hey"], "reach", "!r")
check("never twice without an answer", not reach.allowed(db, noon + 5 * 3600))
db.heard("$2", "!r", "made up answer", noon + 5 * 3600)
reach.sent(db, "y", noon + 5 * 3600)
check("two a day at most", not reach.allowed(db, noon + 9.4 * 3600))


class Fake(voice.Voice):
    def __init__(self, texts):
        super().__init__("unix:/nowhere", random.Random(1))
        self.texts, self.seen = list(texts), []

    def chat(self, messages, **options):
        self.seen.append(messages[0]["content"])
        return self.texts.pop(0) if len(self.texts) > 1 else self.texts[0]


v = Fake(["hey you. thinking of you today\nhow are things?"])
check("a vague nudge is dropped", v.reach("made up lab report due tomorrow", "task", ["lab", "report"]) is None)
v = Fake(["the admin report says your form is late", "small thing, but the zebra form still isn't in\nis that on purpose?"])
got = v.reach("flagged: zebra form not submitted", "flag", ["zebra", "form"])
check("names the thing, and never the report", got == "small thing, but the zebra form still isn't in\nis that on purpose?")
check("her persona and the reason are in the prompt", voice.PERSONA[:60] in v.seen[-1] and "zebra form" in v.seen[-1])
v = Fake(["it's been so quiet without you\nwhat did you have for lunch?"])
check("missing him needs no keywords, and gets a thought", v.reach("quiet for 2 days", "miss") is not None
      and "On your mind lately" in v.seen[-1])

import bot  # noqa: E402

home = storage.Store(f"{folder}/bot.db")
assistant = bot.Assistant(None, home, Fake(["x"]), "@a:test", "")
check("!quiet from a text", "only text when you do" in assistant.command("!quiet") and reach.state(home)["off"])

print("reach ok" if not failed else f"{len(failed)} failed")
sys.exit(1 if failed else 0)
