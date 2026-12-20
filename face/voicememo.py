"""Voice memos: the audio goes to the whisper service on hq (a socket file, no network), the words come back, and
The assistant answers them like a typed text. The audio itself is never kept here; only the words, like any text."""
import http.client
import json
import os
import socket

SOCKET = os.environ.get("BOT_WHISPER", "/sock/whisper.sock")


class Local(http.client.HTTPConnection):
    def __init__(self, timeout=180):
        super().__init__("localhost", timeout=timeout)

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(SOCKET)


def is_audio(content):
    return content.get("msgtype") == "m.audio" or "org.matrix.msc3245.voice" in content


def clip(content, at):
    """What to keep about the memo until it's heard: where to download it. Nothing from inside it."""
    return {"mxc": str(content.get("url", ""))[:300], "at": at}


def transcribe(net, memo):
    """The words, or raises ValueError/OSError. net downloads from this Matrix server only."""
    data = net.download(memo["mxc"])
    conn = Local()
    try:
        conn.request("POST", "/transcribe", data, {"Content-Type": "application/octet-stream"})
        response = conn.getresponse()
        got = json.loads(response.read() or b"{}")
    finally:
        conn.close()
    if response.status != 200:
        raise ValueError("couldn't read it")
    return " ".join(str(got.get("text", "")).split())[:4000]
