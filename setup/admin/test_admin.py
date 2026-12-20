"""The admin runner with a stand-in for claude.  python3 -I -B test_admin.py"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    (t / "data").mkdir()
    (t / "data/policies.md").write_text("policy text")
    (t / "data/state.md").write_text("state text")
    (t / "tasks.json").write_text(json.dumps({"open": [{"title": "made up task"}], "done": []}))
    fake = t / "claude"
    fake.write_text(f"""#!{sys.executable}
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
if args[:2] == ["mcp", "list"]:
    up = "Connected" if os.environ.get("FAKE") != "offline" else "Failed to connect"
    print(f"claude.ai Google Calendar: https://x - \u2714 {{up}}\\nclaude.ai Gmail: https://y - \u2714 {{up}}")
    sys.exit(0)
Path({str(t / 'args.json')!r}).write_text(json.dumps({{"args": args, "cwd": os.getcwd(), "files": sorted(os.listdir("."))}}))
mode = os.environ.get("FAKE", "ok")
if mode == "hang":
    import time; time.sleep(5)
if mode == "junk":
    print("not json"); sys.exit(0)
print(json.dumps({{"result": "## Proposed calendar changes\\nNone", "is_error": mode == "error",
                  "permission_denials": [{{"tool_name": "mcp__claude_ai_Google_Calendar__create_event"}}] if mode == "denied" else []}}))
""")
    fake.chmod(0o755)
    env = {**os.environ, "ADMIN_DATA": str(t / "data"), "ADMIN_TASKS": str(t / "tasks.json"),
           "ADMIN_CANVAS": str(t / "canvas.json"), "ADMIN_REPORTS": str(t / "reports"), "ADMIN_CLAUDE": str(fake),
           "ADMIN_PROMPT": str(HERE / "prompt.md"), "ADMIN_WAIT": "2"}

    def run(mode):
        for old in (t / "reports").glob("*.md") if (t / "reports").exists() else []:
            old.unlink()
        r = subprocess.run([sys.executable, "-I", "-B", str(HERE / "hq-admin")], env={**env, "FAKE": mode},
                           capture_output=True, text=True, timeout=60)
        reports = sorted((t / "reports").glob("*.md"))
        return r, reports[-1].read_text() if reports else ""

    r, report = run("ok")
    seen = json.loads((t / "args.json").read_text())
    args = seen["args"]
    assert r.returncode == 0 and "Proposed calendar changes" in report, (r.stdout, r.stderr)
    assert "--restricted" in args and "opus" in args, args
    allowed = args[args.index("--allowedTools") + 1: args.index("--disallowedTools")]
    assert not [a for a in allowed if any(w in a.lower() for w in ("create", "update", "delete", "send", "draft", "reply", "trash", "bash", "write", "edit"))], allowed
    never = args[args.index("--disallowedTools") + 1:]
    assert {"Bash", "mcp__claude_ai_Google_Calendar__delete_event", "mcp__claude_ai_Gmail__send_message"} <= set(never)
    prompt = args[args.index("-p") + 1]
    assert "SHADOW MODE" in prompt and "{now}" not in prompt and "never (the file is missing)" in prompt
    assert seen["files"] == ["policies.md", "state.md", "tasks.json"], seen["files"]
    assert not Path(seen["cwd"]).exists(), "the run folder should be cleaned up"
    assert "made up" not in r.stdout + r.stderr and "Proposed" not in r.stdout + r.stderr, "journal must not hold the report"
    r, report = run("denied")
    assert "## Blocked" in report and "create_event" in report
    r, report = run("error")
    assert r.returncode == 1 and report.startswith("## The run failed")
    r, report = run("junk")
    assert r.returncode == 1 and "unreadable" in report
    # apply: the page drops a request file, the runner takes it once
    req = t / "requests"
    req.mkdir()
    env["ADMIN_REQUESTS"] = str(req)
    env["ADMIN_APPLY_PROMPT"] = str(HERE / "prompt-apply.md")
    (t / "reports").mkdir(exist_ok=True)
    (t / "reports/2026-11-22-1631.md").write_text(
        "## Proposed calendar changes\n1. Create on UT Academic Tasks: made up session. Today 7:00-8:15 PM.\n\n## Flags for Aiden\n- x\n")
    (t / "reports/2026-11-22-0730.md").write_text("## Proposed calendar changes\nNone\n\n## Brief\nquiet")

    def requests(*names, mode="ok"):
        for n in names:
            (req / n).write_text("")
        return subprocess.run([sys.executable, "-I", "-B", str(HERE / "hq-admin"), "--requests"],
                              env={**env, "FAKE": mode}, capture_output=True, text=True, timeout=60)

    (t / "args.json").unlink()
    r = requests("apply-2026-11-22-1631")
    seen = json.loads((t / "args.json").read_text())
    args = seen["args"]
    allowed = args[args.index("--allowedTools") + 1: args.index("--disallowedTools")]
    prompt = args[args.index("-p") + 1]
    assert r.returncode == 0 and not list(req.iterdir()), r.stderr
    assert "mcp__claude_ai_Google_Calendar__create_event" in allowed and "mcp__claude_ai_Google_Calendar__delete_event" in allowed
    assert not [a for a in allowed if "Gmail" in a or a == "Bash"], allowed
    assert "made up session" in prompt and "Flags for Aiden" not in prompt and "{changes}" not in prompt
    assert seen["files"] == ["policies.md", "state.md"], seen["files"]
    applied = t / "reports/2026-11-22-1631.applied.md"
    assert applied.read_text().startswith("Applied ")
    (t / "args.json").unlink()
    requests("apply-2026-11-22-1631")
    assert not (t / "args.json").exists(), "applied twice"
    requests("apply-2026-11-22-0730")
    assert not (t / "args.json").exists() and "proposes no changes" in (t / "reports/2026-11-22-0730.applied.md").read_text()
    for bad in ("apply-..x", "apply-2026-11-22-1631.md", "apply-2026-11-22-9999", "rm -rf", "apply-"):
        requests(bad)
    assert not (t / "args.json").exists() and not list(req.iterdir()), "odd requests must do nothing"
    before = len(list((t / "reports").glob("[0-9]*[0-9].md")))
    requests("run")
    assert len(list((t / "reports").glob("[0-9]*[0-9].md"))) >= before and (t / "args.json").exists()
    # automatic: the run applies its own report
    (t / "data/auto").write_text("")
    for old in (t / "reports").glob("*"):
        old.unlink()
    (t / "args.json").unlink()
    r = requests("run")
    applied = list((t / "reports").glob("*.applied.md"))
    prompt = json.loads((t / "args.json").read_text())["args"]
    assert r.returncode == 0 and len(applied) == 1, (r.stdout, r.stderr, list((t / "reports").iterdir()))
    assert "nothing to apply" in applied[0].read_text().lower() or "Applied" in applied[0].read_text()
    r, report = run("error")
    assert not list((t / "reports").glob("*.applied.md")), "a failed report must not be applied"
    # right after a boot the Google connectors may not be up: wait, and if they never come, no report and a failure
    (t / "data/auto").unlink()
    (t / "args.json").unlink()
    r, report = run("offline")
    assert r.returncode == 1 and report == "" and not (t / "args.json").exists(), (r.stdout, report)
    assert "not reachable" in r.stdout
    # undo: the apply run's record of what it did is kept apart, checked, and only a real list is kept
    import importlib.machinery, importlib.util
    loader = importlib.machinery.SourceFileLoader("hq_admin", str(HERE / "hq-admin"))
    spec = importlib.util.spec_from_loader("hq_admin", loader)
    admin = importlib.util.module_from_spec(spec)
    loader.exec_module(admin)
    said, record = admin.split_undo('1. done\nUNDO:\n[{"n": 1, "did": "created", "calendar": "c1", "event": "e1", "title": "made up"}]')
    assert said == "1. done" and json.loads(record)[0]["event"] == "e1", (said, record)
    assert admin.split_undo("1. skipped\nUNDO:\n[]") == ("1. skipped", None)
    assert admin.split_undo('UNDO: [{"did": "rm -rf"}]')[1] is None, "an odd record is never kept"
    assert admin.split_undo("1. done")[1] is None
    assert "UNDO:" in (HERE / "prompt-apply.md").read_text() and "{undo}" in (HERE / "prompt-undo.md").read_text()
    print("admin runner ok")
