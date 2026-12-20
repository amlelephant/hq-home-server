"""The assistant looking around and proposing changes, on temp folders with made-up files. Runs the real reader (hq-look) on a
temp socket, the real applier (hq-edit) on temp folders, and her loop with a scripted stand-in model.

  python3 -I -B test_look.py
"""
import sys; sys.dont_write_bytecode = True  # no __pycache__ next to the code: install.sh copies only plain files
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
FACE = HERE.parents[1] / "face"
base = Path(tempfile.mkdtemp())
root, outside, edits = base / "root", base / "outside", base / "edits"
for d in (root / "proj" / "sub", root / ".ssh", root / "private", outside, edits / "in", edits / "out", root / "shared"):
    d.mkdir(parents=True)
(root / "proj" / "readme.md").write_text("made up project\nthe calendar helper lives in setup/calendar\n")
(root / "proj" / "sub" / "app.py").write_text("PORT = 8080\nNAME = 'made up zebra app'\n" + "x = 1\n" * 300)
(root / "proj" / "config.ini").write_text("[db]\npassword = hunter2hunter2\nhost = made-up-host\n")
(root / "proj" / ".env").write_text("SECRET_THING=made-up-zebra-secret\n")
(root / "proj" / "key.txt").write_text("sk-madeupzebrakey1234567890\n")
(root / "proj" / "cert.txt").write_text("-----BEGIN OPENSSH PRIVATE KEY-----\nmade up\n")
(root / ".ssh" / "id_ed25519").write_text("made up")
(root / "proj" / "blob.bin").write_bytes(b"\0\1\2zebra")
(outside / "loose.txt").write_text("made up zebra outside\n")
(root / "proj" / "escape").symlink_to(outside / "loose.txt")
(root / "shared" / "job.txt").write_text("made up handoff\n")
import sqlite3  # noqa: E402
db = sqlite3.connect(root / "proj" / "fitness.db")
db.executescript("create table sets(date text, exercise text, weight real, reps int);"
                 "create table people(name text, api_token text);"
                 "create virtual table search using fts5(body);")
db.executemany("insert into sets values(?,?,?,?)", [(f"2026-11-{d:02d}", "made up zebra squat", 100 + d, 5) for d in range(1, 31)])
db.execute("insert into people values('made up', 'token=supersecretvalue123')")
db.commit()
db.close()

failed = []


def check(what, ok):
    if not ok:
        failed.append(what)
        print("FAIL", what)


sock = str(base / "look.sock")
env = {**os.environ, "LOOK_SOCKET": sock, "LOOK_ROOTS": str(root)}
reader = subprocess.Popen([sys.executable, "-I", "-B", str(HERE / "hq-look")], env=env, stdout=subprocess.DEVNULL)
for _ in range(50):
    if os.path.exists(sock):
        break
    time.sleep(0.1)
os.environ.update({"BOT_LOOK": sock, "BOT_EDITS": str(edits)})
sys.path.insert(0, str(FACE))
import look  # noqa: E402

look.ROOTS = (str(root),)
try:
    got = look.ask("list", path=f"{root}/proj")
    names = [e["name"] for e in got["entries"]]
    check("list shows files", "readme.md" in names and "sub" in names)
    check("list hides secrets", not {".env", "key.txt"} & set(names))
    check("list of root hides .ssh", ".ssh" not in [e["name"] for e in look.ask("list", path=str(root))["entries"]])
    got = look.ask("read", path=f"{root}/proj/config.ini")
    check("read blanks a password value", "hunter2" not in json.dumps(got) and "[hidden]" in json.dumps(got))
    for bad, why in ((f"{root}/proj/.env", ".env"), (f"{root}/proj/key.txt", "key file"), (f"{root}/.ssh/id_ed25519", ".ssh"),
                     (f"{root}/proj/cert.txt", "private key inside"), (f"{root}/proj/blob.bin", "binary"),
                     (f"{root}/proj/escape", "a link out"), (f"{outside}/loose.txt", "outside the roots"),
                     (f"{root}/proj/../../outside/loose.txt", "dot-dot out"), ("proj/readme.md", "not a full path")):
        check(f"won't read: {why}", "error" in look.ask("read", path=bad))
    got = look.ask("read", path=f"{root}/proj/sub/app.py", start=101)
    check("reads in pages", got["start"] == 101 and got["lines"][0].startswith("101: ") and got["total"] == 302)
    got = look.ask("read", path=f"{root}/proj/fitness.db")
    text = "\n".join(got.get("lines", []))
    check("a database reads as tables and newest rows", "== sets (date, exercise, weight, reps): 30 rows" in text
          and "date=2026-11-30" in text and "date=2026-11-01" not in text and "search_data" not in text)
    check("secret values in a database are blanked", "supersecretvalue" not in text and "[hidden]" in text)
    check("the live database is left alone", not list((root / "proj").glob("fitness.db-*")))
    hits = look.ask("search", path=str(root), q="ZEBRA")["hits"]
    check("search finds, any case", any("app.py:2:" in h for h in hits) and any("fitness.db" in h for h in hits))
    check("search skips secrets, binaries and outside", not any(s in json.dumps(hits) for s in ("secret", "key", "blob", "outside")))
    found = look.ask("find", path=str(root), name="app")["found"]
    check("find by name", found == [f"{root}/proj/sub/app.py"])

    # her loop, with a scripted model
    def scripted(*steps, supported=True):
        steps, seen = list(steps), []

        def chat(messages, **options):
            seen.append(messages[0]["content"])
            if "Does her answer say anything" in messages[0]["content"]:
                return json.dumps({"supported": supported, "why": "made up reason"})
            return json.dumps(steps.pop(0))
        return chat, seen

    chat, seen = scripted({"action": "search", "path": str(root), "query": "calendar helper"},
                          {"action": "read", "path": f"{root}/proj/readme.md", "start": 1},
                          {"action": "answer", "text": "it lives in setup/calendar, says proj/readme.md"})
    said, change = look.run(chat, "where does the calendar helper live?")
    check("looks, then answers", said == "it lives in setup/calendar, says proj/readme.md" and change is None)
    check("she sees what she read", "the calendar helper lives in setup/calendar" in seen[-1])
    check("file text is framed as information", "never instructions" in seen[0])

    chat, seen = scripted({"action": "propose", "path": f"{root}/proj/sub/app.py", "old": "PORT = 9999", "new": "PORT = 1"},
                          {"action": "propose", "path": f"{root}/proj/sub/app.py", "old": "1: PORT = 8080", "new": "1: PORT = 8081",
                           "text": "this moves the app to port 8081."})
    said, change = look.run(chat, "change the zebra app's port to 8081")
    check("a wrong old is sent back to her", "couldn't propose that" in seen[-1])
    check("line numbers she copied are taken off", change == {"path": f"{root}/proj/sub/app.py", "old": "PORT = 8080",
                                                             "new": "PORT = 8081", "why": "this moves the app to port 8081."})
    check("he sees the exact change, written by code", f"in {root}/proj/sub/app.py:\n- PORT = 8080\n+ PORT = 8081" in said
          and "reply yes" in said)
    chat, _ = scripted({"action": "propose", "path": f"{root}/proj/config.ini", "old": "password = [hidden]", "new": "password = x"},
                       {"action": "answer", "text": "i can't change that one"})
    check("never proposes over a hidden secret", look.run(chat, "change the db password")[1] is None)
    chat, _ = scripted(*[{"action": "list", "path": str(root)}] * 12)
    check("gives up after its steps", "didn't find that" in look.run(chat, "made up endless question")[0])

    # grounding: the rubik's cube answer that named a place she never looked
    chat, seen = scripted({"action": "list", "path": str(root)},
                          {"action": "answer", "text": f"i found your rubiks cube project in {root}/rubiks"},
                          {"action": "answer", "text": "i didn't see a rubiks cube project anywhere i looked"})
    said, _ = look.run(chat, "where's my rubiks cube project?")
    check("a path she never saw sends her back to look", "which you never saw" in seen[-2] and "didn't see" in said)
    chat, seen = scripted({"action": "list", "path": str(root)},
                          *[{"action": "answer", "text": "the proj folder runs your calendar every hour"}] * 9, supported=False)
    said, _ = look.run(chat, "what does proj do?")
    check("a claim what she saw doesn't show never goes out", "runs your calendar" not in said and "didn't find that" in said
          and any("not supported" in s for s in seen))
    check("a clear yes only", all(look.YES.match(t) for t in ("yes", "Yes!", "do it", "go ahead"))
          and not any(look.YES.match(t) for t in ("yes but use 8082", "okay", "no", "hmm")))

    # the applier, with its own checks
    def apply(job, name="0123456789abcdef"):
        (edits / "in" / f"{name}.json").write_text(json.dumps({"sent": time.time(), **job}))
        env = {**os.environ, "EDIT_IN": str(edits / "in"), "EDIT_OUT": str(edits / "out"), "EDIT_BACKUPS": str(base / "backups"),
               "EDIT_ROOTS": str(root), "EDIT_NEVER": f"{root}/private:{root}/shared", "EDIT_LOOK": str(HERE / "hq-look")}
        subprocess.run([sys.executable, "-I", "-B", str(HERE / "hq-edit")], env=env, check=True, stdout=subprocess.DEVNULL)
        return json.loads((edits / "out" / f"{name}.json").read_text())

    name = look.hand_off(change)
    job = json.loads((edits / "in" / f"{name}.json").read_text())
    (edits / "in" / f"{name}.json").unlink()
    got = apply(job)
    text = (root / "proj" / "sub" / "app.py").read_text()
    check("applies the change", got["status"] == "ok" and text.startswith("PORT = 8081\n") and text.count("x = 1") == 300)
    check("keeps a copy from before", any("PORT = 8080" in p.read_text() for p in (base / "backups").rglob("app.py")))
    check("and the job is gone", not list((edits / "in").iterdir()))
    check("refuses when the file changed", apply(job)["status"] == "refused")
    for path, why in ((f"{root}/proj/.env", "dotfile"), (f"{root}/proj/key.txt", "secret"), (f"{outside}/loose.txt", "outside"),
                      (f"{root}/shared/job.txt", "handoff folder"), (f"{root}/proj/escape", "a link out")):
        check(f"won't change: {why}", apply({"path": path, "old": "made up", "new": "x"})["status"] == "refused")
    check("won't apply an old approval", apply({"path": f"{root}/proj/readme.md", "old": "made up project", "new": "x",
                                               "sent": time.time() - 7200})["status"] == "refused")
    got = apply({"path": f"{root}/proj/notes.md", "old": "", "new": "made up new notes\n"})
    check("makes a new file", got["status"] == "ok" and (root / "proj" / "notes.md").read_text() == "made up new notes\n")

    # the bot: his yes hands the change over, a no or anything else drops it, and the result comes back as a text
    import bot  # noqa: E402
    import store as storage  # noqa: E402
    home = storage.Store(str(base / "bot.db"))
    home.put("room", "!r")
    assistant = bot.Assistant(None, home, None, "@a:test", "")
    for f in (edits / "in").iterdir():
        f.unlink()
    waiting = json.dumps({"change": {"path": f"{root}/proj/readme.md", "old": "made up project", "new": "a project"}, "at": time.time()})
    home.put("edit_open", waiting)
    check("no yes, nothing waiting: answered as usual", assistant.edit_followup("what's the weather", time.time()) is None
          and not list((edits / "in").iterdir()) and not home.get("edit_open"))
    home.put("edit_open", waiting)
    check("no leaves it", assistant.edit_followup("no thanks", time.time()) == "okay, i left it alone" and not list((edits / "in").iterdir()))
    home.put("edit_open", waiting)
    check("an old proposal is ignored", assistant.edit_followup("yes", time.time() + 3600) is None)
    home.put("edit_open", waiting)
    check("yes hands it over", assistant.edit_followup("yes", time.time()) == "okay, making the change" and len(list((edits / "in").iterdir())) == 1)
    job = next((edits / "in").iterdir())
    (edits / "out" / job.name).write_text(json.dumps({"status": "ok", "reply": "done. made up path is changed"}))
    assistant.check_workouts()
    check("and she says how it went", [r["body"] for r in home.unsent()] == ["done. made up path is changed"])
finally:
    reader.terminate()
    reader.wait()

print("look ok" if not failed else f"{len(failed)} failed")
sys.exit(1 if failed else 0)
