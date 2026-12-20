"""The workout photo reader with a fake Claude, and the fitness page's import of what it read. Made-up data only.

  python3 -I -B test_workout.py
"""
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "stacks" / "web-chat"))
import fitness  # noqa: E402

failed = []


def check(what, ok):
    if not ok:
        failed.append(what)
        print("FAIL", what)


FAKE = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
Path(os.environ["SEEN"]).write_text(json.dumps({"args": args, "cwd": os.getcwd(), "files": sorted(os.listdir("."))}))
mode = Path(os.environ["MODE"]).read_text()
answers = {
  "ok": "Here you go:\n```json\n" + json.dumps({"sessions": [
      {"date": "2026-11-21", "session": "Push", "exercises": [
          {"name": "Incline DB press", "sets": [{"weight": 45, "reps": 10}, {"weight": 45, "reps": 9}, {"weight": "x", "reps": 3}]},
          {"name": "Dips", "sets": [{"weight": 0, "reps": 12}]}, {"name": "", "sets": [{"weight": 1, "reps": 1}]}]},
      {"date": "2031-01-01", "session": "Legs", "exercises": [{"name": "Squat", "sets": [{"weight": 135, "reps": 8}]}]},
      {"date": "2026-11-20", "session": "Chest day", "exercises": [{"name": "Pec fly", "sets": [{"weight": 1e9, "reps": 8}]}]}],
    "unclear": ["Squat set 3 reps", ""]}) + "\n```",
  "junk": "I can't help with that.",
}
if mode == "error":
    print(json.dumps({"is_error": True, "result": "boom"}))
else:
    print(json.dumps({"result": answers[mode]}))
'''

with tempfile.TemporaryDirectory() as folder:
    t = Path(folder)
    for part in ("work/in", "work/out", "export"):
        (t / part).mkdir(parents=True)
    (t / "claude").write_text(FAKE)
    (t / "claude").chmod(0o755)
    (t / "export" / "program.json").write_text(json.dumps([{"day": "Push", "exercise": "Incline DB press", "subs": "machine"}]))
    env = {**os.environ, "WORKOUT_FOLDER": str(t / "work"), "WORKOUT_PROGRAM": str(t / "export" / "program.json"),
           "WORKOUT_PROMPT": str(HERE / "prompt-workout.md"), "WORKOUT_CLAUDE": str(t / "claude"),
           "SEEN": str(t / "seen.json"), "MODE": str(t / "mode")}

    def drop(job, sent=1795300000):
        (t / "work/in" / f"{job}.jpg").write_bytes(b"made up photo")
        (t / "work/in" / f"{job}.json").write_text(json.dumps({"sent": sent}))

    def run(mode):
        (t / "mode").write_text(mode)
        return subprocess.run([sys.executable, "-I", "-B", str(HERE / "hq-workout")], env=env, capture_output=True, text=True, timeout=60)

    drop("a" * 16)
    r = run("ok")
    out = json.loads((t / "work/out" / f"{'a' * 16}.json").read_text())
    seen = json.loads((t / "seen.json").read_text())
    check("runs", r.returncode == 0)
    check("restricted, read only, opus", "--restricted" in seen["args"] and seen["args"][seen["args"].index("--allowedTools") + 1] == "Read"
          and "Bash" in seen["args"] and "opus" in seen["args"])
    check("Claude's folder holds only the photo", seen["files"] == ["photo.jpg"] and seen["cwd"] != str(t / "work/in"))
    prompt = seen["args"][seen["args"].index("-p") + 1]
    check("prompt names the photo, date and program", "photo.jpg" in prompt and "2026-11-21" in prompt
          and "Push: Incline DB press (substitutes: machine)" in prompt and "{" in prompt)
    check("photo taken from the inbox", not any((t / "work/in").iterdir()))
    check("read ok", out["status"] == "ok")
    first = out["sessions"][0]
    check("good sets kept, junk dropped", first["exercises"] == [
        {"name": "Incline DB press", "sets": [{"weight": 45.0, "reps": 10}, {"weight": 45.0, "reps": 9}]},
        {"name": "Dips", "sets": [{"weight": 0.0, "reps": 12}]}])
    check("future day dropped", all(s["date"] != "2031-01-01" for s in out["sessions"]))
    check("unknown session name blanked, absurd weight dropped", len(out["sessions"]) == 1)
    check("unclear kept", out["unclear"] == ["Squat set 3 reps"])
    check("log holds counts only", "Incline" not in r.stdout + r.stderr and "workout read: ok, 1 days, 2 exercises" in r.stdout)
    check("result readable by the page and the assistant", (t / "work/out" / f"{'a' * 16}.json").stat().st_mode & 0o777 == 0o644)

    for mode in ("junk", "error"):
        drop("b" * 16)
        run(mode)
        check(f"{mode}: reported as failed", json.loads((t / "work/out" / f"{'b' * 16}.json").read_text()) == {"status": "failed"})
    (t / "work/in" / "weird name.txt").write_text("x")
    run("ok")
    check("odd files cleared so it doesn't keep waking up", not (t / "work/in" / "weird name.txt").exists())

    # the page's side
    store = fitness.Fitness(":memory:")
    store.weigh(dt.date(2026, 11, 21), 150)
    today = dt.date(2026, 11, 22)
    check("imports what was read", fitness.take_photos(store, str(t / "work/out"), today) == 2)
    sets = store.sets_on(dt.date(2026, 11, 21))
    check("sets saved", [(s["exercise"], s["weight"], s["reps"]) for s in sets] ==
          [("Incline DB press", 45, 10), ("Incline DB press", 45, 9), ("Dips", 0, 12)])
    check("session filled in, weight kept", store.days(dt.date(2026, 11, 21))["2026-11-21"]["session"] == "Push"
          and store.weights(dt.date(2026, 11, 21))["2026-11-21"] == 150)
    check("each file once", fitness.take_photos(store, str(t / "work/out"), today) == 0 and len(store.sets_on(dt.date(2026, 11, 21))) == 3)
    (t / "work/out" / f"{'d' * 16}.json").write_text(json.dumps({"status": "ok", "sessions": [{"date": "2026-11-21", "session": "Pull",
        "exercises": [{"name": "Incline DB press", "sets": [{"weight": 50, "reps": 8}]}]}]}))
    fitness.take_photos(store, str(t / "work/out"), today)
    sets = store.sets_on(dt.date(2026, 11, 21))
    check("a re-sent page replaces, doesn't double", [(s["exercise"], s["weight"]) for s in sets] == [("Dips", 0), ("Incline DB press", 50)])
    check("a session already set is kept", store.days(dt.date(2026, 11, 21))["2026-11-21"]["session"] == "Push")
    (t / "work/out" / f"{'e' * 16}.json").write_text("{broken")
    (t / "work/out" / f"{'f' * 16}.json").write_text(json.dumps({"status": "ok", "sessions": [{"date": "nope"}, 5, {"date": "2026-11-19",
        "exercises": [{"name": "Row", "sets": [{"weight": -5, "reps": 8}]}]}]}))
    fitness.take_photos(store, str(t / "work/out"), today)
    check("malformed results don't save anything", not store.sets_on(dt.date(2026, 11, 19)))
    store.run("insert into program(day, exercise, scheme, subs) values('Push', 'Incline DB press', '3 × 8–12', 'machine')")
    path = str(t / "export" / "program.json")
    fitness.export_program(store, path)
    check("program exported", json.loads(Path(path).read_text()) == [{"day": "Push", "exercise": "Incline DB press", "subs": "machine"}]
          and os.stat(path).st_mode & 0o777 == 0o644)

print("workout reader ok" if not failed else f"{len(failed)} failed")
sys.exit(bool(failed))
