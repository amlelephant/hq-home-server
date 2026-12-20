"""The assistant's memory, for the Memory page. A unix socket only the web service can reach (its folder belongs to hq-web's
group), so the assistant stays the only one writing her database, and every edit goes through the same forgetting rules.

  GET  /memory           profile, notes and diary as JSON
  POST /note/add         {"body", "kind", "due"}   a note Aiden wrote himself
  POST /note/edit        {"id", "body", "due"}
  POST /note/forget      {"id"}
  POST /profile/forget   {"section", "line"}       the line and the notes it came from, so it doesn't come back
  POST /diary/edit       {"date", "body"}
  POST /diary/forget     {"date"}                  kept as a blank day, so it isn't written again

Nothing here logs what's in a memory.
"""
import json
import os
import socketserver
import threading
import time
from datetime import date as Date
from http.server import BaseHTTPRequestHandler

SOCKET = os.environ.get("BOT_MEMORY_SOCKET", "/memory/memory.sock")
BY_HAND = 0  # the source of a note Aiden typed on the page: no text behind it, and none can delete it


class Problem(ValueError):
    pass


def clean(text, most):
    text = " ".join(str(text or "").split())[:most]
    if not text:
        raise Problem("empty")
    return text


def number(value):
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise Problem("bad id")
    return value


def due(value):
    value = str(value or "").strip()
    if not value:
        return None
    try:
        return Date.fromisoformat(value).isoformat()
    except ValueError:
        raise Problem("bad date") from None


def snapshot(store):
    profile = store.profile() or {"sections": []}
    notes = [{"id": f["id"], "kind": f["kind"], "body": f["body"], "due": f["due"], "at": f["at"],
              "by_hand": bool(store.run("select 1 from sources where fact=? and message=?", f["id"], BY_HAND))}
             for f in store.facts()]
    diary = [dict(r) for r in store.run("select date, body from diary where body!='' order by date desc")]
    return {"profile": profile, "notes": notes, "diary": diary}


def change(store, path, got):
    with store.lock:
        if path == "/note/add":
            kind = "open" if got.get("kind") == "open" else "fact"
            return store.remember(kind, clean(got.get("body"), 240), {BY_HAND}, due(got.get("due")) if kind == "open" else None)
        if path == "/note/edit":
            n = number(got.get("id"))
            row = store.run("select kind from facts where id=?", n)
            if not row:
                raise Problem("gone")
            store.unprofile({n})  # the old wording may be in the profile; it's rebuilt tonight
            store.run("update facts set body=?, due=?, asked=0 where id=?", clean(got.get("body"), 240),
                      due(got.get("due")) if row[0]["kind"] == "open" else None, n)
            store.run("delete from vectors where kind='note' and ref=?", str(n))
            return n
        if path == "/note/forget":
            return store.forget(number(got.get("id")))
        if path == "/profile/forget":
            profile = store.profile() or {"sections": []}
            section = next((s for s in profile["sections"] if s["name"] == got.get("section")), None)
            line = got.get("line")
            if not section or not isinstance(line, int) or not 0 <= line < len(section["lines"]):
                raise Problem("gone")
            for n in section["lines"][line]["notes"]:
                store.forget(n)  # takes the line with it
            return True
        if path in ("/diary/edit", "/diary/forget"):
            day = due(got.get("date"))
            if not day:
                raise Problem("bad date")
            body = clean(got.get("body"), 300) if path == "/diary/edit" else ""
            store.run("insert or replace into diary values(?,?,?)", day, body, time.time())
            store.run("delete from vectors where kind='day' and ref=?", day)
            return True
    raise KeyError(path)


def serve(store, path=SOCKET):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def address_string(self):
            return "web"

        def answer(self, value, status=200):
            data = json.dumps(value).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path != "/memory":
                return self.answer({"error": "not found"}, 404)
            self.answer(snapshot(store))

        def do_POST(self):
            size = self.headers.get("Content-Length", "")
            if not size.isdigit() or int(size) > 20000:
                return self.answer({"error": "too big"}, 413)
            try:
                got = json.loads(self.rfile.read(int(size)) or b"{}")
                if not isinstance(got, dict):
                    raise Problem("not an object")
                result = change(store, self.path, got)
            except KeyError:
                return self.answer({"error": "not found"}, 404)
            except (Problem, ValueError) as problem:
                return self.answer({"error": str(problem)[:40]}, 400)
            self.answer({"ok": True, "result": result})

    class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
        daemon_threads = True

        def handle_error(self, request, client_address):
            pass  # a broken request never takes the assistant down, and its contents never reach a log

    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    server = Server(path, Handler)
    os.chmod(path, 0o660)  # the folder's group (hq-web) may connect; no one else
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server

