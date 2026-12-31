"""The assistant in a browser: one small page over the same Matrix room as Element.

The message list comes live through live.js, or without scripts as a page that keeps loading, one text at a time.
Stores nothing and logs no text: the browser's cookie is the Matrix login, and Matrix checks it.
"""
import hashlib
import html
import sys
import http.client
import json
import os
import re
import secrets
import socket
import socketserver
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, quote, urlencode, urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I leaves the script's folder out
import tasks as tasklist  # noqa: E402
import books  # noqa: E402
import photos  # noqa: E402
import vault  # noqa: E402
import watch  # noqa: E402
import fitness  # noqa: E402

NAME = os.environ.get("HQ_NAME", "hq.example.ts.net")  # hq's Tailscale name: the service file sets it at install
# the assistant's name and Matrix account stay on hq (face/identity.json): the service file sets them at install
BOT_NAME = os.environ.get("BOT_NAME", "Assistant")
BOT_USER = os.environ.get("BOT_USER", "assistant")
if not (re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,30}", BOT_NAME) and re.fullmatch(r"[a-z][a-z0-9]{0,30}", BOT_USER)):
    raise SystemExit("BOT_NAME or BOT_USER has an odd shape")  # they go into pages unescaped
AIDEN, BOT = f"@aiden:{NAME}", f"@{BOT_USER}:{NAME}"
ORIGIN = os.environ.get("WEB_ORIGIN", f"https://{NAME}")
MATRIX = os.environ.get("WEB_MATRIX", "http://127.0.0.1:8008")
SOCKET = os.environ.get("WEB_SOCKET", "/run/hq-web-chat/web.sock")
TASKS_SOCKET = os.environ.get("WEB_TASKS_SOCKET", "/run/hq-web-chat/tasks.sock")
TASKS_DB = os.environ.get("WEB_TASKS_DB", "/srv/hq/private/web/tasks.db")
TASKS_EXPORT = os.environ.get("WEB_TASKS_EXPORT", "/srv/hq/shared/tasks/tasks.json")
ADMIN_REPORTS = os.environ.get("WEB_ADMIN_REPORTS", "/srv/hq/shared/admin")
ADMIN_REQUESTS = os.environ.get("WEB_ADMIN_REQUESTS", "/srv/hq/shared/requests")
FITNESS_SOCKET = os.environ.get("WEB_FITNESS_SOCKET", "/run/hq-web-chat/fitness.sock")
BOOKS_SOCKET = os.environ.get("WEB_BOOKS_SOCKET", "/run/hq-web-chat/books.sock")
PHOTOS_SOCKET = os.environ.get("WEB_PHOTOS_SOCKET", "/run/hq-web-chat/photos.sock")
WATCH_SOCKET = os.environ.get("WEB_WATCH_SOCKET", "/run/hq-web-chat/watch.sock")
# the keys to Audiobookshelf, Immich and Jellyfin on vault: files only root can read, handed over by systemd (install.sh asks once)
KEYS = os.environ.get("CREDENTIALS_DIRECTORY", "/nonexistent")
BOOKS_KEY = os.environ.get("WEB_BOOKS_KEY", os.path.join(KEYS, "audiobooks-key"))
PHOTOS_KEY = os.environ.get("WEB_PHOTOS_KEY", os.path.join(KEYS, "photos-key"))
WATCH_KEY = os.environ.get("WEB_WATCH_KEY", os.path.join(KEYS, "watch-key"))
FITNESS_DB = os.environ.get("WEB_FITNESS_DB", "/srv/hq/private/web/fitness.db")
WORKOUTS_OUT = os.environ.get("WEB_WORKOUTS_OUT", "/srv/hq/shared/workouts/out")
PROGRAM_EXPORT = os.environ.get("WEB_PROGRAM_EXPORT", "/srv/hq/shared/fitness/program.json")
PHOTO_POLL = float(os.environ.get("WEB_PHOTO_POLL", "10"))
TASKS_IN = os.environ.get("WEB_TASKS_IN", "/srv/hq/shared/tasks-in")
BODY_IN = os.environ.get("WEB_BODY_IN", "/srv/hq/private/body-in")  # weight the assistant was texted
FOOD_TODAY = os.environ.get("WEB_FOOD_TODAY", "/srv/hq/private/body-out/today.json")  # today's food, for the assistant to read
WAIT = float(os.environ.get("WEB_WAIT", "15"))
STREAM = float(os.environ.get("WEB_STREAM", "1800"))
HOME = ZoneInfo("America/Chicago")
BOT_MEMORY = os.environ.get("WEB_BOT_MEMORY", "/var/lib/hq-chat/memory/memory.sock")
BOT_SELF = os.environ.get("WEB_BOT_SELF", "/var/lib/hq-chat/memory/self.sock")  # her journal, for the Self page
COOKIE = "__Host-hq"  # one sign-in for /chat and /tasks
Down = (OSError, http.client.HTTPException, ValueError)
login_lock = threading.Lock()

# one script is allowed: live.js, served from here. Nothing inline, so a text can never become a script
CSP = ("default-src 'none'; script-src 'self'; connect-src 'self'; style-src 'unsafe-inline'; img-src data:; frame-src 'self'; frame-ancestors 'self'; "
       "form-action 'self'; base-uri 'none'")
CSS = """*{box-sizing:border-box}
html,body{margin:0;height:100%;background:#fff;color:#111;color-scheme:light;
font:16px/1.5 Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}
a{color:inherit;text-underline-offset:.25em}
button{padding:0;border:0;background:none;color:inherit;font:inherit;cursor:pointer}
button:hover{text-decoration:underline;text-underline-offset:.25em}
input:not([type=checkbox]){width:100%;padding:.6rem 0;border:0;border-bottom:1px solid #111;border-radius:0;
background:none;color:inherit;font:inherit;outline-offset:4px}
.bad{color:#a65050}
header{display:flex;flex-wrap:wrap;gap:1.25rem;align-items:baseline;margin-bottom:2.5rem;font-size:.875rem}
header h1{margin:0 auto 0 0;font-size:2rem;font-weight:600;letter-spacing:-.025em}
header{position:relative}
.menu{align-self:center}
.menu summary{list-style:none;cursor:pointer;display:flex;align-items:center;padding:.25rem;margin:-.25rem;color:#111}
.menu summary::-webkit-details-marker{display:none}
.menu summary:focus-visible{outline:2px solid #111;outline-offset:2px}
.menu>div{position:absolute;right:0;top:100%;z-index:10;display:flex;flex-direction:column;align-items:flex-start;
gap:.6rem;min-width:9rem;margin-top:.5rem;padding:.9rem 1.1rem;background:#fff;border:1px solid #e6e6e6}
.menu a{text-decoration:none}.menu a:hover,.menu a[aria-current]{text-decoration:underline}
.menu form{margin:0}.menu button{color:#777}
nav{display:flex;gap:1.25rem}
nav a{text-decoration:none}
nav a:hover,nav a[aria-current]{text-decoration:underline}
"""


class Refused(Exception):
    def __init__(self, status):
        super().__init__(status)
        self.status = status


def matrix(method, path, token=None, body=None, query=None, timeout=20):
    url = f"{MATRIX}/_matrix/client/v3/{path}" + (f"?{urlencode(query)}" if query else "")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None if body is None else json.dumps(body).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, headers, method=method), timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as error:
        error.close()
        raise Refused(error.code) from None


def bot_room(token):
    """The room with the assistant that was used last, and its recent events oldest first."""
    if matrix("GET", "account/whoami", token).get("user_id") != AIDEN:
        raise Refused(401)
    best = None
    for room in matrix("GET", "joined_rooms", token)["joined_rooms"]:
        where = f"rooms/{quote(room, safe='')}"
        if BOT not in matrix("GET", f"{where}/joined_members", token)["joined"]:
            continue
        events = matrix("GET", f"{where}/messages", token, query={"dir": "b", "limit": 150})["chunk"]
        latest = events[0].get("origin_server_ts", 0) if events else 0
        if not best or latest > best[0]:
            best = (latest, room, events[::-1])
    if not best:
        raise Refused(404)
    return best[1], best[2]


# a rating on one of the assistant's texts is a Matrix reaction, so Element shows it and the assistant's existing feedback table keeps it
RATINGS = {"👍": "up", "👎": "down"}
KEYS = {value: key for key, value in RATINGS.items()}
EVENT_ID = re.compile(r"\$[A-Za-z0-9_+/=.:-]{1,255}")


# links in texts: only http(s), the address ends before spaces, quotes, brackets and closing punctuation
LINK = re.compile(r"https?://[^\s<>\"'`]+[^\s<>\"'`.,;:!?)\]}]")


def linked(text):
    """A text as HTML: escaped, with web addresses made clickable. Nothing else in it can become a tag."""
    out, at = [], 0
    for m in LINK.finditer(text):
        url = m.group()
        out.append(html.escape(text[at:m.start()]))
        out.append(f'<a href="{html.escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">{html.escape(url)}</a>')
        at = m.end()
    return "".join(out) + html.escape(text[at:])


def mark(event_id):
    return "m" + hashlib.sha256(event_id.encode()).hexdigest()[:24]


class Log:
    """Turns Matrix events into HTML that is only ever appended to."""

    def __init__(self):
        self.seen, self.who, self.shown = set(), {}, {}
        self.rated = {}  # his rating reactions still standing: reaction -> the text it rates
        self.ops = []  # the same changes, for live.js

    def line(self, event_id, who, body):
        name = f"{mark(event_id)}v{len(self.seen)}"
        self.shown[event_id], self.who[event_id] = name, who
        side = "me" if who == AIDEN else "bot"
        self.ops.append({"show": name, "side": side, "text": body, **({"event": event_id} if side == "bot" else {})})
        return f'<p class="{side}" id="{name}" dir="auto">{linked(body)}</p>'

    def hide(self, event_id):
        name = self.shown.pop(event_id, None)
        if name:
            self.ops.append({"hide": name})
        return f"<style>#{name}{{display:none}}</style>" if name else ""

    def rate(self, target, value):
        # live.js only: the no-script page leaves ratings out
        if target in self.shown and self.who.get(target) == BOT:
            self.ops.append({"rate": self.shown[target], "value": value})
        return ""

    def take(self):
        ops, self.ops = self.ops, []
        return ops

    def add(self, event):
        number, kind = event.get("event_id"), event.get("type")
        who, content = event.get("sender"), event.get("content") or {}
        if not number or number in self.seen:
            return ""
        self.seen.add(number)
        if kind == "m.room.redaction":
            gone = content.get("redacts") or event.get("redacts")
            if gone in self.rated:
                return self.rate(self.rated.pop(gone), "")
            return self.hide(gone)
        relation = content.get("m.relates_to") or {}
        if kind == "m.reaction" and who == AIDEN and relation.get("rel_type") == "m.annotation" and relation.get("key") in RATINGS:
            self.rated[number] = relation.get("event_id")
            return self.rate(relation.get("event_id"), RATINGS[relation["key"]])
        if kind != "m.room.message" or who not in (AIDEN, BOT) or not content:
            return ""
        if relation.get("rel_type") == "m.replace":
            target = relation.get("event_id")
            if target not in self.shown or self.who.get(target) != who:
                return ""
            body = str((content.get("m.new_content") or {}).get("body", ""))
            return self.hide(target) + self.line(target, who, body)
        text = content.get("msgtype") in ("m.text", "m.notice", "m.emote")
        return self.line(number, who, str(content.get("body", "")) if text else "(open Element to see this)")


# the tab icon: a black tile with a white ring, like a projector's light. Inline, so it needs no extra request
ICON = ("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E"
        "%3Crect width='32' height='32' rx='7' fill='%23111'/%3E"
        "%3Ccircle cx='16' cy='16' r='8' fill='none' stroke='%23fff' stroke-width='3'/%3E"
        "%3Ccircle cx='16' cy='16' r='2.5' fill='%23fff'/%3E%3C/svg%3E")
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "live.js"), "rb") as f:
    LIVE_JS = f.read()
SCRIPTS = {}
for script in ("books.js", "photos.js", "watch.js"):
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), script), "rb") as f:
        SCRIPTS[script] = f.read()
RECENT = 15 * 60  # a fresh visit or reload of the chat shows the last 15 minutes


# dark from 6pm to 8am Central (where he is), light in between. The server picks, so pages still run no scripts
HOME_ZONE = ZoneInfo("America/Chicago")
DARK = {"#fff": "#151515", "#111": "#e4e4e4", "#555": "#a6a6a6", "#777": "#8a8a8a", "#999": "#6a6a6a",
        "#c4c4c4": "#555", "#d4d4d4": "#444", "#e5e5e5": "#2c2c2c", "#e6e6e6": "#2c2c2c", "#eee": "#262626",
        "#f2f2f2": "#202020", "#a65050": "#d98a8a", "#4f7d5a": "#86b892"}
COLOR = re.compile(r"#[0-9a-fA-F]{3,6}\b")


THEME = os.environ.get("WEB_THEME", "auto")  # "light" or "dark" pins it (tests); otherwise by the clock


def dark_now(now=None):
    if THEME in ("light", "dark") and now is None:
        return THEME == "dark"
    hour = (now or datetime.now(HOME_ZONE)).hour
    return hour >= 18 or hour < 8


def darken(markup):
    """Swap the palette in styles and SVG color attributes only; text he wrote is never touched."""
    swap = lambda m: COLOR.sub(lambda c: DARK.get(c.group().lower(), c.group()), m.group())
    markup = re.sub(r"<style>.*?</style>", lambda m: swap(m).replace("color-scheme:light", "color-scheme:dark"),
                    markup, flags=re.S)
    return re.sub(r'\b(?:fill|stroke|stop-color)="#[0-9a-fA-F]{3,6}"', swap, markup)


def page(body, css="", head="", dark=None):
    markup = ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
              '<meta name="viewport" content="width=device-width,initial-scale=1">'
              '<title>hq</title>'
              f'<link rel="icon" href="{ICON}">{head}<style>{CSS}{css}</style></head><body>{body}</body></html>')
    return darken(markup) if (dark_now() if dark is None else dark) else markup


def login_page(problem="", app="chat"):
    return page(
        f'<main><h1>{ {"tasks": "Tasks", "fitness": "Fitness", "audiobooks": "Audiobooks", "photos": "Photos", "watch": "Media"}.get(app, "Chat") }</h1><form method="post" action="/{app}/login">'
        '<input type="text" name="username" value="aiden" autocomplete="username" readonly hidden>'
        '<input type="password" name="password" aria-label="Password" placeholder="Password" '
        'autocomplete="current-password" required autofocus>'
        '<label><input type="checkbox" name="stay" checked> Stay signed in</label>'
        f'<button>Sign in</button><p class="bad">{html.escape(problem)}</p></form></main>',
        "main{max-width:32rem;margin:auto;padding:18vh 1.5rem 3rem}"
        "h1{margin:0 0 3rem;font-size:2rem;font-weight:600;letter-spacing:-.025em}"
        "label{display:block;margin:1.25rem 0 2rem;font-size:.875rem}")


def chat_page():
    # each visit shows only the last 15 minutes, and keeps that start when it reconnects
    since = int((time.time() - RECENT) * 1000)
    return page(
        '<main>' + chat_nav("Chat", "Chat") +
        # live.js fills #live; without scripts, the old streaming frame is the fallback
        f'<div class="log" id="live" data-since="{since}" hidden aria-live="polite">'
        f'<p id="typing" class="bot" hidden aria-label="{BOT_NAME} is typing">...</p><div id="log"></div></div>'
        f'<noscript><iframe class="log" src="/chat/log?since={since}" title="Messages"></iframe></noscript>'
        '<p id="live-note" class="note"></p>'
        f'<iframe class="box" src="/chat/box" title="Write to {BOT_NAME}"></iframe></main>'
        '<script src="/chat/live.js" defer></script>',
        "body{overflow:hidden}"
        "main{height:100vh;height:100dvh;max-width:40rem;margin:auto;padding:2.5rem 1.5rem 1rem;"
        "display:flex;flex-direction:column}"
        "header{margin-bottom:1rem}"
        "iframe{display:block;width:100%;border:0}.log{flex:1;min-height:0}.box{height:4.5rem;flex:none}"
        "div.log{display:flex;flex-direction:column-reverse;overflow-y:auto;overflow-wrap:anywhere}"
        "div.log{scrollbar-width:thin;scrollbar-color:transparent transparent}div.log:hover{scrollbar-color:#d4d4d4 transparent}"
        "div.log::-webkit-scrollbar{width:6px}div.log::-webkit-scrollbar-track{background:transparent}"
        "div.log::-webkit-scrollbar-thumb{background:transparent;border-radius:3px}div.log:hover::-webkit-scrollbar-thumb{background:#d4d4d4}"
        "#log a{color:inherit;text-decoration:underline;text-underline-offset:.2em}"
        "div.log[hidden]{display:none}#log{display:flex;flex-direction:column;flex-shrink:0}"
        "#log p,#typing{max-width:85%;margin:.45rem 0;white-space:pre-wrap}#log .me{align-self:flex-end;text-align:right}"
        "#log .bot,#typing{align-self:flex-start}#typing[hidden]{display:none}"
        # ratings: faint until you point at a text (always faint on a phone); a chosen one stays, softly colored
        ".rate{margin-left:.5rem;white-space:nowrap;font-size:.75rem;opacity:0;transition:opacity .15s}"
        ".rate button{color:#999;padding:0 .2rem}.rate button:hover{color:#111;text-decoration:none}"
        "#log p:hover .rate,.rate:focus-within,.rate.on{opacity:1}@media (hover:none){.rate{opacity:.5}}"
        ".rate.on button{opacity:.35}.rate button[aria-pressed=true]{opacity:1}"
        ".rate .up[aria-pressed=true]{color:#4f7d5a}.rate .down[aria-pressed=true]{color:#a65050}"
        "#live-note{min-height:0;margin:0;font-size:.75rem;color:#777}")


def box_page(text="", problem=""):
    return page(
        '<form method="post" action="/chat/send">'
        f'<input type="hidden" name="txn" value="{secrets.token_hex(16)}">'
        f'<input type="text" name="text" value="{html.escape(text)}" placeholder="{html.escape(problem or f"Write to {BOT_NAME}")}" '
        f'aria-label="Write to {BOT_NAME}" maxlength="4000" autocomplete="off" required autofocus>'
        '<button>Send</button></form>' + (f'<small class="bad">{html.escape(problem)}</small>' if problem else ""),
        "body{overflow:hidden}form{display:flex;gap:1.25rem;padding:.75rem 4px 0}small{padding:0 4px}")


class UnixHTTP(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("localhost", timeout=15)
        self.unix = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.unix)


def bot_memory(method, path, body=None, where=None):
    """The assistant's own memory socket (or where: her self socket). Raises OSError when she can't be reached, ValueError when
    she refuses."""
    conn = UnixHTTP(where or BOT_MEMORY)
    try:
        conn.request(method, path, json.dumps(body).encode() if body is not None else None, {"Content-Type": "application/json"})
        reply = conn.getresponse()
        data = json.loads(reply.read() or b"{}")
    except http.client.HTTPException as error:
        raise OSError("memory socket") from error
    finally:
        conn.close()
    if reply.status != 200:
        raise ValueError(data.get("error", "refused"))
    return data


# the chat's pages, in the ☰ menu
CHAT_MENU = (("Chat", "/chat"), ("History", "/chat/history"), ("Memory", "/chat/memory"), ("Self", "/chat/self"), ("Shortcut", "/chat/shortcut"))


def chat_nav(title, here):
    return tasklist.nav(title, "Chat", "/chat/logout", CHAT_MENU, here)


QUICK_WAIT = float(os.environ.get("WEB_QUICK_WAIT", "40"))  # how long a Shortcut waits for her answer


def shortcut_page(problem="", key=""):
    """How to text the assistant from an iPhone Shortcut or Siri, and a key for it."""
    steps = (f"https://{NAME}/chat/quick")
    out = ["<main>", chat_nav("Shortcut", "Shortcut"),
           f"<p>Text {BOT_NAME} from the home screen or with Siri, without opening the chat. Her answer shows (or Siri reads it).</p>"]
    if key:
        out += ['<p>Your key. Copy it into the Shortcut now: it isn\'t shown again. To turn it off, sign out the '
                '"iPhone Shortcut" session in Element.</p>',
                f'<p><input readonly value="{html.escape(key)}"></p>']
    else:
        out += [f'<p class="bad">{html.escape(problem)}</p>' if problem else "",
                '<form method="post" action="/chat/shortcut"><p><input type="password" name="password" '
                'autocomplete="current-password" placeholder="Your password, to make a key"></p>'
                "<button>Make a key</button></form>"]
    out += ["<h2>Make the Shortcut</h2><ol>",
            f"<li>Shortcuts app, new shortcut, name it <b>Tell {BOT_NAME}</b> (that's what you say to Siri).</li>",
            "<li>Add <b>Dictate Text</b> (or <b>Ask for Input</b> to type).</li>",
            f"<li>Add <b>Get Contents of URL</b>: URL <code>{html.escape(steps)}</code>, Method POST, "
            "Header <code>Authorization</code> = <code>Bearer</code>, a space, and your key. "
            "Request Body: Form, field <code>text</code> = the Dictated Text.</li>",
            "<li>Add <b>Show Result</b> (or <b>Speak Text</b>) with the Contents of URL.</li>",
            "<li>For one tap logging, make more with fixed text, like <b>Log weight</b>: Ask for Number, then text "
            "<code>weight</code> and the number. Add them to the home screen.</li>",
            "</ol><p>Works only on your tailnet, like the rest of hq.</p></main>"]
    return page("".join(out))


def memory_page(data, problem=""):
    esc = lambda v: html.escape(str(v or ""), quote=True)
    hidden = lambda **kv: "".join(f'<input type="hidden" name="{k}" value="{esc(v)}">' for k, v in kv.items())
    forget = lambda action, **kv: (f'<form method="post" action="/chat/memory/{action}">{hidden(**kv)}'
                                   '<button class="quiet">Forget</button></form>')
    out = ['<main>' + chat_nav("Memory", "Memory"),
           f'<p class="note">Everything {BOT_NAME} remembers about you, kept on hq. Forgetting something here works like deleting '
           'the text: it\'s gone from her memory, and so is anything built from it.</p>']
    if problem:
        out.append(f'<p class="bad">{esc(problem)}</p>')
    profile = data.get("profile") or {}
    out.append("<h2>Who you are, to her</h2>")
    if profile.get("sections"):
        built = datetime.fromtimestamp(profile.get("built", 0), HOME)
        out.append(f'<p class="note">She rewrites this every night from her notes. Last: {built:%a %b} {built.day}, {built:%-I:%M %p}. '
                   "Forgetting a line also forgets the notes it came from.</p>")
        for s in profile["sections"]:
            out.append(f"<h3>{esc(s['name'])}</h3><ul>")
            for i, line in enumerate(s["lines"]):
                out.append(f"<li><span>{esc(line['text'])}</span>{forget('profile-forget', section=s['name'], line=i)}</li>")
            out.append("</ul>")
    else:
        out.append('<p class="note">Nothing yet. It fills in overnight.</p>')
    notes = data.get("notes") or []
    out.append("<h2>Notes</h2>"
               '<form class="row" method="post" action="/chat/memory/note-add">'
               '<input type="text" name="body" maxlength="240" placeholder="Tell her something to remember" aria-label="New note" required>'
               '<select name="kind" aria-label="Kind"><option value="fact">Fact</option><option value="open">Plan</option></select>'
               '<input type="date" name="due" aria-label="Date, for a plan"><button>Add</button></form>')
    groups = (("Coming up", sorted((n for n in notes if n["kind"] == "open"), key=lambda n: (n["due"] or "9999", n["id"]))),
              ("What she knows", sorted((n for n in notes if n["kind"] != "open"), key=lambda n: -n["id"])))
    for name, rows in groups:
        if not rows:
            continue
        out.append(f"<h3>{name}</h3>")
        for n in rows:
            date = (f'<input type="date" name="due" value="{esc(n["due"])}" aria-label="Date">' if n["kind"] == "open" else "")
            out.append(f'<div class="item"><form class="row" method="post" action="/chat/memory/note-edit">{hidden(id=n["id"])}'
                       f'<input type="text" name="body" maxlength="240" value="{esc(n["body"])}" aria-label="Note" required>{date}'
                       f'<button>Save</button></form>{forget("note-forget", id=n["id"])}</div>')
    diary = data.get("diary") or []
    out.append("<h2>Diary</h2>")
    if not diary:
        out.append('<p class="note">Nothing yet. She writes it at night.</p>')
    for d in diary:
        day = datetime.strptime(d["date"], "%Y-%m-%d")
        out.append(f'<p class="when">{day:%a %b} {day.day}</p><div class="item"><form class="row" method="post" action="/chat/memory/diary-edit">'
                   f'{hidden(date=d["date"])}<input type="text" name="body" maxlength="300" value="{esc(d["body"])}" aria-label="Diary entry" required>'
                   f'<button>Save</button></form>{forget("diary-forget", date=d["date"])}</div>')
    out.append("</main>")
    return page("".join(out), "main{max-width:44rem;margin:auto;padding:2.5rem 1.5rem 4rem}"
                ".sub{display:flex;gap:1.25rem;margin:-1.5rem 0 1.5rem;font-size:.875rem}.sub a{text-decoration:none}"
                ".sub a:hover,.sub a[aria-current]{text-decoration:underline}.note{font-size:.8rem;color:#777}"
                "h2{margin:2.5rem 0 .5rem;font-size:1rem;font-weight:600}h3{margin:1.5rem 0 .25rem;font-size:.875rem;font-weight:600}"
                "ul{list-style:none;margin:0;padding:0}li{display:flex;gap:1rem;align-items:baseline;padding:.3rem 0}"
                "li span{flex:1}.item{display:flex;gap:1rem;align-items:baseline}.row{display:flex;gap:1rem;flex:1;align-items:baseline}"
                ".row input[type=text]{flex:1}.row input[type=date]{width:auto;flex:none}select{font:inherit;border:0;"
                "border-bottom:1px solid #111;background:none;padding:.6rem 0}.quiet{font-size:.75rem;opacity:.55}"
                ".when{margin:1rem 0 0;font-size:.8rem;color:#777}form{margin:0}")


def self_page(data):
    """Who the assistant is becoming: her portrait of herself, how it read before, and her journal. Hers, shown read-only."""
    esc = lambda v: html.escape(str(v or ""))
    when = lambda at: (lambda d: f"{d:%a %b} {d.day}, {d:%-I:%M %p}")(datetime.fromtimestamp(at, HOME))
    para = lambda text: "".join(f"<p>{esc(p)}</p>" for p in str(text).split("\n") if p.strip())
    out = ['<main>' + chat_nav("Self", "Self"),
           f'<p class="note">{BOT_NAME} keeps a journal on her own, a few times a day, whether or not you\'re talking. Every so often '
           "she rereads it and rewrites who she is. That part goes into every reply, so she can change over time. "
           "It all stays on hq.</p>"]
    portrait = data.get("portrait") or {}
    out.append(f'<h2>Who she is becoming</h2><p class="when">{when(portrait.get("at", 0))}</p>'
               f'<div class="portrait">{para(portrait.get("body", ""))}</div>')
    older = data.get("portraits") or []
    if older:
        out.append(f'<details><summary>Earlier ({len(older)})</summary>' + "".join(
            f'<p class="when">{when(p["at"])}</p><div class="old">{para(p["body"])}</div>' for p in older) + "</details>")
    journal = data.get("journal") or []
    out.append("<h2>Journal</h2>")
    if not journal:
        out.append('<p class="note">Nothing yet. Her first entry comes in a few hours, once things are quiet.</p>')
    for e in journal:
        out.append(f'<article><p class="when">{when(e["at"])}</p>{para(e["body"])}'
                   f'<form method="post" action="/chat/self/forget"><input type="hidden" name="id" value="{int(e["id"])}">'
                   '<button class="quiet" title="She won\'t build on this entry">Forget</button></form></article>')
    out.append("</main>")
    return page("".join(out), "main{max-width:40rem;margin:auto;padding:2.5rem 1.5rem 4rem}"
                ".sub{display:flex;gap:1.25rem;margin:-1.5rem 0 1.5rem;font-size:.875rem}.sub a{text-decoration:none}"
                ".sub a:hover,.sub a[aria-current]{text-decoration:underline}.note{font-size:.8rem;color:#777}"
                "h2{margin:2.5rem 0 .5rem;font-size:1rem;font-weight:600}.when{margin:1.25rem 0 .25rem;font-size:.8rem;color:#777}"
                ".portrait p{margin:.5rem 0;font-size:1.05rem;line-height:1.6}.old p{margin:.4rem 0;color:#555}"
                "details{margin:1rem 0 0;font-size:.875rem}summary{cursor:pointer;color:#777}"
                "article{padding:.25rem 0 1rem;border-bottom:1px solid #eee}article p{margin:.4rem 0}"
                ".quiet{font-size:.75rem;opacity:.55}form{margin:0}")


MEMORY_ACTIONS = {
    "note-add": ("/note/add", lambda f: {"body": f.get("body", ""), "kind": f.get("kind", "fact"), "due": f.get("due", "")}),
    "note-edit": ("/note/edit", lambda f: {"id": int(f["id"]), "body": f.get("body", ""), "due": f.get("due", "")}),
    "note-forget": ("/note/forget", lambda f: {"id": int(f["id"])}),
    "profile-forget": ("/profile/forget", lambda f: {"section": f.get("section", ""), "line": int(f["line"])}),
    "diary-edit": ("/diary/edit", lambda f: {"date": f.get("date", ""), "body": f.get("body", "")}),
    "diary-forget": ("/diary/forget", lambda f: {"date": f.get("date", "")}),
}


def history_page(token, q="", before=""):
    """Everything said with the assistant, newest first, a page at a time, or every text matching q."""
    q = " ".join(q.split())[:100]
    if not re.fullmatch(r"[A-Za-z0-9_.~+/=-]{0,300}", before):
        before = ""
    room, _ = bot_room(token)
    where = f"rooms/{quote(room, safe='')}/messages"
    found, edits, gone, token_from, oldest = [], {}, set(), before or None, None
    for _ in range(40 if q else 1):  # a search looks back through about 4000 events
        query = {"dir": "b", "limit": 100, **({"from": token_from} if token_from else {})}
        got = matrix("GET", where, token, query=query)
        for e in got.get("chunk", []):
            content, who = e.get("content") or {}, e.get("sender")
            if e.get("type") == "m.room.redaction":
                gone.add(content.get("redacts") or e.get("redacts"))
                continue
            if e.get("type") != "m.room.message" or who not in (AIDEN, BOT) or not content or e.get("event_id") in gone:
                continue
            relation = content.get("m.relates_to") or {}
            if relation.get("rel_type") == "m.replace":
                edits.setdefault(relation.get("event_id"), (who, str((content.get("m.new_content") or {}).get("body", ""))))
                continue
            body = str(content.get("body", "")) if content.get("msgtype") in ("m.text", "m.notice", "m.emote") else "(a photo or file)"
            edit = edits.get(e.get("event_id"))
            if edit and edit[0] == who:
                body = edit[1]
            oldest = e.get("origin_server_ts", 0)
            if not q or q.lower() in body.lower():
                found.append((oldest, who, body))
        token_from = got.get("end")
        if not token_from or not got.get("chunk") or len(found) >= 200:
            break
    stamp = lambda ms: datetime.fromtimestamp(ms / 1000, HOME)
    out = ['<main>' + chat_nav("History", "History") +
           f'<form class="find" method="get" action="/chat/history"><input type="search" name="q" value="{html.escape(q, quote=True)}" '
           'placeholder="Search everything you two said" aria-label="Search" maxlength="100"><button>Search</button></form>']
    if q:
        out.append(f'<p class="note">{len(found)} found' + (f", searched back to {stamp(oldest):%b} {stamp(oldest).day}" if oldest else "")
                   + ' · <a href="/chat/history">Clear</a></p>')
    if not found:
        out.append('<p class="note">Nothing here.</p>')
    day = None
    for ms, who, body in found[:200]:
        moment = stamp(ms)
        if moment.date() != day:
            day = moment.date()
            out.append(f"<h2>{moment:%A, %B} {moment.day}</h2>")
        out.append(f'<p class="{"me" if who == AIDEN else "bot"}" dir="auto"><span class="at">{moment:%-I:%M %p}</span>'
                   f"{linked(body)}</p>")
    if not q and token_from and found:
        out.append(f'<p class="sub"><a href="/chat/history?from={quote(token_from, safe="")}">Older</a></p>')
    out.append("</main>")
    return page("".join(out), "main{max-width:40rem;margin:auto;padding:2.5rem 1.5rem 4rem}"
                ".sub{display:flex;gap:1.25rem;margin:-1.5rem 0 1.5rem;font-size:.875rem}.sub a{text-decoration:none}"
                ".sub a:hover,.sub a[aria-current]{text-decoration:underline}"
                ".find{display:flex;gap:1.25rem;margin-bottom:1rem}.note{font-size:.8rem;color:#777}"
                "h2{margin:2rem 0 .5rem;font-size:.875rem;font-weight:600}"
                "p.me,p.bot{max-width:85%;margin:.35rem 0;white-space:pre-wrap;overflow-wrap:anywhere}"
                ".me{margin-left:auto!important;text-align:right}"
                ".at{display:block;font-size:.7rem;color:#999}")


# column-reverse keeps the newest text in view as the page grows
LOG_CSS = ("body{display:flex;flex-direction:column-reverse;overflow-y:auto;overflow-wrap:anywhere}"
           "html,body{scrollbar-width:thin;scrollbar-color:transparent transparent}html:hover,body:hover{scrollbar-color:#d4d4d4 transparent}"
           "::-webkit-scrollbar{width:6px}::-webkit-scrollbar-thumb{background:transparent;border-radius:3px}"
           ":hover::-webkit-scrollbar-thumb{background:#d4d4d4}"
           "main{display:flex;flex-direction:column;flex-shrink:0}"
           "p{max-width:85%;margin:.45rem 0;white-space:pre-wrap}.me{align-self:flex-end;text-align:right}"
           ".bot{align-self:flex-start}#typing{display:none;flex-shrink:0}")


class Handler(BaseHTTPRequestHandler):
    timeout = 60

    def log_message(self, *args):
        pass

    def address_string(self):
        return "tailscale"

    app, csp = "chat", CSP

    def route_path(self):
        path = urlsplit(self.path).path
        if (path + "/").startswith(f"/{self.app}/"):  # in case the proxy didn't strip it. Whole word only: /photos.js is a file
            path = path[len(self.app) + 1:]
        return "/" + path.strip("/")

    def token(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == COOKIE and re.fullmatch(r"[A-Za-z0-9._~+/=-]{1,512}", value):
                return value
        return None

    def top(self, status=200, extra=(), kind="text/html; charset=utf-8"):
        self.send_response(status)
        for key, value in (("Content-Type", kind), ("Cache-Control", "no-store"),
                           ("Content-Security-Policy", self.csp), ("X-Content-Type-Options", "nosniff"),
                           ("Referrer-Policy", "same-origin"), *extra):
            self.send_header(key, value)
        self.end_headers()

    def show(self, text, status=200, extra=()):
        self.top(status, extra)
        self.wfile.write(text.encode())

    def go(self, where, extra=()):
        self.top(303, (("Location", where), *extra))

    def cookie(self, value, age=None):
        # written by hand: SimpleCookie quotes / and =, which tokens may hold
        parts = [f"{COOKIE}={value}", "Path=/", "Secure", "HttpOnly", "SameSite=Lax"]
        if age is not None:
            parts.append(f"Max-Age={age}")
        return "Set-Cookie", "; ".join(parts)

    def signed_out(self):
        self.show(page(f'<a href="/{self.app}" target="_top">Sign in again</a>'), 401, [self.cookie("", 0)])

    def me(self, token):
        """True if the cookie is Aiden's live Matrix login."""
        try:
            return matrix("GET", "account/whoami", token).get("user_id") == AIDEN
        except Refused as error:
            if error.status in (401, 403):
                return False
            raise

    def do_GET(self):
        path, token = self.route_path(), self.token()
        try:
            if path == "/":
                if token:
                    try:
                        if matrix("GET", "account/whoami", token).get("user_id") == AIDEN:
                            return self.show(chat_page())
                    except Refused as error:
                        if error.status not in (401, 403):
                            raise
                return self.show(login_page(app=self.app), extra=[self.cookie("", 0)] if token else [])
            if path == "/live.js":
                self.top(kind="text/javascript; charset=utf-8")
                self.wfile.write(LIVE_JS)
                return
            if path == "/more":
                return self.go("/chat")  # the old More page; its links are in the menu now
            if path == "/shortcut":
                if not token or not self.me(token):
                    return self.show(login_page(app=self.app))
                return self.show(shortcut_page())
            if path not in ("/log", "/events", "/box", "/history", "/memory", "/self"):
                return self.show(page("Not found"), 404)
            if not token:
                return self.show(login_page(app=self.app)) if path in ("/history", "/memory", "/self") else self.signed_out()
            if path in ("/box", "/history", "/memory", "/self"):
                if matrix("GET", "account/whoami", token).get("user_id") != AIDEN:
                    return self.signed_out() if path == "/box" else self.show(login_page(app=self.app), extra=[self.cookie("", 0)])
                if path == "/self":
                    try:
                        return self.show(self_page(bot_memory("GET", "/self", where=BOT_SELF)))
                    except (OSError, ValueError):
                        return self.show(page(f'<main><p class="bad">{BOT_NAME}\'s journal can\'t be reached right now. '
                                              '<a href="/chat/self">Try again</a></p></main>'), 503)
                if path == "/memory":
                    try:
                        return self.show(memory_page(bot_memory("GET", "/memory")))
                    except (OSError, ValueError):
                        return self.show(page(f'<main><p class="bad">{BOT_NAME}\'s memory can\'t be reached right now. '
                                              '<a href="/chat/memory">Try again</a></p></main>'), 503)
                if path == "/history":
                    query = parse_qs(urlsplit(self.path).query)
                    return self.show(history_page(token, query.get("q", [""])[0], query.get("from", [""])[0]))
                return self.show(box_page())
            self.stream(token, live=path == "/events")
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Refused as error:
            if error.status in (401, 403):
                self.signed_out()
            else:
                self.waiting()
        except Down:
            self.waiting()

    def waiting(self):
        self.show(page(f'<p class="bad">Can\'t reach {BOT_NAME}. Retrying.</p>', head='<meta http-equiv="refresh" content="5">'), 503)

    def stream(self, token, live=False):
        """The chat as it happens. live: as events for live.js. Otherwise as one HTML page that keeps loading."""
        first = {"presence": {"not_types": ["*"]}, "account_data": {"not_types": ["*"]},
                 "room": {"timeline": {"limit": 1}}}
        since = matrix("GET", "sync", token, query={"timeout": 0, "filter": json.dumps(first)})["next_batch"]
        room, events = bot_room(token)
        since_text = parse_qs(urlsplit(self.path).query).get("since", ["0"])[0]
        start = int(since_text) if since_text.isascii() and since_text.isdigit() and len(since_text) < 16 else 0
        events = [e for e in events if e.get("origin_server_ts", 0) >= start]
        log = Log()
        self.connection.settimeout(60)
        if live:
            self.top(kind="text/event-stream; charset=utf-8")
            for e in events:
                log.add(e)
            self.events([{"reset": True}, *log.take()], "retry: 3000\n")
        else:
            self.top()
        # no refresh in the head: some browsers count it down while the log is still open and reload it. It's added
        # only when the stream ends, so the log reconnects then and only then
        start = "" if live else page("", LOG_CSS).removesuffix("</body></html>")
        # the padding is so Safari draws before the page finishes
        out = [start, f'<p id="typing" class="bot" aria-label="{BOT_NAME} is typing">...</p><main aria-live="polite">',
               "<!--" + " " * 1024 + "-->", *(log.add(e) for e in events)]
        if not log.shown:
            out.append('<p class="bot"></p>')
        if not live:
            self.write("".join(out))
        following = {"presence": {"not_types": ["*"]}, "account_data": {"not_types": ["*"]},
                     "room": {"rooms": [room], "timeline": {"limit": 100}, "ephemeral": {"types": ["m.typing"]}}}
        typing, until = False, time.monotonic() + STREAM
        while time.monotonic() < until:
            try:
                data = matrix("GET", "sync", token, timeout=WAIT + 20,
                              query={"timeout": int(WAIT * 1000), "since": since, "filter": json.dumps(following)})
            except (Refused, *Down):
                break  # the page reloads itself and says what's wrong
            since = data["next_batch"]
            info = data.get("rooms", {}).get("join", {}).get(room, {})
            timeline = info.get("timeline", {})
            if timeline.get("limited"):
                break
            out = [log.add(e) for e in timeline.get("events", [])]
            for event in info.get("ephemeral", {}).get("events", []):
                if event.get("type") != "m.typing":
                    continue
                now = BOT in event.get("content", {}).get("user_ids", [])
                if now != typing:
                    typing = now
                    log.ops.append({"typing": now})
                    out.append(f"<style>#typing{{display:{'block' if now else 'none'}}}</style>")
            ops = log.take()
            if live:
                self.events(ops)
            else:
                self.write("".join(out) or "<!-- -->")  # also how we notice the tab closed
        if not live:  # live.js reconnects by itself
            self.write('</main><meta http-equiv="refresh" content="3"></body></html>')

    def events(self, ops, first=""):
        # a comment line when there's nothing new keeps the connection alive and notices a closed tab
        self.write(first + "".join(f"data: {json.dumps(op)}\n\n" for op in ops) if ops or first else ": \n\n")

    def write(self, text):
        self.wfile.write(text.encode())
        self.wfile.flush()

    def quick(self):
        """POST /chat/quick from an iPhone Shortcut: the text goes to the assistant as his, and her answer comes back as plain
        text (or "sent" if she takes longer). The key is its own Matrix login, in the Authorization header."""
        auth = self.headers.get("Authorization", "")
        token = auth[7:] if auth.startswith("Bearer ") and re.fullmatch(r"Bearer [A-Za-z0-9._~+/=-]{1,512}", auth) else None
        size = self.headers.get("Content-Length", "")
        if not token or not (size.isascii() and size.isdigit()) or int(size) > 8000:
            return self.plain("no", 401 if not token else 413)
        raw = self.rfile.read(int(size)).decode("utf-8", "replace")
        if (self.headers.get("Content-Type") or "").startswith("application/x-www-form-urlencoded"):
            raw = (parse_qs(raw).get("text") or [""])[0]
        elif (self.headers.get("Content-Type") or "").startswith("application/json"):
            try:
                raw = str(json.loads(raw).get("text", ""))
            except (ValueError, AttributeError):
                raw = ""
        text = raw.strip()[:4000]
        if not text:
            return self.plain("say something first", 400)
        try:
            room, _ = bot_room(token)
            where = f"rooms/{quote(room, safe='')}"
            mine = matrix("PUT", f"{where}/send/m.room.message/quick-{secrets.token_hex(16)}", token,
                          {"msgtype": "m.text", "body": text, "hq.via": "shortcut"})["event_id"]
            mine_at = None
            deadline = time.time() + QUICK_WAIT
            answer = []
            while time.time() < deadline:
                time.sleep(1.5)
                events = matrix("GET", f"{where}/messages", token, query={"dir": "b", "limit": 20})["chunk"][::-1]
                for event in events:
                    if event.get("event_id") == mine:
                        mine_at = event.get("origin_server_ts", 0)
                answer = [e["content"]["body"] for e in events if mine_at and e.get("sender") == BOT
                          and e.get("type") == "m.room.message" and e.get("origin_server_ts", 0) > mine_at
                          and isinstance((e.get("content") or {}).get("body"), str)]
                if answer:
                    time.sleep(2)  # her second text usually follows within a moment
                    events = matrix("GET", f"{where}/messages", token, query={"dir": "b", "limit": 20})["chunk"][::-1]
                    answer = [e["content"]["body"] for e in events if e.get("sender") == BOT
                              and e.get("type") == "m.room.message" and e.get("origin_server_ts", 0) > mine_at
                              and isinstance((e.get("content") or {}).get("body"), str)]
                    break
        except Refused as error:
            return self.plain("that key doesn't work anymore. make a new one at /chat/shortcut" if error.status in (401, 403)
                              else f"{BOT_NAME.lower()} isn't reachable right now", 401 if error.status in (401, 403) else 503)
        except Down:
            return self.plain(f"{BOT_NAME.lower()} isn't reachable right now", 503)
        self.plain("\n".join(answer) if answer else "sent. she'll text you back")

    def plain(self, text, status=200):
        self.top(status, kind="text/plain; charset=utf-8")
        self.wfile.write(text.encode())

    def shortcut_key(self, form, token):
        """A long-lived login just for the Shortcut, made with his password; shown once."""
        if not token or not self.me(token):
            return self.signed_out()
        password = form.get("password", "")
        if not password or len(password) > 1024:
            return self.show(shortcut_page("Type your password"), 403)
        with login_lock:
            try:
                got = matrix("POST", "login", body={
                    "type": "m.login.password", "identifier": {"type": "m.id.user", "user": AIDEN},
                    "password": password, "initial_device_display_name": "iPhone Shortcut"})
            except Refused:
                time.sleep(2)
                return self.show(shortcut_page("Wrong password"), 403)
        if got.get("user_id") != AIDEN:
            return self.show(shortcut_page("Wrong account"), 403)
        return self.show(shortcut_page(key=got["access_token"]))

    def do_POST(self):
        if self.route_path() == "/quick":
            return self.quick()  # from a Shortcut: no browser, no Origin; the key in the header is the login
        # only this page can post here, not another site or another port on hq
        if self.headers.get("Origin") != ORIGIN:
            return self.show(page("Refused"), 403)
        size = self.headers.get("Content-Length", "")
        if not (size.isascii() and size.isdigit()) or int(size) > 65536:
            return self.show(page("Refused"), 413)
        sent = parse_qs(self.rfile.read(int(size)).decode("utf-8", "replace"))
        form = {key: values[0] for key, values in sent.items()}
        path, token = self.route_path(), self.token()
        if path == "/login":
            return self.login(form)
        if path == "/logout":
            VaultHandler.lately.clear()
            if token:
                try:
                    matrix("POST", "logout", token, {})
                except (Refused, *Down):
                    pass
            return self.go(f"/{self.app}", [self.cookie("", 0)])
        if path == "/send":
            return self.send(form, token)
        if path == "/shortcut":
            return self.shortcut_key(form, token)
        if path == "/rate":
            return self.rate(form, token)
        if path == "/self/forget":
            try:
                if not token or matrix("GET", "account/whoami", token).get("user_id") != AIDEN:
                    return self.signed_out()
                bot_memory("POST", "/journal/forget", {"id": int(form.get("id", ""))}, where=BOT_SELF)
            except Refused as error:
                return self.signed_out() if error.status in (401, 403) else self.waiting()
            except (ValueError, *Down):
                return self.show(page('<main><p class="bad">That didn\'t work. Nothing changed.</p></main>'), 400)
            return self.go("/chat/self")
        if path.startswith("/memory/") and path[8:] in MEMORY_ACTIONS:
            try:
                if not token or matrix("GET", "account/whoami", token).get("user_id") != AIDEN:
                    return self.signed_out()
            except Refused as error:
                return self.signed_out() if error.status in (401, 403) else self.waiting()
            except Down:
                return self.waiting()
            route, build = MEMORY_ACTIONS[path[8:]]
            try:
                bot_memory("POST", route, build(form))
            except (KeyError, ValueError) as problem:  # odd form values, or she refused them
                try:
                    return self.show(memory_page(bot_memory("GET", "/memory"), "That didn't work. Nothing changed."), 400)
                except (OSError, ValueError):
                    return self.show(page("Refused"), 400)
            except OSError:
                return self.show(page(f'<main><p class="bad">{BOT_NAME}\'s memory can\'t be reached right now.</p></main>'), 503)
            return self.go("/chat/memory")
        self.show(page("Not found"), 404)

    def login(self, form):
        password = form.get("password", "")
        if not password or len(password) > 1024:
            return self.show(login_page("Wrong password", self.app), 403)
        with login_lock:  # one guess at a time, and a wrong one costs two seconds
            try:
                got = matrix("POST", "login", body={
                    "type": "m.login.password", "identifier": {"type": "m.id.user", "user": AIDEN},
                    "password": password, "initial_device_display_name": "hq website"})
            except Refused as error:
                time.sleep(2)
                words = "Wrong password" if error.status in (400, 401, 403) else "Try again in a minute"
                return self.show(login_page(words, self.app), 403)
            except Down:
                return self.show(login_page(f"Can't reach {BOT_NAME}", self.app), 503)
        if got.get("user_id") != AIDEN:
            return self.show(login_page("Wrong account", self.app), 403)
        self.go(f"/{self.app}", [self.cookie(got["access_token"], 30 * 86400 if "stay" in form else None)])

    def send(self, form, token):
        if not token:
            return self.signed_out()
        text, txn = form.get("text", "").strip()[:4000], form.get("txn", "")
        if not text:
            return self.go("/chat/box")
        if not re.fullmatch("[0-9a-f]{32}", txn):
            return self.show(box_page(text, "Not sent. Try again"), 400)
        try:
            room, _ = bot_room(token)
            matrix("PUT", f"rooms/{quote(room, safe='')}/send/m.room.message/web-{txn}", token,
                   {"msgtype": "m.text", "body": text, "hq.via": "web"})  # so the assistant answers without pinging the phone
        except Refused as error:
            if error.status in (401, 403):
                return self.signed_out()
            return self.show(box_page(text, "Not sent. Try again"), 503)
        except Down:
            return self.show(box_page(text, "Not sent. Try again"), 503)
        self.go("/chat/box")


    def rate(self, form, token):
        """Good, bad or neither on one of the assistant's texts: his old rating reaction is taken back, the new one sent.
        Answers with a bare status, for live.js."""
        target, value = form.get("event", ""), form.get("value", "")
        if not EVENT_ID.fullmatch(target) or value not in ("up", "down", ""):
            return self.top(400)
        if not token:
            return self.top(401)
        try:
            room, events = bot_room(token)  # also checks it's Aiden
            if not any(e.get("event_id") == target and e.get("sender") == BOT for e in events):
                return self.top(404)  # only her recent texts
            where = f"rooms/{quote(room, safe='')}"
            for e in events:
                relation = (e.get("content") or {}).get("m.relates_to") or {}
                if (e.get("type") == "m.reaction" and e.get("sender") == AIDEN and relation.get("event_id") == target
                        and relation.get("key") in RATINGS):
                    matrix("PUT", f"{where}/redact/{quote(e['event_id'], safe='')}/rate-{secrets.token_hex(16)}", token, {})
            if value:
                matrix("PUT", f"{where}/send/m.reaction/rate-{secrets.token_hex(16)}", token,
                       {"m.relates_to": {"rel_type": "m.annotation", "event_id": target, "key": KEYS[value]}})
        except Refused as error:
            return self.top(401 if error.status in (401, 403) else 503)
        except Down:
            return self.top(503)
        self.top(204)


class TaskHandler(Handler):
    app = "tasks"
    store = None

    def do_GET(self):
        path, token = self.route_path(), self.token()
        one = re.fullmatch(r"/(\d{1,9})", path)
        if path not in ("/", "/admin") and not one:
            return self.show(page("Not found"), 404)
        try:
            if not token or not self.me(token):
                return self.show(login_page(app="tasks"), extra=[self.cookie("", 0)] if token else [])
        except Down:
            return self.waiting()
        if path == "/admin":
            return self.show(page(tasklist.admin_body(ADMIN_REPORTS, ADMIN_REQUESTS), tasklist.CSS))
        if one:
            row = self.store.get(int(one[1]))
            if not row:
                return self.show(page('<main><p>That task is gone. <a href="/tasks">All tasks</a></p></main>'), 404)
            return self.show(page(tasklist.task_body(row), tasklist.CSS))
        added = parse_qs(urlsplit(self.path).query).get("added", [""])[0]
        body = tasklist.page_body(self.store, int(added) if added.isascii() and added.isdigit() else None)
        self.show(page(body, tasklist.CSS))

    def do_POST(self):
        if self.route_path() in ("/login", "/logout"):
            return Handler.do_POST(self)
        if self.headers.get("Origin") != ORIGIN:
            return self.show(page("Refused"), 403)
        size = self.headers.get("Content-Length", "")
        if not (size.isascii() and size.isdigit()) or int(size) > 65536:
            return self.show(page("Refused"), 413)
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(int(size)).decode("utf-8", "replace")).items()}
        token = self.token()
        try:
            if not token or not self.me(token):
                return self.signed_out()
        except Down:
            return self.waiting()
        path, number = self.route_path(), form.get("id", "")
        number = int(number) if number.isascii() and number.isdigit() else None
        if path == "/add" and form.get("text", "").strip():
            return self.go(f"/tasks?added={self.store.add(form['text'].strip())}")
        if path == "/admin/run":
            tasklist.ask_admin(ADMIN_REQUESTS, "run")
            return self.go("/tasks/admin")
        if path == "/admin/undo":
            name = form.get("name", "")
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}-\d{4}", name) and os.path.exists(os.path.join(ADMIN_REPORTS, name + ".undo.json")):
                tasklist.ask_admin(ADMIN_REQUESTS, "undo-" + name)
            return self.go("/tasks/admin")
        if path == "/save" and number and self.store.get(number):
            if not self.store.save(number, form.get("title", ""), form.get("course", ""), form.get("due", ""),
                                   form.get("notes", "")):
                return self.show(page(tasklist.task_body(self.store.get(number), "Couldn't read that date. Nothing was saved.", form),
                                      tasklist.CSS), 400)
            return self.go(f"/tasks/{number}")
        if path == "/toggle" and number:
            self.store.toggle(number)
            if form.get("back") and self.store.get(number):
                return self.go(f"/tasks/{number}")
        elif path == "/remove" and number:
            self.store.remove(number)
        elif path not in ("/add", "/toggle", "/remove", "/save"):
            return self.show(page("Not found"), 404)
        self.go("/tasks")


class FitnessHandler(Handler):
    """Fitness pages. Everything stays on hq: nothing here calls out, and nothing is logged."""
    app = "fitness"
    store = None
    # the dashboard first; today's plan has its own page
    PAGES = {"/": fitness.dashboard_body, "/dashboard": fitness.dashboard_body, "/today": fitness.home_body,
             "/history": fitness.history_body}

    def signed_in(self):
        token = self.token()
        try:
            if token and self.me(token):
                return True
        except Down:
            self.waiting()
            return False
        if self.command == "POST":
            self.signed_out()
        else:
            self.show(login_page(app="fitness"), extra=[self.cookie("", 0)] if token else [])
        return False

    def do_GET(self):
        path = self.route_path()
        if path not in (*self.PAGES, "/log"):
            return self.show(page("Not found"), 404)
        if not self.signed_in():
            return
        if path == "/log":
            saved = parse_qs(urlsplit(self.path).query).get("saved", [""])[0]
            return self.show(page(fitness.log_body(self.store, fitness.SAVED.get(saved, "")), fitness.CSS))
        self.show(page(self.PAGES[path](self.store), fitness.CSS))

    def do_POST(self):
        path = self.route_path()
        if path in ("/login", "/logout"):
            return Handler.do_POST(self)
        if self.headers.get("Origin") != ORIGIN:
            return self.show(page("Refused"), 403)
        size = self.headers.get("Content-Length", "")
        if not (size.isascii() and size.isdigit()) or int(size) > 65536:
            return self.show(page("Refused"), 413)
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(int(size)).decode("utf-8", "replace")).items()}
        if not self.signed_in():
            return
        if path == "/remove":
            number = form.get("id", "")
            if form.get("kind") in ("meal", "set") and number.isascii() and number.isdigit():
                self.store.remove(form["kind"], int(number))
            return self.go("/fitness/log")
        try:
            fitness.handle(self.store, path, form)
        except KeyError:
            return self.show(page("Not found"), 404)
        except fitness.Bad as problem:
            return self.show(page(fitness.log_body(self.store, problem=str(problem)), fitness.CSS), 400)
        self.go(f"/fitness/log?saved={path.strip('/')}#{path.strip('/')}")


class VaultHandler(Handler):
    """Pages over a service on vault. The browser only ever talks to hq: pictures and sound pass through here, so the service's
    key never leaves it."""
    csp = CSP.replace("img-src data:", "img-src 'self' data:; media-src 'self'")
    store = None  # None until there's a key
    name, wrap, css = "", staticmethod(lambda: ""), ""
    lately = {}  # logins Matrix said yes to in the last 30 seconds: a page of photos asks a hundred times at once

    def me_lately(self, token):
        key, now = hashlib.sha256(token.encode()).digest(), time.time()
        if self.lately.get(key, 0) > now:
            return True
        if not self.me(token):
            return False
        for old in [k for k, until in list(self.lately.items()) if until < now]:
            self.lately.pop(old, None)
        self.lately[key] = now + 30
        return True

    def signed_in(self, quiet=False):
        """quiet: pictures, sound and the scripts' own requests get a bare status, not a page."""
        token = self.token()
        try:
            if token and (self.me_lately(token) if quiet else self.me(token)):
                return True
        except Down:
            self.top(503) if quiet else self.waiting()
            return False
        if quiet:
            self.top(401)
        elif self.command == "POST":
            self.signed_out()
        else:
            self.show(login_page(app=self.app), extra=[self.cookie("", 0)] if token else [])
        return False

    def body(self, inner, status=200):
        self.show(page(inner + self.wrap(), self.css), status)

    def data(self, value):
        self.top(kind="application/json")
        self.wfile.write(json.dumps(value).encode())

    def script(self, name):
        self.top(kind="text/javascript; charset=utf-8")
        self.wfile.write(SCRIPTS[name])

    def from_vault(self, work, quiet=False):
        """Runs work(), and says so plainly when vault can't be asked or has no such thing."""
        try:
            if self.store is None:
                raise vault.Away("no key")
            work()
        except vault.Gone:
            self.top(404) if quiet else self.body(self.trouble(f'That\'s gone. <a href="/{self.app}">Back to {self.name}</a>'), 404)
        except vault.Away:
            words = (f"The {self.name} page isn't set up yet: run its installer on hq." if self.store is None
                     else f"Can't reach the {self.name} on vault right now.")
            self.top(503) if quiet else self.body(self.trouble(words), 503)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass  # skipped ahead, or closed the page

    def pass_on(self, path, kind, keep, body=None, name=""):
        """A picture, a piece of sound or video, or a download, straight through. Players ask for pieces (Range), so skipping
        doesn't load the whole file. name: saved under it instead of shown."""
        wanted = self.headers.get("Range") or ""
        with self.store.open(path, "GET" if body is None else "POST", body, {"Range": wanted} if vault.RANGE.fullmatch(wanted) else None) as answer:
            got = answer.headers.get("Content-Type", "")
            if not got.startswith(kind):
                raise vault.Gone(path)
            self.send_response(answer.status)
            for key in ("Content-Length", "Content-Range", "Accept-Ranges"):
                if answer.headers.get(key):
                    self.send_header(key, answer.headers[key])
            for key, value in (("Content-Type", got), ("Cache-Control", f"private, max-age={keep}" if keep else "no-store"),
                               ("Content-Security-Policy", CSP), ("X-Content-Type-Options", "nosniff"),
                               *([("Content-Disposition", photos.attachment(name))] if name else [])):
                self.send_header(key, value)
            self.end_headers()
            self.connection.settimeout(120)  # a paused player stops reading; it asks again when it needs more
            while piece := answer.read(65536):
                self.wfile.write(piece)

    def sent(self, most):
        """The body of a POST from this site, or None after refusing it."""
        size = self.headers.get("Content-Length", "")
        if self.headers.get("Origin") != ORIGIN:
            self.show(page("Refused"), 403)
        elif not (size.isascii() and size.isdigit()) or int(size) > most:
            self.show(page("Refused"), 413)
        else:
            return self.rfile.read(int(size)).decode("utf-8", "replace")
        return None


    def read_place(self, sent, playing, item):
        """(id, seconds, finished) from a player, which sends it every so often, or from a page's mark-as-finished button."""
        try:
            if playing:
                form = json.loads(sent)
                got = str(form["id"]), float(form["at"]), form.get("finished") is True
            else:
                form = {k: v[0] for k, v in parse_qs(sent).items()}
                got = form["id"], 0.0, form.get("value") == "1"
            if item.fullmatch(got[0]) and 0 <= got[1] < 1e7:
                return got
        except (ValueError, KeyError, TypeError):
            pass
        self.show(page("Refused"), 400)
        return None


class BooksHandler(VaultHandler):
    app, name, css = "audiobooks", "audiobooks", books.CSS
    wrap, trouble = staticmethod(books.player), staticmethod(books.trouble_body)

    def do_GET(self):
        path = self.route_path()
        if path == "/books.js":
            return self.script("books.js")
        what, _, rest = path[1:].partition("/")
        number, _, file = rest.partition("/")
        if path != "/" and not (what in ("book", "state", "cover", "audio") and vault.ITEM.fullmatch(number)
                                and (re.fullmatch(r"\d{1,20}", file) if what == "audio" else not file)):
            return self.show(page("Not found"), 404)
        quiet = what in ("state", "cover", "audio")
        if self.signed_in(quiet):
            self.from_vault({
                "": lambda: self.body(books.home_body(self.store.books())),
                "book": lambda: self.body(books.book_body(self.store.book(number))),
                "state": lambda: self.data(self.store.book(number)),
                "cover": lambda: self.pass_on(f"/api/items/{number}/cover?width=600&format=jpeg", "image/", 7 * 86400),
                "audio": lambda: self.pass_on(f"/api/items/{number}/file/{file}", "audio/", 3600)}[what], quiet)

    def do_POST(self):
        path = self.route_path()
        if path in ("/login", "/logout"):
            return Handler.do_POST(self)
        sent = self.sent(4096)
        if sent is None:
            return
        if path not in ("/place", "/finished"):
            return self.show(page("Not found"), 404)
        quiet = path == "/place"
        if not self.signed_in(quiet):
            return
        got = self.read_place(sent, quiet, vault.ITEM)
        if got is None:
            return
        number, at, finished = got

        def save():
            self.store.save(number, at, finished)
            self.top(204) if quiet else self.go(f"/audiobooks/book/{number}")
        self.from_vault(save, quiet)


class PhotosHandler(VaultHandler):
    """Photos: looking and downloading only."""
    app, name, css = "photos", "photos", photos.CSS
    wrap, trouble = staticmethod(photos.viewer), staticmethod(photos.trouble_body)
    FILES = {"small": ("/api/assets/{}/thumbnail?size=thumbnail", "image/"), "large": ("/api/assets/{}/thumbnail?size=preview", "image/"),
             "video": ("/api/assets/{}/video/playback", "video/"), "face": ("/api/people/{}/thumbnail", "image/")}

    def do_GET(self):
        path = self.route_path()
        if path == "/photos.js":
            return self.script("photos.js")
        what, _, rest = path[1:].partition("/")
        ask = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
        album, person = ask.get("album", ""), ask.get("person", "")
        known = (path in ("/", "/albums") or what == "month" and re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", rest)
                 or what in (*self.FILES, "about", "original", "zip") and vault.ITEM.fullmatch(rest))
        if not known or any(x and not vault.ITEM.fullmatch(x) for x in (album, person)):
            return self.show(page("Not found"), 404)
        quiet = what in (*self.FILES, "month", "about")
        if not self.signed_in(quiet):
            return
        today, only = datetime.now(HOME_ZONE), photos.Photos.only(album, person, "favorites" in ask)

        def home():
            words = ask.get("q", "").strip()[:200]
            if words:
                return self.body(photos.search_body(self.store, words))
            if album or person or "favorites" in ask:
                return self.body(photos.part_body(self.store, album, person, "favorites" in ask))
            self.body(photos.home_body(self.store, today))

        def zipped():
            found = self.store.album(rest)
            self.zip(self.store.everything(photos.Photos.only(album=rest)), found["albumName"] or "album", today)

        if what in self.FILES:
            where, kind = self.FILES[what]
            return self.from_vault(lambda: self.pass_on(where.format(rest), kind, 30 * 86400 if kind == "image/" else 3600), True)
        self.from_vault({
            "": home, "albums": lambda: self.body(photos.albums_body(self.store)),
            "month": lambda: self.data(self.store.month(rest, only)), "about": lambda: self.data(self.store.about(rest)),
            "original": lambda: self.pass_on(f"/api/assets/{rest}/original", "", 0, name=self.store.name(rest)), "zip": zipped}[what], quiet)

    def zip(self, ids, name, today):
        """The originals as one zip, made on vault while it downloads: nothing is stored anywhere."""
        self.pass_on("/api/download/archive", "application/", 0, {"assetIds": ids}, photos.zip_name(name, today.date()))

    def do_POST(self):
        path = self.route_path()
        if path in ("/login", "/logout"):
            return Handler.do_POST(self)
        sent = self.sent(300_000)
        if sent is None:
            return
        if path != "/download":
            return self.show(page("Not found"), 404)
        if not self.signed_in():
            return
        ids = parse_qs(sent).get("ids", [""])[0].split(",")
        if not 0 < len(ids) <= photos.MOST or not all(vault.ITEM.fullmatch(i) for i in ids):
            return self.show(page("Refused"), 400)
        self.from_vault(lambda: self.zip(ids, "photos", datetime.now(HOME_ZONE)))


class WatchHandler(VaultHandler):
    """Movies and shows."""
    app, name, css = "watch", "movies and shows", watch.CSS
    wrap, trouble = staticmethod(watch.player), staticmethod(watch.trouble_body)
    PICTURES = {"poster": "/Items/{}/Images/Primary?fillWidth=480&quality=88", "wide": "/Items/{}/Images/Backdrop?fillWidth=900&quality=85",
                "still": "/Items/{}/Images/Primary?fillWidth=600&quality=85"}

    def do_GET(self):
        path = self.route_path()
        if path == "/watch.js":
            return self.script("watch.js")
        what, _, rest = path[1:].partition("/")
        number, _, words = rest.partition("/")
        if path != "/" and not (what in ("title", "state", "video", "download", "words", *self.PICTURES) and watch.ITEM.fullmatch(number)
                                and (re.fullmatch(r"\d{1,3}", words) if what == "words" else not words)):
            return self.show(page("Not found"), 404)
        season = parse_qs(urlsplit(self.path).query).get("season", [""])[0]
        season = int(season) if re.fullmatch(r"[0-9]{1,4}", season) else None
        quiet = what in ("state", "video", "words", *self.PICTURES)
        if not self.signed_in(quiet):
            return

        def download():
            self.pass_on(f"/Items/{number}/Download", "", 0, name=self.store.title(number)["file"] or "video")

        if what in self.PICTURES:
            return self.from_vault(lambda: self.pass_on(self.PICTURES[what].format(number), "image/", 7 * 86400), True)
        self.from_vault({
            "": lambda: self.body(watch.home_body(self.store)), "title": lambda: self.body(watch.title_body(self.store, number, season)),
            "state": lambda: self.data(self.store.state(number)), "download": download,
            "video": lambda: self.pass_on(f"/Videos/{number}/stream?static=true&mediaSourceId={number}", "video/", 3600),
            "words": lambda: self.pass_on(f"/Videos/{number}/{number}/Subtitles/{words}/Stream.vtt", "text/vtt", 3600)}[what], quiet)

    def do_POST(self):
        path = self.route_path()
        if path in ("/login", "/logout"):
            return Handler.do_POST(self)
        sent = self.sent(4096)
        if sent is None:
            return
        if path not in ("/place", "/watched"):
            return self.show(page("Not found"), 404)
        quiet = path == "/place"
        if not self.signed_in(quiet):
            return
        got = self.read_place(sent, quiet, watch.ITEM)
        if got is None:
            return
        number, at, finished = got

        def save():
            if quiet:
                self.store.save(number, at, finished)
                return self.top(204)
            self.store.watched(number, finished)
            season = self.store.title(number)
            self.go(f"/watch/title/{number}" + (f"?season={season['season']}" if season["series"] else ""))
        self.from_vault(save, quiet)


def open_store(path, make, url):
    try:
        with open(path, encoding="ascii") as f:
            key = f.read().strip()
    except (OSError, ValueError):
        return None
    return make(url, key) if re.fullmatch(r"[A-Za-z0-9._-]{20,2048}", key) else None


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    request_queue_size = 256  # a page of photos asks for a hundred pictures at once

    def handle_error(self, request, client_address):
        import sys
        # the type only: a message could hold a text
        print("request failed:", sys.exc_info()[0].__name__, flush=True)


def listen(path, handler):
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    server = Server(path, handler)
    os.chmod(path, 0o600)
    return server


if __name__ == "__main__":
    store = tasklist.Tasks(TASKS_DB, TASKS_EXPORT if os.path.isdir(os.path.dirname(TASKS_EXPORT)) else None)
    first = os.path.join(os.path.dirname(TASKS_DB), "import.md")
    if os.path.exists(first) and store.empty():
        print("imported tasks:", store.load(open(first, encoding="utf-8").read()), flush=True)
    if os.path.exists(first):
        os.remove(first)
    store.export()
    TaskHandler.store = store
    tasks_server = listen(TASKS_SOCKET, TaskHandler)
    threading.Thread(target=tasks_server.serve_forever, daemon=True).start()
    FitnessHandler.store = fitness.Fitness(FITNESS_DB)
    BooksHandler.store = open_store(BOOKS_KEY, books.Shelf, books.MANAGE)
    PhotosHandler.store = open_store(PHOTOS_KEY, photos.Photos, photos.MANAGE)
    WatchHandler.store = open_store(WATCH_KEY, watch.Watch, watch.MANAGE)
    for where, handler in ((BOOKS_SOCKET, BooksHandler), (PHOTOS_SOCKET, PhotosHandler), (WATCH_SOCKET, WatchHandler)):
        threading.Thread(target=listen(where, handler).serve_forever, daemon=True).start()

    def take_in():
        """Every few seconds: workout photos the reader finished, tasks the assistant added, and the program names."""
        while True:
            try:
                taken = fitness.take_photos(FitnessHandler.store, WORKOUTS_OUT)
                if taken:
                    print("workout photos imported:", taken, flush=True)
                if fitness.take_body(FitnessHandler.store, BODY_IN):
                    print(f"body numbers logged by {BOT_NAME.lower()}", flush=True)
                added = tasklist.take_dropped(TaskHandler.store, TASKS_IN)
                if added:
                    print(f"tasks added by {BOT_NAME.lower()}:", added, flush=True)
                if os.path.isdir(os.path.dirname(FOOD_TODAY)):
                    fitness.export_today(FitnessHandler.store, FOOD_TODAY)
                if os.path.isdir(os.path.dirname(PROGRAM_EXPORT)):
                    fitness.export_program(FitnessHandler.store, PROGRAM_EXPORT)
            except Exception as error:
                print("photo import problem:", type(error).__name__, flush=True)
            time.sleep(PHOTO_POLL)

    threading.Thread(target=take_in, daemon=True).start()
    fitness_server = listen(FITNESS_SOCKET, FitnessHandler)
    threading.Thread(target=fitness_server.serve_forever, daemon=True).start()
    listen(SOCKET, Handler).serve_forever()
