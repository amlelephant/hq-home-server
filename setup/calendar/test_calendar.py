"""The calendar helper with a fake Claude. Made-up requests only.

  python3 -I -B test_calendar.py
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
failed = []


def check(what, ok):
    if not ok:
        failed.append(what)
        print("FAIL", what)


FAKE = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
Path(os.environ["SEEN"]).write_text(json.dumps({"args": sys.argv[1:], "files": sorted(os.listdir(".")),
                                               "admin": Path("admin-reports.md").read_text() if os.path.exists("admin-reports.md") else ""}))
mode = Path(os.environ["MODE"]).read_text()
if mode == "error":
    print(json.dumps({"is_error": True, "result": "boom"}))
else:
    print(json.dumps({"result": {"ok": 'Done.\n{"reply": "added made up gym,\n tue 6-7pm on Personal"}',
                                 "junk": "I did it!", "empty": '{"reply": "  "}',
                                 "ask": '{"reply": "delete these 10?", "waiting": true}'}[mode]}))
'''

with tempfile.TemporaryDirectory() as folder:
    t = Path(folder)
    for part in ("cal/in", "cal/out", "data", "reports"):
        (t / part).mkdir(parents=True)
    (t / "claude").write_text(FAKE)
    (t / "claude").chmod(0o755)
    (t / "data/policies.md").write_text("made up rules")
    for n in range(6):
        (t / "reports" / f"2026-11-1{n}-0730.md").write_text("made up report")
    (t / "reports" / "notes.txt").write_text("not a report")
    env = {**os.environ, "CALENDAR_FOLDER": str(t / "cal"), "CALENDAR_PROMPT": str(HERE / "prompt.md"),
           "CALENDAR_POLICIES": str(t / "data/policies.md"), "CALENDAR_REPORTS": str(t / "reports"), "CALENDAR_CLAUDE": str(t / "claude"),
           "SEEN": str(t / "seen.json"), "MODE": str(t / "mode")}

    def run(mode, job="a" * 16, request='add made up gym tue at 6 "now"'):
        (t / "mode").write_text(mode)
        (t / "cal/in" / f"{job}.json").write_text(json.dumps({"request": request, "sent": 1795300000}))
        r = subprocess.run([sys.executable, "-I", "-B", str(HERE / "hq-calendar")], env=env, capture_output=True, text=True, timeout=60)
        return r, json.loads((t / "cal/out" / f"{job}.json").read_text())

    r, out = run("ok")
    seen = json.loads((t / "seen.json").read_text())
    args = seen["args"]
    allowed = args[args.index("--allowedTools") + 1:args.index("--disallowedTools")]
    check("runs", r.returncode == 0 and out == {"status": "ok", "reply": "added made up gym, tue 6-7pm on Personal", "waiting": False})
    r, out = run("ask", "e" * 16)
    check("says when it's waiting for him", out == {"status": "ok", "reply": "delete these 10?", "waiting": True})
    check("restricted opus", "--restricted" in args and "opus" in args)
    check("calendar tools only", "mcp__claude_ai_Google_Calendar__create_event" in allowed and "Read" in allowed
          and not any("Gmail" in a or a in ("Bash", "Write", "WebFetch") for a in allowed))
    check("shell and web refused outright", all(x in args for x in ("Bash", "WebFetch", "WebSearch")))
    check("only his rules and reports in its folder", seen["files"] == ["admin-reports.md", "policies.md"])
    check("the 4 newest admin reports", [f"2026-11-1{n}-0730" for n in range(2, 6)] == __import__("re").findall(r"report (\S+) =", seen["admin"]))
    prompt = args[args.index("-p") + 1]
    check("prompt has the request and time", "add made up gym tue at 6 'now'" in prompt and "2026-11-21" in prompt)
    check("request taken", not any((t / "cal/in").iterdir()))
    check("answer readable by the assistant's group only", (t / "cal/out" / f"{'a' * 16}.json").stat().st_mode & 0o777 == 0o640)
    check("log holds no words", "gym" not in r.stdout + r.stderr and "calendar request: ok" in r.stdout)
    for mode in ("junk", "error", "empty"):
        r, out = run(mode, "b" * 16)
        check(f"{mode}: says it couldn't", out["status"] == "failed" and "couldn't get to your calendar" in out["reply"])
    r, out = run("ok", "c" * 16, "")
    check("no request: nothing asked", out["status"] == "failed")
    (t / "cal/in" / "junk name.txt").write_text("x")
    run("ok", "d" * 16)
    check("odd files cleared", not (t / "cal/in" / "junk name.txt").exists())

print("calendar helper ok" if not failed else f"{len(failed)} failed")
sys.exit(bool(failed))
