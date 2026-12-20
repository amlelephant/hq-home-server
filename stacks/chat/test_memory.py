"""The assistant's nightly memory pass and profile, with a fake model. Made-up notes only.

  python3 -I -B test_memory.py
"""
import sys; sys.dont_write_bytecode = True  # no __pycache__ next to the code: install.sh copies only plain files
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "face"))
import memory  # noqa: E402
import store as storage  # noqa: E402

failed = []


def check(what, ok):
    if not ok:
        failed.append(what)
        print("FAIL", what)


class Fake:
    """Answers the tidy and profile prompts with whatever the test sets."""
    def __init__(self):
        self.tidy, self.portrait, self.prompts = {"merge": [], "done": []}, {"sections": []}, []
        self.learned, self.entry = {"remember": [], "done": []}, {"entry": ""}

    def __call__(self, messages, **options):
        prompt = messages[0]["content"]
        self.prompts.append(prompt)
        if "Read their new texts" in prompt:
            return json.dumps(self.learned)
        if "private diary" in prompt:
            return json.dumps(self.entry)
        return json.dumps(self.tidy if "Tidy them" in prompt else self.portrait)


with tempfile.TemporaryDirectory() as folder:
    s = storage.Store(str(Path(folder) / "bot.db"))
    now = time.time()
    texts = {}
    for i, body in enumerate(["my roommate is made up sam", "sam moved out, my new roommate is made up alex",
                              "i'm in made up cs 314h", "made up interview on dec 2", "i love made up ramen"], 1):
        s.heard(f"$t{i}", "!r", body, now - 7200, "")
        texts[i] = s.run("select id from messages where event=?", f"$t{i}")[0]["id"]
    s.run("update messages set answered=1")
    a = s.remember("fact", "His roommate is Sam.", {texts[1]})
    b = s.remember("fact", "His roommate is now Alex; Sam moved out.", {texts[2]})
    c = s.remember("fact", "He takes CS 314H.", {texts[3]})
    d = s.remember("open", "Interview on Dec 2.", {texts[4]})
    e = s.remember("fact", "He loves ramen.", {texts[5]})
    chat = Fake()

    check("due with notes and no profile, once quiet", memory.nightly_due(s, now))
    check("not while they're talking", not memory.nightly_due(s, now, quiet=3 * 3600))

    chat.tidy = {"merge": [{"notes": [a, b], "text": "His roommate is Alex; Sam moved out."},
                           {"notes": [c, 999], "text": "ignored: only one real note"}], "done": [c, d, 12345]}
    chat.portrait = {"sections": [
        {"name": "People", "lines": [{"text": "Roommate: Alex (Sam moved out).", "notes": [999]},  # replaced below
                                     {"text": "Made up invented friend.", "notes": [4242]}]},
        {"name": "Likes and dislikes", "lines": [{"text": "Loves ramen.", "notes": [e]}, {"text": "Loves ramen.", "notes": [e]}]},
        {"name": "School", "lines": [{"text": "In CS 314H.", "notes": [c]}]}]}
    merged = memory.tidy(s, chat, now)
    facts = {f["id"]: f for f in s.facts()}
    roommate = [f for f in facts.values() if "Alex" in f["body"]]
    check("repeats merged, newer wins", len(roommate) == 1 and a not in facts and b not in facts and merged == 2)
    check("merged note keeps both texts as sources", sorted(r["message"] for r in s.run(
        "select message from sources where fact=?", roommate[0]["id"])) == sorted([texts[1], texts[2]]))
    check("only open notes can be done", c in facts and d not in facts)
    check("a merge needs two real notes", "ignored" not in json.dumps([dict(f) for f in s.facts()]))

    chat.portrait["sections"][0]["lines"][0]["notes"] = [roommate[0]["id"]]
    lines = memory.build_profile(s, chat, now)
    text = memory.profile_text(s.profile())
    check("profile built", lines == 3 and "People:\n- Roommate: Alex" in text and "School:\n- In CS 314H." in text)
    check("lines citing no real note dropped", "invented friend" not in text)
    check("no repeated lines", text.count("Loves ramen") == 1)
    check("sections in a fixed order", text.index("People") < text.index("School") < text.index("Likes"))
    check("profile is built from notes only, not texts", all("made up" not in p for p in chat.prompts))

    context = memory.context(s, "hi", [], 10 ** 9, now)
    check("profile goes into what she knows", "Who Aiden is" in context and "Loves ramen." in context)

    s.removed("$t5")
    check("deleting a text takes its profile lines at once", "ramen" not in memory.profile_text(s.profile()))
    s.forget(c)
    check("forgetting a note takes its profile lines", "314H" not in memory.profile_text(s.profile())
          and "Alex" in memory.profile_text(s.profile()))

    memory.nightly(s, chat, now)
    check("then not again the same day", not memory.nightly_due(s, now))
    chat.portrait = "not json"
    s2 = storage.Store(str(Path(folder) / "joi2.db"))
    s2.heard("$x", "!r", "made up", now - 7200, "")
    s2.remember("fact", "Made up fact.", {s2.run("select id from messages")[0]["id"]})
    check("a broken answer leaves no profile", memory.build_profile(s2, lambda *a, **k: "{broken", now) == 0 and s2.profile() is None)

# step 2: dates, follow-ups, diary
import datetime as dt  # noqa: E402
from zoneinfo import ZoneInfo  # noqa: E402
ZONE = ZoneInfo("America/Chicago")
with tempfile.TemporaryDirectory() as folder:
    s = storage.Store(str(Path(folder) / "bot.db"))
    noon = dt.datetime(2026, 11, 20, 12, tzinfo=ZONE).timestamp()
    for i, body in enumerate(["made up interview at made up corp on tuesday", "nervous about it lol",
                              "also made up exam on dec 20"]):
        s.heard(f"$d{i}", "!r", body, noon + i * 60, "")
    s.run("update messages set answered=1")
    chat = Fake()
    chat.learned = {"done": [], "remember": [
        {"kind": "open", "text": "Interview at Made Up Corp on Nov 24.", "quote": "made up interview at made up corp", "replaces": 0, "date": "2026-11-24"},
        {"kind": "open", "text": "Exam on Dec 20.", "quote": "made up exam on dec 20", "replaces": 0, "date": "2031-01-01"},
        {"kind": "fact", "text": "Gets nervous before interviews.", "quote": "nervous about it", "replaces": 0, "date": "2026-11-24"}]}
    memory.learn(s, chat, noon + 600)
    due = {f["body"]: f["due"] for f in s.facts()}
    check("open notes keep their date", due["Interview at Made Up Corp on Nov 24."] == "2026-11-24")
    check("absurd dates dropped", due["Exam on Dec 20."] is None)
    check("facts have no date", due["Gets nervous before interviews."] is None)

    on = lambda y, m, d, h=18: dt.datetime(y, m, d, h, tzinfo=ZONE).timestamp()
    check("wishes luck on the day", "Today, for Aiden: Interview at Made Up Corp" in memory.context(s, "hey", [], 10 ** 9, on(2026, 11, 24)))
    mid = [{"at": on(2026, 11, 25) - 60, "id": 1, "body": "x", "who": "aiden"}]
    check("not in the middle of a conversation", "wondering" not in memory.context(s, "hey", mid, 10 ** 9, on(2026, 11, 25)))
    first = memory.context(s, "hey", [], 10 ** 9, on(2026, 11, 25))
    check("asks how it went after", "wondering about: Interview at Made Up Corp" in first and "ask how it went" in first)
    check("asks only once", "wondering" not in memory.context(s, "hey", [], 10 ** 9, on(2026, 11, 26)))
    s.run("update facts set asked=0")
    check("not after a week", "wondering" not in memory.context(s, "hey", [], 10 ** 9, on(2026, 12, 5)))

    chat.entry = {"entry": "He had a made up interview coming and was nervous."}
    written = memory.write_diary(s, chat, on(2026, 11, 22, 5))
    check("diary written for days with texts", written == 1 and s.run("select date from diary")[0]["date"] == "2026-11-20")
    check("diary prompt holds only that day", "made up interview" in chat.prompts[-1] and "Nov 20" in chat.prompts[-1])
    check("not written twice", memory.write_diary(s, chat, on(2026, 11, 23, 5)) == 0)
    seen = memory.context(s, "hey", mid, 10 ** 9, on(2026, 11, 22))
    check("recent diary in context", "Your diary" in seen and "Friday Nov 20: He had a made up interview" in seen)
    for i in range(10):
        s.run("insert into diary values(?,?,?)", f"2026-10-{10 + i:02d}", "Talked about made up nothing.", 0)
    s.run("insert into diary values(?,?,?)", "2026-09-01", "He adopted a made up turtle named Shelly.", 0)
    check("older days that match come back", "turtle" in memory.context(s, "how is shelly doing", mid, 10 ** 9, on(2026, 11, 22))
          and "turtle" not in memory.context(s, "hey", mid, 10 ** 9, on(2026, 11, 22)))
    s.edited("$d1", "made up edit")
    check("an edited text's day is rewritten", not s.run("select 1 from diary where date='2026-11-20'"))
    memory.write_diary(s, chat, on(2026, 11, 22, 5))
    s.removed("$d0")
    check("a deleted text's day goes", not s.run("select 1 from diary where date='2026-11-20'"))
    check("deleted text's notes gone", not any("Interview" in f["body"] for f in s.facts()))
    chat.entry = {"entry": "made up"}
    s.heard("$c", "!r", "made up crisis", on(2026, 11, 21, 12), "crisis")
    s.heard("$c2", "!r", "made up crisis two", on(2026, 11, 21, 12), "crisis")
    memory.write_diary(s, chat, on(2026, 11, 22, 5))
    check("crisis talk stays out of the diary", not s.run("select 1 from diary where date='2026-11-21'"))
    check("nightly does all three", memory.nightly(s, chat, on(2026, 11, 23, 5))[2] >= 0)

# !why: which of what went into the prompt her reply leaned on
w = storage.Store(tempfile.mktemp())
check("before any reply", "haven't answered" in memory.why(w))
exam = w.remember("open", "Made up cs314 exam on friday in the big hall", set(), "2026-12-18")
dog = w.remember("fact", "Made up dog named biscuit", set())
w.put("why_shown", json.dumps({"notes": [exam, dog], "diary": [], "texts": []}))
memory.leaned_on(w, "good luck on the cs314 exam friday. you know it")
said = memory.why(w)
check("names the note it used, with its number", f"{exam}. Made up cs314 exam" in said and "biscuit" not in said and "!forget" in said)
w.put("why_shown", json.dumps({"notes": [exam, dog], "diary": [], "texts": []}))
memory.leaned_on(w, "that sounds like a lot. how are you holding up?")
check("nothing used, says so", "nothing from my memory" in memory.why(w))

print("memory ok" if not failed else f"{len(failed)} failed")
sys.exit(bool(failed))
