"""Texting first only when it's worth it, reminders on time, the Sunday look back, and the game server switch.
Fake model, made-up data.
  cd /srv/hq/face && python3 ../stacks/chat/test_checkin.py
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
os.environ.update({"BOT_REPORTS": folder, "BOT_TASKS": f"{folder}/tasks.json", "BOT_FOOD_TODAY": f"{folder}/today.json",
                   "BOT_GAME_IN": f"{folder}/game", "BOT_STATUS": f"{folder}/status.json", "BOT_PACE": "0",
                   "BOT_JOBS": f"{folder}/jobs", "BOT_GPU": f"{folder}/gpu.json"})
os.makedirs(f"{folder}/jobs")
os.makedirs(f"{folder}/game")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "face"))
import abilities  # noqa: E402
import checkin  # noqa: E402
import reach  # noqa: E402
import store as storage  # noqa: E402
import voice  # noqa: E402

failed = []


def check(what, ok):
    if not ok:
        failed.append(what)
        print("FAIL", what)


ZONE = ZoneInfo("America/Chicago")
at = lambda d, h, m=0: dt.datetime(2026, 12, d, h, m, tzinfo=ZONE).timestamp()


class Fake(voice.Voice):
    """pick: the item number her judgment picks. texts: what she writes. when: a reminder's resolved time."""
    def __init__(self, pick=0, texts=("x",), when=None, what="call mom"):
        super().__init__("unix:/nowhere", random.Random(4))
        self.pick, self.texts, self.when, self.what, self.asked = pick, list(texts), when, what, []

    def chat(self, messages, **options):
        ask = messages[-1]["content"] if messages[-1]["role"] == "user" else messages[0]["content"]
        self.asked.append(ask)
        if "response_format" in options:
            if "judgment about texting" in ask:
                return json.dumps({"item": self.pick, "why": "made up"})
            if "asked $NAME to remind him" in ask:
                return json.dumps({"what": self.what, "when": self.when or ""})
            if "did NOT do anything" in ask:
                return json.dumps({"claims": False})
            return json.dumps({"kind": "everyday", "actions": []})
        return self.texts.pop(0) if len(self.texts) > 1 else self.texts[0]


Path(folder, "tasks.json").write_text(json.dumps({"open": [
    {"id": 1, "title": "Made up lab report", "course": "CH 999", "due": "2026-12-15", "time": "09:00"}],
    "done": [{"id": 2, "title": "Made up essay", "course": None, "done": "2026-12-12T15:00"}]}))

# the looks: set times, and nothing forced
db = storage.Store(f"{folder}/a.db")
checkin.setup(db)
check("looks only at set hours", checkin.look_due(db, at(14, 11, 5)) and not checkin.look_due(db, at(14, 12, 5)))
real, abilities.TASKS = abilities.TASKS, Path(folder, "none.json")
empty = Fake(pick=1)
check("nothing to look at, nothing asked", checkin.look(empty.chat, db, at(14, 11)) is None and empty.asked == [])
abilities.TASKS = real
check("and that hour's look is used up", not checkin.look_due(db, at(14, 11, 30)))
found = checkin.items(db, at(14, 14))
check("a task due tomorrow is an item", [i[1] for i in found] == ["task"] and "lab report" in found[0][2])
fake = Fake(pick=0)
check("she can decide nothing is worth a text", checkin.look(fake.chat, db, at(14, 14)) is None)
check("and she saw what she'd already said today", "What you already said to him today" in fake.asked[-1])
check("she picks one when it is", checkin.look(Fake(pick=1).chat, db, at(14, 17))[1] == "task")
check("a nonsense pick is nothing", checkin.look(Fake(pick=7).chat, db, at(14, 20)) is None)
db.heard("$1", "!r", "made up hello", at(10, 9))
check("days of quiet is something she may text about", "miss" in [i[1] for i in checkin.items(db, at(14, 14))])
db.remember("open", "Made up cousin's recital", set(), "2026-12-13")
note = [i for i in checkin.items(db, at(14, 14)) if i[1] == "note"]
check("asks how something went the day after", note and "recital" in note[0][2])
fake = Fake(pick=[n for n, i in enumerate(checkin.items(db, at(14, 14)), 1) if i[1] == "note"][0])
db.put("look_last", "")
checkin.look(fake.chat, db, at(14, 14))
check("a note she texted about isn't asked about again", all(f["asked"] for f in db.facts() if "recital" in f["body"]))

# the bot: a look that picks nothing sends nothing; one that picks sends one text
import bot  # noqa: E402

home = storage.Store(f"{folder}/bot.db")
home.put("room", "!r")
home.heard("$1", "!r", "made up hello", at(14, 6))
assistant = bot.Assistant(None, home, Fake(pick=0), "@a:test", "")
assistant.check_in(at(14, 11))
check("no forced text", home.unsent() == [])
assistant = bot.Assistant(None, home, Fake(pick=1, texts=["made up lab report is tomorrow at 9\nhow far along is it?"]), "@a:test", "")
assistant.check_in(at(14, 17))
check("a worthwhile one goes out as hers", [r["kind"] for r in home.unsent()] == ["reach", "reach"])

# reminders
r = storage.Store(f"{folder}/r.db")
checkin.setup(r)
said = checkin.remind(Fake(when="2026-12-14T15:00").chat, r, "remind me at 3 to call mom", at(14, 10))
check("a reminder is set, with the exact time in code's words", said == "reminder set for today at 3 pm: call mom")
check("no time: she asks", "when should i remind you" in checkin.remind(Fake(when=None).chat, r, "remind me to call mom", at(14, 10)))
check("a time gone by: she asks", "already passed" in checkin.remind(Fake(when="2026-12-14T08:00").chat, r, "x", at(14, 10)))
check("the list", "today at 3 pm: call mom" in checkin.reminders(r, at(14, 10)))
check("not before its time", checkin.due_reminders(r, at(14, 14, 59)) == [])
check("on time, once", len(checkin.due_reminders(r, at(14, 15))) == 1 and checkin.due_reminders(r, at(14, 15, 1)) == [])
checkin.remind(Fake(when="2026-12-16T09:00", what="cs314 quiz").chat, r, "x", at(14, 10))
check("cancel by name", "cs314 quiz" in checkin.unremind(r, "the quiz one", at(14, 10)) and checkin.reminders(r, at(14, 10)) == "no reminders set")

assistant = bot.Assistant(None, home, Fake(texts=["hey, it's 3. call mom"]), "@a:test", "")
home.run("insert into reminders(at, what, made) values(?,?,?)", at(14, 15), "call mom", at(14, 10))
before = len(home.unsent())
reach.set_quiet(home, True)
assistant.remind_now(at(14, 15))
check("the bot sends it even with !quiet on, since he asked", [r["kind"] for r in home.unsent()[before:]] == ["reminder"])
check("and the picker knows reminders", "remind:" in abilities.ASK and "unremind:" in abilities.ASK)

# sunday
Path(folder, "today.json").write_text(json.dumps({"week": {"weight_avg": 156.2, "weight_avg_before": 156.9, "weigh_ins": 5,
                                                            "lift_days": 4, "protein_avg": 150, "kcal_avg": 2400, "days_logged": 6}}))
check("only sunday evening", checkin.sunday_due(r, at(13, 18, 30)) and not checkin.sunday_due(r, at(13, 12))
      and not checkin.sunday_due(r, at(14, 18, 30)))
good = "you lifted four days this week. that's real\nthe lab report is due tuesday, so maybe start it tomorrow\nproud of you"
check("a made-up number is thrown out", checkin.sunday(Fake(texts=["you lifted 9 days, wow\nkeep going"]).chat, r, at(13, 18, 30)) is None)
fake = Fake(texts=[good])
check("a true one goes out", checkin.sunday(fake.chat, r, at(13, 18, 30)) == good)
check("she saw the week", "average weight 156.2" in fake.asked[0] and "Made up essay" in fake.asked[0])

# the game servers
now = dt.datetime.now().timestamp()
for name in ("satisfactory", "minecraft"):
    Path(folder, "game", name).mkdir(parents=True, exist_ok=True)
Path(folder, "status.json").write_text(json.dumps({"time": now, "satisfactory": {"value": "off", "players": None},
                                                   "minecraft": {"value": "on", "players": 0}}))
check("status of both", abilities.game("status") == "the satisfactory server is off\nthe minecraft server is on, nobody on")
check("status of one", abilities.game("minecraft status") == "the minecraft server is on, nobody on")
check("turning one on drops the word in its folder", "turning the satisfactory server on" in abilities.game("satisfactory on")
      and Path(folder, "game/satisfactory/want").read_text() == "on" and not Path(folder, "game/minecraft/want").exists())
check("on without saying which asks", abilities.game("on") == "which one, satisfactory or minecraft?")
Path(folder, "status.json").write_text(json.dumps({"time": now, "satisfactory": {"value": "on", "players": 2},
                                                   "minecraft": {"value": "off", "players": None}}))
Path(folder, "game/satisfactory/want").unlink()
check("never kicks people on her own", "2 people are on" in abilities.game("satisfactory off")
      and not Path(folder, "game/satisfactory/want").exists())
check("already on", abilities.game("satisfactory on") == "the satisfactory server is already on")
check("minecraft on says when it turns off", "3 days" in abilities.game("minecraft on")
      and Path(folder, "game/minecraft/want").read_text() == "on")
check("a stale status isn't trusted", (Path(folder, "status.json").write_text(json.dumps({"time": now - 900}))
      or True) and abilities.game("status").startswith("i can't tell"))

# jobs from hq-job
import jobs  # noqa: E402

js = storage.Store(f"{folder}/jobs.db")
job = lambda i, state, **more: Path(folder, "jobs", f"{i}.json").write_text(json.dumps(
    {"id": i, "name": "made up train", "made": now - 100, "started": now - 3700, "ended": now - 10, "state": state, "gpu": True, **more}))
job("old", "done")
check("the first look only remembers old ones", jobs.newly_over(js) == [])
job("new", "done", last="epoch 20 acc 0.93")
job("bad", "failed", code=1, last="Traceback")
job("run", "running")
fresh = sorted(j["id"] for j in jobs.newly_over(js))
check("a failed one is news right away, with the rest, once", fresh == ["bad", "new"] and jobs.newly_over(js) == [])
one = lambda i: json.loads(Path(folder, f"jobs/{i}.json").read_text())
check("the report is one line, without the output", jobs.report([one("new")]) == 'your job "made up train" finished after 1h 1m.')
check("a failed one says why", jobs.report([one("bad")])
      == 'your job "made up train" failed (exit code 1) after 1h 1m. its last line: Traceback.')
check("several are still one line", jobs.report([one("new"), one("bad")]).count("made up train") == 2
      and "\n" not in jobs.report([one("new"), one("bad")]))
job("q1", "done")
job("q2", "done", last="line one\nline two\nline three")
check("finished ones wait while more are lined up", jobs.newly_over(js) == [])
job("q1", "done", ended=now - jobs.HOLD - 60)
check("but not for too long", [j["id"] for j in jobs.newly_over(js)] == ["q1", "q2"])
job("q3", "done")
job("run", "running", made=now - 2 * 86400)
check("one left behind by a restart doesn't hold the news", [j["id"] for j in jobs.newly_over(js)] == ["q3"])
job("run", "running")
jr = storage.Store(f"{folder}/jobs-room.db")
jr.put("room", "!r")
teller = bot.Assistant(None, jr, Fake(texts=("hey",)), "@a:test", "")
teller.jobs_over()
job("q4", "failed", code=1, last="a\nb\nc")
job("q5", "done", last="a\nb\nc")
teller.in_her_words = lambda said, about: "ok so\none failed\n\nand one finished"
teller.jobs_over()
teller.jobs_over()
check("whatever she writes, he gets one text", [r["body"] for r in jr.unsent()] == ["ok so one failed and one finished"])
check("how they're going", '"made up train": running' in jobs.status() and "failed (exit code 1)" in jobs.status())
check("she can be asked", "jobs:" in abilities.ASK)
Path(folder, "gpu.json").write_text(json.dumps({"paused": True}))
rest = storage.Store(f"{folder}/rest.db")
rest.put("room", "!r")
assistant = bot.Assistant(None, rest, Fake(), "@a:test", "")
assistant.net = type("Net", (), {"read": lambda *a: None, "typing": lambda *a: None})()
rest.heard("$1", "!r", "made up hey you there", now)
bot.SETTLE = 0
assistant.respond()
assistant.respond()
check("while her model is lent out she says so once, and his text waits",
      [r["body"][:12] for r in rest.unsent()] == ["i'm resting "] and len(rest.waiting()) == 1)
Path(folder, "gpu.json").write_text(json.dumps({"paused": False}))

print("checkin ok" if not failed else f"checkin FAILED {len(failed)}")
sys.exit(1 if failed else 0)
