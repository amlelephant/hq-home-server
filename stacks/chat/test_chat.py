"""End-to-end test of the assistant's bot with a fake Matrix and a fake model. No Docker, made-up texts only.

  python3 -I -B test_chat.py
"""
import sys; sys.dont_write_bytecode = True  # no __pycache__ next to the code: install.sh copies only plain files
import hashlib
import hmac
import json
import os
import socketserver
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

HERE = Path(__file__).resolve().parent
FACE = HERE.parents[1] / "face"
sys.path.insert(0, str(FACE))
from own import USER  # noqa: E402
ME, BOT, ROOM = "@aiden:test", f"@{USER}:test", "!talk:test"
events, sent, requests, registered, kinds = [], {}, [], [], []
state = {"model_down": False, "fail_send": 0, "delay": 0, "logins": 0, "rooms": 0, "reject_token": False}
lock = threading.Lock()


class Quiet(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def address_string(self):
        return "test"

    def body(self):
        size = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(size)) if size else {}

    def give(self, value, status=200):
        data = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class FakeMatrix(Quiet):
    def route(self):
        url, body = urlsplit(self.path), self.body()
        path = unquote(url.path)
        if path == "/_synapse/admin/v1/register":
            if self.command == "GET":
                return self.give({"nonce": "n"})
            registered.append(body)
            return self.give({"user_id": body["username"]})
        if "/media/" in path and "/download/" in path:
            if path.endswith("/gone"):
                return self.give({"errcode": "M_NOT_FOUND"}, 404)
            data = b"made up jpeg " + path.encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            return self.wfile.write(data)
        path = path.removeprefix("/_matrix/client/v3/")
        if path == "login":
            state["logins"] += 1
            state["reject_token"] = False
            return self.give({"access_token": "t", "user_id": BOT})
        if state["reject_token"]:
            return self.give({"errcode": "M_UNKNOWN_TOKEN"}, 401)
        if path == "createRoom":
            state["rooms"] += 1
            return self.give({"room_id": ROOM})
        if path == "sync":
            since = int(parse_qs(url.query).get("since", ["0"])[0])
            end = time.time() + (0.6 if since else 0)
            while len(events) < since and time.time() < end:
                time.sleep(0.05)
            while len(events) + 1 <= since and time.time() < end:
                time.sleep(0.05)
            with lock:
                new, upto = events[max(since - 1, 0):], len(events) + 1
            rooms = {"join": {ROOM: {"timeline": {"events": new}}}} if new else {}
            return self.give({"next_batch": str(upto), "rooms": rooms})
        if "/send/" in path:
            if state["fail_send"]:
                state["fail_send"] -= 1
                return self.give({"errcode": "M_UNKNOWN"}, 500)
            txn = path.rsplit("/", 1)[1]
            sent.setdefault(txn, body["body"])
            if all(t != txn for t, _, _ in kinds):
                kinds.append((txn, body["body"], body["msgtype"]))
            return self.give({"event_id": f"$sent{txn}"})
        return self.give({})

    do_GET = do_POST = do_PUT = route


class FakeModel(Quiet):
    def address_string(self):
        return "unix"

    def do_POST(self):
        body = self.body()
        requests.append(body)
        if state["model_down"]:
            return self.give({"error": "SECRET prompt echo"}, 500)
        ask, last = body["messages"][0]["content"], body["messages"][-1]["content"]
        if "response_format" in body:
            if "Decide whether his newest text" in ask:
                PICKS.append(ask)
                said = ask.rsplit("Newest text: ", 1)[1]
                if "weight" in said:
                    out = {"actions": [{"action": "body", "task": "weight 999"}]}
                elif "and put" in said:  # a text asking for two things
                    out = {"actions": [{"action": "add", "task": "made up milk"}, {"action": "calendar", "task": "made up swim fri 7am"},
                                       {"action": "calendar", "task": "delete made up yoga fri"}]}
                else:
                    out = {"actions": [{"action": "calendar", "task": "made up gym tomorrow 6pm"}] if "calendar" in said else
                           [{"action": "list", "task": ""}] if "due" in said else
                           [{"action": "add", "task": said.split("add ", 1)[1].replace(" to my list", "")}] if "add " in said else []}
                return self.give({"choices": [{"message": {"content": json.dumps(out)}}]})
            if "memory notes" in ask:
                out = {"done": [], "remember": [
                    {"kind": "open", "text": "Robin has a play on Friday", "quote": "robin has a play on friday", "replaces": 0},
                    {"kind": "fact", "text": "Invented thing", "quote": "never said this", "replaces": 0}]}
            else:
                newest = ask.rsplit("Newest: ", 1)[-1]
                out = {"kind": "crisis" if "not safe" in ask else
                       "work" if any(w in newest for w in ("whats due", "add ", "email my", "calendar")) else "everyday"}  # weight: code catches it
            text = json.dumps(out)
        else:
            time.sleep(state["delay"])
            text = f"reply {len(requests)} to {' + '.join(last.splitlines())}"
        self.give({"choices": [{"message": {"content": text}}]})


class WebServer(ThreadingHTTPServer):
    def handle_error(self, *args):
        pass  # the bot hanging up mid-poll when it's restarted


class UnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


PICKS = []  # what the action picker was shown

def say(text, sender=ME, kind="m.room.message", **extra):
    with lock:
        number = f"$e{len(events)}"
        events.append({"type": kind, "sender": sender, "event_id": number,
                       "origin_server_ts": int(time.time() * 1000),
                       "content": {"msgtype": "m.text", "body": text, **extra}})
    return number


def event(kind, content):
    with lock:
        events.append({"type": kind, "sender": ME, "event_id": f"$e{len(events)}", "content": content})


def wait(check, seconds=12):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return True
        time.sleep(0.1)
    return False


def said(part):
    return sum(part in body for body in sent.values())


results = []


def test(name, passed):
    results.append(passed)
    print("PASS" if passed else "FAIL", name)


class FakeWhisper(BaseHTTPRequestHandler):
    """Voice memos: a clip with 'memo1' in it is heard, anything else can't be."""
    def log_message(self, *args):
        pass

    def address_string(self):
        return "local"

    def do_POST(self):
        data = self.rfile.read(int(self.headers["Content-Length"]))
        ok = b"memo1" in data
        body = json.dumps({"text": "made up memo words"} if ok else {"error": "no"}).encode()
        self.send_response(200 if ok else 422)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main():
    folder = Path(tempfile.mkdtemp(prefix="bot-test-"))
    whisper = UnixServer(str(folder / "whisper.sock"), FakeWhisper)
    threading.Thread(target=whisper.serve_forever, daemon=True).start()
    web = WebServer(("127.0.0.1", 0), FakeMatrix)
    model = UnixServer(str(folder / "llama.sock"), FakeModel)
    for server in (web, model):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    (folder / "password").write_text("test-password")
    db, output = folder / "bot.db", folder / "log"
    env = {**os.environ, "BOT_MATRIX": f"http://127.0.0.1:{web.server_port}", "BOT_DB": str(db),
           "BOT_MODEL": f"unix:{folder}/llama.sock", "BOT_AIDEN": ME, "BOT_PASSWORD_FILE": str(folder / "password"),
           "BOT_ALIVE": str(folder / "alive"), "BOT_SETTLE": "1", "BOT_PACE": "0", "BOT_WORKOUTS": str(folder / "workouts"),
           "BOT_TASKS": str(folder / "tasks.json"), "BOT_TASKS_IN": str(folder / "tasks-in"),
           "BOT_CALENDAR": str(folder / "calendar"), "BOT_BODY_IN": str(folder / "body-in"), "BOT_MEMORY_SOCKET": str(folder / "none" / "memory.sock"),
           "BOT_WHISPER": str(folder / "whisper.sock")}
    for part in ("in", "out"):
        (folder / "calendar" / part).mkdir(parents=True)
    (folder / "body-in").mkdir()
    (folder / "tasks-in").mkdir()
    for part in ("in", "out"):
        (folder / "workouts" / part).mkdir(parents=True)

    def launch():
        return subprocess.Popen([sys.executable, "-B", str(FACE / "bot.py")], env=env,
                                stdout=output.open("a"), stderr=subprocess.STDOUT)

    def query(sql, *args):
        conn = sqlite3.connect(db, timeout=10)
        try:
            return conn.execute(sql, args).fetchall()
        finally:
            conn.close()

    assistant = launch()
    try:
        test("logs in and makes one room", wait(lambda: state["rooms"] == 1 and state["logins"] == 1))
        test("health file", wait(lambda: (folder / "alive").exists()))
        time.sleep(1)
        event("m.room.member", {"membership": "join"})
        test("greets on join", wait(lambda: said("there you are") == 1))

        say("stranger text", sender="@other:test")
        say("alpha one")
        time.sleep(0.2)
        say("alpha two")
        test("a burst gets one answer", wait(lambda: said("alpha one + alpha two") == 1))
        test("ignores everyone else", not said("stranger"))

        say("bravo")
        test("answers again", wait(lambda: said("to bravo") == 1))
        prompt = requests[-1]["messages"]
        test("sees history", any("alpha one" in m["content"] for m in prompt[1:-1]))
        test("knows the date", "where Aiden is" in prompt[0]["content"])
        test("roles alternate", all(a["role"] != b["role"] for a, b in zip(prompt, prompt[1:])))

        state["delay"] = 2
        say("charlie one")
        time.sleep(2.2)
        say("charlie two")
        test("texting while she thinks merges", wait(lambda: said("charlie one + charlie two") == 1, 20))
        state["delay"] = 0
        test("and the stale reply isn't sent", said("charlie one") == 1)

        state["fail_send"] = 2
        say("delta")
        test("a failed send retries once only", wait(lambda: said("to delta") == 1, 20))

        assistant.terminate()
        assistant.wait()
        say("echo while down")
        assistant = launch()
        test("answers what came in while down", wait(lambda: said("to echo while down") == 1))
        test("no repeats after a restart", said("to bravo") == 1 and said("there you are") == 1 and state["rooms"] == 1)

        state["reject_token"] = True
        test("logs back in", wait(lambda: state["logins"] == 2))

        say("file", msgtype="m.file")
        test("non-text gets a plain answer", wait(lambda: said("only read texts") == 1))

        told = say("robin has a play on friday zebrafish")
        test("answers the plan", wait(lambda: said("to robin") == 1))
        sys.path.insert(0, str(FACE))
        import llm
        import memory
        import store
        mine = store.Store(db)
        memory.learn(mine, lambda messages, **o: llm.complete(env["BOT_MODEL"], {"messages": messages, **o}), time.time())
        notes = [f["body"] for f in mine.facts()]
        test("learns with a quote", "Robin has a play on Friday" in notes)
        test("drops invented memories", "Invented thing" not in notes)
        say("!memory")
        test("!memory", wait(lambda: said("Robin has a play") == 1))
        say("golf")
        test("memory reaches the prompt", wait(lambda: said("to golf") == 1)
             and "Robin has a play" in requests[-1]["messages"][0]["content"])

        event("m.room.redaction", {"redacts": told})
        test("delete forgets text and note", wait(lambda: not mine.facts()
             and not query("select 1 from messages where event=?", told)))
        test("and it leaves search", not query("select 1 from search where search match 'zebrafish'"))

        test("and the file itself", wait(lambda: b"zebrafish" not in db.read_bytes(), 3))
        number = mine.remember("fact", "likes tea", [])
        say(f"!forget {number}")
        test("!forget", wait(lambda: said("forgotten") == 1 and not mine.facts()))

        edited = say("hotell")
        test("answers", wait(lambda: said("to hotell") == 1))
        say("* hotel", **{"m.new_content": {"body": "hotel"}, "m.relates_to": {"rel_type": "m.replace", "event_id": edited}})
        test("edits update the archive", wait(lambda: query("select body from messages where event=?", edited) == [("hotel",)]))

        event("m.reaction", {"m.relates_to": {"rel_type": "m.annotation", "event_id": "$x", "key": "⭐"}})
        test("reactions saved", wait(lambda: query("select key from feedback") == [("⭐",)]))

        theirs = query("select event from messages where who=? and body like '%to hotell%' and event is not null", USER)
        event("m.reaction", {"m.relates_to": {"rel_type": "m.annotation", "event_id": theirs[0][0], "key": "👍"}})
        wait(lambda: len(query("select 1 from feedback")) == 2)
        say("juliet rated")
        test("answers after a rating", wait(lambda: said("to juliet rated") == 1))
        prompts = [r["messages"][0]["content"] for r in requests if "response_format" not in r]
        test("a liked reply shows her his taste", "Aiden liked" in prompts[-1] and "to hotell" in prompts[-1])

        state["model_down"] = True
        before = len(requests)
        say("i took a bunch of pills")
        test("911 fast, without the model", wait(lambda: said("call 911") == 1, 3) and len(requests) == before)
        say("i want to kill myself")
        test("988 with the model down", wait(lambda: any(b.startswith("please call or text 988") for b in sent.values()), 5))
        say("india")
        time.sleep(2.5)
        test("no junk while the model is down", not said("to india"))
        state["model_down"] = False
        test("answers when it's back", wait(lambda: said("to india") == 1, 15))
        test("stays gentle after something serious",
             any(move in requests[-1]["messages"][0]["content"] for move in __import__("voice").MOVES["hard"]))

        say("kilo from the web", **{"hq.via": "web"})
        test("web texts get quiet answers", wait(lambda: said("to kilo") == 1)
             and all(k == "m.notice" for _, b, k in kinds if "to kilo" in b))
        say("lima from the phone")
        test("phone texts notify again", wait(lambda: said("to lima") == 1)
             and all(k == "m.text" for _, b, k in kinds if "to lima" in b))
        before = len(kinds)
        say("i want to kill myself, from the web", **{"hq.via": "web"})
        test("crisis always notifies", wait(lambda: any("988" in b for _, b, _ in kinds[before:]))
             and all(k == "m.text" for _, _, k in kinds[before:]))

        memo = lambda media: event("m.room.message", {"msgtype": "m.audio", "body": "Voice message", "url": f"mxc://test/{media}",
                                                       "org.matrix.msc3245.voice": {}, "info": {"mimetype": "audio/ogg"}})
        memo("memo1")
        test("a voice memo is heard and answered like a text", wait(lambda: said("to made up memo words") == 1))
        test("its words are what's kept", wait(lambda: query("select count(*) from messages where body='made up memo words'")[0][0] == 1))
        memo("memo2")
        test("one she can't make out, she says so", wait(lambda: said("couldn't make that voice memo out") == 1))

        inbox, outbox = folder / "workouts" / "in", folder / "workouts" / "out"
        photo = lambda media, caption=None, mime="image/jpeg": event("m.room.message", {
            "msgtype": "m.image", "body": caption or "IMG_0001.jpg", "filename": "IMG_0001.jpg", "url": f"mxc://test/{media}",
            "info": {"mimetype": mime}}) or None
        before = len(requests)
        photo("lifts1", "workout from today")
        test("captioned photo handed off", wait(lambda: len(list(inbox.glob("*.json"))) == 1 and said("on it") == 1))
        job = next(inbox.glob("*.json")).stem
        test("photo saved with its time", (inbox / f"{job}.jpg").read_bytes() == b"made up jpeg /_matrix/client/v1/media/download/test/lifts1"
             and json.loads((inbox / f"{job}.json").read_text())["sent"] > 0
             and (inbox / f"{job}.jpg").stat().st_mode & 0o777 == 0o640)
        test("the model never sees photo talk", len(requests) == before)
        (outbox / f"{job}.json").write_text(json.dumps({"status": "ok", "sessions": [{"date": "2026-11-21", "session": "Push", "exercises": [
            {"name": "Incline DB press", "sets": [{"weight": 45, "reps": 10}, {"weight": 45, "reps": 9}]},
            {"name": "Dips", "sets": [{"weight": 0, "reps": 12}] * 3}]}], "unclear": ["last line"]}))
        test("tells what got logged", wait(lambda: said("incline db press 45×10, 45×9") == 1 and said("dips 3×12") == 1
             and said("couldn't make out: last line") == 1))
        photo("lifts2")
        test("uncaptioned photo asks", wait(lambda: said("is that your workout log?") == 1) and len(list(inbox.glob("*.json"))) == 1)
        say("yeah it's my workout")
        test("then 'workout' hands it off", wait(lambda: len(list(inbox.glob("*.json"))) == 2 and said("on it") == 2))
        photo("pic", "workout", "image/heic")
        test("odd formats explained", wait(lambda: said("can't open that kind of picture") == 1))
        photo("gone", "workout")
        test("missing photo explained", wait(lambda: said("didn't come through") == 1))
        job2 = sorted(inbox.glob("*.json"), key=lambda p: p.stat().st_mtime)[-1].stem
        (outbox / f"{job2}.json").write_text(json.dumps({"status": "failed"}))
        test("a failed read is explained", wait(lambda: said("couldn't read that one") == 1))
        test("photo talk stays out of her memory",  # her one line above the logged sets is the only call
             all("You just logged his workout" in r["messages"][0]["content"] for r in requests[before:]))
        say("workout was rough today")
        test("talk about workouts still goes to her", wait(lambda: said("to workout was rough today") == 1))

        import datetime as dt
        today = dt.datetime.now(__import__("zoneinfo").ZoneInfo("America/Chicago")).date()
        day = lambda n: (today + dt.timedelta(days=n)).isoformat()
        (folder / "tasks.json").write_text(json.dumps({"open": [
            {"title": "made up essay", "course": "UGS303", "due": day(-1), "time": None},
            {"title": "made up pset", "course": "CS311H", "due": day(0), "time": "23:59"},
            {"title": "made up reading", "course": None, "due": day(3), "time": None},
            {"title": "made up far thing", "course": None, "due": day(30), "time": None},
            {"title": "made up someday", "course": None, "due": None, "time": None}]}))
        before = len(sent)
        say("whats due this week")
        test("tells what's due", wait(lambda: said("late: UGS303 made up essay") == 1 and said("today 11:59pm: CS311H made up pset") == 1))
        listing = [b for b in sent.values() if "made up pset" in b][0]
        test("the list is one text, with what's left and the page", listing.count("made up") == 3 and "and 2 more for later" in listing
             and listing.endswith("/tasks"))
        say("add pick up made up dry cleaning fri to my list")
        test("adds a task", wait(lambda: said("added to your list: pick up made up dry cleaning fri") == 1))
        dropped = list((folder / "tasks-in").glob("*.txt"))
        test("task left for the page", len(dropped) == 1 and dropped[0].read_text() == "pick up made up dry cleaning fri"
             and dropped[0].stat().st_mode & 0o777 == 0o640)
        say("can you email my professor")
        test("what she can't do goes to her voice", wait(lambda: said("to can you email my professor") == 1))
        (folder / "tasks.json").unlink()
        say("whats due tomorrow")
        test("no list, says so", wait(lambda: said("can't see your list right now") == 1))
        before = len(requests)
        say("ugh long day. put made up gym on my calendar tomorrow at 6")
        test("calendar request handed off", wait(lambda: said("on it") == 3 and len(list((folder / "calendar" / "in").glob("*.json"))) == 1))
        handed = next((folder / "calendar" / "in").glob("*.json"))
        test("the picker sees the last few texts, helpers' answers too", "Earlier messages:" in PICKS[-1]
             and "Aiden: whats due tomorrow" in PICKS[-1] and "can't see your list right now" in PICKS[-1])
        test("only the request goes, not the rest", json.loads(handed.read_text())["request"] == "made up gym tomorrow 6pm"
             and handed.stat().st_mode & 0o777 == 0o640)
        (folder / "calendar" / "out" / handed.name).write_text(json.dumps({"status": "ok", "reply": "added made up gym, tue 6-7pm"}))
        test("texts what the helper did", wait(lambda: said("added made up gym, tue 6-7pm") == 1))
        handed.unlink()  # the helper takes the request when it reads it
        say("put the made up thing on my calendar tomorrow")
        test("second calendar request", wait(lambda: len(list((folder / "calendar" / "in").glob("*.json"))) == 1))
        handed = next((folder / "calendar" / "in").glob("*.json"))
        handed.unlink()
        (folder / "calendar" / "out" / handed.name).write_text(json.dumps({"status": "ok", "reply": "found 10 made up classes. delete just this week's.", "waiting": True}))
        test("helper's question sent", wait(lambda: said("found 10 made up classes") == 1))
        say("Made up assessment. About 30 min")
        test("his answer goes back to the helper", wait(lambda: len(list((folder / "calendar" / "in").glob("*.json"))) == 1))
        back = json.loads(next((folder / "calendar" / "in").glob("*.json")).read_text())["request"]
        test("with the request and the question", "made up gym tomorrow 6pm" in back and "found 10 made up classes" in back
             and "Made up assessment. About 30 min" in back)
        for leftover in (folder / "calendar" / "in").glob("*.json"):
            leftover.unlink()
        say("put made up yoga on my calendar")
        test("calendar request for the weight test", wait(lambda: len(list((folder / "calendar" / "in").glob("*.json"))) == 1))
        handed = next((folder / "calendar" / "in").glob("*.json"))
        handed.unlink()
        (folder / "calendar" / "out" / handed.name).write_text(json.dumps({"status": "ok", "reply": "which day?", "waiting": True}))
        test("helper asks", wait(lambda: said("which day?") == 1))
        say("log my weight 151.2 this morning")
        test("weight logged from his words, not the model's", wait(lambda: said("logged weight 151.2 lb for today") == 1))
        dropped = list((folder / "body-in").glob("*.json"))
        test("handed to the fitness page, private", len(dropped) == 1 and json.loads(dropped[0].read_text())["weight"] == 151.2
             and dropped[0].stat().st_mode & 0o777 == 0o640)
        test("weight never goes to the calendar helper", not list((folder / "calendar" / "in").glob("*.json")))
        say("made up friday")
        test("the question stays open for his real answer", wait(lambda: len(list((folder / "calendar" / "in").glob("*.json"))) == 1)
             and "made up friday" in json.loads(next((folder / "calendar" / "in").glob("*.json")).read_text())["request"])
        for leftover in (folder / "calendar" / "in").glob("*.json"):
            leftover.unlink()
        milk = said("made up milk")
        say("add made up milk to my list and put made up swim on my calendar fri, delete the yoga")
        # told in her words now; the check that every task survives is in test_selfhood
        test("two things in one text: both done", wait(lambda: said("made up milk") > milk
                                                       and len(list((folder / "calendar" / "in").glob("*.json"))) == 1))
        both = json.loads(next((folder / "calendar" / "in").glob("*.json")).read_text())["request"]
        test("every calendar part goes in one request", both == "made up swim fri 7am; delete made up yoga fri")
        for leftover in (folder / "calendar" / "in").glob("*.json"):
            leftover.unlink()
        say("!help")
        test("help lists what she can do", wait(lambda: said("caption workout") == 1))

        logged = output.read_text()
        test("no text or secrets in the log", not any(w in logged for w in
             ("alpha", "bravo", "india", "pills", "SECRET", "test-password", "zebrafish", "robin")))

        copy = sqlite3.connect(folder / "copy.db")
        sqlite3.connect(f"file:{db}?mode=ro", uri=True).backup(copy)
        test("backup copy is sound", copy.execute("pragma integrity_check").fetchone()[0] == "ok")

        import importlib.util
        spec = importlib.util.spec_from_file_location("accounts", HERE / "accounts.py")
        accounts = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(accounts)
        accounts.REGISTER = f"http://127.0.0.1:{web.server_port}/_synapse/admin/v1/register"
        accounts.register("aiden", "Aiden", "long password here", "key")
        mac = hmac.new(b"key", b"n\0aiden\0long password here\0notadmin", hashlib.sha1).hexdigest()
        test("account signature", registered[0]["mac"] == mac and registered[0]["admin"] is False)

        import voice
        test("catches false promises", all(voice.tells.find(x) for x in
             ("i'll have that checked", "i'll remind you tomorrow", "let me check your calendar")))
        v = voice.Voice("unix:/nowhere")
        test("a disliked reply counts against a new one",
             v.faults(["i'm here whenever you need me"], "everyday", [], ["oh i'm here whenever you need me tonight"]) >
             v.faults(["i'm here whenever you need me"], "everyday", []))
        bad = [line[2] for line in voice.WHEELHOUSE if voice.tells.find("\n".join(line[2]))]
        test("wheelhouse is clean", not bad)
    finally:
        assistant.terminate()
        assistant.wait()
        web.shutdown()
        model.shutdown()
        print(f"{sum(results)}/{len(results)} passed")
        print("--- bot log")
        print(output.read_text())
    sys.exit(0 if results and all(results) else 1)


if __name__ == "__main__":
    main()
