"""Long project jobs run with hq-job (setup/jobs): she reads their state, tells him when one finishes, and answers
"is my training done?". Read only; the states hold a job's name, timing and last few output lines, nothing else."""
import json
import os
import time
from pathlib import Path

FOLDER = Path(os.environ.get("BOT_JOBS", "/jobs"))
GPU = Path(os.environ.get("BOT_GPU", "/status/gpu.json"))
OVER = ("done", "failed", "stopped")
HOLD = 6 * 3600  # the longest a finished job's news waits for the rest of the queue


def all_jobs():
    out = []
    for path in FOLDER.glob("*.json"):
        try:
            job = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(job, dict) and job.get("id") and job.get("made"):
            out.append(job)
    return sorted(out, key=lambda j: j["made"])


def took(job):
    seconds = (job.get("ended") or time.time()) - (job.get("started") or job.get("ended") or time.time())
    hours, minutes = int(seconds // 3600), int(seconds % 3600 // 60)
    return f"{hours}h {minutes}m" if hours else f"{minutes} min" if minutes else f"{int(seconds)} seconds"


def how(job):
    if job["state"] == "failed":
        return f"failed (exit code {job['code']})" if job.get("code") is not None else f"failed: {job.get('note', 'something went wrong')}"
    return {"done": "finished", "stopped": "was stopped"}[job["state"]]


def report(over):
    """The jobs that just ended, in one line: what, how it went, how long. Their output stays in hq-job log, except a
    failed one's last line, which usually says why."""
    said = []
    for job in over:
        last = (job.get("last") or "").strip().split("\n")[-1].strip()[:200] if job["state"] == "failed" else ""
        said.append(f'"{job["name"]}" {how(job)} after {took(job)}' + (f". its last line: {last}" if last else ""))
    if len(said) == 1:
        return f"your job {said[0]}" + ("" if said[0].endswith(".") else ".")
    return f"{len(said)} of your jobs are over: " + "; ".join(said) + "."


def newly_over(store):
    """Jobs that ended since she last told him, each once. While more are still lined up it waits, so a queue is one text
    and not one each, but not past HOLD, and not when one failed. The first look only remembers, so old ones aren't news."""
    told, now = json.loads(store.get("jobs_told") or "null"), time.time()
    everything = all_jobs()
    over = [j for j in everything if j.get("state") in OVER]
    fresh = [] if told is None else [j for j in over if j["id"] not in told and now - j.get("ended", 0) < 86400]
    # a day old and still "running" means hq restarted under it: that one never ends
    more = any(j.get("state") not in OVER and now - j["made"] < 86400 for j in everything)
    if fresh and more and all(j["state"] != "failed" for j in fresh) and now - min(j["ended"] for j in fresh) < HOLD:
        return []  # not marked as told, so they're in the next one
    store.put("jobs_told", json.dumps(sorted({j["id"] for j in over})[-200:]))
    return sorted(fresh, key=lambda j: j["ended"])


def status(task=""):
    jobs = all_jobs()[-6:]
    if not jobs:
        return "you haven't run any jobs with hq-job yet"
    lines = []
    for j in reversed(jobs):
        state = how(j) if j["state"] in OVER else j["state"]
        lines.append(f'"{j["name"]}": {state}' + (f", {took(j)} so far" if j["state"] == "running" else
                                                  f", took {took(j)}" if j["state"] in OVER and j.get("started") else ""))
    return "\n".join(lines)


def gpu_paused():
    try:
        return bool(json.loads(GPU.read_text()).get("paused"))
    except (OSError, ValueError, AttributeError):
        return False
