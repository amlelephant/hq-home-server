"""Calendar requests. The assistant hands just the request, in Aiden's words, to the calendar helper on hq (Claude, calendar
tools only) and texts him its answer. Nothing else from the chat goes along. Aiden asked for this (2026-11-22).

  /calendar/in   the assistant writes <id>.json: {"request", "sent"}. The helper takes it.
  /calendar/out  the helper writes <id>.json: {"status", "reply"}. The assistant sends the reply.
(Named schedule, not calendar, so it doesn't hide Python's own calendar module.)
"""
import json
import os
import secrets
import time
from pathlib import Path

FOLDER = Path(os.environ.get("BOT_CALENDAR", "/calendar"))
GIVE_UP = 15 * 60


def hand_off(request):
    job = secrets.token_hex(8)
    part = FOLDER / "in" / f".{job}.part"
    with open(part, "w", encoding="utf-8") as f:
        json.dump({"request": request[:2500], "sent": time.time()}, f)
        os.fchmod(f.fileno(), 0o640)  # the helper reads it through the folder's group
    part.replace(FOLDER / "in" / f"{job}.json")
    return job


def result(job):
    try:
        return json.loads((FOLDER / "out" / f"{job}.json").read_text()[:20000])
    except (OSError, ValueError):
        return None


def reply(got):
    text = " ".join(str(got.get("reply", "") if isinstance(got, dict) else "").split())[:400]
    return text or "i couldn't get to your calendar just now. try again in a bit?"
