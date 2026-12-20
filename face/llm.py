"""Talks to llama-server, over a unix socket in real use (no port anyone could read from)."""
import http.client
import json
import socket
import urllib.request

from own import named


class UnixHTTP(http.client.HTTPConnection):
    def __init__(self, path, timeout):
        super().__init__("localhost", timeout=timeout)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def fill(content):
    """Her name goes into prompts here, the one place every prompt passes ($NAME in the code, see own.py)."""
    if isinstance(content, list):  # text and image parts
        return [{**part, "text": named(part["text"])} if isinstance(part, dict) and "text" in part else part for part in content]
    return named(content)


def complete(url, body, timeout=90):
    body = {**body, "messages": [{**m, "content": fill(m.get("content"))} for m in body.get("messages", [])]}
    data = json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    route = "/v1/chat/completions"
    if url.startswith("unix:"):
        conn = UnixHTTP(url[5:], timeout)
        try:
            conn.request("POST", route, data, headers)
            response = conn.getresponse()
            if response.status != 200:
                # the body could quote the prompt, so it's never put in the error
                raise OSError(f"model returned {response.status}")
            result = json.loads(response.read())
        finally:
            conn.close()
    else:
        with urllib.request.urlopen(urllib.request.Request(url + route, data, headers), timeout=timeout) as response:
            result = json.load(response)
    return result["choices"][0]["message"].get("content") or ""
