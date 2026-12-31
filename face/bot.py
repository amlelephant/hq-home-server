"""The assistant's body: listens in Matrix, finds words with voice.py, texts like a person, remembers.

Runs with no internet. Logs say what happened, never what was said.
"""
import datetime
import re
import os
import random
import threading
import json
import time
import traceback
from pathlib import Path

import matrix
import memory
import store as storage
import abilities
import meaning
import body
import memapi
import schedule
import reach
import checkin
import look
import selfhood
import meals
import plan
import morning
import taste
import voice
import workout
import voicememo
import jobs
import deploy
from own import NAME, USER

NIGHT_QUIET = float(os.environ.get("BOT_NIGHT_QUIET", "600"))  # she tidies her memory only after this long without texts
SETTLE = float(os.environ.get("BOT_SETTLE", "2.5"))  # waits for them to finish a burst of texts
PACE = float(os.environ.get("BOT_PACE", "1"))  # 0 turns the human delays off, for tests
ALIVE = Path(os.environ.get("BOT_ALIVE", "/tmp/alive"))
CAN_END_WITHOUT_A_QUESTION = {"wonder", "silly", "win", "everyday", "affection", "opinion", "people"}
HELP = ("!profile shows what i know about you, !diary what i wrote about our last week\n"
        "!why shows what from my memory my last text leaned on\n"
        "ask me to add, move or check things on your calendar\n"
        "ask what's due, or tell me to add something to your list\n"
        "remind me at 3 to call mom, or ask what reminders you have\n"
        "turn the satisfactory or minecraft server on or off, or ask if anyone's on\n"
        "send a photo of your workout log with the caption workout and i'll log it\n"
        "send a voice memo and i'll listen to it like a text\n"
        "!memory shows what i remember\n!forget 3 erases that note\n"
        "delete any text and i forget it, plus what i learned from it\nreact 👍 or 👎 to tell me how i did\n"
        "!quiet if you'd rather i never text first, !chatty to undo it (reminders still come)")


def log(*parts):
    print(time.strftime("%F %T"), *parts, flush=True)


def where(error):
    """The error's type and line. Never its message, which could hold a text."""
    frames = traceback.extract_tb(error.__traceback__)
    return type(error).__name__ + (f" at {Path(frames[-1].filename).name}:{frames[-1].lineno}" if frames else "")


GAP = 2 * 3600  # a pause this long, and his next text carries its time


def stamp(at):
    local = datetime.datetime.fromtimestamp(at, voice.HOME)
    return f"[{local:%a %b} {local.day}, {local:%I:%M%p}] ".replace(" 0", " ").lower()


def turns(rows):
    out, last = [], None
    for row in rows:
        role = "assistant" if row["who"] == storage.ME else "user"
        body = row["body"][:1500]
        if role == "user" and (last is None or row["at"] - last >= GAP):
            body = stamp(row["at"]) + body  # so she can tell yesterday's talk from this morning's
        last = row["at"]
        if out and out[-1]["role"] == role:
            out[-1]["content"] += "\n" + body
        elif out or role == "user":  # the model wants Aiden first
            out.append({"role": role, "content": body})
    if out and out[-1]["role"] == "user":
        out.append({"role": "assistant", "content": "..."})
    return out


class Assistant:
    def __init__(self, net, store, voice, aiden, password, rng=None):
        self.net, self.store, self.voice, self.aiden = net, store, voice, aiden
        self.password, self.rng = password, rng or random.Random()
        self.wake, self.stop, self.last_new = threading.Event(), threading.Event(), 0.0
        self.broken_since, self.told = None, False
        self.learn_after = 0.0
        self.index_after = 0.0
        checkin.setup(store)
        self.self_after = time.time() + 600
        where = os.environ.get("BOT_SELF_DB", "/data/self.db")
        self.selfhood = selfhood.Self(where if Path(where).parent.is_dir() else ":memory:", voice.chat if voice else None, self.rng)
        self.on_web = False  # their last text came from the web page, which is open, so don't ping the phone

    def login(self):
        self.net.login(USER, self.password)
        self.store.put("token", self.net.token)
        self.store.put("user", self.net.user)

    def start(self):
        self.net.token, self.net.user = self.store.get("token"), self.store.get("user")
        if self.net.token:
            try:
                self.net.call("GET", "account/whoami")
            except matrix.MatrixError as error:
                if error.status != 401:
                    raise
                self.login()
        else:
            self.login()
        self.net.profile(NAME)
        if not self.store.get("room"):
            self.store.put("room", self.net.create_room(self.aiden, NAME))

    # listening

    def event(self, room, event):
        kind, content = event.get("type"), event.get("content") or {}
        if event.get("sender") != self.aiden:
            return
        number = event.get("event_id")
        if kind == "m.room.member":
            if content.get("membership") == "join" and not self.store.get("greeted"):
                self.store.put("greeted", "1")
                self.store.answer([], ["hi. there you are"], "everyday", room)
            return
        if kind == "m.room.redaction":
            target = content.get("redacts") or event.get("redacts")
            if target:
                self.store.removed(target)
            return
        relation = content.get("m.relates_to") or {}
        if kind == "m.reaction":
            self.store.run("insert into feedback values(?,?,?,?)", number, relation.get("event_id"),
                           str(relation.get("key", ""))[:20], time.time())
            return
        if kind != "m.room.message" or not number or not content:
            return
        if relation.get("rel_type") == "m.replace":
            self.store.edited(relation.get("event_id"), str((content.get("m.new_content") or {}).get("body", ""))[:4000])
            return
        self.on_web = content.get("hq.via") == "web"
        body, tag = str(content.get("body", "")).strip()[:4000], ""
        at = event.get("origin_server_ts", time.time() * 1000) / 1000
        if voicememo.is_audio(content):
            self.store.put(f"memo:{number}", json.dumps(voicememo.clip(content, at)))
            body, tag = "(sent a voice memo)", "voice"
        elif content.get("msgtype") == "m.image":
            self.store.put("photo", json.dumps(workout.photo(content, at)))
            body, tag = "(sent a photo)", "workout" if workout.WORDS.search(workout.caption(content)) else "photo"
        elif content.get("msgtype") not in ("m.text", "m.emote"):
            body, tag = "(sent something that isn't text)", "notice"
        elif workout.YES.match(body) and self.fresh_photo(at):
            tag = "workout"
        elif body.lower().startswith(("!memory", "!forget", "!help", "!profile", "!diary", "!quiet", "!chatty", "!why")):
            tag = "command"
        if body:
            self.store.heard(number, room, body, at, tag)
            self.last_new = time.monotonic()

    def hear_memo(self, row):
        """His voice memo becomes his words, then it's answered like any text. If it can't be heard, she says so."""
        memo = json.loads(self.store.get(f"memo:{row['event']}") or "null")
        self.store.put(f"memo:{row['event']}", "")
        words = ""
        if memo:
            try:
                words = voicememo.transcribe(self.net, memo)
            except (ValueError, OSError, matrix.MatrixError, *matrix.Down) as error:
                log("voice memo not heard:", where(error))
        if words:
            self.store.edited(row["event"], words)  # the words replace the placeholder everywhere, search included
            self.store.run("update messages set kind='' where id=?", row["id"])
            log("voice memo heard")  # never the words
        else:
            self.store.run("update messages set kind='notice' where id=?", row["id"])
            self.store.answer([self.store.run("select * from messages where id=?", row["id"])[0]],
                              ["i couldn't make that voice memo out. can you try again, or type it?"], "notice", row["room"])

    def fresh_photo(self, now):
        picture = json.loads(self.store.get("photo") or "null")
        return picture if picture and now - picture["at"] < workout.FRESH else None

    def read_workout(self):
        """Hands the last photo to the reader. Returns what to say right away."""
        picture = self.fresh_photo(time.time())
        if not picture:
            return "send me the photo of your log first"
        self.store.put("photo", "")  # used once, whatever happens
        try:
            job = workout.hand_off(self.net, picture)
        except ValueError as problem:
            return str(problem) if str(problem).startswith("i ") else "that photo didn't come through. send it again?"
        except (matrix.MatrixError, *matrix.Down) as error:
            log("photo download failed:", where(error))
            return "that photo didn't come through. send it again?"
        jobs = json.loads(self.store.get("jobs") or "[]")
        jobs.append({"id": job, "at": time.time(), "room": self.store.get("room")})
        self.store.put("jobs", json.dumps(jobs))
        log("workout photo handed off")
        return "on it. give me a minute to read it"

    def lately(self, before, now):
        """The last few texts both ways, her helpers' answers included, so "add it" knows what it is."""
        rows = self.store.run("select who, body from messages where id<? and at>? and kind!='crisis' order by id desc limit 6",
                              before, now - 3 * 3600)[::-1]
        return "\n".join(f"{NAME if r['who'] == storage.ME else 'Aiden'}: {r['body'][:400]}" for r in rows)

    def calendar_followup(self, text, now):
        """His answer to the calendar helper's question, sent back with the original request. None if there's no
        open question (or it's over 30 minutes old)."""
        try:
            open_ = json.loads(self.store.get("calendar_open") or "null")
        except ValueError:
            open_ = None
        if not open_ or now - open_.get("at", 0) > 30 * 60 or body.private(text):
            return None
        self.store.put("calendar_open", "")
        return self.ask_calendar(f"{open_['request']}\nYou asked him: {open_['question'][:400]}\nHis answer: {text[:1200]}")

    def look(self, text):
        """Looks around the server for his answer. A proposed change waits for his yes (edit_followup)."""
        said, change = look.run(self.voice.chat, text, self.lately(10**12, time.time()))
        self.store.put("edit_open", json.dumps({"change": change, "at": time.time()}) if change else "")
        log("looked around:", "proposed a change" if change else "answered")  # never the question or the files
        return said

    def edit_followup(self, text, now):
        """His answer to a proposed change: a clear yes sends it to hq-edit, anything else drops it.
        None if no change is waiting (or it's over 30 minutes old) and his text isn't a plain no."""
        try:
            open_ = json.loads(self.store.get("edit_open") or "null")
        except ValueError:
            open_ = None
        if not open_ or now - open_.get("at", 0) > 30 * 60:
            return None
        self.store.put("edit_open", "")
        if look.YES.match(text.strip()):
            try:
                job = look.hand_off(open_["change"])
            except OSError as error:
                log("edit hand-off failed:", where(error))
                return "i couldn't hand that change over just now, so nothing changed"
            jobs = json.loads(self.store.get("jobs") or "[]")
            jobs.append({"id": job, "at": time.time(), "room": self.store.get("room"), "kind": "edit"})
            self.store.put("jobs", json.dumps(jobs))
            return "okay, making the change"
        if re.match(r"^\W*(?:no|nope|nah|don'?t|cancel|leave it|stop)\b", text.strip(), re.I):
            return "okay, i left it alone"
        return None  # he moved on; the change is dropped and his text is answered as usual

    def plan_day(self, text, history, first, now):
        """What he should do with the rest of his day, thinking ahead. The plain list if no good plan came out."""
        context = memory.context(self.store, text, history, first, now)
        made = plan.make(self.voice.chat, text, self.store, context)
        log("plan for his day:", "made" if made else "fell back to the list")
        return abilities.Voiced(made) if made else abilities.due_list()

    def ask_meal(self, food, text):
        """Only the food words leave hq; the day comes from his own text ("yesterday")."""
        food = meals.food_only(food)
        if not food:
            return "what did you have? tell me the food and i'll log it"
        eaten = meals.day(text)
        try:
            job = meals.hand_off(food, eaten)
        except OSError as error:
            log("meal hand-off failed:", where(error))
            return "i can't reach your food log right now. try again in a bit?"
        jobs = json.loads(self.store.get("jobs") or "[]")
        jobs.append({"id": job, "at": time.time(), "room": self.store.get("room"), "kind": "meal",
                     "date": eaten.isoformat()})
        self.store.put("jobs", json.dumps(jobs))
        log("meal handed off")
        return "on it, adding that to your food log"

    def ask_calendar(self, request):
        try:
            job = schedule.hand_off(request)
        except OSError as error:
            log("calendar hand-off failed:", where(error))
            return "i can't reach your calendar right now. try again in a bit?"
        jobs = json.loads(self.store.get("jobs") or "[]")
        jobs.append({"id": job, "at": time.time(), "room": self.store.get("room"), "kind": "calendar", "request": request[:2500]})
        self.store.put("jobs", json.dumps(jobs))
        log("calendar request handed off")
        return "on it"

    def check_workouts(self):
        jobs = json.loads(self.store.get("jobs") or "[]")
        if not jobs:
            return
        left = []
        for job in jobs:
            if job.get("kind") == "meal":
                got = meals.result(job["id"])
                if got is not None or time.time() - job["at"] > meals.GIVE_UP:
                    try:
                        said = meals.log(got or {}, datetime.date.fromisoformat(job["date"]))
                    except (OSError, ValueError, KeyError):
                        said = "i couldn't get that into your food log. try again in a bit?"
                    self.store.answer([], self.in_her_words(said, "his food log").split("\n"), "relay", job["room"])
                    log("meal:", (got or {}).get("status", "no answer"))
                else:
                    left.append(job)
                continue
            if job.get("kind") == "edit":
                got = look.result(job["id"])
                if got is not None or time.time() - job["at"] > look.GIVE_UP:
                    said = str((got or {}).get("reply", ""))[:400] or "the change didn't go through, so nothing changed"
                    self.store.answer([], self.in_her_words(said, "a change to a file he approved").split("\n"), "relay", job["room"])
                    log("edit:", (got or {}).get("status", "no answer"))
                else:
                    left.append(job)
                continue
            calendar = job.get("kind") == "calendar"
            got = (schedule if calendar else workout).result(job["id"])
            if got is not None:
                said = schedule.reply(got) if calendar else workout.summary(got)
                if calendar:  # Claude's answer, told in her own words (every time, day and number kept)
                    self.store.answer([], self.in_her_words(said, "his calendar").split("\n"), "relay", job["room"])
                else:  # the sets stay exactly as logged; the line above them is hers
                    self.store.answer([], [self.with_her_lead(said)], "command", job["room"])
                if calendar:  # a question from the helper: his next text is the answer, and goes back to it
                    asked = (isinstance(got, dict) and got.get("waiting") is True or "?" in said) and job.get("request")
                    self.store.put("calendar_open", json.dumps({"request": job["request"], "question": said, "at": time.time()})
                                   if asked else "")
                log("calendar done:" if calendar else "workout read:", got.get("status") if isinstance(got, dict) else "?")
            elif time.time() - job["at"] > (schedule.GIVE_UP if calendar else workout.GIVE_UP):
                self.store.answer([], ["i couldn't get that done on your calendar. try again in a bit?" if calendar else
                                       "i couldn't get that workout read. try sending it again in a bit?"], "command", job["room"])
                log("calendar helper didn't answer" if calendar else "workout reader didn't answer")
            else:
                left.append(job)
        self.store.put("jobs", json.dumps(left))

    def take(self, data):
        rooms = data.get("rooms", {})
        for room, info in rooms.get("invite", {}).items():
            events = info.get("invite_state", {}).get("events", [])
            if any(e.get("type") == "m.room.member" and e.get("sender") == self.aiden
                   and e.get("state_key") == self.net.user for e in events):
                try:
                    self.net.join(room)
                except matrix.MatrixError as error:
                    log("could not join:", error)
        first = not self.store.get("since")
        for room, info in rooms.get("join", {}).items():
            for event in info.get("timeline", {}).get("events", []):
                if first and event.get("type") != "m.room.member":
                    continue  # with a new database, don't answer texts from before it existed
                self.event(room, event)
        # saved last: a crash before this replays events, and duplicates are ignored
        self.store.put("since", data["next_batch"])

    def listen(self):
        pause = 1
        while not self.stop.is_set():
            try:
                self.take(self.net.sync(self.store.get("since")))
                ALIVE.touch()
                self.wake.set()
                pause = 1
            except matrix.MatrixError as error:
                log("sync refused:", error)
                if error.status == 401:
                    try:
                        self.login()
                    except (matrix.MatrixError, *matrix.Down) as again:
                        log("login failed:", where(again))
                self.stop.wait(pause)
                pause = min(pause * 2, 60)
            except Exception as error:
                log("sync problem:", where(error))
                self.stop.wait(pause)
                pause = min(pause * 2, 30)

    # talking

    def quietly(self, call, *args):
        try:
            call(*args)
        except (matrix.MatrixError, *matrix.Down):
            pass  # typing and read receipts don't matter enough to retry

    def send_waiting(self):
        for row in self.store.unsent():
            if PACE and row["kind"] not in ("crisis", "command", "notice"):
                self.quietly(self.net.typing, row["room"], True)
                self.stop.wait(PACE * min(4.0, 0.6 + len(row["body"]) * 0.03))
            try:
                # a notice shows like any text, but Matrix's default rules don't notify for it.
                # crisis replies always notify
                quiet = self.on_web and row["kind"] not in ("crisis", "reach", "morning", "reminder", "sunday")  # texting first should reach his phone
                event = self.net.send(row["room"], row["body"], f"{USER}-{self.store.get('id')}-{row['id']}",
                                      "m.notice" if quiet else "m.text")
            except matrix.MatrixError as error:
                if error.status not in (403, 404):
                    raise
                event = None  # the room is gone, so let it go and don't block the next one
            self.store.was_sent(row["id"], event)
            self.quietly(self.net.typing, row["room"], False)

    def command(self, text):
        name, _, value = text.lower().partition(" ")
        if name in ("!quiet", "!chatty"):
            reach.set_quiet(self.store, name == "!quiet")
            return ("okay. i'll only text when you do" if name == "!quiet"
                    else "okay. i'll say hi now and then, and tell you when something's due")
        if name == "!memory":
            facts = self.store.facts()
            return "\n".join(f"{f['id']}. {f['body']}" for f in facts) or "nothing yet. talk to me"
        if name == "!why":
            return memory.why(self.store)
        if name == "!diary":
            rows = self.store.run("select date, body from diary where body!='' order by date desc limit 7")[::-1]
            return "\n".join(f"{r['date']}: {r['body']}" for r in rows) or "nothing yet. i write it at night"
        if name == "!profile":
            return memory.profile_text(self.store.profile()) or "nothing yet. it fills in overnight as i get to know you"
        if name == "!forget":
            value = value.strip()
            if not value.isascii() or not value.isdigit():
                return "which one? !memory shows the numbers"
            return "forgotten" if self.store.forget(int(value[:9])) else "i don't have a note with that number"
        return HELP

    def respond(self):
        rows = self.store.waiting()
        if not rows:
            return
        for row in [r for r in rows if r["kind"] == "voice"]:
            self.hear_memo(row)
        rows = self.store.waiting()
        special = [r for r in rows if r["kind"] in ("command", "notice", "workout", "photo")]
        for row in special:
            if row["kind"] == "command":
                text = self.command(row["body"])
            elif row["kind"] == "workout":
                text = self.read_workout()
            elif row["kind"] == "photo":
                text = "is that your workout log? say workout and i'll log it"
            else:
                text = "i can only read texts for now. tell me in words?"
            # answered as commands, so the photo talk stays out of what the model sees
            self.store.answer([row], [text], "command" if row["kind"] in ("workout", "photo") else row["kind"], row["room"])
        rows = [r for r in rows if r not in special]
        if not rows:
            return
        text = "\n".join(r["body"] for r in rows)[:4000]
        urgent = voice.urgent(text)
        if not urgent and jobs.gpu_paused():
            # her model is paused for one of his GPU jobs: say so once, and answer for real when it's back
            if not self.store.get("resting_said"):
                self.store.put("resting_said", "1")
                self.store.answer([], ["i'm resting while your job uses the graphics card. i'll answer as soon as it's done"],
                                  "notice", rows[-1]["room"])
            return
        if not urgent and time.monotonic() - self.last_new < SETTLE:
            return  # they may still be typing
        room, first, now = rows[-1]["room"], rows[0]["id"], time.time()
        if not urgent:
            self.quietly(self.net.read, room, rows[-1]["event"])
            self.quietly(self.net.typing, room, True)
        history = self.store.history(first)
        serious = any(r["kind"] == "crisis" and now - r["at"] < 3 * 3600 for r in history)
        try:
            followup = None if urgent or voice.CRISIS.search(text) else (self.edit_followup(text, now)
                                                                          or deploy.followup(self.store, text, now, look.YES)
                                                                          or self.calendar_followup(text, now))
            said, kind = (followup, "command") if followup else self.voice.reply(text, turns(history), self.store.recent_replies(first),
                                          context=lambda: memory.context(self.store, text, history, first, now),
                                          serious=serious, taste=lambda: taste.ratings(self.store), act=lambda asked: abilities.act(self.voice.chat, asked, self.ask_calendar, self.lately(first, now), self.look,
                                                                     self.ask_meal,
                                                                     lambda asked: self.plan_day(asked, history, first, now),
                                          {"remind": lambda task: checkin.remind(self.voice.chat, self.store, task, time.time()),
                                           "reminders": lambda task: checkin.reminders(self.store, time.time()),
                                           "unremind": lambda task: checkin.unremind(self.store, task, time.time())}))
        except Exception as error:
            log("no reply from the model:", where(error))
            self.broken_since = self.broken_since or time.monotonic()
            if not self.told and time.monotonic() - self.broken_since > 90:
                self.told = True
                self.store.answer([], ["something's wrong on my end and i can't think right now. i'll answer when i can"],
                                  "notice", room)
            self.stop.wait(3)
            return
        self.broken_since, self.told = None, False
        waiting = self.store.waiting()
        still_there = {r["id"]: r["body"] for r in waiting}
        if any(still_there.get(r["id"]) != r["body"] for r in rows):
            return  # edited or deleted while she was thinking
        if kind != "crisis":
            if len(waiting) > len(rows) and len(rows) < 6:
                return  # they texted again, so answer all of it together
        # something she did, like the task list, is one text. Talk is split into texts by line
        # code's answers, and a long retelling of a list, are one text; talk is split into texts by line
        replies = ([said] if kind == "command" or (kind == "relay" and said.count("\n") >= 3)
                   else [b for b in said.split("\n") if b])
        if (len(replies) > 1 and replies[-1].endswith("?") and kind in CAN_END_WITHOUT_A_QUESTION
                and self.rng.random() < 0.2):
            replies.pop()
        self.store.answer(rows, replies, kind, room)
        if kind not in ("command", "crisis"):
            memory.leaned_on(self.store, "\n".join(replies))

    def in_her_words(self, said, about):
        try:
            before = (self.store.run("select max(id) from messages")[0][0] or 0) + 1
            return self.voice.relay(said, about, turns(self.store.history(before))[-6:], self.store.recent_replies(before))
        except Exception as error:  # the model being down must not lose the result
            log("couldn't put it in her words:", where(error))
            return said

    def with_her_lead(self, summary):
        if not summary.startswith("got it, logged:"):
            return summary  # a problem reading it: plain words are clearer
        try:
            before = (self.store.run("select max(id) from messages")[0][0] or 0) + 1
            line = self.voice.lead("You just logged his workout from the photo he sent. The list of what you logged follows.",
                                   turns(self.store.history(before))[-4:], ())
        except Exception:
            line = None
        return line + summary[len("got it, logged:"):] if line else summary

    def check_in(self, now):
        """One of her set looks: she decides whether anything is worth a text right now. Usually it isn't."""
        if not reach.allowed(self.store, now):
            self.store.put("look_last", f"{checkin.local(now).date().isoformat()}:{checkin.local(now).hour}")
            return  # he's talking, it's late, she already texted, or he said !quiet: no look this hour
        picked = checkin.look(self.voice.chat, self.store, now)
        if not picked:
            log("check-in: nothing worth a text")
            return
        k, kind, why, must = picked
        room = self.store.get("room")
        before = (self.store.run("select max(id) from messages")[0][0] or 0) + 1
        history = self.store.history(before)
        said = self.voice.reach(why, kind, must, turns(history), self.store.recent_replies(before),
                                memory.context(self.store, why, history, before, now), taste.ratings(self.store)[1])
        if not said or not room:
            reach.skip(self.store, k)
            log("check-in: nothing good came out")
            return
        self.store.answer([], [b for b in said.split("\n") if b], "reach", room)
        reach.sent(self.store, k, now)
        log("check-in: texted about a", kind)  # the kind of reason only, never the words

    def remind_now(self, now):
        """Reminders he asked for whose time has come. Always sent, quiet or not: he asked."""
        room = self.store.get("room")
        if not room:
            return
        for row in checkin.due_reminders(self.store, now):
            late = now - row["at"] > 15 * 60  # hq was down at the time
            said = self.in_her_words(f"reminder he asked for{' (this is late, hq was down then)' if late else ''}: "
                                     f"{row['what']}", "a reminder he asked you to give him, now")
            self.store.answer([], [b for b in said.split("\n") if b], "reminder", room)
            log("reminder sent")

    def jobs_over(self):
        """Jobs he ran with hq-job ended: one text about all of them, in her words, every fact kept."""
        if not jobs.gpu_paused():
            self.store.put("resting_said", "")
        room = self.store.get("room")
        if not room or jobs.gpu_paused():
            return  # she can't find words without her model; the news waits for it to come back
        over = jobs.newly_over(self.store)
        if over:
            said = self.in_her_words(jobs.report(over), "what he ran on hq (hq-job) just ended")
            self.store.answer([], [" ".join(b.strip() for b in said.split("\n") if b.strip())], "reminder", room)  # one text, always
            log("jobs over:", *[job["state"] for job in over])

    def deploys(self, now):
        """Merged code waiting to be installed: ask him once. And how an install he okayed went."""
        room = self.store.get("room")
        if not room:
            return
        for facts, about in ((deploy.outcome(self.store), "how the install he okayed went"),
                             (deploy.news(self.store, now), "code he merged on github that needs installing; ask if you should")):
            if facts:
                said = facts if jobs.gpu_paused() else self.in_her_words(facts, about)
                self.store.answer([], [b for b in said.split("\n") if b], "reminder", room)
                log("install:", "reported" if about.startswith("how") else "offered")

    def sunday(self, now):
        room = self.store.get("room")
        if not room or reach.state(self.store)["off"]:
            self.store.put("sunday_sent", checkin.local(now).date().isoformat())
            return
        recent = self.store.recent_replies((self.store.run("select max(id) from messages")[0][0] or 0) + 1)
        said = checkin.sunday(self.voice.chat, self.store, now,
                              lambda lines: self.voice.faults(lines, "reach", recent, taste.ratings(self.store)[1]))
        if not said:
            self.store.put("sunday_next", now + 15 * 60)
            log("sunday look back: nothing good came out, trying again soon")
            return
        self.store.answer([], [b for b in said.split("\n") if b], "sunday", room)
        self.store.put("sunday_sent", checkin.local(now).date().isoformat())
        log("sunday look back: sent")

    def good_morning(self, now):
        """Her 8am text: what matters today from the admin report and his list, and a little of her."""
        room = self.store.get("room")
        if not room:
            return
        before = (self.store.run("select max(id) from messages")[0][0] or 0) + 1
        history = self.store.history(before)
        recent = self.store.recent_replies(before)
        said = morning.write(self.voice.chat, self.store, now,
                             # who he is in general, not her notes: old plans and stories don't belong in a morning text
                             ("What you know about him in general:\n" + memory.profile_text(self.store.profile())
                              if self.store.profile() else ""),
                             recent, None,
                             lambda lines: self.voice.faults(lines, "reach", recent, taste.ratings(self.store)[1]))
        if not said:
            self.store.put("morning_next", now + morning.RETRY)
            log("good morning: nothing good came out, trying again soon")
            return
        self.store.answer([], [b for b in said.split("\n") if b], "morning", room)
        self.store.put("morning_sent", datetime.datetime.fromtimestamp(now, morning.plan.ZONE).date().isoformat())
        log("good morning: sent")  # never the words

    def talk(self):
        while not self.stop.is_set():
            self.wake.wait(0.5)
            self.wake.clear()
            try:
                self.send_waiting()
                self.respond()
                self.check_workouts()
                self.send_waiting()
                now = time.time()
                self.remind_now(now)  # reminders go out even while she rests, in plain words if need be
                self.jobs_over()
                self.deploys(now)
                if jobs.gpu_paused():
                    continue  # her model is lent to one of his jobs: everything below needs it
                his = self.store.run("select max(at) from messages where who='aiden'")[0][0] or 0
                if now > self.self_after and not self.store.waiting() and now - his > selfhood.QUIET:
                    # her own time: a journal entry now and then, and now and then a look at who she's becoming
                    self.self_after = now + 600
                    if self.selfhood.due(now):
                        log("journal:", "wrote" if self.selfhood.write(self.store, now) else "nothing good came out")
                    elif self.selfhood.reflect_due(now):
                        log("portrait:", "rewritten" if self.selfhood.reflect(now) else "unchanged")
                if (not self.store.waiting() and morning.due(self.store, now, reach.state(self.store)["off"])
                        and morning.ready(now)):
                    self.good_morning(now)
                if not self.store.waiting() and checkin.look_due(self.store, now):
                    self.check_in(now)
                if not self.store.waiting() and checkin.sunday_due(self.store, now):
                    self.sunday(now)
                if now > self.learn_after and not self.store.waiting() and memory.due(self.store, now):
                    self.learn_after = now + 60
                    log("memory pass, notes changed:", memory.learn(self.store, self.voice.chat, now))
                elif now > self.learn_after and not self.store.waiting() and memory.nightly_due(self.store, now, NIGHT_QUIET):
                    self.learn_after = now + 60
                    merged, lines, days = memory.nightly(self.store, self.voice.chat, now)
                    log("nightly memory: notes tidied", merged, "profile lines", lines, "diary days", days)
                elif now > self.index_after and not self.store.waiting():
                    # whatever is new gets its meaning worked out, a few hundred at a time, between texts
                    found = meaning.index(self.store)
                    self.index_after = now + (60 if found > 0 else 600)
                    if found:
                        log("search by meaning:", "model down" if found < 0 else f"{found} indexed")
            except Exception as error:
                log("problem:", where(error))
                self.stop.wait(3)


def main():
    os.umask(0o077)
    assistant = Assistant(matrix.Matrix(os.environ.get("BOT_MATRIX", "http://matrix:8008")),
              storage.Store(os.environ.get("BOT_DB", f"/data/{USER}.db")),
              voice.Voice(os.environ.get("BOT_MODEL", "unix:/sock/llama.sock")),
              os.environ["BOT_AIDEN"],
              Path(os.environ.get("BOT_PASSWORD_FILE", f"/secrets/{USER}_password")).read_text().strip())
    while True:
        try:
            assistant.start()
            break
        except (matrix.MatrixError, *matrix.Down) as error:
            log("waiting for matrix:", where(error))
            time.sleep(5)
    if Path(memapi.SOCKET).parent.is_dir():
        memapi.serve(assistant.store)  # for the Memory page
        assistant.selfhood.serve()  # for the Self page
    log("ready")
    threading.Thread(target=assistant.talk, daemon=True).start()
    assistant.listen()


if __name__ == "__main__":
    main()
