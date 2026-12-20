"""The assistant texting first: when she may (allowed), and what's on his plate (tasks, flags). checkin.py decides whether
anything is worth a text. Every check is on hq: the task list, this morning's admin report, her own notes. Nothing goes to Claude, and what she says is written by her own voice.

Rules, so it stays a nice surprise and never nagging:
  - only between 10am and 9:30pm Central time, at most 2 a day, at least 4 hours apart
  - never while they're talking (he texted in the last 3 hours), never twice in a row without an answer
  - each task, flag or note gets one text at most
  - "!quiet" turns it off, "!chatty" back on
What she reached out about is kept in her meta table (keys only), never in a log.
"""
import datetime as dt
import hashlib
import json
import re
from zoneinfo import ZoneInfo

import abilities
from own import USER

ZONE = ZoneInfo("America/Chicago")
WAKE, SLEEP = 10, 21.5  # hours
PER_DAY, APART, TALKING = 2, 4 * 3600, 3 * 3600


def key(*parts):
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()[:16]


def state(store):
    try:
        got = json.loads(store.get("reach") or "{}")
    except ValueError:
        got = {}
    return {"sent": got.get("sent", []), "done": got.get("done", []), "off": bool(got.get("off"))}


def save(store, s):
    s["done"] = s["done"][-300:]
    s["sent"] = s["sent"][-20:]
    store.put("reach", json.dumps(s))


def set_quiet(store, off):
    s = state(store)
    s["off"] = off
    save(store, s)


def allowed(store, now):
    """May she text first right now? Only timing; whether there's anything to say comes after."""
    s = state(store)
    local = dt.datetime.fromtimestamp(now, ZONE)
    if s["off"] or not WAKE <= local.hour + local.minute / 60 < SLEEP:
        return False
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    if sum(1 for t in s["sent"] if t >= midnight) >= PER_DAY or any(now - t < APART for t in s["sent"]):
        return False
    last = store.run("select who, kind, at from messages order by id desc limit 1")
    if not last:
        return False  # they've never talked; the first hello is his
    if last[0]["who"] == USER and last[0]["kind"] in ("reach", "morning", "sunday"):
        return False  # her last one is still unanswered
    his = store.run("select max(at) from messages where who='aiden'")[0][0] or 0
    return now - his >= TALKING


def flags(today):
    """This morning's "Flags for Aiden", one line each."""
    try:
        reports = sorted(p for p in abilities.REPORTS.glob(f"{today.isoformat()}-*.md") if not p.name.endswith(".applied.md"))
        text = reports[-1].read_text(errors="replace")[:20000] if reports else ""
    except OSError:
        return []
    found = re.search(r"^##\s*Flags for Aiden\s*$(.*?)(?=^##\s|\Z)", text, re.M | re.S | re.I)
    if not found:
        return []
    lines = [re.sub(r"\*\*|`", "", m).strip() for m in re.findall(r"^\s*[-*]\s+(.+)$", found[1], re.M)]
    return [line[:400] for line in lines if line]


def tasks(today):
    try:
        rows = [r for r in json.loads(abilities.TASKS.read_text())["open"] if isinstance(r, dict) and r.get("title") and r.get("due")]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    out = []
    for r in rows:
        try:
            days = (dt.date.fromisoformat(r["due"]) - today).days
        except ValueError:
            continue
        if days in (0, 1):
            name = (f"{r['course']} " if r.get("course") else "") + str(r["title"])[:120]
            out.append((days, r.get("time") or "99", name, abilities.when(r, today), r["due"]))
    return sorted(out)


COMMON = set("""a an and the to of for on in at by is are was be it its this that his her he you your with from or not
still due today tomorrow check whether may has have had about after before into than then there what when""".split())


def words(text):
    """The words that show she's actually texting about it: a task's name, a flag's subject."""
    found = [w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2 and w not in COMMON]
    return found[:8]


def skip(store, k):
    """Nothing good came out for this one; let it go rather than try again every check."""
    s = state(store)
    s["done"].append(k)
    save(store, s)


def sent(store, k, now):
    s = state(store)
    s["done"].append(k)
    s["sent"].append(now)
    save(store, s)
