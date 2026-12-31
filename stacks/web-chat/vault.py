"""The way to vault, the storage server, shared by the audiobooks and photos pages. Each service there has its own key, and the
key goes in a header, never in a link, so it can't end up in a log or a page."""
import http.client
import json
import queue
import re
from urllib.parse import urlsplit

ITEM = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
RANGE = re.compile(r"bytes=\d{0,15}-\d{0,15}")


class Away(Exception):
    """The service didn't answer, or refused the key."""


class Gone(Exception):
    """No such thing there."""


class Answer:
    """One answer, for use in a with block. Read to the end, its connection is kept for the next question: a page of photos
    asks for a hundred small pictures, and a new secure connection for each would be slow."""
    def __init__(self, store, conn, reply):
        self.store, self.conn, self.reply = store, conn, reply
        self.status, self.headers, self.read = reply.status, reply.headers, reply.read

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self.reply.isclosed():
            try:
                return self.store.idle.put_nowait(self.conn)
            except queue.Full:
                pass
        self.conn.close()


class Store:
    missing = (404, 416)

    def __init__(self, url, headers):
        self.where, self.headers, self.idle = urlsplit(url), headers, queue.LifoQueue(12)

    def open(self, path, method="GET", body=None, headers=None):
        data = None if body is None else json.dumps(body).encode()
        headers = {**self.headers, **({"Content-Type": "application/json"} if data else {}), **(headers or {})}
        while True:
            try:
                conn, old = self.idle.get_nowait(), True
            except queue.Empty:
                kind = http.client.HTTPSConnection if self.where.scheme == "https" else http.client.HTTPConnection
                conn, old = kind(self.where.hostname, self.where.port, timeout=30), False
            try:
                conn.request(method, path, data, headers)
                reply = conn.getresponse()
                break
            except (OSError, http.client.HTTPException):
                conn.close()
                if not old:  # a kept connection may have been closed from the other side: try the next, then a new one
                    raise Away("no answer") from None
        if reply.status >= 300:
            conn.close()
            raise (Gone if reply.status in self.missing else Away)(reply.status)
        return Answer(self, conn, reply)

    def ask(self, path, method="GET", body=None):
        try:
            with self.open(path, method, body) as answer:
                data = answer.read()
        except (OSError, http.client.HTTPException):
            raise Away("cut off") from None
        try:
            return json.loads(data)
        except ValueError:
            return None  # "OK" after a change
