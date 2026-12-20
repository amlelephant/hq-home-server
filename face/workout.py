"""Workout photos. The assistant hands a photo of Aiden's logbook to the reader on hq and later tells him what got logged.

Only the photo is handed over, never a text: Aiden decided workout numbers aren't private (2026-11-22).
  /workouts/in   the assistant writes <id>.<ext> and then <id>.json (when it was sent). The reader takes both.
  /workouts/out  the reader writes <id>.json with what it read. The fitness page imports it, the assistant reports it.
"""
import json
import os
import re
import secrets
import time
from pathlib import Path

FOLDER = Path(os.environ.get("BOT_WORKOUTS", "/workouts"))
TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif"}
WORDS = re.compile(r"\b(workouts?|lifts?|lifting|gym|log ?book|logs?|session)\b", re.I)
# "workout", "yeah it's my workout", "log it", "lifts" ... sent right after a photo
YES = re.compile(r"^\W*(yes|yeah|yep|ya|yup|sure|ok)?\W*(it'?s |that'?s )?(my |the |a |today'?s )?"
                 r"(workout|lifts?|log ?book|gym|log it|session)"
                 r"(\s+(log|page|from|for|today|yesterday|pls|please|one|this|sheet|it))*\W*$", re.I)
FRESH = 30 * 60  # how long a photo waits for "workout"
GIVE_UP = 20 * 60  # how long before the assistant says the reader didn't answer


def caption(content):
    """A photo's caption. Clients put it in body, with the file name in filename; without one, body is the name."""
    body, name = str(content.get("body", "")).strip(), content.get("filename")
    return body if name and body != name else ""


def photo(content, at):
    info = content.get("info") or {}
    return {"mxc": str(content.get("url", ""))[:300], "mime": str(info.get("mimetype", ""))[:60], "at": at}


def hand_off(net, picture):
    """Downloads the photo into the reader's folder. Returns the job id, or raises ValueError with what to say."""
    kind = TYPES.get(picture["mime"].lower())
    if not kind:
        raise ValueError("i can't open that kind of picture. can you send it as a normal photo?")
    data = net.download(picture["mxc"])
    job = secrets.token_hex(8)
    inbox = FOLDER / "in"
    for name, content in ((f"{job}.{kind}", data), (f"{job}.json", json.dumps({"sent": picture["at"]}).encode())):
        part = inbox / f"{job}.part"
        with open(part, "wb") as f:
            f.write(content)
            os.fchmod(f.fileno(), 0o640)  # the reader gets it through the folder's group
        part.replace(inbox / name)  # the .json goes last: it means "ready"
    return job


def result(job):
    path = FOLDER / "out" / f"{job}.json"
    try:
        return json.loads(path.read_text()[:200000])
    except (OSError, ValueError):
        return None


def sets_text(sets):
    """45×10, 45×9 ... and 3×10 at 135 when they're all the same."""
    pairs = [(s.get("weight"), s.get("reps")) for s in sets if isinstance(s, dict)]
    num = lambda x: f"{x:g}" if isinstance(x, (int, float)) else "?"
    if len(pairs) > 1 and len(set(pairs)) == 1:
        weight, reps = pairs[0]
        return f"{len(pairs)}×{num(reps)} at {num(weight)}" if weight else f"{len(pairs)}×{num(reps)}"
    return ", ".join(f"{num(w)}×{num(r)}" if w else f"{num(r)} reps" for w, r in pairs)


def summary(got):
    if not isinstance(got, dict) or got.get("status") != "ok":
        return "i couldn't read that one. can you send a clearer photo?"
    lines = []
    for session in (got.get("sessions") or [])[:7]:
        if not isinstance(session, dict):
            continue
        try:
            when = time.strftime("%a %b %-d", time.strptime(str(session.get("date")), "%Y-%m-%d")).lower()
        except ValueError:
            continue
        name = str(session.get("session") or "").lower()[:20]
        lines.append(f"{name + ', ' if name else ''}{when}:")
        for exercise in (session.get("exercises") or [])[:20]:
            if isinstance(exercise, dict):
                lines.append(f"{str(exercise.get('name', ''))[:80].lower()} {sets_text((exercise.get('sets') or [])[:12])}")
    if not lines:
        return "i looked but couldn't find any sets in that one. is it the right page?"
    unclear = [str(u)[:120] for u in (got.get("unclear") or [])[:5]]
    text = "got it, logged:\n" + "\n".join(lines)
    if unclear:
        text += "\n\ncouldn't make out: " + "; ".join(unclear)
    return text + "\n\n" + os.environ.get("BOT_SITE", "https://hq.example.ts.net") + "/fitness/dashboard"
