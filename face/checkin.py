"""When the assistant texts first. No timer that makes her say something: at a few set times she looks at what's going on and
decides, like an assistant would, whether anything is worth interrupting him for. Usually nothing is, and she stays
quiet.

Three things here:
  check-ins   at LOOKS (11am, 2pm, 5pm, 8pm Central), if reach.allowed: the model sees what's on his plate and what
              she already told him today, and picks one thing worth a text, or nothing. Each thing comes up once.
  reminders   ones he asked for ("remind me at 3 to call mom"). Code keeps the time; it always goes out, on time.
  sunday      a look back at his week and ahead at the next, Sunday evening.
Everything stays on hq. Logs say what kind of thing happened, never the words.
"""
import datetime as dt
import json
import re

import abilities
import plan
import reach
import tells
import voice
from own import NAME, USER

ZONE = reach.ZONE
LOOKS = (11, 14, 17, 20)  # hours she looks; at most one look per hour, if it's allowed then
SUNDAY = (18, 21)  # Sunday evening, between these hours
SILENT_DAYS = 2  # this long without a word from him, and "it's been a while" becomes something she may text about

DECIDE = """You are $NAME's judgment about texting Aiden first. He hasn't texted; it's {now}. Texting him first
interrupts his day, so only do it when he'd be glad you did: something he'd want to know or act on now and might not
have in mind, or a follow-up on something he told you about that just happened. Most of the time the answer is no.

Say no when: it's nothing new, he already knows (it was in your morning text or you talked about it today), it can wait
for the next time he texts, or it's only to say hi. A task due tomorrow is worth a text in the evening if it looks
undone, not at every look. Something due today is worth one text if the day is getting on.

What you already said to him today:
{said}

He last texted {last}.

What's going on (number. kind: what):
{items}

Answer with the number of the one thing worth a text right now, or 0 for nothing, and why in a few words."""
DECIDE_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["item", "why"],
                 "properties": {"item": {"type": "integer"}, "why": {"type": "string", "maxLength": 200}}}


def local(now):
    return dt.datetime.fromtimestamp(now, ZONE)


def setup(store):
    store.run("create table if not exists reminders(id integer primary key autoincrement, at real not null, "
              "what text not null, made real not null, sent real)")


# what's going on

def items(store, now):
    """[(key, kind, line, words)]: what she could text about, each with a key so it comes up once."""
    today = local(now).date()
    done = set(reach.state(store)["done"])
    out = []
    for days, _, name, when, due in reach.tasks(today):
        out.append((reach.key("task", name, due), "task", f'"{name}" on his list is due {when}', reach.words(name)))
    for line in reach.flags(today):
        out.append((reach.key("flag", today.isoformat(), line[:200]), "flag", f"from this morning's check: {line}",
                    reach.words(line)))
    for f in store.facts():
        if f["kind"] != "open" or not f["due"] or f["asked"]:
            continue
        try:
            ago = (today - dt.date.fromisoformat(f["due"])).days
        except ValueError:
            continue
        if ago in (0, 1):
            out.append((reach.key("note", str(f["id"])), "note",
                        f"from your notes about him, {'today' if ago == 0 else 'yesterday'}: {f['body']}", reach.words(f["body"])))
    his = store.run("select max(at) from messages where who='aiden'")[0][0]
    if his and now - his >= SILENT_DAYS * 86400:
        days = int((now - his) // 86400)
        out.append((reach.key("miss", str(int(his))), "miss", f"he hasn't texted in {days} days", []))
    return [i for i in out if i[0] not in done]


def said_today(store, now):
    midnight = local(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    rows = store.run("select body from messages where who=? and at>=? and kind not in ('crisis','notice') "
                     "order by id desc limit 12", USER, midnight)[::-1]
    return "\n".join(f"- {r['body'][:300]}" for r in rows) or "(nothing yet)"


def look_due(store, now):
    """One of today's looks has come and hasn't been done."""
    hour = local(now).hour
    slot = f"{local(now).date().isoformat()}:{hour}"
    return hour in LOOKS and store.get("look_last") != slot


def look(chat, store, now):
    """The model's pick: one item, or None. The look is used up either way."""
    store.put("look_last", f"{local(now).date().isoformat()}:{local(now).hour}")
    found = items(store, now)
    if not found:
        return None
    his = store.run("select max(at) from messages where who='aiden'")[0][0]
    ask = DECIDE.format(now=f"{local(now):%A %-I:%M %p}".lower(), said=said_today(store, now),
                        last=voice_ago(now - his) if his else "never",
                        items="\n".join(f"{n}. {kind}: {line}" for n, (_, kind, line, _) in enumerate(found, 1)))
    try:
        got = json.loads(chat([{"role": "user", "content": ask}], temperature=0, max_tokens=80,
                              response_format={"type": "json_schema", "json_schema": {"schema": DECIDE_SCHEMA}}))
        number = int(got["item"])
    except (ValueError, KeyError, TypeError):
        return None
    if not 1 <= number <= len(found):
        return None
    picked = found[number - 1]
    if picked[1] == "note":  # asked about now, so the next conversation doesn't ask again
        for f in store.facts():
            if reach.key("note", str(f["id"])) == picked[0]:
                store.run("update facts set asked=1 where id=?", f["id"])
    return picked


def voice_ago(seconds):
    hours = seconds / 3600
    return ("a few minutes ago" if hours < 1 else f"about {round(hours)} hours ago" if hours < 36
            else f"{round(hours / 24)} days ago")


# reminders he asked for

WHEN = """Aiden asked $NAME to remind him of something. It's {now} where he is. This week: {week}.
His request: {task}

what: the thing to remind him of, short, in his words ("call mom", "cs314 quiz").
when: the moment to remind him, as YYYY-MM-DDTHH:MM in his time. A day with no time means 9:00 that day. "in 20 minutes"
counts from now. If he gave no time at all, "" ."""
WHEN_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["what", "when"],
               "properties": {"what": {"type": "string", "maxLength": 200}, "when": {"type": "string", "maxLength": 20}}}


def say_when(at, now):
    moment, today = local(at), local(now).date()
    days = (moment.date() - today).days
    day = ("today" if days == 0 else "tomorrow" if days == 1 else f"{moment:%a}".lower() if 1 < days < 7
           else f"{moment:%b} {moment.day}".lower())
    return f"{day} at {moment:%-I:%M %p}".replace(":00 ", " ").lower()


def remind(chat, store, task, now):
    """Sets one. Returns what to tell him (code's words, so the time is exact)."""
    today = local(now).date()
    week = ", ".join(f"{d:%a %b} {d.day}" for d in (today + dt.timedelta(days=i) for i in range(8)))
    try:
        got = json.loads(chat([{"role": "user", "content": WHEN.format(now=f"{local(now):%A %B %-d %Y, %-I:%M %p}",
                                                                       week=week, task=task[:400])}],
                              temperature=0, max_tokens=80,
                              response_format={"type": "json_schema", "json_schema": {"schema": WHEN_SCHEMA}}))
        what = " ".join(str(got["what"]).split())[:200]
        when = dt.datetime.strptime(got["when"], "%Y-%m-%dT%H:%M").replace(tzinfo=ZONE).timestamp() if got["when"] else None
    except (ValueError, KeyError, TypeError):
        return "when should i remind you?"
    if not what:
        return "what should i remind you about?"
    if when is None:
        return f"when should i remind you to {what}?"
    if when < now - 60:
        return f"that time's already passed. when should i remind you to {what}?"
    if when > now + 366 * 86400:
        return "that's too far out for me. put it on your calendar instead?"
    store.run("insert into reminders(at, what, made) values(?,?,?)", when, what, now)
    return f"reminder set for {say_when(when, now)}: {what}"


def reminders(store, now):
    rows = store.run("select * from reminders where sent is null order by at")
    if not rows:
        return "no reminders set"
    return "your reminders:\n" + "\n".join(f"{say_when(r['at'], now)}: {r['what']}" for r in rows)


def unremind(store, task, now):
    want = abilities.significant(task)
    rows = store.run("select * from reminders where sent is null order by at")
    hits = [r for r in rows if want and want & abilities.significant(r["what"])] or (rows[-1:] if not want else [])
    if not hits:
        return "i couldn't find that reminder.\n" + reminders(store, now)
    gone = hits[0]
    store.run("delete from reminders where id=?", gone["id"])
    return f"took off the reminder for {say_when(gone['at'], now)}: {gone['what']}"


def due_reminders(store, now):
    """Ones whose time has come. Marked sent here, so a crash can't send one twice."""
    rows = store.run("select * from reminders where sent is null and at<=? order by at", now)
    for r in rows:
        store.run("update reminders set sent=? where id=?", now, r["id"])
    return rows


# sunday

WEEK = """{persona}

It's Sunday evening, {now}. Text Aiden a short look back at his week and ahead at the next one, the way someone who
cares about him would: notice what went well, be honest and kind about what didn't, and name what's coming that
matters. Pick what matters; don't recite everything. If something is missing below, don't mention it.

Rules: three to five short texts, one per line, lowercase, plain everyday words, no lists, bullets or markdown. Only use
names, days and numbers that appear below. Weight goes up and down; talk about the trend, not one day, and never judge
his body. Don't mention a report or a system; you just know.

His week in fitness (7 days, and the 7 before):
{fitness}

Done from his list this week:
{done}

Due in the next 7 days:
{ahead}

Coming up, from your notes:
{coming}

Write only the texts."""


def sunday_due(store, now):
    moment = local(now)
    return (moment.weekday() == 6 and SUNDAY[0] <= moment.hour < SUNDAY[1]
            and store.get("sunday_sent") != moment.date().isoformat()
            and now >= float(store.get("sunday_next") or 0))


def fitness_week():
    try:
        week = json.loads(abilities.FOOD_TODAY.read_text()).get("week") or {}
    except (OSError, ValueError, AttributeError):
        return "(not available)"
    parts = []
    if week.get("weight_avg"):
        parts.append(f"average weight {week['weight_avg']}" + (f" (the week before: {week['weight_avg_before']})"
                                                               if week.get("weight_avg_before") else "")
                     + f", {week.get('weigh_ins', 0)} weigh-ins")
    if week.get("lift_days") is not None:
        parts.append(f"lifted on {week['lift_days']} days")
    if week.get("days_logged"):
        parts.append(f"food logged on {week['days_logged']} days, about {week.get('kcal_avg')} kcal and "
                     f"{week.get('protein_avg')}g protein a day")
    return "; ".join(parts) or "(nothing logged)"


def list_week(today):
    try:
        data = json.loads(abilities.TASKS.read_text())
    except (OSError, ValueError):
        return "(not available)", "(not available)"
    start = (today - dt.timedelta(days=7)).isoformat()
    name = lambda r: (f"{r['course']} " if r.get("course") else "") + str(r.get("title", ""))[:100]
    done = [name(r) for r in data.get("done", []) if isinstance(r, dict) and str(r.get("done") or "")[:10] >= start]
    ahead = []
    for r in plan.open_tasks() or []:
        if r.get("due") and r["due"] <= (today + dt.timedelta(days=7)).isoformat():
            try:
                ahead.append(f"{name(r)} (due {abilities.when(r, today) if r['due'] >= today.isoformat() else 'already, late'})")
            except ValueError:
                continue
    return "\n".join(done[:15]) or "(nothing checked off)", "\n".join(ahead[:15]) or "(nothing due)"


def sunday(chat, store, now, faults=None, tries=4):
    """Her Sunday texts, or None if nothing passed (tried again in a bit, until the window closes)."""
    today = local(now).date()
    fitness = fitness_week()
    done, ahead = list_week(today)
    coming = plan.coming(store, today)
    ask = WEEK.format(persona=voice.PERSONA, now=f"{local(now):%B %-d, %-I:%M %p}", fitness=fitness, done=done,
                      ahead=ahead, coming=coming)
    known = voice.facts("\n".join([fitness, done, ahead, coming, f"{today:%A %B %-d}"]))
    best, best_score = None, 100
    for _ in range(tries):
        raw = re.sub(r"[\x00-\x09\x0b-\x1f\x7f-\x9f]", "", chat([{"role": "user", "content": ask}], temperature=0.85,
                                                                 max_tokens=400).replace("—", ", "))
        said = [re.sub(r"^(?:you|" + re.escape(NAME.lower()) + r"): *", "", b.strip()) for b in raw.split("\n") if b.strip()][:5]
        text = "\n".join(said)
        if len(text) < 40 or re.search(r"^\s*(?:[-*•]|\d+\.|#)", text, re.M) or not voice.facts(text) <= known:
            continue  # a list, or a number she didn't read: made up
        score = 10 * len(tells.find(text)) + (faults(said) if faults else 0)
        if score < best_score:
            best, best_score = text, score
        if score == 0:
            break
    return best if best is not None and best_score < 10 else None
