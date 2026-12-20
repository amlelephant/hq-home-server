"""Meals Aiden texts the assistant. Only the food words (never his name, weight or the chat) go to the meal helper, Claude
with no tools, for an estimate; Aiden allowed "meal words" (2026-11-23). The estimate goes into his food log through
the same private folder as his weight, and the assistant tells him what she logged.

  /meals/in   the assistant writes <id>.json: {"food", "sent"}    /meals/out  the helper's {"status", "items", "unsure"}
  /body-in    the assistant writes <id>.json: {"date", "meal": {"what", "kcal", "protein", "carbs", "fat"}} for the fitness page
"""
import datetime as dt
import json
import os
import re
import secrets
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import body

FOLDER = Path(os.environ.get("BOT_MEALS", "/meals"))
ZONE = ZoneInfo("America/Chicago")
GIVE_UP = 10 * 60
SITE = os.environ.get("BOT_SITE", "https://hq.example.ts.net") + "/fitness/today"


def food_only(task):
    """The food words, ready to leave hq: no name, no weights or measurements, short."""
    text = re.sub(r"\baiden\b", "", " ".join(str(task).split()), flags=re.I).strip(" ,.:;-")[:300]
    if not text or body.private(text):
        return ""
    return text


def hand_off(food, date=None):
    """date: the day he ate it, so the helper can read that day's dining hall menu. Just a date, nothing about him."""
    job = secrets.token_hex(8)
    part = FOLDER / "in" / f".{job}.part"
    with open(part, "w", encoding="utf-8") as f:
        json.dump({"food": food, "sent": time.time(), **({"date": date.isoformat()} if date else {})}, f)
        os.fchmod(f.fileno(), 0o640)  # the helper reads it through the folder's group
    part.replace(FOLDER / "in" / f"{job}.json")
    return job


def result(job):
    try:
        got = json.loads((FOLDER / "out" / f"{job}.json").read_text()[:20000])
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) else {"status": "failed"}


WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def day(text, now=None):
    """The day he ate it: today, yesterday / last night, "2 days ago", or the latest monday..sunday (this week's, or today)."""
    today = dt.datetime.fromtimestamp(now or time.time(), ZONE).date()
    low = text.lower()
    if re.search(r"\byesterday\b|\blast night\b", low):
        return today - dt.timedelta(days=1)
    ago = re.search(r"\b([2-6]|two|three|four|five|six) days ago\b", low)
    if ago:
        n = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6}.get(ago[1]) or int(ago[1])
        return today - dt.timedelta(days=n)
    for i, name in enumerate(WEEKDAYS):
        # full names, or a short one after "on"/"last": "i sat down" and "the sun" aren't days
        if (re.search(rf"\b{name}(?:'s)?\b|\b(?:on|last) {name[:3]}\b", low)) and not re.search(r"\btoday\b", low):
            back = (today.weekday() - i) % 7
            return today - dt.timedelta(days=back)
    return today


def log(got, date):
    """Puts the estimate in his food log; returns what to tell him (plain, before she says it her way)."""
    items = [i for i in (got.get("items") or []) if isinstance(i, dict)]
    if got.get("status") != "ok" or not items:
        return "i couldn't work that meal out. tell me again, a little more specifically?"
    total = {k: sum(i.get(k, 0) for i in items) for k in ("kcal", "protein", "carbs", "fat")}
    what = ", ".join(str(i["name"]) for i in items)[:200]
    name = secrets.token_hex(8)
    folder = Path(body.FOLDER)
    part = folder / f".{name}.part"
    with open(part, "w", encoding="utf-8") as f:
        json.dump({"date": date.isoformat(), "meal": {"what": what, **total}}, f)
        os.fchmod(f.fileno(), 0o640)
    part.replace(folder / f"{name}.json")
    each = "; ".join(f"{i['name']} {i['kcal']} kcal" for i in items[:6])
    unsure = f" (a guess on: {got['unsure']})" if got.get("unsure") else ""
    return (f"logged {'yesterday' if date < dt.datetime.now(ZONE).date() else 'today'}: {each}. "
            f"that's {total['kcal']} kcal and {total['protein']}g protein{unsure}\n{SITE}")
