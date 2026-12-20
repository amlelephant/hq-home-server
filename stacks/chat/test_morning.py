"""Her 8am text: timing, what she reads, and code catching made-up facts. Temp folders, made-up tasks and a scripted model.

  python3 -I -B test_morning.py
"""
import sys; sys.dont_write_bytecode = True  # no __pycache__ next to the code: install.sh copies only plain files
import datetime as dt
import json
import os
import tempfile
from pathlib import Path
from zoneinfo import ZoneInfo

folder = Path(tempfile.mkdtemp())
os.environ.update({"BOT_TASKS": str(folder / "tasks.json"), "BOT_REPORTS": str(folder)})
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "face"))
import morning  # noqa: E402
import reach  # noqa: E402
import store as storage  # noqa: E402

failed = []


def check(what, ok):
    if not ok:
        failed.append(what)
        print("FAIL", what)


ZONE = ZoneInfo("America/Chicago")
at = lambda h, m=0, d=24: dt.datetime(2026, 11, d, h, m, tzinfo=ZONE).timestamp()
(folder / "tasks.json").write_text(json.dumps({"open": [
    {"id": 3, "title": "Made up section 14.6", "course": "M 408M", "due": "2026-11-29", "time": None, "notes": ""},
    {"id": 4, "title": "Made up poster", "course": "UGS 303", "due": "2026-12-01", "time": None, "notes": ""}]}))
mem = storage.Store(str(folder / "bot.db"))
mem.remember("open", "Aiden goes on a made up hunting trip friday", set(), "2026-11-27")

check("not before 8", not morning.due(mem, at(7, 59)))
check("at 8", morning.due(mem, at(8, 0)))
check("not after 11", not morning.due(mem, at(11, 0)))
check("not when he's turned her quiet", not morning.due(mem, at(8, 0), off=True))
check("waits for the morning report", not morning.ready(at(8, 5)))
check("but not forever", morning.ready(at(8, 31)))
(folder / "2026-11-24-0730.md").write_text("## Brief\nMade up: class 3:30-5pm today. Thanksgiving thu.\n\n"
                                           "## Flags for Aiden\n- Made up zebra form overdue\n\n## Email\nmade up private email\n")
(folder / "2026-11-24-0730.applied.md").write_text("Made up: added study block wed 2-4pm.")
check("report's in, she's ready", morning.ready(at(8, 5)))


class Script:
    def __init__(self, *texts):
        self.texts, self.asked = list(texts), []

    def __call__(self, messages, **options):
        self.asked.append(messages[0]["content"])
        return self.texts.pop(0) if len(self.texts) > 1 else self.texts[0]


GOOD = ("morning, sleepyhead\nthat zebra form is still hanging around, worth knocking out before class at 3:30\n"
        "and the poster's due dec 1, so maybe start it before the hunting trip friday\n"
        "i was up thinking about rain again. no reason. have a good one")
chat = Script("morning! your poster is due at 9am today", "- a list\n- of things", GOOD)
said = morning.write(chat, mem, at(8, 2), mind="made up journal thought about rain")
seen = chat.asked[0]
check("she reads the report's useful parts, not email", "zebra form" in seen and "private email" not in seen)
check("and what it changed, his tasks, and what's coming", "study block wed 2-4pm" in seen and "Made up poster" in seen
      and "hunting trip" in seen and "rain" in seen)
check("a made-up time or deadline is thrown out, and lists", len(chat.asked) == 3 and said == GOOD)
check("nothing good, nothing sent", morning.write(Script("ok"), mem, at(8, 2)) is None)
check("free talk is fine", morning.write(Script("good morning. nothing urgent today, honestly\n"
                                                "i hope you slept okay. i kept thinking about how quiet it gets here at night"),
                                         mem, at(8, 2)) is not None)

# like texting first: she won't text again until he answers
mem.heard("$1", "!r", "made up hi", at(7))
mem.answer([], ["made up morning"], "morning", "!r")
check("an unanswered morning text holds her other texts", not reach.allowed(mem, at(15)))

# the bot sends it once, as a "morning" text (which notifies his phone)
import random  # noqa: E402
import bot  # noqa: E402
import voice  # noqa: E402


class Says(voice.Voice):
    def chat(self, messages, **options):
        return GOOD


mem.put("room", "!r")
assistant = bot.Assistant(None, mem, Says("unix:/nowhere", random.Random(1)), "@a:test", "")
assistant.selfhood.thought = lambda now=None: None
before = len(mem.unsent())
assistant.good_morning(at(8, 2))
new = mem.unsent()[before:]
check("sent as her morning text", [r["kind"] for r in new] == ["morning"] * 4 and new[0]["body"] == "morning, sleepyhead")
check("once a day", not morning.due(mem, at(9)) and morning.due(mem, at(8, 0, 25)))

# a sense of time: today and the week in every prompt, and his older texts carry their time after a gap
import datetime as _d  # noqa: E402
told = voice.time_now(_d.datetime(2026, 11, 24, 9, 5, tzinfo=ZONE))
check("she's told the day, the hour and the week", "Tuesday, November 24, 2026, 9:05 am (morning)" in told
      and "tomorrow is Wednesday" in told and "Fri Nov 27" in told)
rows = [{"who": "aiden", "body": "made up night", "at": at(21, 40, 23)}, {"who": storage.ME, "body": "sleep well", "at": at(21, 41, 23)},
        {"who": "aiden", "body": "made up morning", "at": at(9, 0)}, {"who": storage.ME, "body": "hey", "at": at(9, 1)},
        {"who": "aiden", "body": "made up right after", "at": at(9, 2)}]
history = bot.turns(rows)
check("texts after a gap carry their time", history[0]["content"] == "[mon nov 23, 9:40pm] made up night"
      and history[2]["content"] == "[tue nov 24, 9:00am] made up morning" and history[4]["content"] == "made up right after")
check("she never writes the brackets", voice.bubbles("[tue nov 24, 9:05am] morning you") == ["morning you"])

print("morning ok" if not failed else f"{len(failed)} failed")
sys.exit(1 if failed else 0)
