"""Long project jobs run with hq-job (setup/jobs): she reads their state, tells him when one finishes, and answers
"is my training done?". Read only; the states hold a job's name, timing and last few output lines, nothing else."""
import json
import os
import time
from pathlib import Path

FOLDER = Path(os.environ.get("BOT_JOBS", "/jobs"))
GPU = Path(os.environ.get("BOT_GPU", "/status/gpu.json"))
OVER = ("done", "failed", "stopped")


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


def report(job):
    """One finished job, plainly: what, how it went, how long, and its last lines."""
    how = {"done": "finished", "failed": f"failed (exit code {job.get('code')})" if job.get("code") is not None
           else f"failed: {job.get('note', 'something went wrong')}", "stopped": "was stopped"}[job["state"]]
    last = f"\nits last lines:\n{job['last']}" if job.get("last") else ""
    return f'your job "{job["name"]}" {how} after {took(job)}.{last}'


def newly_over(store):
    """Jobs that ended since she last looked, each once. The first look only remembers, so old ones aren't news."""
    told = set(json.loads(store.get("jobs_told") or "null") or [])
    first = store.get("jobs_told") is None
    over = [j for j in all_jobs() if j.get("state") in OVER]
    fresh = [] if first else [j for j in over if j["id"] not in told and time.time() - j.get("ended", 0) < 86400]
    store.put("jobs_told", json.dumps(sorted({j["id"] for j in over})[-200:]))
    return fresh


def status(task=""):
    jobs = all_jobs()[-6:]
    if not jobs:
        return "you haven't run any jobs with hq-job yet"
    lines = []
    for j in reversed(jobs):
        state = j["state"] if j["state"] not in OVER else report(j).split(" after ")[0].split('" ', 1)[1]
        lines.append(f'"{j["name"]}": {state}' + (f", {took(j)} so far" if j["state"] == "running" else
                                                  f", took {took(j)}" if j["state"] in OVER and j.get("started") else ""))
    return "\n".join(lines)


def gpu_paused():
    try:
        return bool(json.loads(GPU.read_text()).get("paused"))
    except (OSError, ValueError, AttributeError):
        return False
