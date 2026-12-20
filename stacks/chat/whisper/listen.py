"""Turns a voice memo into text, for the assistant. Listens on a unix socket in /sock (no network at all).

  POST /transcribe   the audio file's bytes (ogg/opus from iPhone voice messages, m4a, mp3, wav)
                     -> {"text": "..."}
  GET  /health       200 when the model is loaded

Nothing is saved or logged: the audio lives in memory for the length of one request.
"""
import io
import json
import os
import socketserver
from http.server import BaseHTTPRequestHandler

from faster_whisper import WhisperModel

SOCKET = os.environ.get("WHISPER_SOCKET", "/sock/whisper.sock")
MODEL = os.environ.get("WHISPER_MODEL", "/models/faster-whisper-small.en")
LIMIT = 25_000_000

model = WhisperModel(MODEL, device="cpu", compute_type="int8", cpu_threads=int(os.environ.get("WHISPER_THREADS", "8")))


def transcribe(data):
    segments, _ = model.transcribe(io.BytesIO(data), language="en", beam_size=5, vad_filter=True)
    return " ".join(s.text.strip() for s in segments).strip()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def answer(self, value, status=200):
        data = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.answer({"ok": True} if self.path == "/health" else {"error": "not found"}, 200 if self.path == "/health" else 404)

    def do_POST(self):
        size = self.headers.get("Content-Length", "")
        if self.path != "/transcribe" or not size.isdigit() or not 0 < int(size) <= LIMIT:
            return self.answer({"error": "no"}, 400)
        try:
            text = transcribe(self.rfile.read(int(size)))
        except Exception:  # an odd file: say so, never what was in it
            return self.answer({"error": "couldn't read that audio"}, 422)
        self.answer({"text": text})


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass


if __name__ == "__main__":
    os.umask(0o077)
    try:
        os.unlink(SOCKET)
    except FileNotFoundError:
        pass
    Server(SOCKET, Handler).serve_forever()
