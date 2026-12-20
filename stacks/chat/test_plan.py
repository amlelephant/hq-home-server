"""Planning his day: she sees every open task, what's coming from her notes and this morning's report, and code
writes the real task titles. Temp folders, made-up tasks and notes, and a scripted stand-in model.

  python3 -I -B test_plan.py
"""
import sys; sys.dont_write_bytecode = True  # no __pycache__ next to the code: install.sh copies only plain files
import datetime as dt
import json
import os
import random
import tempfile
from pathlib import Path
from zoneinfo import ZoneInfo

folder = Path(tempfile.mkdtemp())
os.environ.update({"BOT_TASKS": str(folder / "tasks.json"), "BOT_REPORTS": str(folder)})
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "face"))
import abilities  # noqa: E402
import plan  # noqa: E402
import store as storage  # noqa: E402
import voice  # noqa: E402

failed = []


def check(what, ok):
    if not ok:
        failed.append(what)
        print("FAIL", what)


ZONE = ZoneInfo("America/Chicago")
now = dt.datetime(2026, 11, 23, 14, 30, tzinfo=ZONE)  # a monday afternoon
(folder / "tasks.json").write_text(json.dumps({"open": [
    {"id": 7, "title": "Made up poster, revise + print", "course": "UGS 303", "due": "2026-12-01", "time": None, "notes": "worth 25%"},
    {"id": 8, "title": "Made up reading ch 19.8", "course": "CS 314H", "due": None, "time": None, "notes": ""},
    {"id": 9, "title": "Made up HireVue", "course": None, "due": None, "time": None, "notes": ""}]}))
(folder / "2026-11-23-0700.md").write_text("## Proposed calendar changes\n1. Made up block tue 9am\n\n## Flags for Aiden\n"
                                           "- Made up zebra form overdue\n\n## Email\nmade up private email talk\n\n"
                                           "## Brief\nMade up: class 3:30-5pm today.\n")
mem = storage.Store(str(folder / "bot.db"))
mem.remember("open", "Aiden leaves for a made up vacation on Wednesday", set(), "2026-11-25")
mem.remember("open", "A made up party far away", set(), "2027-03-01")


class Script:
    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def __call__(self, messages, **options):
        self.asked.append(messages[0]["content"])
        return json.dumps(self.answer)


chat = Script({"opening": "you leave wednesday, so today and tomorrow are really all you've got before the trip.",
               "steps": [{"id": 9, "when": "now", "why": "it's been hanging over you"},
                         {"id": 999, "when": "3pm", "why": "made up task that doesn't exist"},
                         {"id": 7, "when": "after class", "why": "it's due while you're away"},
                         {"id": 0, "what": "start packing", "when": "after dinner", "why": "so wednesday is easy"},
                         {"id": 7, "when": "later", "why": "twice"}],
               "closing": "you can do this. i'll be here."})
said = plan.make(chat, "what should i be doing for the rest of the day", mem, "made up context", now)
seen = chat.asked[0]
check("she sees every open task, dated or not", all(t in seen for t in ("Made up poster", "Made up reading", "Made up HireVue"))
      and "7: UGS 303" in seen and "no date" in seen)
check("she sees what's coming from her notes, not far-off things", "wednesday" in seen.lower() and "vacation" in seen
      and "(2 days)" in seen and "made up party" not in seen)
check("she sees the useful parts of this morning's report only", "class 3:30-5pm" in seen and "zebra form" in seen
      and "private email" not in seen)
check("and the time she has", "2:30 PM" in seen and "hours are left" in seen)
lines = said.split("\n")
check("her opening thinks ahead", lines[0].startswith("you leave wednesday"))
check("tasks are named by code, made-up ones dropped, none twice", lines[1:4] == [
    "1. now: Made up HireVue, it's been hanging over you",
    "2. after class: UGS 303 Made up poster, revise + print, it's due while you're away",
    "3. after dinner: start packing, so wednesday is easy"])
check("a closing, and the link", lines[-2] == "you can do this. i'll be here." and lines[-1].endswith("/tasks"))
check("no good plan, no plan", plan.make(Script({"opening": "", "steps": [], "closing": ""}), "plan my day", mem, "", now) is None)

# routing: "what should i do" is a plan, not the due list, and what she wrote isn't retold
picker = lambda messages, **o: json.dumps({"actions": [{"action": "list", "task": ""}, {"action": "plan", "task": ""}]})
check("asking what to do picks plan, not the list", abilities.pick(picker, "what should i do today") == [("plan", "")])
done = abilities.act(picker, "what should i do today", plan=lambda t: abilities.Voiced("made up plan"))
check("a plan stays as she wrote it", isinstance(done, abilities.Voiced))


class Fake(voice.Voice):
    def chat(self, messages, **options):
        if "response_format" in options:
            return json.dumps({"kind": "work"})
        raise AssertionError("a plan must not be retold")


said, kind = Fake("unix:/nowhere", random.Random(1)).reply("what should i do today", act=lambda t: abilities.Voiced("made up plan"))
check("and goes out as is, as her own text", said == "made up plan" and kind == "relay")

# talking about what he has to do isn't asking: nothing added, she talks and may offer
os.environ["BOT_TASKS_IN"] = str(folder / "in")
(folder / "in").mkdir()
abilities.TASKS_IN = folder / "in"
adder = lambda messages, **o: json.dumps({"actions": [{"action": "add", "task": "made up: glue the panels"}]})
vent = "i just have a hard time starting it. i'll also need to put all the panels i printed onto the poster. just a lot to do"
got = abilities.act(adder, vent)
check("venting about tasks adds nothing", getattr(got, "offer", False) and not list((folder / "in").iterdir()))
got = abilities.act(adder, "made up: put the panels on my list")
check("asking does add", got.startswith("added to your list"))
dupe = lambda messages, **o: json.dumps({"actions": [{"action": "add", "task": "revise and print UGS 303 made up poster"}]})
got = abilities.act(dupe, "add revise and print the poster to my list")
check("what's already on his list isn't added twice", got
      .startswith("already on your list: UGS 303 Made up poster") and len(list((folder / "in").iterdir())) == 1)


class Talks(voice.Voice):
    def __init__(self):
        super().__init__("unix:/nowhere", random.Random(1))
        self.seen = []

    def chat(self, messages, **options):
        if "response_format" in options:
            return json.dumps({"kind": "work"})
        self.seen.append(messages[0]["content"])
        return "open-ended ones are the worst to start\nwant me to put the panels and the poster on your list?"


t = Talks()
said, kind = t.reply(vent, act=lambda text: abilities.act(adder, text))
check("she talks back instead", kind != "relay" and "worst to start" in said and "didn't ask you to add" in t.seen[-1])

# a calendar ask that reads like news still reaches the calendar, and she can't claim she did it herself
handed = []


class Chatty(voice.Voice):
    def chat(self, messages, **options):
        if "response_format" in options:
            return json.dumps({"kind": "everyday"})
        return "i've blocked out friday morning on your academic tasks from 7:00 am to 12:00 pm."


said, kind = Chatty("unix:/nowhere", random.Random(1)).reply(
    "could you block out the entire morning on friday for a made up bird hunting trip",
    act=lambda text: handed.append(text) or "on it")
check("block out friday goes to the calendar", handed and said == "on it")
check("saying she blocked it out herself is caught", "claims to act" in voice.tells.find(
    "i've blocked out friday morning on your academic tasks from 7:00 am to 12:00 pm."))

print("plan ok" if not failed else f"{len(failed)} failed")
sys.exit(1 if failed else 0)
