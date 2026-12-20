"""Weight and body measurements Aiden texts the assistant ("153.4 this morning", "waist 32.5"). Private: read here by plain
code, handed to the fitness page through a private folder only it and the assistant can open. Never to Claude.

  /body-in/<id>.json   {"date": "YYYY-MM-DD", "weight": 153.4, "waist": 32.5, ...}  the fitness page picks it up
"""
import datetime as dt
import json
import os
import re
import secrets
from pathlib import Path

from memory import ZONE

FOLDER = Path(os.environ.get("BOT_BODY_IN", "/body-in"))
SITE = os.environ.get("BOT_SITE", "https://hq.example.ts.net") + "/fitness"
# the same limits as the fitness page
PARTS = {"waist": (r"waist|navel|stomach", (3, 100)), "chest": (r"chest", (3, 100)),
         "arm": (r"arms?|bicep?s?", (3, 100)), "thigh": (r"thighs?|legs?", (3, 100)),
         "shoulders": (r"shoulders?", (3, 100))}
WEIGHT = (60, 500)
WORDS = re.compile(r"\b(?:weigh\w*|bw|lbs?|pounds|waist|navel|chest|arms?|biceps?|thighs?|shoulders?|measurements?)\b", re.I)


def private(text):
    """True when a text is about his weight or body: it must never leave hq, even as an answer to the calendar helper."""
    return bool(WORDS.search(text)) and bool(read(text))
NUMBER = r"(?<![\d.])(\d{2,3}(?:\.\d{1,2})?)(?![\d.])"
SEP = r"\s*(?:(?:is|was|at|of|as|now|in|=|:|-)\s*)?"  # "waist at 32", "weight: 153"


def read(text, today=None):
    """{"date", "weight"?, part?...} from a text, or {} if it holds nothing sensible."""
    today = today or dt.datetime.now(ZONE).date()
    low = text.lower()
    date = today - dt.timedelta(days=1) if "yesterday" in low else today
    found = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", low) or None
    if found:
        try:
            date = dt.date(int(found[1]), int(found[2]), int(found[3]))
        except ValueError:
            return {}
    else:
        found = re.search(r"\b(1[0-2]|0?[1-9])/([12]\d|3[01]|0?[1-9])\b", low)
        if found:
            try:
                date = dt.date(today.year, int(found[1]), int(found[2]))
            except ValueError:
                return {}
            if date > today:
                date = date.replace(year=today.year - 1)
    if date > today or (today - date).days > 60:
        return {}
    low = re.sub(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}/\d{1,2}\b", " ", low)
    got = {}
    for key, (words, (least, most)) in PARTS.items():
        # the word first ("waist 32"), else the number first ("32 waist")
        m = (re.search(rf"\b(?:{words})\b{SEP}{NUMBER}", low)
             or re.search(rf"{NUMBER}\s*(?:in\b|inches\b|\")?\s*(?:at the |on the |for |my )?(?:{words})\b", low))
        if m:
            value = float(m[1])
            if least <= value <= most:
                got[key] = value
    m = (re.search(rf"\b(?:weight|weigh|weighed|weighing|bw|body ?weight)\b{SEP}{NUMBER}", low)
         or re.search(rf"{NUMBER}\s*(?:lb|lbs|pounds)\b", low))
    if not m and not got:
        m = re.fullmatch(rf"\D*{NUMBER}\D*", low)  # "153.4 this morning"
    if m:
        value = float(m[1])
        if WEIGHT[0] <= value <= WEIGHT[1]:
            got["weight"] = value
    return {"date": date.isoformat(), **got} if got else {}


def log(text, today=None):
    """Hands it to the fitness page and says what was logged, or asks for the number."""
    got = read(text, today)
    if not got:
        return "what's the number? like \"weight 153.4\" or \"waist 32.5\""
    name = secrets.token_hex(8)
    part = FOLDER / f".{name}.part"
    with open(part, "w", encoding="utf-8") as f:
        json.dump(got, f)
        os.fchmod(f.fileno(), 0o640)  # the fitness page reads it through the folder's group
    part.replace(FOLDER / f"{name}.json")
    today = today or dt.datetime.now(ZONE).date()
    day = dt.date.fromisoformat(got["date"])
    when = "today" if day == today else "yesterday" if (today - day).days == 1 else f"{day:%b} {day.day}".lower()
    parts = ([f"weight {got['weight']:g} lb"] if "weight" in got else []) + [f"{k} {v:g} in" for k, v in got.items()
                                                                            if k in PARTS]
    return f"logged {', '.join(parts)} for {when}\n{SITE}"
