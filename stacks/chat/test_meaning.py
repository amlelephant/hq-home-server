"""Search by meaning, with a fake embedding model on a unix socket. Made-up texts only.

  python3 -I -B test_meaning.py
"""
import sys; sys.dont_write_bytecode = True  # no __pycache__ next to the code: install.sh copies only plain files
import json
import os
import socketserver
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path

FACE = Path(__file__).resolve().parents[2] / "face"
sys.path.insert(0, str(FACE))
folder = tempfile.mkdtemp(prefix="meaning-test-")
SOCK = os.path.join(folder, "embed.sock")
os.environ["BOT_EMBED"] = "unix:" + SOCK
import meaning  # noqa: E402
import memory  # noqa: E402
import store as storage  # noqa: E402

# made-up meanings: words in a group land in the same spot
GROUPS = [{"mom", "mother", "mama"}, {"gym", "lifting", "lifts", "workout"}, {"rain", "raining", "storm"},
          {"exam", "test", "midterm"}, {"turtle", "shelly"}]
calls, failed = [], []


def vector(text):
    words = set(text.lower().replace("search_query: ", "").replace("search_document: ", "").split())
    v = [0.0] * 300
    for i, group in enumerate(GROUPS):
        if words & group:
            v[i] = 1.0
    v[299] = 0.2  # everything shares a little
    return v


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def address_string(self):
        return "unix"

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        calls.append(body["input"])
        data = json.dumps({"data": [{"index": i, "embedding": vector(t)} for i, t in enumerate(body["input"])]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


def check(what, ok):
    if not ok:
        failed.append(what)
        print("FAIL", what)


server = Server(SOCK, Fake)
threading.Thread(target=server.serve_forever, daemon=True).start()
s = storage.Store(os.path.join(folder, "the assistant.db"))
now = time.time()
for i, body in enumerate(["my mother called me today about made up stuff", "made up pizza for dinner again",
                          "ok", "it's raining so hard here", "made up crisis words here"]):
    s.heard(f"$m{i}", "!r", body, now - 86400 * 3 + i, "crisis" if "crisis" in body else "")
s.run("update messages set answered=1")
ids = {r["body"]: r["id"] for r in s.run("select id, body from messages")}
lift = s.remember("fact", "He started lifting in October.", {ids["made up pizza for dinner again"]})
s.remember("fact", "He likes made up pizza.", {ids["made up pizza for dinner again"]})
s.run("insert into diary values('2026-09-01', 'He adopted a made up turtle.', 0)")

found = meaning.index(s)
check("indexes texts, notes and diary days", found == 6)
check("short texts and crisis talk are skipped", not s.run("select 1 from vectors where kind='text' and ref in (?, ?)",
                                                            str(ids["ok"]), str(ids["made up crisis words here"])))
check("documents marked as documents", all(t.startswith("search_document: ") for t in calls[-1]))
check("nothing twice", meaning.index(s) == 0)

asked = meaning.query("how is my mom doing")
check("queries marked as queries", calls[-1] == ["search_query: how is my mom doing"])
earlier = memory.recall(s, "how is my mom doing", 10 ** 9, asked)
check("finds by meaning, not words", earlier and earlier[0]["body"].startswith("my mother called"))
check("unrelated texts stay out", all("pizza" not in r["body"] for r in earlier))
context = memory.context(s, "should i go to the gym today", [], 10 ** 9, now)
check("related notes come up", "started lifting" in context)
days = memory.diary_for(s, "how is shelly", memory.datetime.fromtimestamp(now).date(), asked=meaning.query("how is shelly"))
check("diary days by meaning", any("turtle" in b for _, b in days))

s.removed("$m0")
check("deleting a text deletes its numbers", not s.run("select 1 from vectors where kind='text' and ref=?", str(ids["my mother called me today about made up stuff"])))
s.forget(lift)
check("forgetting a note deletes its numbers", not s.run("select 1 from vectors where kind='note' and ref=?", str(lift)))
s.edited("$m3", "made up edit of the rain")
check("an edited text is redone", not s.run("select 1 from vectors where kind='text' and ref=?", str(ids["it's raining so hard here"]))
      and meaning.index(s) >= 1)

server.shutdown()
server.server_close()
os.unlink(SOCK)
check("model down: no numbers, no crash", meaning.query("my mom is here") is None and meaning.index(s) in (0, -1))
check("model down: word search still works", "pizza" in memory.context(s, "made up pizza tonight?", [], 10 ** 9, now))

print("meaning ok" if not failed else f"{len(failed)} failed")
sys.exit(bool(failed))
