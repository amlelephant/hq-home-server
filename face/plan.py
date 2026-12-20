"""Planning his day: what he should do now and for the rest of the day, thinking ahead (a trip on Wednesday means
everything before it), not just what's due today. Her own model, on hq, with:
  - his open tasks (tasks.json), every one, dated or not
  - what's coming in his life, from her notes ("leaving for vacation wednesday")
  - this morning's admin report: his day, flags, the study blocks it booked
  - the time, and what she knows of him (memory context)
She picks tasks by their number, so code writes their real titles: she can't invent a task or misname one.
"""
import datetime as dt
import json
import re
from zoneinfo import ZoneInfo

import abilities
import tells

ZONE = ZoneInfo("America/Chicago")
SECTIONS = ("brief", "flags for aiden", "proposed calendar changes")
ASK = """You're $NAME, helping Aiden plan the rest of his day. He asked: "{question}"

It's {now}. {left}
Think like someone who knows his life: look at what's coming in the next days (a trip, an exam, a busy day), not only
at what's due today. If he's leaving soon, everything that has to happen before then counts now. Put first what
matters most or has to happen soonest; be realistic about the hours left, and leave room for food and sleep.

His open tasks (number: task, due):
{tasks}

What's coming, from your notes about him:
{coming}

This morning's check of his calendar and email:
{report}

{context}

Answer with JSON: "opening" is your first text to him, in your voice: what you see about today and the days ahead,
in a sentence or two (lowercase, plain, warm, no lists). "steps" is the plan in order, at most 6: "id" is a task's
number, or 0 for something not on his list (like packing or dinner, at most two of those, with "what" saying it);
"when" is a rough time like "now", "3-5pm" or "after dinner"; "why" is a few words in your voice. "closing" is one
short last text from you, or "". Only use task numbers from the list."""
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["opening", "steps", "closing"],
          "properties": {"opening": {"type": "string", "maxLength": 300}, "closing": {"type": "string", "maxLength": 200},
                         "steps": {"type": "array", "maxItems": 6, "items": {
                             "type": "object", "additionalProperties": False, "required": ["id", "when", "why"],
                             "properties": {"id": {"type": "integer"}, "what": {"type": "string", "maxLength": 60},
                                            "when": {"type": "string", "maxLength": 30},
                                            "why": {"type": "string", "maxLength": 160}}}}}}


def open_tasks():
    try:
        rows = json.loads(abilities.TASKS.read_text())["open"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return [r for r in rows if isinstance(r, dict) and isinstance(r.get("id"), int) and r.get("title")]


def task_line(r, today):
    name = (f"{r['course']} " if r.get("course") else "") + str(r["title"])[:100]
    try:
        due = abilities.when(r, today) if r.get("due") else "no date"
        if r.get("due") and r["due"] < today.isoformat():
            due = f"late, was due {r['due']}"
    except ValueError:
        due = "no date"
    notes = " ".join(str(r.get("notes") or "").split())[:120]
    return f"{r['id']}: {name} (due {due})" + (f" - {notes}" if notes else "")


def coming(store, today):
    """Plans and events in his life from her notes, from yesterday to two weeks out, soonest first."""
    rows = [f for f in store.facts() if f["kind"] == "open" and f["due"]]
    out = []
    for f in sorted(rows, key=lambda f: f["due"]):
        try:
            days = (dt.date.fromisoformat(f["due"]) - today).days
        except ValueError:
            continue
        if -1 <= days <= 14:
            when = "today" if days == 0 else "tomorrow" if days == 1 else "yesterday" if days == -1 else \
                f"{dt.date.fromisoformat(f['due']):%A %b %-d} ({days} days)"
            out.append(f"- {when}: {f['body']}")
    return "\n".join(out) or "(nothing noted)"


def report(today):
    """The useful parts of the newest admin report from today or yesterday."""
    try:
        files = sorted(p for p in abilities.REPORTS.glob("[0-9]*.md") if not p.name.endswith(".applied.md"))
    except OSError:
        return "(none)"
    files = [p for p in files if p.name[:10] >= (today - dt.timedelta(days=1)).isoformat()]
    if not files:
        return "(none today)"
    text = files[-1].read_text(errors="replace")[:30000]
    parts = re.split(r"^##\s+", text, flags=re.M)
    kept = [p for p in parts if p.split("\n", 1)[0].strip().lower() in SECTIONS]
    return ("\n".join("## " + p.strip() for p in kept) or text)[:3500]


def make(chat, question, store, context="", now=None):
    """The plan as text, or None when it can't be made (then the plain list goes out)."""
    local = now or dt.datetime.now(ZONE)
    today = local.date()
    rows = open_tasks()
    if rows is None:
        return None
    by_id = {r["id"]: r for r in rows}
    hours = max(0, 23 - local.hour)
    ask = ASK.format(question=question[:400], now=f"{local:%A %B} {local.day}, {local:%-I:%M %p}",
                     left=f"About {hours} hours are left in his day." if hours else "It's late; tomorrow is close.",
                     tasks="\n".join(task_line(r, today) for r in rows[:40]) or "(his list is empty)",
                     coming=coming(store, today), report=report(today), context=context[-2500:] if context else "")
    for _ in range(3):
        try:
            got = json.loads(chat([{"role": "user", "content": ask}], temperature=0.7, max_tokens=900,
                                  response_format={"type": "json_schema", "json_schema": {"schema": SCHEMA}}))
        except (ValueError, TypeError):
            continue
        text = build(got, by_id)
        if text and not tells.find(text.replace("—", "-")):
            return text
    return None


def build(got, by_id):
    opening = " ".join(str(got.get("opening", "")).split())
    closing = " ".join(str(got.get("closing", "")).split())
    lines, used, extra = [], set(), 0
    for step in got.get("steps", [])[:6]:
        number, when, why = step.get("id"), " ".join(str(step.get("when", "")).split()), " ".join(str(step.get("why", "")).split())
        if number in by_id and number not in used:
            r = by_id[number]
            name = (f"{r['course']} " if r.get("course") else "") + str(r["title"])[:100]
            used.add(number)
        elif number == 0 and step.get("what") and extra < 2:
            name, extra = " ".join(str(step["what"]).split())[:60], extra + 1
        else:
            continue  # a task that isn't on his list: never shown
        lines.append(f"{len(lines) + 1}. {when + ': ' if when else ''}{name}" + (f", {why}" if why else ""))
    if not opening or not lines:
        return None
    return "\n".join([opening, *lines, *([closing] if closing else []), f"{abilities.SITE}/tasks"])
