"""End-to-end test of the web chat with a fake Matrix. Made-up texts only.

  python3 -I -B test_web.py
"""
import http.client
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlencode, urlsplit

HERE = Path(__file__).resolve().parent
NAME = "hq.example.ts.net"  # made up
AIDEN, BOT, OTHER = (f"@{n}:{NAME}" for n in ("aiden", "testbot", "other"))
ROOM, OLD = f"!talk:{NAME}", f"!old:{NAME}"
GOOD, ORIGIN = "a/b+c=tok.en", f"https://{NAME}"
EVIL = '<script>alert(1)</script></main><p id="typing">&\'"'
tokens = {GOOD: AIDEN, "otherstoken": OTHER}
events, sync, sent, failed, bodies = [], [], {}, [], []
reacts, redactions = [], []
state = {"down": False, "logins": []}
passed = 0


def check(what, ok):
    global passed
    if not ok:
        failed.append(what)
        print("FAIL", what)
    else:
        passed += 1


def text(number, who, body, **more):
    return {"type": "m.room.message", "event_id": number, "sender": who, "origin_server_ts": 100,
            "content": {"msgtype": "m.text", "body": body, **more}}


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def give(self, value, status=200):
        data = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def route(self):
        url = urlsplit(self.path)
        size = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(size)) if size else {}
        path = unquote(url.path).removeprefix("/_matrix/client/v3/")
        if state["down"]:
            return self.give({}, 500)
        if path == "login":
            state["logins"].append(body)
            if body["password"] != "made up password":
                return self.give({}, 403)
            tokens[GOOD] = AIDEN
            return self.give({"access_token": GOOD, "user_id": AIDEN})
        token = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
        if token not in tokens:
            return self.give({}, 401)
        if path == "account/whoami":
            return self.give({"user_id": tokens[token]})
        if path == "logout":
            del tokens[token]
            return self.give({})
        if path == "joined_rooms":
            return self.give({"joined_rooms": [OLD, "!nojoi:x", ROOM]})
        if path.endswith("/joined_members"):
            return self.give({"joined": {AIDEN: {}} if "!nojoi" in path else {AIDEN: {}, BOT: {}}})
        if path.endswith("/messages"):
            if OLD in path:
                return self.give({"chunk": [{**text("$old", BOT, "WRONG ROOM"), "origin_server_ts": 5}]})
            return self.give({"chunk": events[::-1]})
        if "/send/m.reaction/" in path:
            reacts.append(body)
            return self.give({"event_id": "$reacted"})
        if "/redact/" in path:
            redactions.append(path.split("/redact/")[1].rsplit("/", 1)[0])
            return self.give({"event_id": "$redaction"})
        if "/send/" in path:
            sent.setdefault(path.rsplit("/", 1)[1], (path, body["body"]))
            bodies.append(body)
            return self.give({"event_id": "$new"})
        if path == "sync":
            query = parse_qs(url.query)
            if "since" in query:
                end = time.time() + int(query["timeout"][0]) / 1000
                while not sync and time.time() < end:
                    time.sleep(0.02)
            info = sync.pop(0) if "since" in query and sync else None
            return self.give({"next_batch": "n", "rooms": {"join": {ROOM: info}} if info else {}})
        self.give({}, 404)

    do_GET = do_POST = do_PUT = route


class Local(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("localhost", timeout=10)
        self.where = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(10)
        self.sock.connect(self.where)


class Tags(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.found, self.attrs, self.words = [], [], []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        self.found.append(tag)
        self.attrs += attrs

    def handle_data(self, data):
        self.words.append(data)


def ask(path, method="GET", form=None, token=None, origin=ORIGIN, stream=False, length=None, where=None):
    conn, headers = Local(where or SOCK), {}
    if token:
        headers["Cookie"] = f"other=1; __Host-hq={token}"
    if method == "POST":
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        if origin:
            headers["Origin"] = origin
    if length:
        headers["Content-Length"] = length
    conn.request(method, path, urlencode(form) if form else None, headers)
    reply = conn.getresponse()
    if stream:
        return conn, reply
    data = reply.read().decode()
    conn.close()
    return reply.status, reply.headers, data


def until(reply, word, seconds=8):
    got, end = b"", time.time() + seconds
    while word.encode() not in got and time.time() < end:
        more = reply.read1(65536)
        if not more:
            break
        got += more
    return got.decode()


def run(prefix):
    """prefix: what the proxy leaves on the path."""
    events[:] = [text("$1", AIDEN, "made up hello"), text("$2", BOT, EVIL), text("$3", BOT, "to be deleted"),
                 text("$4", AIDEN, "tpyo"),
                 text("$5", AIDEN, "* typo", **{"m.relates_to": {"rel_type": "m.replace", "event_id": "$4"},
                                                "m.new_content": {"body": "typo fixed"}}),
                 text("$6", BOT, "* forged", **{"m.relates_to": {"rel_type": "m.replace", "event_id": "$1"},
                                                "m.new_content": {"body": "forged edit"}}),
                 text("$7", OTHER, "stranger text"),
                 {"type": "m.reaction", "event_id": "$r1", "sender": AIDEN, "origin_server_ts": 100,
                  "content": {"m.relates_to": {"rel_type": "m.annotation", "event_id": "$2", "key": "👍"}}},
                 {"type": "m.reaction", "event_id": "$r2", "sender": OTHER, "origin_server_ts": 100,
                  "content": {"m.relates_to": {"rel_type": "m.annotation", "event_id": "$3", "key": "👎"}}},
                 {"type": "m.room.redaction", "event_id": "$8", "sender": BOT, "redacts": "$3",
                  "origin_server_ts": 100, "content": {}}]
    sync.clear()
    sent.clear()
    tokens[GOOD] = AIDEN
    home = prefix or "/"

    code, head, page = ask(home)
    check("login page", code == 200 and 'action="/chat/login"' in page and "made up" not in page)
    csp = head["Content-Security-Policy"]
    check("only hq's own script file", "default-src 'none'" in csp and "script-src 'self';" in csp and "unsafe-inline' " not in csp.split("style-src")[0]
          and "unsafe-eval" not in csp)
    check("not cached", head["Cache-Control"] == "no-store")
    code, head, js = ask(prefix + "/live.js")
    check("live script served", code == 200 and head["Content-Type"].startswith("text/javascript") and "textContent" in js
          and "innerHTML" not in js)
    for path in ("/log", "/box", "/events"):
        code, _, page = ask(prefix + path)
        check(f"{path} needs a login", code == 401 and "made up" not in page)
        check(f"{path} refuses a made-up token", ask(prefix + path, token="nope")[0] == 401)
        check(f"{path} refuses another account", ask(prefix + path, token="otherstoken")[0] == 401)
    check("home refuses a made-up token", 'action="/chat/login"' in ask(home, token="nope")[2])
    check("home refuses another account", 'action="/chat/login"' in ask(home, token="otherstoken")[2])
    check("unknown path", ask(prefix + "/../x", token=GOOD)[0] == 404)

    right = {"password": "made up password"}
    for bad in (None, "null", "http://hq", "http://hq.example.ts.net:3001", "https://evil.example"):
        check(f"post refused from {bad}", ask(prefix + "/login", "POST", right, origin=bad)[0] == 403)
        check(f"send refused from {bad}", ask(prefix + "/send", "POST", {"text": "x"}, GOOD, bad)[0] == 403)
    check("huge post refused", ask(prefix + "/login", "POST", length="999999")[0] == 413)
    code, head, _ = ask(prefix + "/login", "POST", {"password": "wrong"})
    check("wrong password", code == 403 and not head["Set-Cookie"])
    code, head, _ = ask(prefix + "/login", "POST", {**right, "username": "testbot"})
    cookie = head["Set-Cookie"]
    check("login", code == 303 and head["Location"] == "/chat" and cookie.startswith(f"__Host-hq={GOOD};"))
    check("cookie locked down", all(p in cookie for p in ("Secure", "HttpOnly", "SameSite=Lax", "Path=/;")))
    check("not kept unless asked", "Max-Age" not in cookie)
    check("only ever signs in aiden", state["logins"][-1]["identifier"]["user"] == AIDEN)
    check("stay signed in", "Max-Age=2592000" in ask(prefix + "/login", "POST", {**right, "stay": "on"})[1]["Set-Cookie"])

    page = ask(home, token=GOOD)[2]
    check("chat page", 'src="/chat/log?since=' in page and 'src="/chat/box"' in page
          and '<details class="menu">' in page and 'href="/chat/history"' in page and 'class="sub"' not in page)
    check("live chat with a no-script fallback", '<script src="/chat/live.js" defer>' in page and "<noscript><iframe" in page
          and 'id="live"' in page and "<script>" not in page)
    since = int(re.search(r'/chat/log\?since=(\d+)', page)[1])
    check("starts 15 minutes back", abs(since - (time.time() - 900) * 1000) < 5000)
    check("tab icon, allowed by the policy", 'rel="icon" href="data:image/svg+xml' in page)
    conn, reply = ask(prefix + f"/log?since={since}", token=GOOD, stream=True)
    fresh = until(reply, "<main", 3) + until(reply, "zzz-never", 1)
    check("a new visit starts clean", "made up hello" not in fresh and "typo" not in fresh and reply.status == 200)
    conn.close()
    conn, reply = ask(prefix + "/log?since=junk", token=GOOD, stream=True)
    check("bad start shows everything", "made up hello" in until(reply, "made up hello"))
    conn.close()
    time.sleep(1)  # let those two streams notice they're closed before the live tests feed the fake sync
    code, _, page = ask(prefix + "/history", token=GOOD)
    tags = Tags(page)
    check("history lists everything", code == 200 and "made up hello" in page and "typo fixed" in page and "tpyo" not in page)
    check("history hides deleted", "to be deleted" not in page)
    check("history escapes", "script" not in tags.found and EVIL in "".join(tags.words))
    check("history has the header", "aria-current=page>Chat" in page and "<h2>" in page)
    page = ask(prefix + "/history?q=HELLO", token=GOOD)[2]
    check("search finds, any case", "made up hello" in page and "typo fixed" not in page and "1 found" in page)
    check("search miss", "0 found" in ask(prefix + "/history?q=zebrafish", token=GOOD)[2])
    check("odd from ignored", ask(prefix + "/history?from=%3Cx%3E", token=GOOD)[0] == 200)
    check("history needs a login", 'action="/chat/login"' in ask(prefix + "/history")[2])

    conn, reply = ask(prefix + "/events?since=0", token=GOOD, stream=True)
    feed = until(reply, "typo fixed")
    ops = [json.loads(line[6:]) for line in feed.splitlines() if line.startswith("data: ")]
    shown = {o["show"]: o for o in ops if "show" in o}
    hidden_ids = {o["hide"] for o in ops if "hide" in o}
    check("live feed", reply.headers["Content-Type"].startswith("text/event-stream") and ops[0] == {"reset": True}
          and "retry: 3000" in feed)
    check("live feed: texts as plain text", any(o["text"] == EVIL for o in shown.values()))
    check("live feed: deletes and edits", any(o["text"] == "to be deleted" and n in hidden_ids for n, o in shown.items())
          and any(o["text"] == "typo fixed" and n not in hidden_ids for n, o in shown.items()))
    check("live feed: only the two of you", "stranger text" not in feed and "forged edit" not in feed)
    names = {o["event"]: n for n, o in shown.items() if "event" in o}
    rates = [o for o in ops if "rate" in o]
    check("live feed: her texts can be rated, his can't", "$2" in names and all(o["side"] == "bot" for o in shown.values() if "event" in o))
    check("live feed: his rating shows, no one else's", rates == [{"rate": names["$2"], "value": "up"}])
    conn.close()
    time.sleep(1)

    conn, reply = ask(prefix + "/log", token=GOOD, stream=True)
    page = until(reply, "typo fixed")
    tags = Tags(page)
    check("history", "made up hello" in page and reply.status == 200)
    check("texts can't become tags", "script" not in tags.found and tags.attrs.count(("id", "typing")) == 1)
    check("shown exactly as typed", EVIL in "".join(tags.words))
    check("no handlers", not any(name.startswith("on") for name, _ in tags.attrs))
    check("newest room", "WRONG ROOM" not in page)
    check("edit shown", "typo fixed" in page and "* typo" not in page)
    check("can't edit the other's text", "forged edit" not in page)
    check("only the two of you", "stranger text" not in page)
    def hidden(body):
        found = re.search(r'id="(\w+)" dir="auto">' + re.escape(body) + "<", page)
        return found and f"#{found[1]}{{display:none}}" in page
    check("deleted text hidden", hidden("to be deleted"))
    check("old wording hidden", hidden("tpyo"))
    check("fixed wording visible", not hidden("typo fixed"))
    check("doesn't reload while open", 'http-equiv="refresh"' not in page)

    sync.append({"ephemeral": {"events": [{"type": "m.typing", "content": {"user_ids": [BOT]}}]}})
    check("typing shows", "#typing{display:block}" in until(reply, "display:block"))
    sync.append({"timeline": {"events": [text("$9", BOT, "made up live reply"), text("$1", AIDEN, "made up hello")]},
                 "ephemeral": {"events": [{"type": "m.typing", "content": {"user_ids": []}}]}})
    live = until(reply, "display:none}</style>")
    check("live reply", "made up live reply" in live)
    check("no repeats", "made up hello" not in live)
    sync.append({"timeline": {"events": [{"type": "m.room.redaction", "event_id": "$10", "sender": AIDEN,
                                         "content": {"redacts": "$9"}}]}})
    check("live delete", "display:none" in until(reply, "display:none"))
    sync.append({"timeline": {"limited": True, "events": []}})
    check("reloads after a gap", until(reply, "</html>").endswith("</html>"))
    conn.close()

    page = ask(prefix + "/box", token=GOOD)[2]
    txn = re.search(r'name="txn" value="(\w+)"', page)[1]
    form = {"txn": txn, "text": "made up question"}
    code, head, _ = ask(prefix + "/send", "POST", form, GOOD)
    check("send", code == 303 and head["Location"] == "/chat/box")
    ask(prefix + "/send", "POST", form, GOOD)
    check("double submit sends once", len(sent) == 1)
    path, body = next(iter(sent.values()))
    check("sent to the right room", ROOM in path and body == "made up question")
    check("marked as from the web", bodies[-1].get("hq.via") == "web")
    check("send needs a login", ask(prefix + "/send", "POST", form)[0] == 401)
    check("no other account sends", ask(prefix + "/send", "POST", form, "otherstoken")[0] == 401)

    reacts.clear(), redactions.clear()
    code = ask(prefix + "/rate", "POST", {"event": "$2", "value": "down"}, GOOD)[0]
    check("rate: the old rating is taken back, the new one sent", code == 204 and redactions == ["$r1"]
          and reacts == [{"m.relates_to": {"rel_type": "m.annotation", "event_id": "$2", "key": "👎"}}])
    reacts.clear(), redactions.clear()
    code = ask(prefix + "/rate", "POST", {"event": "$3", "value": ""}, GOOD)[0]
    check("rate: clearing sends nothing new, and leaves others' reactions", code == 204 and not reacts and not redactions)
    check("rate: only her texts", ask(prefix + "/rate", "POST", {"event": "$1", "value": "up"}, GOOD)[0] == 404)
    check("rate: odd values refused", ask(prefix + "/rate", "POST", {"event": "$2", "value": "love"}, GOOD)[0] == 400
          and ask(prefix + "/rate", "POST", {"event": "<x>", "value": "up"}, GOOD)[0] == 400)
    check("rate: needs a login", ask(prefix + "/rate", "POST", {"event": "$2", "value": "up"})[0] == 401
          and ask(prefix + "/rate", "POST", {"event": "$2", "value": "up"}, "otherstoken")[0] == 401)
    check("rate: only from this page", ask(prefix + "/rate", "POST", {"event": "$2", "value": "up"}, GOOD, "https://evil.example")[0] == 403)
    check("rate: nothing sent when refused", not reacts)

    state["down"] = True
    code, _, page = ask(prefix + "/send", "POST", {"txn": "0" * 32, "text": 'keep "this"'}, GOOD)
    check("failed send keeps the text", code == 503 and "keep &quot;this&quot;" in page)
    code, _, page = ask(prefix + "/log", token=GOOD)
    check("retries when Matrix is down", code == 503 and "refresh" in page)
    state["down"] = False

    code, head, _ = ask(prefix + "/logout", "POST", token=GOOD)
    check("sign out", code == 303 and "Max-Age=0" in head["Set-Cookie"] and GOOD not in tokens)
    check("old cookie is dead", ask(prefix + "/log", token=GOOD)[0] == 401)


def run_tasks():
    tokens[GOOD] = AIDEN
    t = lambda path, *a, **k: ask(path, *a, where=TASKS, **k)
    code, head, page = t("/")
    check("tasks ask for a login", code == 200 and 'action="/tasks/login"' in page and "Poster" not in page)
    check("tasks refuse a made-up token", 'action="/tasks/login"' in t("/", token="nope")[2])
    check("tasks refuse another account", 'action="/tasks/login"' in t("/", token="otherstoken")[2])
    for path in ("/add", "/toggle", "/remove"):
        check(f"{path} needs a login", t(path, "POST", {"text": "x", "id": "1"})[0] == 401)
        check(f"{path} refused from another site", t(path, "POST", {"text": "x", "id": "1"}, GOOD, "https://evil.example")[0] == 403)
    code, head, _ = t("/login", "POST", {"password": "made up password"})
    check("tasks sign-in", code == 303 and head["Location"] == "/tasks" and "Path=/;" in head["Set-Cookie"])
    page = t("/", token=GOOD)[2]
    check("imported open tasks", all(w in page for w in ("Read ch 19.8", "Poster presentation", "Multivar + Gov Test out")))
    check("imported due date", "Mon Dec 1" in page or "Tue Dec 1" in page or "Dec 1" in page)
    check("old done tasks not listed", "Fold laundry" not in page)
    check("course shown apart", '<span class="course">CS314H</span>' in page)
    code, head, _ = t("/add", "POST", {"text": EVIL + " fri 5pm"}, GOOD)
    check("add", code == 303 and head["Location"].startswith("/tasks?added="))
    page = t(head["Location"].removeprefix("/tasks") or "/", token=GOOD)[2]
    tags = Tags(page)
    check("task text can't become tags", "script" not in tags.found and EVIL.split(" fri")[0] in "".join(tags.words))
    check("says what it understood", "Added" in page and "5 PM" in page)
    number = re.search(r'name="id" value="(\d+)"><button class="box" aria-label="Done: ' + re.escape(EVIL.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;").replace("'", "&#x27;")), page)
    check("row has its own id", bool(number))
    if number:
        t("/toggle", "POST", {"id": number[1]}, GOOD)
        page = t("/", token=GOOD)[2]
        check("done moves it down", "Done this week" in page and f'class=done><form method="post" action="/tasks/toggle"><input type="hidden" name="id" value="{number[1]}"' in page)
        t("/toggle", "POST", {"id": number[1]}, GOOD)
        t("/remove", "POST", {"id": number[1]}, GOOD)
        check("remove", number[1] not in re.findall(r'name="id" value="(\d+)"', t("/", token=GOOD)[2]))
    number = re.search(r'href="/tasks/(\d+)">.{0,80}Poster presentation', t("/", token=GOOD)[2])[1]
    code, _, page = t(f"/{number}", token=GOOD)
    check("task page", code == 200 and 'name="notes"' in page and "Dec 1, 2026" in page and 'value="UGS303"' in page)
    check("task page needs a login", 'action="/tasks/login"' in t(f"/{number}")[2] and "Poster" not in t(f"/{number}")[2])
    check("missing task", t("/99999", token=GOOD)[0] == 404)
    edit = {"id": number, "title": "Poster presentation", "due": "12/3 9pm", "course": "ugs 303", "notes": EVIL + "\nbring tape"}
    check("save refused from another site", t("/save", "POST", edit, GOOD, "https://evil.example")[0] == 403)
    check("save needs a login", t("/save", "POST", edit)[0] == 401)
    code, head, _ = t("/save", "POST", edit, GOOD)
    check("save", code == 303 and head["Location"] == f"/tasks/{number}")
    page = t(f"/{number}", token=GOOD)[2]
    tags = Tags(page)
    check("new date kept", "Dec 3, 2026 9pm" in page and 'value="UGS303"' in page)
    check("notes kept and harmless", "script" not in tags.found and EVIL in "".join(tags.words) and "bring tape" in page)
    lst = t("/", token=GOOD)[2]
    check("list shows the change", "· notes" in lst and "Thu Dec 3, 9 PM" in lst)
    code, _, page = t("/save", "POST", {**edit, "due": "whenever", "notes": "typed but not saved"}, GOOD)
    check("bad date says so, keeps what was typed", code == 400 and "read that date" in page and "typed but not saved" in page)
    check("and changes nothing", "bring tape" in t(f"/{number}", token=GOOD)[2])
    t("/save", "POST", {**edit, "due": ""}, GOOD)
    check("blank due clears it", "No date" in t(f"/{number}", token=GOOD)[2] and "Someday" in t("/", token=GOOD)[2])
    code, head, _ = t("/toggle", "POST", {"id": number, "back": "1"}, GOOD)
    check("done from the task page stays there", head["Location"] == f"/tasks/{number}" and "Not done" in t(f"/{number}", token=GOOD)[2])
    t("/toggle", "POST", {"id": number, "back": "1"}, GOOD)
    export = json.loads(Path(EXPORT).read_text())
    check("export has open tasks", any(o["title"] == "Read ch 19.8" for o in export["open"]))
    check("export follows edits", any(o["title"] == "Poster presentation" and o["due"] is None for o in export["open"]))
    code, _, page = t("/admin", token=GOOD)
    tags = Tags(page)
    check("admin page lists reports, folded", code == 200 and page.count("<details>") == 2 and "<details open" not in page)
    check("newest first", page.index("Sun Nov 22, 7:30 AM") < page.index("Sat Nov 21, 7:30 AM"))
    check("report markdown shown as headings and lists", "<h3>Proposed calendar changes</h3>" in page and "<ol><li>create" in page)
    check("report text can't become tags", "script" not in tags.found and not any(n.startswith("on") for n, _ in tags.attrs))
    check("no apply button", "/tasks/admin/apply" not in page and "Apply" not in page)
    check("same header everywhere", all('aria-current=page>' + n in p and "<nav>" in p for n, p in (
        ("Admin", page), ("Tasks", t("/", token=GOOD)[2]), ("Chat", ask("/", token=GOOD)[2]))))
    for name, p in (("tasks", t("/", token=GOOD)[2]), ("chat", ask("/", token=GOOD)[2])):
        bar, menu = p.split("<nav>")[1].split("</nav>")[0], p.split('<details class="menu">')[1].split("</details>")[0]
        check(f"admin and media are in the {name} menu, not the bar", "Admin" not in bar and "Media" not in bar
              and 'href="/tasks/admin"' in menu and 'href="/watch"' in menu)
    check("admin page needs a login", "Proposed" not in t("/admin")[2])
    req = os.path.join(os.path.dirname(EXPORT), "..", "requests")
    check("run now refused from another site", t("/admin/run", "POST", {}, GOOD, "https://evil.example")[0] == 403)
    check("run now needs a login", t("/admin/run", "POST", {})[0] == 401)
    check("apply is gone", t("/admin/apply", "POST", {"r": "2026-11-22-0730"}, GOOD)[0] == 404 and not os.listdir(req))
    check("run now asks", t("/admin/run", "POST", {}, GOOD)[0] == 303 and os.path.exists(os.path.join(req, "run"))
          and os.stat(os.path.join(req, "run")).st_mode & 0o777 == 0o640)
    check("then shows it's running", "Running now" in t("/admin", token=GOOD)[2] and "Run now</button>" not in t("/admin", token=GOOD)[2])
    check("pressing twice asks once", t("/admin/run", "POST", {}, GOOD)[0] == 303 and os.listdir(req) == ["run"])
    os.remove(os.path.join(req, "run"))
    Path(os.path.dirname(EXPORT), "..", "reports", "2026-11-22-0730.applied.md").write_text("Applied Sun\n\n1. done " + EVIL)
    page = t("/admin", token=GOOD)[2]
    check("shows the changes made", "changes made" in page and "<h3>Changes made</h3>" in page and "script" not in Tags(page).found)
    check("bad id ignored", t("/toggle", "POST", {"id": "1 or 1=1"}, GOOD)[0] == 303)
    check("chat cookie works on tasks too", t("/", token=GOOD)[0] == 200 and "Sign out" in t("/", token=GOOD)[2])
    code, head, _ = t("/logout", "POST", token=GOOD)
    check("tasks sign out", code == 303 and head["Location"] == "/tasks" and GOOD not in tokens)


def run_fitness():
    tokens[GOOD] = AIDEN
    f = lambda path, *a, **k: ask(path, *a, where=FIT, **k)
    check("fitness socket is private", os.stat(FIT).st_mode & 0o777 == 0o600)
    for path in ("/", "/dashboard", "/log", "/fitness/log"):
        code, _, page = f(path)
        check(f"fitness {path} asks for a login", code == 200 and 'action="/fitness/login"' in page and "Weight" not in page)
    check("fitness refuses another account", 'action="/fitness/login"' in f("/", token="otherstoken")[2])
    check("fitness unknown page", f("/nope", token=GOOD)[0] == 404)
    check("weight needs a login", f("/weight", "POST", {"weight": "150"})[0] == 401)
    check("weight refused from another site", f("/weight", "POST", {"weight": "150"}, GOOD, "https://evil.example")[0] == 403)
    for path in ("/", "/dashboard", "/history", "/log"):
        code, _, page = f(path, token=GOOD)
        check(f"fitness {path} opens", code == 200 and "aria-current=page>Fitness" in page)
    code, head, _ = f("/weight", "POST", {"weight": "150.4"}, GOOD)
    check("weight saved", code == 303 and head["Location"].startswith("/fitness/log?saved=weight"))
    check("saved line", "Weight saved." in f("/log?saved=weight", token=GOOD)[2])
    check("weight shows on the home page", "150.4 lb" in f("/", token=GOOD)[2])
    code, _, page = f("/weight", "POST", {"weight": "heavy"}, GOOD)
    check("bad weight explained", code == 400 and "should be a number" in page)
    code, _, page = f("/meal", "POST", {"what": "made up wrap", "kcal": "500", "protein": "30"}, GOOD)
    check("meal saved", code == 303 and "made up wrap" in f("/today", token=GOOD)[2])
    home = f("/", token=GOOD)[2]
    check("fitness opens on the dashboard, the rest in the menu", "Lift days this week" in home
          and all(f'href="/fitness/{p}"' in home for p in ("today", "log", "history")) and 'class="sub"' not in home)
    meal = re.search(r'name="kind" value="meal"><input type="hidden" name="id" value="(\d+)"', f("/log", token=GOOD)[2])
    check("meal removed", meal and f("/remove", "POST", {"kind": "meal", "id": meal[1]}, GOOD)[0] == 303
          and "made up wrap" not in f("/", token=GOOD)[2])
    check("remove ignores junk", f("/remove", "POST", {"kind": "days", "id": "1"}, GOOD)[0] == 303)
    check("fitness unknown form", f("/drop", "POST", {}, GOOD)[0] == 404)
    code, head, _ = f("/logout", "POST", token=GOOD)
    check("fitness sign out", code == 303 and head["Location"] == "/fitness")


memory_posts = []
MEMORY = {"profile": {"built": 1795300000, "sections": [{"name": "People", "lines": [{"text": "Made up sister " + EVIL, "notes": [1]}]}]},
          "notes": [{"id": 1, "kind": "fact", "body": "Made up fact " + EVIL, "due": None, "at": 1, "by_hand": False},
                    {"id": 2, "kind": "open", "body": "Made up concert", "due": "2026-12-05", "at": 2, "by_hand": True}],
          "diary": [{"date": "2026-11-20", "body": "Made up day " + EVIL}]}


class FakeMemory(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def address_string(self):
        return "unix"

    def reply(self, value, status=200):
        data = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.reply(MEMORY)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        memory_posts.append((self.path, body))
        self.reply({"error": "empty"} if body.get("body") == "refuse me" else {"ok": True}, 400 if body.get("body") == "refuse me" else 200)


def run_memory():
    tokens[GOOD] = AIDEN
    import socketserver
    code, _, page = ask("/memory")
    check("memory page needs a login", 'action="/chat/login"' in page and "Made up" not in page)
    code, _, page = ask("/memory", token=GOOD)
    check("memory down says so", code == 503 and "can't be reached" in page)

    class Unix(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
        daemon_threads = True
    server = Unix(MEMSOCK, FakeMemory)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    code, _, page = ask("/memory", token=GOOD)
    tags = Tags(page)
    check("memory page shows all three", code == 200 and "Made up sister" in page and "Made up fact" in page
          and "Made up day" in page and "Coming up" in page and 'value="2026-12-05"' in page)
    check("memory page escapes", "script" not in tags.found and not any(n.startswith("on") for n, _ in tags.attrs))
    check("memory page has the links", 'href="/chat/memory" aria-current=page>Memory' in page and 'href="/chat"' in page)
    for action, form, want in (("note-add", {"body": "made up new", "kind": "open", "due": "2026-12-01"},
                                ("/note/add", {"body": "made up new", "kind": "open", "due": "2026-12-01"})),
                               ("note-edit", {"id": "1", "body": "made up edit", "due": ""}, ("/note/edit", {"id": 1, "body": "made up edit", "due": ""})),
                               ("note-forget", {"id": "2"}, ("/note/forget", {"id": 2})),
                               ("profile-forget", {"section": "People", "line": "0"}, ("/profile/forget", {"section": "People", "line": 0})),
                               ("diary-edit", {"date": "2026-11-20", "body": "made up"}, ("/diary/edit", {"date": "2026-11-20", "body": "made up"})),
                               ("diary-forget", {"date": "2026-11-20"}, ("/diary/forget", {"date": "2026-11-20"}))):
        code, head, _ = ask(f"/memory/{action}", "POST", form, GOOD)
        check(f"{action} goes to the assistant", code == 303 and head["Location"] == "/chat/memory" and memory_posts[-1] == want)
    before = len(memory_posts)
    check("memory forms refused from another site", ask("/memory/note-forget", "POST", {"id": "1"}, GOOD, "https://evil.example")[0] == 403)
    check("memory forms need a login", ask("/memory/note-forget", "POST", {"id": "1"})[0] == 401)
    check("odd values never reach her", ask("/memory/note-forget", "POST", {"id": "x"}, GOOD)[0] == 400 and len(memory_posts) == before)
    code, _, page = ask("/memory/note-add", "POST", {"body": "refuse me"}, GOOD)
    check("her refusal is shown", code == 400 and "Nothing changed" in page)
    check("unknown memory action", ask("/memory/drop", "POST", {}, GOOD)[0] == 404)
    server.shutdown()
    server.server_close()


def run_self():
    """The Self page, against the assistant's real journal code on a throwaway database."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "face"))
    import selfhood
    code, _, page = ask("/self")
    check("self page needs a login", 'action="/chat/login"' in page)
    check("self page down says so", ask("/self", token=GOOD)[0] == 503)
    me = selfhood.Self(":memory:", None)
    me.run("insert into journal(at, door, body) values(?,?,?)", 1795300000, "x", "made up first thought " + EVIL)
    me.run("insert into journal(at, door, body) values(?,?,?)", 1795310000, "x", "made up second thought")
    me.run("insert into portraits(at, body) values(?,?)", 1795320000, "made up newer me")
    server = me.serve(SELFSOCK)
    code, _, page = ask("/self", token=GOOD)
    tags = Tags(page)
    check("self page shows her portrait, the old one and her journal", code == 200 and "made up newer me" in page
          and "Earlier (1)" in page and "still finding out" in page and "made up second thought" in page)
    check("self page escapes", "script" not in tags.found and not any(n.startswith("on") for n, _ in tags.attrs))
    check("self page is in the menu", 'href="/chat/self" aria-current=page>Self' in page and "Sign out" in page)
    check("the old More page goes to the chat", ask("/more", token=GOOD)[1].get("Location") == "/chat")
    first = me.run("select id from journal order by id")[0][0]
    check("forget refused from another site", ask("/self/forget", "POST", {"id": str(first)}, GOOD, "https://evil.example")[0] == 403)
    check("forget needs a login", ask("/self/forget", "POST", {"id": str(first)})[0] == 401)
    check("odd ids refused", ask("/self/forget", "POST", {"id": "x"}, GOOD)[0] == 400)
    code, head, _ = ask("/self/forget", "POST", {"id": str(first)}, GOOD)
    check("forget an entry, and the portrait built on it", code == 303 and head["Location"] == "/chat/self"
          and len(me.run("select 1 from journal")) == 1 and me.portrait() == selfhood.FIRST)
    server.shutdown()
    server.server_close()


def run_links():
    sys.path.insert(0, str(HERE))
    import server as web
    got = web.linked('see https://hq.example.ts.net/fitness/today. and <b>x</b>')
    check("links are clickable", got == 'see <a href="https://hq.example.ts.net/fitness/today" target="_blank" '
          'rel="noopener noreferrer">https://hq.example.ts.net/fitness/today</a>. and &lt;b&gt;x&lt;/b&gt;')
    tags = Tags(web.linked('x https://a.test/"onmouseover="alert(1) javascript:alert(1) (https://b.test/p?q=1&r=2)'))
    check("a link can't carry a handler, and only http(s) links", not any(n.startswith("on") for n, _ in tags.attrs)
          and [v for n, v in tags.attrs if n == "href"] == ["https://a.test/", "https://b.test/p?q=1&r=2"])
    js = (HERE / "live.js").read_text()
    check("live.js never sets HTML", "innerHTML" not in js and "insertAdjacentHTML" not in js and "createTextNode" in js)
    js = (HERE / "books.js").read_text()
    check("books.js never sets HTML", "innerHTML" not in js and "insertAdjacentHTML" not in js and "outerHTML" not in js)
    js = (HERE / "watch.js").read_text()
    check("watch.js never sets HTML", "innerHTML" not in js and "insertAdjacentHTML" not in js and "outerHTML" not in js)
    js = (HERE / "photos.js").read_text()
    check("photos.js never sets HTML", "innerHTML" not in js and "insertAdjacentHTML" not in js and "outerHTML" not in js)


run_links()


def run_theme():
    import server as web
    from datetime import datetime
    at = lambda h, m=0: datetime(2026, 11, 23, h, m, tzinfo=web.HOME_ZONE)
    check("dark from 6pm to 8am, light between", [web.dark_now(at(h, m)) for h, m in
          ((17, 59), (18, 0), (23, 30), (2, 0), (7, 59), (8, 0), (12, 0))] == [False, True, True, True, True, False, False])
    night = web.page('<p>my note about #fff and color-scheme:light</p><svg><circle fill="#111" stroke="#fff"/></svg>',
                     ".x{color:#777}", dark=True)
    check("at night the palette is dark", "background:#151515" in night and "color-scheme:dark" in night
          and ".x{color:#8a8a8a}" in night and 'fill="#e4e4e4" stroke="#151515"' in night)
    check("what he wrote is never changed", "my note about #fff and color-scheme:light" in night)
    day = web.page("<p>x</p>", dark=False)
    check("by day it's as before", "background:#fff;color:#111;color-scheme:light" in day)
    every = web.CSS + web.tasklist.CSS + web.fitness.CSS + web.books.CSS + web.photos.CSS + web.watch.CSS + web.LOG_CSS
    missing = {c.lower() for c in web.COLOR.findall(every)} - set(web.DARK)
    check("every color on the site has a dark one", not missing)


run_theme()
def run_quick():
    """The iPhone Shortcut: a key in the header, text in, her answer out."""
    def quick(body, key=GOOD, kind="application/x-www-form-urlencoded"):
        conn = Local(SOCK)
        headers = {"Content-Type": kind, **({"Authorization": f"Bearer {key}"} if key else {})}
        conn.request("POST", "/quick", body.encode(), headers)
        r = conn.getresponse()
        return r.status, r.read().decode()
    tokens[GOOD] = AIDEN
    check("no key, no entry", quick("text=hi", key=None)[0] == 401)
    check("a wrong key is told to make a new one", "make a new one" in quick("text=hi", key="nope")[1])
    check("empty text", quick("text=")[0] == 400)
    events.append({**text("$new", AIDEN, "made up weight 150"), "origin_server_ts": 900})
    events.append({**text("$q1", BOT, "made up logged 150"), "origin_server_ts": 950})
    status, said = quick("text=made+up+weight+150")
    check("sent as his, and her answer comes back", status == 200 and said == "made up logged 150"
          and any(b.get("hq.via") == "shortcut" and b.get("body") == "made up weight 150" for b in bodies))
    del events[-2:]
    status, said = quick(json.dumps({"text": "made up json"}), kind="application/json")
    check("json works too, and no answer in time is just sent", status == 200 and said.startswith("sent"))
    page = ask("/shortcut", token=GOOD)[2]
    check("the shortcut page has the steps", "Get Contents of URL" in page and "/chat/quick" in page)
    check("making a key needs the password", "Wrong password" in ask("/shortcut", "POST", {"password": "nope"}, token=GOOD)[2])


BOOK, OTHER_BOOK = "11111111-2222-3333-4444-555555555555", "99999999-2222-3333-4444-555555555555"
BOOKS_KEY = "made.up.key-for-the-tests-only"
SOUND = bytes(range(256)) * 40
shelf = {"down": False, "saved": [], "keys": set(), "at": 130.0, "finished": False}


class FakeShelf(BaseHTTPRequestHandler):
    """Audiobookshelf, as much of it as the pages use."""
    def log_message(self, *args):
        pass

    def give(self, value, status=200, kind="application/json", extra=()):
        data = value if isinstance(value, bytes) else json.dumps(value).encode()
        self.send_response(status)
        for k, v in (("Content-Type", kind), ("Content-Length", str(len(data))), *extra):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def item(self, full):
        about = {"title": "Made up book " + EVIL, "authorName": "Made up author " + EVIL, "narratorName": "Made up reader " + EVIL,
                 "descriptionPlain": "Made up blurb " + EVIL}
        media = {"metadata": about, "duration": 200.0, "coverPath": "/x/cover.jpg"}
        if full:
            media["tracks"] = [{"ino": "71", "startOffset": 0, "duration": 120.0}, {"ino": "72", "startOffset": 120.0, "duration": 80.0}]
            media["chapters"] = [{"title": f"0{n}_made-up", "start": (n - 1) * 50.0, "end": n * 50.0} for n in range(1, 5)]
        return {"id": BOOK, "mediaType": "book", "updatedAt": 7, "media": media}

    def do_GET(self):
        shelf["keys"].add(self.headers.get("Authorization"))
        path = urlsplit(self.path).path
        if shelf["down"]:
            return self.give({}, 500)
        if path == "/api/libraries":
            return self.give({"libraries": [{"id": "pods", "mediaType": "podcast"}, {"id": "lib", "mediaType": "book"}]})
        if path == "/api/libraries/lib/items":
            return self.give({"results": [self.item(False)]})
        if path == "/api/me":
            return self.give({"mediaProgress": [{"libraryItemId": BOOK, "episodeId": None, "currentTime": shelf["at"], "isFinished": shelf["finished"], "lastUpdate": 5}]})
        if path == f"/api/items/{BOOK}":
            return self.give(self.item(True))
        if path == f"/api/items/{BOOK}/cover":
            return self.give(b"made up picture", kind="image/jpeg")
        if path == f"/api/items/{BOOK}/file/72":
            return self.give(b"<script>", kind="text/html")
        if path == f"/api/items/{BOOK}/file/71":
            part = re.fullmatch(r"bytes=(\d+)-(\d+)", self.headers.get("Range") or "")
            if not part:
                return self.give(SOUND, kind="audio/mp4")
            a, b = int(part[1]), int(part[2])
            return self.give(SOUND[a:b + 1], 206, "audio/mp4", [("Content-Range", f"bytes {a}-{b}/{len(SOUND)}")])
        self.give({}, 404)

    def do_PATCH(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if shelf["down"]:
            return self.give({}, 500)
        shelf["saved"].append((self.path, body))
        self.give(b"OK", kind="text/plain")


def run_books():
    tokens[GOOD] = AIDEN
    b = lambda path, *a, **k: ask(path, *a, where=BOOKS, **k)

    def raw(path, method="GET", body=None, token=GOOD, origin=ORIGIN, headers=()):
        conn = Local(BOOKS)
        conn.request(method, path, body, {**({"Cookie": f"__Host-hq={token}"} if token else {}), **({"Origin": origin} if origin else {}), **dict(headers)})
        reply = conn.getresponse()
        return reply.status, reply.headers, reply.read()
    check("books socket is private", os.stat(BOOKS).st_mode & 0o777 == 0o600)
    for path in ("/", "/audiobooks", f"/book/{BOOK}"):
        code, _, page = b(path)
        check(f"books {path} asks for a login", code == 200 and 'action="/audiobooks/login"' in page and "Made up" not in page)
    check("books refuse another account", "Made up" not in b("/", token="otherstoken")[2])
    for path in (f"/state/{BOOK}", f"/cover/{BOOK}", f"/audio/{BOOK}/71"):
        check(f"{path[:6]} needs a login", raw(path, token=None)[0] == 401 and raw(path, token="otherstoken")[0] == 401)
    code, head, page = b("/", token=GOOD)
    tags = Tags(page)
    check("books page lists the book and his place", code == 200 and "Made up book" in page and "Continue listening" in page and "1 min left" in page)
    check("book details can't become tags", tags.found.count("script") == 1 and "alert(1)</script>" not in page and not any(n.startswith("on") for n, _ in tags.attrs))
    check("only our own script, pictures and sound", "script-src 'self'" in head["Content-Security-Policy"] and "media-src 'self'" in head["Content-Security-Policy"])
    check("other pages allow no sound", "media-src" not in ask("/", token=GOOD, where=FIT)[1]["Content-Security-Policy"])
    code, _, page = b(f"/book/{BOOK}", token=GOOD)
    check("book page: chapters, his place, file names tidied", code == 200 and page.count('data-at="') == 4 and "Chapter 3, 1 min left" in page
          and '<li class="now"><button data-play' in page and "_made-up" not in page and Tags(page).found.count("script") == 1)
    code, _, data = raw(f"/state/{BOOK}")
    state = json.loads(data)
    check("the player gets files, chapters and place", code == 200 and state["at"] == 130 and [t["ino"] for t in state["tracks"]] == ["71", "72"] and len(state["chapters"]) == 4)
    check("the key never reaches the browser", BOOKS_KEY.encode() not in data and BOOKS_KEY not in page and shelf["keys"] == {f"Bearer {BOOKS_KEY}"})
    code, head, data = raw(f"/cover/{BOOK}?v=7")
    check("cover", code == 200 and data == b"made up picture" and "private" in head["Cache-Control"])
    code, head, data = raw(f"/audio/{BOOK}/71", headers={"Range": "bytes=100-299"})
    check("a piece of sound", code == 206 and data == SOUND[100:300] and head["Content-Range"] == f"bytes 100-299/{len(SOUND)}")
    check("all the sound", raw(f"/audio/{BOOK}/71")[2] == SOUND)
    check("only sound comes through as sound", raw(f"/audio/{BOOK}/72")[0] == 404)
    check("odd paths", all(raw(p)[0] == 404 for p in ("/nope", "/book/1", f"/book/{BOOK}/x", f"/audio/{BOOK}/../71", f"/audio/{BOOK}/x", f"/state/{OTHER_BOOK}")))
    place = lambda body, **k: raw("/place", "POST", json.dumps(body), headers={"Content-Type": "application/json"}, **k)[0]
    check("saving a place needs a login and this page", place({"id": BOOK, "at": 5}, token=None) == 401
          and place({"id": BOOK, "at": 5}, origin="https://evil.example") == 403 and not shelf["saved"])
    check("place saved", place({"id": BOOK, "at": 50.0, "finished": False}) == 204 and shelf["saved"][-1] == (f"/api/me/progress/{BOOK}",
          {"currentTime": 50.0, "duration": 200.0, "progress": 0.25, "isFinished": False}))
    check("never past the end", place({"id": BOOK, "at": 9999}) == 204 and shelf["saved"][-1][1]["currentTime"] == 200)
    count = len(shelf["saved"])
    check("odd places refused", all(place(x) == 400 for x in ({"id": BOOK, "at": -1}, {"id": BOOK, "at": float("nan")}, {"id": "../me", "at": 1}, {"at": 1}, [], "x"))
          and len(shelf["saved"]) == count)
    code, head, _ = b("/finished", "POST", {"id": BOOK, "value": "1"}, GOOD)
    check("mark finished", code == 303 and head["Location"] == f"/audiobooks/book/{BOOK}" and shelf["saved"][-1][1]["isFinished"] is True)
    shelf["finished"] = True
    page = b(f"/book/{BOOK}", token=GOOD)[2]
    check("a finished book can be started again", "Listen again" in page and "Mark not finished" in page and "Continue listening" not in b("/", token=GOOD)[2])
    shelf["finished"], shelf["down"] = False, True
    code, _, page = b("/", token=GOOD)
    check("vault off: says so, and the player knows", code == 503 and "reach the audiobooks" in page and place({"id": BOOK, "at": 5}) == 503)
    shelf["down"] = False
    check("then it comes back", b("/", token=GOOD)[0] == 200)
    code, head, _ = b("/logout", "POST", token=GOOD)
    check("books sign out", code == 303 and head["Location"] == "/audiobooks" and GOOD not in tokens)


PIC, CLIP, NONE, ALBUM, PERSON = (f"{n}{n}{n}{n}{n}{n}{n}{n}-2222-3333-4444-555555555555" for n in "abcde")
PHOTOS_KEY = "madeUpPhotosKeyForTheTestsOnly"
immich = {"down": False, "keys": set(), "asked": [], "connections": 0}


class FakeImmich(FakeShelf):
    """Immich, as much of it as the pages use. Anything that changes something isn't here, so using it would fail a test."""
    protocol_version = "HTTP/1.1"  # keeps connections open, like the real one

    def setup(self):
        immich["connections"] += 1
        super().setup()

    def do_PATCH(self):
        immich["asked"].append(("PATCH", self.path, None))
        self.give({}, 403)

    do_PUT = do_DELETE = do_PATCH

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        immich["asked"].append(("POST", self.path, body))
        if self.path == "/api/search/smart":
            return self.give({"assets": {"items": [self.asset(PIC, "IMAGE")]}})
        if self.path == "/api/download/archive":  # no length: the zip is made while it's sent
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            return self.wfile.write(b"b\r\nmade up zip\r\n0\r\n\r\n")
        self.give({}, 403)

    def asset(self, number, kind):
        return {"id": number, "type": kind, "duration": None if kind == "IMAGE" else 65000, "localDateTime": "2025-12-31T09:00:00+00:00",
                "originalFileName": 'Made up "é"\r\nX-Evil: 1.heic', "people": [{"name": "Made up person " + EVIL}],
                "exifInfo": {"city": "Made up town", "model": "Made up camera", "exifImageWidth": 40, "exifImageHeight": 30, "fileSizeInByte": 2500000}}

    def do_GET(self):
        immich["keys"].add(self.headers.get("x-api-key"))
        immich["asked"].append(("GET", self.path, None))
        url = urlsplit(self.path)
        ask, path = {k: v[0] for k, v in parse_qs(url.query).items()}, url.path
        if immich["down"]:
            return self.give({}, 500)
        if path == "/api/timeline/buckets":
            return self.give([{"timeBucket": "2026-12-01", "count": 2}, {"timeBucket": "2026-11-01", "count": 0}])
        if path == "/api/timeline/bucket":
            return self.give({"id": [PIC, CLIP], "isImage": [True, False], "duration": [None, 65000],
                              "fileCreatedAt": ["2026-12-05T03:00:00", "2026-12-01T12:00:00.000Z"], "localOffsetHours": [-6, 5.5]})
        if path == "/api/memories":
            return self.give([{"type": "on_this_day", "data": {"year": 2024}, "assets": [self.asset(PIC, "IMAGE")]}, {"type": "other", "data": {}, "assets": []}])
        if path == "/api/albums":
            return self.give([{"id": ALBUM, "albumName": "Made up album " + EVIL, "assetCount": 2, "albumThumbnailAssetId": PIC, "endDate": "2026-12-05"},
                              {"id": NONE, "albumName": "Made up empty", "assetCount": 0}])
        if path == "/api/search/person":
            return self.give([{"id": PERSON, "name": "Made up person " + EVIL}])
        if path == f"/api/people/{PERSON}":
            return self.give({"id": PERSON, "name": "Made up person " + EVIL})
        if path == f"/api/assets/{PIC}":
            return self.give(self.asset(PIC, "IMAGE"))
        if path in (f"/api/assets/{PIC}/thumbnail", f"/api/people/{PERSON}/thumbnail"):
            return self.give(f'made up {ask.get("size", "face")}'.encode(), kind="image/webp")
        if path == f"/api/assets/{CLIP}/thumbnail":
            return self.give(b"<script>", kind="text/html")
        if path == f"/api/assets/{PIC}/original":
            return self.give(SOUND, kind="image/heic")
        if path == f"/api/assets/{CLIP}/video/playback":
            a, b = (int(x) for x in re.fullmatch(r"bytes=(\d+)-(\d+)", self.headers["Range"]).groups())
            return self.give(SOUND[a:b + 1], 206, "video/mp4", [("Content-Range", f"bytes {a}-{b}/{len(SOUND)}")])
        self.give({}, 400)


def run_photos():
    tokens[GOOD] = AIDEN
    p = lambda path, *a, **k: ask(path, *a, where=PHOTOS, **k)

    def raw(path, method="GET", body=None, token=GOOD, origin=ORIGIN, headers=()):
        conn = Local(PHOTOS)
        conn.request(method, path, body, {**({"Cookie": f"__Host-hq={token}"} if token else {}), **({"Origin": origin} if origin else {}), **dict(headers)})
        reply = conn.getresponse()
        return reply.status, reply.headers, reply.read()
    check("photos socket is private", os.stat(PHOTOS).st_mode & 0o777 == 0o600)
    for path in ("/", "/albums", "/?q=dog", f"/?album={ALBUM}", f"/original/{PIC}", f"/zip/{ALBUM}"):
        code, _, page = p(path)
        check(f"photos {path[:10]} asks for a login", code == 200 and 'action="/photos/login"' in page and "Made up" not in page)
    check("photos refuse another account", "December" not in p("/", token="otherstoken")[2])
    for path in (f"/small/{PIC}", f"/large/{PIC}", f"/video/{CLIP}", f"/face/{PERSON}", "/month/2026-12", f"/about/{PIC}"):
        check(f"{path[:7]} needs a login", raw(path, token=None)[0] == 401 and raw(path, token="otherstoken")[0] == 401)
    check("nothing was asked of Immich without a login", not immich["asked"])
    code, head, page = p("/", token=GOOD)
    check("photos by month, with this day in other years", code == 200 and 'data-month="2026-12" data-count="2"' in page and "On this day" in page and "ago</b><span>1 photo<" in page)
    check("only our own script, pictures and video", "script-src 'self'" in head["Content-Security-Policy"] and "media-src 'self'" in head["Content-Security-Policy"])
    code, _, data = raw("/month/2026-12")
    check("a month: length, and the time where it was taken", json.loads(data) == [[PIC, 0, "2026-12-04T21:00:00"], [CLIP, 65000, "2026-12-01T17:30:00"]])
    check("archived and locked photos stay out", all("visibility=timeline" in x[1] for x in immich["asked"] if "/timeline/" in x[1]))
    for path in (f"/?album={ALBUM}", f"/?person={PERSON}", "/?favorites=1", "/?q=" + "dog", "/albums"):
        code, _, page = p(path, token=GOOD)
        tags = Tags(page)
        check(f"{path[:6]} page, and names can't become tags", code == 200 and tags.found.count("script") == 1 and "alert(1)</script>" not in page
              and not any(n.startswith("on") for n, _ in tags.attrs))
    page = p("/albums", token=GOOD)[2]
    check("albums, without the empty one", "Made up album" in page and "2 photos" in page and "Made up empty" not in page)
    raw(f"/month/2026-12?album={ALBUM}")
    check("an album's months are the album's", f"albumId={ALBUM}" in immich["asked"][-1][1])
    page = p("/?q=dog", token=GOOD)[2]
    check("search finds people and photos", "Made up person" in page and "Closest matches" in page and PIC in page
          and ("POST", "/api/search/smart", {"query": "dog", "size": 200}) in immich["asked"])
    code, _, data = raw(f"/about/{PIC}")
    rows = dict(json.loads(data)["rows"])
    check("details", code == 200 and rows["Place"] == "Made up town" and rows["Camera"] == "Made up camera" and rows["Size"] == "40 × 30 · 2.5 MB")
    code, head, data = raw(f"/small/{PIC}")
    check("small picture, kept by the browser", code == 200 and data == b"made up thumbnail" and "private" in head["Cache-Control"])
    check("large picture and face", raw(f"/large/{PIC}")[2] == b"made up preview" and raw(f"/face/{PERSON}")[2] == b"made up face")
    check("only pictures come through as pictures", raw(f"/small/{CLIP}")[0] == 404)
    code, head, data = raw(f"/video/{CLIP}", headers={"Range": "bytes=100-299"})
    check("a piece of video", code == 206 and data == SOUND[100:300] and head["Content-Range"] == f"bytes 100-299/{len(SOUND)}")
    code, head, data = raw(f"/original/{PIC}")
    check("download: the original, under its own name, and the name can't add a header", code == 200 and data == SOUND and "X-Evil" not in head
          and unquote(head["Content-Disposition"]).startswith("attachment; filename*=UTF-8''Made up \"é\"") and head["Cache-Control"] == "no-store")
    download = lambda ids, **k: raw("/download", "POST", urlencode({"ids": ids}), headers={"Content-Type": "application/x-www-form-urlencoded"}, **k)
    code, head, data = download(f"{PIC},{CLIP}")
    check("several as one zip", code == 200 and data == b"made up zip" and head["Content-Disposition"].endswith(".zip")
          and immich["asked"][-1] == ("POST", "/api/download/archive", {"assetIds": [PIC, CLIP]}))
    code, head, data = raw(f"/zip/{ALBUM}")
    check("a whole album as one zip", code == 200 and data == b"made up zip" and "Made%20up%20album" in head["Content-Disposition"])
    count = len(immich["asked"])
    check("a zip needs a login and this page", b"made up zip" not in download(PIC, token=None)[2] and download(PIC, origin="https://evil.example")[0] == 403
          and all(download(x)[0] == 400 for x in ("", "../x", f"{PIC},x", ",".join([PIC] * 5001))) and len(immich["asked"]) == count)
    check("odd paths", all(raw(x)[0] == 404 for x in ("/nope", "/small/1", f"/small/{PIC}/x", f"/small/{PIC}/../x", "/month/2026-13", "/month/2026-12-01",
                                                      "/?album=../x", f"/month/2026-12?person=1", "/albums/x", "/zip/x", f"/about/{NONE}")))
    check("it can't change anything", all(raw(f"/{x}/{PIC}", "POST", "a=1")[0] == 404 for x in ("small", "original", "delete"))
          and {x[0] for x in immich["asked"]} == {"GET", "POST"} and {x[1] for x in immich["asked"] if x[0] == "POST"} == {"/api/search/smart", "/api/download/archive"})
    for where, name, app in ((BOOKS, "books.js", "audiobooks"), (PHOTOS, "photos.js", "photos"), (WATCH, "watch.js", "watch")):
        got = [ask(x, where=where) for x in (f"/{name}", f"/{app}/{name}")]  # tailscale serve strips the first part
        check(f"{name} loads, with and without the page's name in front", all(code == 200 and "javascript" in head["Content-Type"]
              and body == (HERE / name).read_text() for code, head, body in got))
    check("the key never reaches the browser", immich["keys"] == {PHOTOS_KEY} and PHOTOS_KEY not in page and PHOTOS_KEY.encode() not in raw("/photos.js")[2])
    before, done = immich["connections"], []
    crowd = [threading.Thread(target=lambda: done.append(raw(f"/small/{PIC}")[0])) for _ in range(120)]
    [t.start() for t in crowd], [t.join() for t in crowd]
    check("a page of pictures at once", done == [200] * 120)
    before = immich["connections"]
    check("connections to vault are reused", all(raw(f"/small/{PIC}")[0] == 200 for _ in range(10)) and immich["connections"] == before)
    immich["down"] = True
    code, _, page = p("/", token=GOOD)
    check("vault off: says so", code == 503 and "reach the photos on vault" in page and raw(f"/small/{PIC}")[0] == 503)
    immich["down"] = False
    check("then it comes back", p("/", token=GOOD)[0] == 200)
    code, head, _ = p("/logout", "POST", token=GOOD)
    check("photos sign out at once, pictures too", code == 303 and head["Location"] == "/photos" and GOOD not in tokens and raw(f"/small/{PIC}")[0] == 401)


fake_shelf = ThreadingHTTPServer(("127.0.0.1", 0), FakeShelf)
fake_shelf.daemon_threads = True
threading.Thread(target=fake_shelf.serve_forever, daemon=True).start()
FILM, OLD_FILM, SERIES, EP1, EP2, NOTHING = (x * 32 for x in "abcdef")
WATCH_KEY = "0123456789abcdef0123456789abcdef"
jelly = {"down": False, "keys": set(), "asked": [], "at": 0, "played": False}


class FakeJellyfin(FakeShelf):
    """Jellyfin, as much of it as the pages use."""
    protocol_version = "HTTP/1.1"

    def film(self, number, kind="Movie", box="mp4", video="h264", sound="aac", **more):
        streams = [{"Type": "Subtitle", "Index": 0, "IsTextSubtitleStream": True, "Language": "eng", "LocalizedLanguage": "English " + EVIL},
                   {"Type": "Subtitle", "Index": 3, "IsTextSubtitleStream": False, "Language": "fra"},
                   {"Type": "Video", "Index": 1, "Codec": video, "BitDepth": 8}, {"Type": "Audio", "Index": 2, "Codec": sound}]
        return {"Id": number, "Type": kind, "Name": f"Made up {number[0]} " + EVIL, "RunTimeTicks": 6000 * 10**7, "ProductionYear": 2001, "Overview": "Made up plot " + EVIL,
                "Genres": ["Drama " + EVIL], "People": [{"Name": "Made up actor " + EVIL, "Role": "x", "Type": "Actor"}], "ImageTags": {"Primary": "abc"}, "BackdropImageTags": ["d"],
                "UserData": {"PlaybackPositionTicks": jelly["at"] * 10**7 if number == FILM else 0, "Played": jelly["played"] and number == FILM},
                "MediaSources": [{"Container": box, "Path": f"/media/movies/Made up {number[0]} é.{box}", "Size": 5_000_000_000, "MediaStreams": streams}], **more}

    def episode(self, number, n):
        return self.film(number, "Episode", SeriesId=SERIES, SeriesName="Made up show " + EVIL, ParentIndexNumber=n, IndexNumber=1)

    def note(self, body=None):
        jelly["keys"].add(self.headers.get("Authorization"))
        jelly["asked"].append((self.command, self.path, body))
        if jelly["down"]:
            self.give({}, 500)
        return not jelly["down"]

    def do_POST(self):
        size = int(self.headers.get("Content-Length") or 0)
        if self.note(json.loads(self.rfile.read(size)) if size else None):
            self.give({})

    do_DELETE = do_PATCH = do_PUT = do_POST

    def do_GET(self):
        if not self.note():
            return
        url = urlsplit(self.path)
        path, ask = url.path, parse_qs(url.query)
        if path == "/Items":
            return self.give({"Items": [self.film(FILM), self.film(OLD_FILM, box="mkv", video="mpeg2video", sound="ac3"), self.film(SERIES, "Series")]})
        if path == "/UserItems/Resume":
            return self.give({"Items": [self.film(FILM)] if jelly["at"] else []})
        if path == "/Shows/NextUp":
            return self.give({"Items": [self.episode(EP2, 2)]})
        if path == f"/Shows/{SERIES}/Episodes":
            return self.give({"Items": [self.episode(EP1, 1), self.episode(EP2, 2)]})
        found = {FILM: lambda: self.film(FILM), OLD_FILM: lambda: self.film(OLD_FILM, box="mkv", video="mpeg2video", sound="ac3"), SERIES: lambda: self.film(SERIES, "Series"),
                 EP1: lambda: self.episode(EP1, 1), EP2: lambda: self.episode(EP2, 2), NOTHING: lambda: {"Id": NOTHING, "Type": "Folder"}}
        if path[7:] in found:
            return self.give(found[path[7:]]())
        if path in (f"/Items/{FILM}/Images/Primary", f"/Items/{FILM}/Images/Backdrop"):
            return self.give(b"made up " + path[-8:].encode(), kind="image/webp")
        if path == f"/Videos/{FILM}/{FILM}/Subtitles/0/Stream.vtt":
            return self.give(b"WEBVTT made up", kind="text/vtt; charset=utf-8")
        if path == f"/Videos/{OLD_FILM}/stream":
            return self.give(b"<script>", kind="text/html")
        if path in (f"/Videos/{FILM}/stream", f"/Items/{FILM}/Download"):
            part = re.fullmatch(r"bytes=(\d+)-(\d+)", self.headers.get("Range") or "")
            if not part:
                return self.give(SOUND, kind="video/mp4")
            a, b = int(part[1]), int(part[2])
            return self.give(SOUND[a:b + 1], 206, "video/mp4", [("Content-Range", f"bytes {a}-{b}/{len(SOUND)}")])
        self.give({}, 404)


def run_watch():
    tokens[GOOD] = AIDEN
    w = lambda path, *a, **k: ask(path, *a, where=WATCH, **k)

    def raw(path, method="GET", body=None, token=GOOD, origin=ORIGIN, headers=()):
        conn = Local(WATCH)
        conn.request(method, path, body, {**({"Cookie": f"__Host-hq={token}"} if token else {}), **({"Origin": origin} if origin else {}), **dict(headers)})
        reply = conn.getresponse()
        return reply.status, reply.headers, reply.read()
    check("watch socket is private", os.stat(WATCH).st_mode & 0o777 == 0o600)
    for path in ("/", "/watch", f"/title/{FILM}", f"/download/{FILM}"):
        code, _, page = w(path)
        check(f"watch {path[:9]} asks for a login", code == 200 and 'action="/watch/login"' in page and "Made up" not in page)
    check("watch refuses another account", "Made up" not in w("/", token="otherstoken")[2])
    for path in (f"/state/{FILM}", f"/video/{FILM}", f"/poster/{FILM}", f"/wide/{FILM}", f"/still/{FILM}", f"/words/{FILM}/0"):
        check(f"{path[:7]} needs a login", raw(path, token=None)[0] == 401 and raw(path, token="otherstoken")[0] == 401)
    check("nothing was asked of Jellyfin without a login", not jelly["asked"])
    for path in ("/", f"/title/{FILM}", f"/title/{SERIES}", f"/title/{EP2}"):
        code, head, page = w(path, token=GOOD)
        tags = Tags(page)
        check(f"{path[:8]} page, and names can't become tags", code == 200 and tags.found.count("script") == 1 and "alert(1)</script>" not in page
              and not any(n.startswith("on") for n, _ in tags.attrs) and "media-src 'self'" in head["Content-Security-Policy"])
    page = w("/", token=GOOD)[2]
    check("the next episode is offered", "Continue watching" in page and "S2 E1 · 1 hr 40 min" in page and page.count('class="shelf"') == 2)
    jelly["at"] = 1500
    page = w("/", token=GOOD)[2]
    check("a half-watched movie comes first", page.index("1 hr 15 min left") < page.index("S2 E1 ·"))
    page = w(f"/title/{FILM}", token=GOOD)[2]
    check("movie page: carries on, and says what the file is", f'data-play="{FILM}" data-at="1500" data-kind="video/mp4; codecs=&quot;avc1.640028, mp4a.40.2&quot;"' in page
          and "Continue, 1 hr 15 min left" in page and "Start over" in page and "Download (5000.0 MB)" not in page and "5.0 GB" in page)
    check("a file browsers can't play says so", f'data-play="{OLD_FILM}" data-at="0" data-kind=""' in w(f"/title/{OLD_FILM}", token=GOOD)[2])
    check("an episode opens its show at its season", 'aria-current=true>Season 2' in w(f"/title/{EP2}", token=GOOD)[2] and 'aria-current=true>Season 1' in w(f"/title/{SERIES}", token=GOOD)[2]
          and 'aria-current=true>Season 2' in w(f"/title/{SERIES}?season=2", token=GOOD)[2])
    code, _, data = raw(f"/state/{EP1}")
    state = json.loads(data)
    check("the player gets the name, length, subtitles as text only, and what's next", code == 200 and state["length"] == 6000 and [x["index"] for x in state["words"]] == [0]
          and state["next"]["id"] == EP2 and state["sub"].startswith("S1 E1") and json.loads(raw(f"/state/{EP2}")[2])["next"] is None and json.loads(raw(f"/state/{FILM}")[2])["next"] is None)
    check("poster and wide picture", raw(f"/poster/{FILM}?v=1")[2] == b"made up /Primary" and raw(f"/wide/{FILM}")[2] == b"made up Backdrop")
    code, head, data = raw(f"/video/{FILM}", headers={"Range": "bytes=100-299"})
    check("a piece of a movie", code == 206 and data == SOUND[100:300] and head["Content-Range"] == f"bytes 100-299/{len(SOUND)}")
    check("only video comes through as video", raw(f"/video/{OLD_FILM}")[0] == 404)
    check("subtitles", raw(f"/words/{FILM}/0")[2] == b"WEBVTT made up" and raw(f"/words/{FILM}/9")[0] == 404)
    code, head, data = raw(f"/download/{FILM}")
    check("download, under the file's own name", code == 200 and data == SOUND and unquote(head["Content-Disposition"]) == "attachment; filename*=UTF-8''Made up a é.mp4")
    check("odd paths", all(raw(x)[0] == 404 for x in ("/nope", "/title/1", f"/title/{FILM}/x", f"/words/{FILM}", f"/words/{FILM}/x", f"/video/{FILM}/../x", f"/title/{NOTHING}", f"/state/{'9' * 32}")))
    writes = lambda: [x for x in jelly["asked"] if x[0] != "GET"]
    place = lambda body, **k: raw("/place", "POST", json.dumps(body), headers={"Content-Type": "application/json"}, **k)[0]
    check("looking changes nothing", not writes())
    check("saving a place needs a login and this page", place({"id": FILM, "at": 50}, token=None) == 401 and place({"id": FILM, "at": 50}, origin="https://evil.example") == 403 and not writes())
    check("place saved", place({"id": FILM, "at": 50.5}) == 204 and writes()[-1][:2] == ("POST", f"/UserItems/{FILM}/UserData") and writes()[-1][2]["PlaybackPositionTicks"] == 505000000
          and "Played" not in writes()[-1][2])
    check("a few seconds in doesn't count as started", place({"id": FILM, "at": 5}) == 204 and writes()[-1][2]["PlaybackPositionTicks"] == 0)
    check("finished", place({"id": FILM, "at": 5900, "finished": True}) == 204 and writes()[-1] == ("POST", f"/UserPlayedItems/{FILM}", None))
    count = len(writes())
    check("odd places refused", all(place(x) == 400 for x in ({"id": FILM, "at": -1}, {"id": FILM, "at": float("nan")}, {"id": "../me", "at": 1}, {"at": 1}, [], "x")) and len(writes()) == count)
    code, head, _ = w("/watched", "POST", {"id": FILM, "value": "0"}, GOOD)
    check("mark not watched", code == 303 and head["Location"] == f"/watch/title/{FILM}" and writes()[-1][:2] == ("DELETE", f"/UserPlayedItems/{FILM}"))
    check("an episode goes back to its season", w("/watched", "POST", {"id": EP2, "value": "1"}, GOOD)[1]["Location"] == f"/watch/title/{EP2}?season=2")
    check("only the place and watched are ever changed", {x[1].split("/")[1] for x in writes()} == {"UserItems", "UserPlayedItems"})
    check("the login never reaches the browser", jelly["keys"] == {f'MediaBrowser Token="{WATCH_KEY}"'} and WATCH_KEY not in w("/", token=GOOD)[2])
    jelly["down"] = True
    code, _, page = w("/", token=GOOD)
    check("vault off: says so, and the player knows", code == 503 and "reach the movies and shows on vault" in page and place({"id": FILM, "at": 50}) == 503)
    jelly["down"] = False
    code, head, _ = w("/logout", "POST", token=GOOD)
    check("watch signs out", code == 303 and head["Location"] == "/watch" and GOOD not in tokens and raw(f"/video/{FILM}")[0] == 401)


fake_jellyfin = ThreadingHTTPServer(("127.0.0.1", 0), FakeJellyfin)
fake_jellyfin.daemon_threads = True
threading.Thread(target=fake_jellyfin.serve_forever, daemon=True).start()
fake_immich = ThreadingHTTPServer(("127.0.0.1", 0), FakeImmich)
fake_immich.daemon_threads = True
threading.Thread(target=fake_immich.serve_forever, daemon=True).start()
fake = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
fake.daemon_threads = True
threading.Thread(target=fake.serve_forever, daemon=True).start()
with tempfile.TemporaryDirectory() as folder:
    SOCK, TASKS = os.path.join(folder, "web.sock"), os.path.join(folder, "tasks.sock")
    EXPORT = os.path.join(folder, "export", "tasks.json")
    Path(folder, "import.md").write_text(Path("/srv/hq/inbox/task-queue.md").read_text())
    env = {**os.environ, "HQ_NAME": NAME, "BOT_NAME": "Testbot", "BOT_USER": "testbot", "WEB_THEME": "light", "WEB_MATRIX": f"http://127.0.0.1:{fake.server_port}", "WEB_SOCKET": SOCK, "WEB_WAIT": "0.3",
           "WEB_TASKS_SOCKET": TASKS, "WEB_TASKS_DB": os.path.join(folder, "tasks.db"),
           "WEB_TASKS_EXPORT": os.path.join(folder, "export", "tasks.json"), "WEB_ADMIN_REPORTS": os.path.join(folder, "reports"),
           "WEB_ADMIN_REQUESTS": os.path.join(folder, "requests"), "WEB_FITNESS_SOCKET": os.path.join(folder, "fitness.sock"),
           "WEB_FITNESS_DB": os.path.join(folder, "fitness.db"), "WEB_TASKS_IN": os.path.join(folder, "tasks-in"), "WEB_BODY_IN": os.path.join(folder, "body-in"),
           "WEB_PHOTO_POLL": "0.2", "WEB_WORKOUTS_OUT": os.path.join(folder, "workouts-out"),
           "WEB_PROGRAM_EXPORT": os.path.join(folder, "export", "program.json"), "WEB_BOT_MEMORY": os.path.join(folder, "the assistant.sock"),
           "WEB_BOT_SELF": os.path.join(folder, "self.sock"), "WEB_QUICK_WAIT": "4",
           "WEB_BOOKS_SOCKET": os.path.join(folder, "books.sock"), "WEB_BOOKS_URL": f"http://127.0.0.1:{fake_shelf.server_port}",
           "WEB_BOOKS_KEY": os.path.join(folder, "books-key"),
           "WEB_PHOTOS_SOCKET": os.path.join(folder, "photos.sock"), "WEB_PHOTOS_URL": f"http://127.0.0.1:{fake_immich.server_port}",
           "WEB_PHOTOS_KEY": os.path.join(folder, "photos-key"),
           "WEB_WATCH_SOCKET": os.path.join(folder, "watch.sock"), "WEB_WATCH_URL": f"http://127.0.0.1:{fake_jellyfin.server_port}",
           "WEB_WATCH_KEY": os.path.join(folder, "watch-key")}
    WATCH = env["WEB_WATCH_SOCKET"]
    Path(env["WEB_WATCH_KEY"]).write_text(WATCH_KEY + "\n")
    PHOTOS = env["WEB_PHOTOS_SOCKET"]
    Path(env["WEB_PHOTOS_KEY"]).write_text(PHOTOS_KEY + "\n")
    BOOKS = env["WEB_BOOKS_SOCKET"]
    Path(env["WEB_BOOKS_KEY"]).write_text(BOOKS_KEY + "\n")
    MEMSOCK = env["WEB_BOT_MEMORY"]
    SELFSOCK = env["WEB_BOT_SELF"]
    os.mkdir(os.path.join(folder, "tasks-in"))
    FIT = env["WEB_FITNESS_SOCKET"]
    os.mkdir(os.path.join(folder, "requests"))
    os.mkdir(os.path.join(folder, "export"))
    os.mkdir(os.path.join(folder, "reports"))
    Path(folder, "reports", "2026-11-22-0730.md").write_text("## Proposed calendar changes\n1. create " + EVIL)
    Path(folder, "reports", "2026-11-21-0730.md").write_text("older report")

    server = subprocess.Popen([sys.executable, "-I", "-B", str(HERE / "server.py")], env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        for _ in range(100):
            if os.path.exists(SOCK):
                break
            time.sleep(0.05)
        time.sleep(0.1)
        check("socket is private", os.stat(SOCK).st_mode & 0o777 == 0o600)
        for prefix in ("", "/chat"):
            run(prefix)
        run_tasks()
        run_fitness()
        run_books()
        run_photos()
        run_watch()
        run_memory()
        run_self()
        run_quick()
        Path(folder, "tasks-in", "0123456789abcdef.txt").write_text("made up chat task tmrw")
        Path(folder, "tasks-in", "not a task.txt").write_text("ignored")
        tokens[GOOD] = AIDEN
        for _ in range(50):
            if not Path(folder, "tasks-in", "0123456789abcdef.txt").exists():
                break
            time.sleep(0.1)
        page = ask("/", token=GOOD, where=TASKS)[2]
        check("task from the assistant added", "made up chat task" in page and not Path(folder, "tasks-in", "0123456789abcdef.txt").exists())
        check("odd files left alone", Path(folder, "tasks-in", "not a task.txt").exists())
        check("import file used up", not os.path.exists(os.path.join(folder, "import.md")))
    finally:
        server.terminate()
        output = server.communicate(timeout=10)[0].decode()
    check("logs hold no text", not any(w in output for w in ("made up", "Made up", BOOKS_KEY, PHOTOS_KEY, WATCH_KEY, "typo", GOOD, "keep", "Poster", "script", "150")))
    if output.strip():
        print("server said:", output[:2000])
print(f"{passed} passed, {len(failed)} failed")
sys.exit(bool(failed))
