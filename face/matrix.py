"""The few Matrix calls the assistant needs. Plain HTTP on a Docker network that has no internet."""
import http.client
import json
import re
import urllib.error
import urllib.request
from urllib.parse import quote, urlencode

Down = (OSError, http.client.HTTPException, ValueError)


class MatrixError(Exception):
    def __init__(self, status, code=""):
        super().__init__(f"{status} {code}")
        self.status, self.code = status, code


class Matrix:
    def __init__(self, base):
        self.base, self.token, self.user = base.rstrip("/"), None, None

    def call(self, method, path, body=None, query=None, timeout=20):
        url = f"{self.base}/_matrix/client/v3/{path}" + (f"?{urlencode(query)}" if query else "")
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data = None if body is None else json.dumps(body).encode()
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data, headers, method=method), timeout=timeout) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as error:
            try:
                code = json.load(error).get("errcode", "")
            except Down:
                code = ""
            raise MatrixError(error.code, code) from None

    def login(self, name, password):
        self.token = None
        got = self.call("POST", "login", {
            "type": "m.login.password", "identifier": {"type": "m.id.user", "user": name},
            "password": password, "device_id": f"{name.upper()}HQ", "initial_device_display_name": f"{name} on hq"})
        self.token, self.user = got["access_token"], got["user_id"]

    def sync(self, since):
        query = {"timeout": 30000 if since else 0,
                 "filter": json.dumps({"presence": {"not_types": ["*"]}, "room": {"timeline": {"limit": 100}}})}
        if since:
            query["since"] = since
        return self.call("GET", "sync", query=query, timeout=50)

    def create_room(self, invite, name):
        return self.call("POST", "createRoom", {
            "preset": "trusted_private_chat", "name": name, "is_direct": True, "invite": [invite],
            "creation_content": {"m.federate": False}})["room_id"]

    def join(self, room):
        self.call("POST", f"join/{quote(room)}", {})

    def profile(self, name):
        self.call("PUT", f"profile/{quote(self.user)}/displayname", {"displayname": name})

    def send(self, room, text, txn, kind="m.text"):
        return self.call("PUT", f"rooms/{quote(room)}/send/m.room.message/{quote(txn)}",
                         {"msgtype": kind, "body": text})["event_id"]

    def download(self, mxc, limit=25_000_000):
        """A file someone sent, from this Matrix server only."""
        found = re.fullmatch(r"mxc://([A-Za-z0-9.:-]{1,255})/([A-Za-z0-9_-]{1,255})", mxc or "")
        if not found:
            raise ValueError("not a media link")
        last = None
        for path in (f"client/v1/media/download/{found[1]}/{found[2]}", f"media/v3/download/{found[1]}/{found[2]}"):
            request = urllib.request.Request(f"{self.base}/_matrix/{path}", headers={"Authorization": f"Bearer {self.token}"})
            try:
                with urllib.request.urlopen(request, timeout=60) as r:
                    data = r.read(limit + 1)
            except urllib.error.HTTPError as error:
                last = MatrixError(error.code)
                continue  # an older server only has the second path
            if len(data) > limit:
                raise ValueError("too big")
            return data
        raise last

    def typing(self, room, on):
        self.call("PUT", f"rooms/{quote(room)}/typing/{quote(self.user)}",
                  {"typing": on, **({"timeout": 30000} if on else {})})

    def read(self, room, event):
        self.call("POST", f"rooms/{quote(room)}/receipt/m.read/{quote(event)}", {})
