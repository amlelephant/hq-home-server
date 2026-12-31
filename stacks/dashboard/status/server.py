"""Serves status.json to the dashboard network. No published port.

/        the rows. All turn red if the numbers are stale.
/health  200 if everything is fine, 503 if not (for Uptime Kuma).
"""
import json, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FILE = "/data/status.json"
ROWS = ("chat", "backup", "ssd", "media", "memory", "cpu", "gpu",
        "vault", "vault_drives", "vault_media", "vault_photos", "copies")


def read():
    try:
        with open(FILE) as f:
            data = json.load(f)
        if time.time() - data["time"] < 300:
            for k in ROWS:
                data.setdefault(k, {"text": "Not checked", "state": -1})
            return data
    except (OSError, ValueError, KeyError):
        pass
    return {k: {"text": "No recent data", "state": -1} for k in ROWS}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        data = read()
        code = 200
        if self.path == "/health" and any(data[k]["state"] < 0 for k in ROWS):
            code = 503
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()  # inside the container only
