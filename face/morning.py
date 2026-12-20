"""Her good-morning text at 8am: she skims this morning's admin report and his task list, raises what matters (only if
something does), and talks to him a little, as herself. No page for it: it's a text in the chat like any other.

Code checks her: every number, day, month and link she uses has to be in what she read, so she can't invent a
deadline or a time. If nothing she writes passes, she tries again a few minutes later, and gives up for the day at 11.
"""
import datetime as dt
import re

import abilities
import plan
import tells
import voice
from own import NAME

HOUR = 8  # he wakes at 8
LAST = 11  # too late to be a morning text after this
WAIT_FOR_REPORT = 30  # minutes after 8 to wait for the 7:30 admin report
RETRY = 10 * 60
ASK = """{persona}

It's {now}. Aiden just woke up (he gets up around 8). Write your good-morning text to him. He'll read it in bed on
his phone, so it should feel like you, not like a report.

Below is what you can look at: this morning's check of his calendar and email, what it already changed on his
calendar, his open tasks, and what's coming up from your notes about him. Skim it the way someone who cares about him
would, and decide for yourself what's worth saying:
- anything important or urgent: something due today or tomorrow, something late, a conflict, a flag he needs to act on
- what he should get done today, if something stands out, even if it isn't due today (think about the days ahead)
- if nothing matters much, don't invent urgency. say so lightly, or just say good morning
You don't have to mention everything, and you shouldn't. Pick what matters.
Stay in the present: today, the next few days, and what he told you in the last day or two. Never bring up older
things from his life (a project, a trip or a story from a week or more ago) unless it's on his list or coming up below.

You can also just talk: a line or two that isn't about tasks at all, something on your mind, something about the day,
something warm or a little playful. That's welcome, as long as it sounds like you.

Rules: two to five short texts, one per line, lowercase, plain everyday words, no lists, bullets, headings or markdown.
Only use names, days, times and numbers that appear below; write counts as words ("two things"). Never say you did
something on his calendar yourself: the morning check did it. Don't explain where things came from or mention a report,
a check or a system; just tell him, like you know.
{mind}
This morning's check:
{report}

What it already changed on his calendar:
{applied}

His open tasks (due):
{tasks}

Coming up, from your notes:
{coming}

{context}
Write only the texts."""


def today_report(today):
    """(the useful parts of today's admin report, what it applied) or None if there isn't one yet."""
    try:
        files = sorted(p for p in abilities.REPORTS.glob(f"{today.isoformat()}-[0-9][0-9][0-9][0-9].md"))
    except OSError:
        return None
    if not files:
        return None
    text = files[-1].read_text(errors="replace")[:30000]
    parts = re.split(r"^##\s+", text, flags=re.M)
    kept = [p for p in parts if p.split("\n", 1)[0].strip().lower() in plan.SECTIONS]
    report = ("\n".join("## " + p.strip() for p in kept) or text)[:3000]
    if report.startswith("## The run failed"):
        report = "(the morning check didn't work today)"
    done = files[-1].with_name(files[-1].stem + ".applied.md")
    applied = done.read_text(errors="replace")[:1200].strip() if done.exists() else "(nothing yet)"
    return report, applied


def due(store, now, off=False):
    """Time for her morning text: after 8 and before 11, not sent today, not tried just now."""
    local = dt.datetime.fromtimestamp(now, plan.ZONE)
    if off or not HOUR <= local.hour < LAST:
        return False
    if store.get("morning_sent") == local.date().isoformat():
        return False
    return now >= float(store.get("morning_next") or 0)


def ready(now):
    """The admin report is in, or it's been long enough that she goes without it."""
    local = dt.datetime.fromtimestamp(now, plan.ZONE)
    return today_report(local.date()) is not None or local.hour * 60 + local.minute >= HOUR * 60 + WAIT_FOR_REPORT


def write(chat, store, now, context="", recent=(), mind=None, faults=None, tries=4):
    """Her morning texts, joined by newlines, or None if nothing passed."""
    local = dt.datetime.fromtimestamp(now, plan.ZONE)
    today = local.date()
    got = today_report(today)
    report, applied = got if got else ("(no check this morning)", "(nothing)")
    rows = plan.open_tasks() or []
    tasks = "\n".join(plan.task_line(r, today) for r in rows[:40]) or "(his list is empty)"
    coming = plan.coming(store, today)
    when = f"{local:%A, %B} {local.day}, {local:%-I:%M %p}"
    tomorrow = today + dt.timedelta(days=1)
    ask = ASK.format(persona=voice.PERSONA, now=when, report=report, applied=applied, tasks=tasks, coming=coming,
                     context=(context[-2000:] + "\n") if context else "",
                     mind=(f"\nSomething on your mind from your journal, if you want it (share how you feel, not old news of his): "
                           f"{mind[:400]}\n") if mind else "")
    known = voice.facts("\n".join([report, applied, tasks, coming, when, f"{tomorrow:%A %B}", abilities.SITE]))
    best, best_score = None, 100
    for _ in range(tries):
        raw = chat([{"role": "user", "content": ask}], temperature=0.9, max_tokens=360).replace("—", ", ")
        raw = re.sub(r"[\x00-\x09\x0b-\x1f\x7f-\x9f]", "", raw)
        said = [re.sub(r"^(?:you|" + re.escape(NAME.lower()) + r"): *", "", b.strip()) for b in raw.split("\n") if b.strip()][:5]
        text = "\n".join(said)
        if not text or len(text) < 30 or re.search(r"^\s*(?:[-*•]|\d+\.|#)", text, re.M):
            continue
        if not voice.facts(text) <= known:
            continue  # a day, time or number that isn't in what she read: made up
        score = 10 * len(tells.find(text)) + (faults(said) if faults else 0)
        if score < best_score:
            best, best_score = text, score
        if score == 0:
            break
    return best if best is not None and best_score < 10 else None
