"""The assistant's memory socket for the Memory page, on a throwaway store. Made-up notes only.

  python3 -I -B test_memapi.py
"""
import sys; sys.dont_write_bytecode = True  # no __pycache__ next to the code: install.sh copies only plain files
import json
import os
import socket
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "face"))
os.environ["BOT_EMBED"] = ""
import memapi  # noqa: E402
import memory  # noqa: E402
import store as storage  # noqa: E402

failed = []


def check(what, ok):
    if not ok:
        failed.append(what)
        print("FAIL", what)


def call(sock, method, path, body=None):
    import http.client

    class Conn(http.client.HTTPConnection):
        def connect(self):
            self.sock = socket.socket(socket.AF_UNIX)
            self.sock.connect(sock)

    conn = Conn("localhost", timeout=5)
    conn.request(method, path, json.dumps(body).encode() if body is not None else None)
    reply = conn.getresponse()
    data = json.loads(reply.read() or b"{}")
    conn.close()
    return reply.status, data


folder = tempfile.mkdtemp(prefix="memapi-")
sock = os.path.join(folder, "the assistant.sock")
s = storage.Store(os.path.join(folder, "the assistant.db"))
now = time.time()
s.heard("$a", "!r", "my made up sister lives in made up dallas", now - 900, "")
text = s.run("select id from messages")[0]["id"]
sister = s.remember("fact", "His sister lives in Dallas.", {text})
plan = s.remember("open", "Made up concert on Dec 5.", {text}, "2026-12-05")
s.set_profile({"built": now, "sections": [{"name": "People", "lines": [{"text": "Sister in Dallas.", "notes": [sister]}]}]})
s.run("insert into diary values('2026-11-20', 'He talked about his made up sister.', 0)")
s.run("insert into vectors values('note', ?, x'00')", str(sister))
memapi.serve(s, sock)
check("socket only for its group", os.stat(sock).st_mode & 0o777 == 0o660)

code, data = call(sock, "GET", "/memory")
check("lists everything", code == 200 and len(data["notes"]) == 2 and data["diary"][0]["date"] == "2026-11-20"
      and data["profile"]["sections"][0]["lines"][0]["text"] == "Sister in Dallas.")

code, data = call(sock, "POST", "/note/add", {"body": "  He is allergic to made up cats. ", "kind": "fact"})
mine = data["result"]
check("adds a note by hand", code == 200 and any(n["body"] == "He is allergic to made up cats." and n["by_hand"]
                                                 for n in call(sock, "GET", "/memory")[1]["notes"]))
check("plans keep a date", call(sock, "POST", "/note/add", {"body": "Made up trip.", "kind": "open", "due": "2026-12-20"})[0] == 200
      and any(n["due"] == "2026-12-20" for n in call(sock, "GET", "/memory")[1]["notes"]))

code, _ = call(sock, "POST", "/note/edit", {"id": sister, "body": "His sister lives in Austin now."})
got = {n["id"]: n for n in call(sock, "GET", "/memory")[1]["notes"]}
check("edits a note", code == 200 and got[sister]["body"] == "His sister lives in Austin now.")
check("an edit takes the old wording out of the profile", not s.profile()["sections"])
check("an edit drops the old search numbers", not s.run("select 1 from vectors where kind='note' and ref=?", str(sister)))
call(sock, "POST", "/note/edit", {"id": plan, "body": "Made up concert moved.", "due": "2026-12-06"})
check("a plan's date can change", {n["id"]: n for n in call(sock, "GET", "/memory")[1]["notes"]}[plan]["due"] == "2026-12-06")

s.set_profile({"built": now, "sections": [{"name": "People", "lines": [{"text": "Sister in Austin.", "notes": [sister]}]}]})
code, _ = call(sock, "POST", "/profile/forget", {"section": "People", "line": 0})
check("forgetting a profile line forgets its notes too", code == 200 and not s.profile()["sections"]
      and sister not in {f["id"] for f in s.facts()})

code, _ = call(sock, "POST", "/diary/edit", {"date": "2026-11-20", "body": "Made up better entry."})
check("edits a diary day", code == 200 and call(sock, "GET", "/memory")[1]["diary"][0]["body"] == "Made up better entry.")
call(sock, "POST", "/diary/forget", {"date": "2026-11-20"})
check("forgets a diary day", not call(sock, "GET", "/memory")[1]["diary"])

class Chat:
    def __call__(self, messages, **options):
        return json.dumps({"entry": "made up rewrite"})
s.heard("$b", "!r", "made up again", time.mktime((2026, 11, 20, 12, 0, 0, 0, 0, -1)), "")
s.heard("$c", "!r", "made up more", time.mktime((2026, 11, 20, 12, 5, 0, 0, 0, -1)), "")
memory.write_diary(s, Chat(), time.mktime((2026, 11, 22, 5, 0, 0, 0, 0, -1)))
check("a forgotten day isn't written again", not call(sock, "GET", "/memory")[1]["diary"])

code, _ = call(sock, "POST", "/note/forget", {"id": mine})
check("forgets a note", code == 200 and mine not in {f["id"] for f in s.facts()})
s.removed("$a")
check("hand-written notes survive deleting texts", any(f["body"] == "Made up trip." for f in s.facts()))

for path, body in (("/note/edit", {"id": "1", "body": "x"}), ("/note/edit", {"id": 99999, "body": "x"}), ("/note/add", {"body": "   "}),
                   ("/diary/edit", {"date": "nope", "body": "x"}), ("/profile/forget", {"section": "People", "line": 7}),
                   ("/note/forget", {"id": True}), ("/note/add", [1, 2])):
    check(f"refuses {path} {body}", call(sock, "POST", path, body)[0] == 400)
check("unknown path", call(sock, "POST", "/drop", {})[0] == 404 and call(sock, "GET", "/x")[0] == 404)

print("memory socket ok" if not failed else f"{len(failed)} failed")
sys.exit(bool(failed))
