"""The on/off switch for the Satisfactory server, for the button on the hq home page.

Runs in its own small container with no Docker access. A press only writes "on" or "off" into a request folder;
a root job on the host (hq-satisfactory-switch) reads that one word and starts or stops the game server.

  GET  /satisfactory   {"state": "on" | "off" | "unknown", "players": n or null, "pending": "on" | "off" | null}
  POST /satisfactory   body "on" or "off". Needs the X-HQ-Switch header, which a plain form or link from
                       another website can't send, so no other page can flip it.
"""
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STATUS = "/status/status.json"  # written every minute by hq-status on the host
REQUESTS = "/requests"
ORIGINS = set(os.environ.get("SWITCH_ORIGINS", "http://hq").split())  # the dashboard compose file sets these


def status():
    """(on/off/unknown, how many playing or None)"""
    try:
        with open(STATUS) as f:
            data = json.load(f)
        if time.time() - data["time"] < 300:
            row = data["satisfactory"]
            return str(row["value"]), row.get("players")
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return "unknown", None


def state():
    return status()[0]


def pending():
    """A press not done yet: waiting for the root job ("want"), or being done by it ("doing")."""
    for path in (os.path.join(REQUESTS, "want"), "/status/satisfactory-doing"):
        try:
            with open(path) as f:
                word = f.read(8).strip()
            if word in ("on", "off"):
                return word
        except OSError:
            pass
    return None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def answer(self, status, value=None):
        data = json.dumps(value if value is not None else {}).encode()
        self.send_response(status)
        origin = self.headers.get("Origin", "")
        if origin in ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST")
            self.send_header("Access-Control-Allow-Headers", "X-HQ-Switch")
            self.send_header("Vary", "Origin")
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        self.answer(204 if self.headers.get("Origin", "") in ORIGINS else 403)

    def do_GET(self):
        if self.path != "/satisfactory":
            return self.answer(404)
        now, players = status()
        self.answer(200, {"state": now, "players": players, "pending": pending()})

    def do_POST(self):
        size = self.headers.get("Content-Length", "")
        if (self.path != "/satisfactory" or self.headers.get("X-HQ-Switch") != "1"
                or self.headers.get("Origin", "") not in ORIGINS or not size.isdigit() or int(size) > 8):
            return self.answer(403)
        word = self.rfile.read(int(size)).decode("ascii", "replace").strip()
        if word not in ("on", "off"):
            return self.answer(400)
        part = os.path.join(REQUESTS, ".want.part")
        with open(part, "w") as f:
            f.write(word)
        os.replace(part, os.path.join(REQUESTS, "want"))
        self.answer(200, {"state": state(), "pending": word})


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()  # inside the container; the port is mapped to the Tailscale IP
