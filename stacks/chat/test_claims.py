"""She never says she did something nothing did, and nothing he asks for is missed because it read like talk.

Built from a real miss (2026-12): "add a CS314 review session 12/9 at 4:00PM" got "added ... to your calendar"
with no calendar call. Fake model, fake texts.
  cd /srv/hq/face && python3 ../stacks/chat/test_claims.py
"""
import sys; sys.dont_write_bytecode = True  # no __pycache__ next to the code: install.sh copies only plain files
import json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "face"))
import random

import voice  # noqa: E402

failed = []


def check(what, ok):
    if not ok:
        failed.append(what)
        print("FAIL", what)


class Fake(voice.Voice):
    """kind: how the reading sorts his text. actions: what the action picker returns.
    replies: her drafts, in order. lies: drafts the claim check should call a claim."""
    def __init__(self, kind, actions, replies, lies=()):
        super().__init__("unix:/nowhere", random.Random(3))
        self.kind, self.actions, self.replies, self.lies = kind, actions, list(replies), set(lies)
        self.asked_claim = []

    def chat(self, messages, **options):
        ask = messages[-1]["content"]
        if "response_format" in options:
            if "did NOT do anything" in ask:
                draft = ask.split("send him:\n\n", 1)[1].split("\n\nDoes it say", 1)[0]
                self.asked_claim.append(draft)
                return json.dumps({"claims": draft in self.lies})
            if "Decide whether his newest text" in ask:
                return json.dumps({"actions": self.actions})
            return json.dumps({"kind": self.kind})
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]


ASK = "add a CS314 review session 12/9 at 4:00PM. Location is to be determined"
LIE = "added cs314 review session for 12/9 at 4:00pm to your calendar. i'll let you know if the location pops up."

# 1. the reading calls it talk, but the action check still runs and the calendar gets it
handed = []
import abilities  # noqa: E402
v = Fake("everyday", [{"action": "calendar", "task": "cs314 review session 12/9 4pm, location tbd"}], ["hm"])
said, kind = v.reply(ASK, act=lambda t: abilities.act(v.chat, t, calendar=lambda task: handed.append(task) or "on it"))
check("a calendar ask read as talk still reaches the calendar", handed == ["cs314 review session 12/9 4pm, location tbd"])
check("and she says only that she's on it", said == "on it" and kind == "command")

# 2. nothing was picked, and every draft claims it's done: none goes out
v = Fake("everyday", [], [LIE], lies={LIE})
said, kind = v.reply(ASK, act=lambda t: abilities.act(v.chat, t))
check("a claim of a calendar change nobody made never goes out", "added" not in said and said == voice.NOTHING_DONE)
check("the model was asked about it", LIE in v.asked_claim)

# 3. a lie in one draft, an honest one after: the honest one goes out
HONEST = "want me to put the cs314 review on your calendar for 12/9 at 4?"
v = Fake("everyday", [], [LIE, HONEST], lies={LIE})
said, _ = v.reply(ASK, tries=2, act=lambda t: abilities.act(v.chat, t))
check("an honest draft wins over a lying one", said == HONEST)

# 4. the server: plans aren't a look, and "found your project" without looking is a claim
FOUND = "i found your rubiks cube project in /home/amlelephant"
v = Fake("about_me", [], [FOUND, "a move classifier! what does it sort moves into?"], lies={FOUND})
said, _ = v.reply("i want to pick back up my rubiks cube move classifier and keep working on your server", tries=2,
                  act=lambda t: abilities.act(v.chat, t))
check("she doesn't say she found something she never looked for", "found" not in said)
check("the picker is told plans are talk", "only says he wants to work on something" in abilities.ASK)

# 5. plain talk with no claim words: no extra question to the model, so replies stay fast
v = Fake("wonder", [], ["oh, a thunderstorm. how loud is it there?"])
said, _ = v.reply("it's storming here", act=lambda t: abilities.act(v.chat, t))
check("plain talk isn't checked for claims", v.asked_claim == [] and "storm" in said)

# 6. the model can't answer the check: the phrase list still stands guard
check("with the check down, the phrase list still catches the old kind of claim",
      voice.Voice.claims(type("V", (), {"chat": lambda self, *a, **k: "not json"})(), "i've added it to your calendar"))

# her prompt: the long list of what she can do only when he asks for something or asks what she can do
v = Fake("everyday", [], ["x"])
check("small talk doesn't carry the abilities list", "What you can do" not in v.prompt("everyday", "hi", "Keep it small."))
check("asking for something does", "What you can do" in v.prompt("work", "add gym", "Say you can't."))
check("and asking what she is", "What you can do" in v.prompt("self", "what can you do", "Answer simply."))

print("claims", "ok" if not failed else f"FAILED {len(failed)}")
sys.exit(1 if failed else 0)
