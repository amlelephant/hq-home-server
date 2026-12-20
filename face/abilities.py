"""Things the assistant can actually do, beyond talking. Each one is plain code: the model only picks which, and never
invents the result.

  his task list   /tasks/tasks.json (read only), the copy the tasks page writes
  adding a task   /tasks-in/<id>.txt, which the tasks page picks up within seconds
  workout photos  workout.py
  calendar        schedule.py, handed to the calendar helper on hq
  weight, body    body.py, read by code and handed to the fitness page (private, stays on hq)
"""
import datetime as dt
import json
import os
import re
import secrets
from pathlib import Path

import body
from memory import ZONE

TASKS = Path(os.environ.get("BOT_TASKS", "/tasks/tasks.json"))
TASKS_IN = Path(os.environ.get("BOT_TASKS_IN", "/tasks-in"))
REPORTS = Path(os.environ.get("BOT_REPORTS", "/admin"))  # the morning admin reports, read only
VAGUE = {"thing", "things", "stuff", "that", "this", "task", "tasks", "list", "admin", "report", "from", "the", "run",
         "about", "with", "for", "add", "put", "my", "on", "to", "and", "it", "one"}
SITE = os.environ.get("BOT_SITE", "https://hq.example.ts.net")  # set by compose at install

ASK = """Aiden texted $NAME. Decide whether his newest text asks her to do any of these. The earlier messages are only
there so you know what "it", "that" or "the thing" means. One text can ask for several things: list each one.
list: he asks what's on his task list or what's due (school, work, errands). Never for food, calories or macros.
plan: he asks what he should do or work on (now, today, tonight, the rest of the day, before a trip), how to plan or
     prioritize, or wants to make sure he gets everything done. This is plan, not list.
add: he wants something put on his task list or to be reminded of it, or says something he asked for isn't on his
     tasks. One per thing to add. task is the thing itself, like "314 report fri 5pm" or "call mom tmrw"
calendar: anything about his calendar or schedule: adding, moving, changing or deleting events, what's on it, undoing
     what the morning admin run changed on it ("undo this morning's calendar changes"), or
     asking her to add something that happens at a set day and time, even without the word calendar, like
     "add a cs314 review session 12/9 at 4pm" (something to do by a deadline is add; something that happens at a time
     is calendar), or
     saying something he asked for isn't on it. If he mentions both calendar and tasks for the same thing, this one.
     Put ALL of his calendar requests from the text into ONE calendar item, every part and every detail (what, day,
     time, how long), like "delete the 3pm study block mon and add gym mon 6-7pm"
body: he gives his body weight or a body measurement (waist, chest, arm, thigh, shoulders) to log. Never add.
     task is the numbers and day, like "weight 153.4 today"
food: he asks how he's doing on food today: calories, protein, carbs, fat, macros, what he's eaten so far, how
     much is left, or whether he's on track. Asking, not telling her a meal.
meal: he tells her what he ate or drank, or asks her to log a meal or snack. Only when he names actual food. Never
     when he wants something taken off. task is ONLY the food and drink with amounts, plus the dining hall if he named
     one (kins, j2, jcl), like "kins: grilled chicken, rice, 2 cookies" or "full shake". If he refers to food from
     the earlier messages that wasn't logged yet ("log it for yesterday", "add that, it was lunch"), task is that food.
redate: a meal he already logged belongs to a different day ("that was yesterday", "log that for yesterday
     instead", "move my dinner to yesterday"). task is the food he names, or "" for the last thing logged.
unmeal: he asks to remove, delete or undo something in his food log, or says a meal was logged twice or by mistake.
     task is the food he names, like "chicken burrito", or "" for the last thing logged. task is ONLY the food and drink with
     amounts, like "chicken burrito, 12 oz coke": no names, places, times, weights or feelings. Never add.
look: a question about his server hq or anything on it: his projects, code, files, folders, settings, how one of
     the services or helpers works, what a file says, or asking her to change a file. task is his question in full.
     Not for questions about her feelings, or about his tasks, calendar or weight (those are above). Not when he
     only says he wants to work on something or tells her his plans ("i want to keep working on my project"):
     that's talk.
remind: he asks to be reminded of something at a time or on a day ("remind me at 3 to call mom", "remind me friday
     about the quiz"). task is what and when, in his words. One per reminder. Not for adding to his task list.
reminders: he asks what reminders he has set.
unremind: he asks to cancel or remove a reminder. task is which one, in his words.
jobs: he asks how his long jobs on hq are going (training runs, hq-job), or whether one is done.
game: he asks to turn a game server on or off (satisfactory or minecraft), or whether one is on or who's playing.
     task is the game and what to do: "satisfactory on", "minecraft off", "minecraft status". Just "status" if he
     asks about the game servers without saying which.
If he isn't asking for any of these (like email, research on the internet, writing, or just talking), return no actions.

Each task must make sense on its own: replace "it", "that" and "the thing" with what they are, using the earlier
messages, and keep names, days and times. Nothing else from the conversation.
"""
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["actions"],
          "properties": {"actions": {"type": "array", "maxItems": 6, "items": {
              "type": "object", "additionalProperties": False, "required": ["action", "task"],
              "properties": {"action": {"enum": ["list", "plan", "add", "calendar", "body", "look", "meal", "food", "unmeal",
                                                                    "redate", "remind", "reminders", "unremind", "game", "jobs"]}, "task": {"type": "string", "maxLength": 600}}}}}}


def pick(chat, text, earlier=""):
    """[(action, task)] from the model: what to do, in order, at most one list and one calendar. [] if nothing,
    or if it gives anything odd. earlier: the last few texts, as lines."""
    ask = ASK + (f"\nEarlier messages:\n{earlier[-2500:]}\n" if earlier else "") + "\nNewest text: " + text[:1000]
    try:
        got = json.loads(chat([{"role": "user", "content": ask}], temperature=0, max_tokens=400,
                              response_format={"type": "json_schema", "json_schema": {"schema": SCHEMA}}))
        items = [(a["action"], " ".join(str(a.get("task", "")).split())[:600]) for a in got["actions"]]
    except (ValueError, KeyError, TypeError):
        return []
    out, calendar = [], []
    for action, task in items:
        if action == "calendar":
            calendar.append(task)  # the helper gets every calendar part at once
        elif action == "add" and task:
            out.append(("add", task) if asked_to_add(text) else ("offer", task))
        elif action == "plan" and ("plan", "") not in out:
            out = [a for a in out if a[0] != "list"] + [("plan", "")]  # a plan already holds the list
        elif action == "list" and ("list", "") not in out and ("plan", "") not in out:
            out.append(("list", ""))
        elif action == "meal" and task:
            out.append(("meal", task))
        elif action == "food" and ("food", "") not in out:
            out.append(("food", ""))
        elif action == "redate" and not any(a in ("unmeal", "redate") for a, _ in out):
            out = [a for a in out if a[0] != "meal"] + [("redate", task)]  # moving one is never also adding one
        elif action == "unmeal" and not any(a == "unmeal" for a, _ in out):
            out = [a for a in out if a[0] != "meal"] + [("unmeal", task)]  # taking one off is never also adding one
        elif action == "look" and not any(a == "look" for a, _ in out):
            out.append(("look", ""))  # his own words go to the looking, not a summary of them
        elif action == "body" and ("body", "") not in out:
            out.insert(0, ("body", ""))  # read from his own words by code, never from the model's summary
        elif action == "remind" and task:
            out.append(("remind", task))
        elif action in ("reminders", "unremind", "game", "jobs") and not any(a == action for a, _ in out):
            out.append((action, task))
    if calendar:
        out.append(("calendar", "; ".join(t for t in calendar if t)))
    return out[:6]


def when(row, today):
    due = dt.date.fromisoformat(row["due"])
    days = (due - today).days
    name = "today" if days == 0 else "tomorrow" if days == 1 else f"{due:%a}".lower() if 1 < days < 7 else f"{due:%b} {due.day}".lower()
    if row.get("time"):
        hour, minute = map(int, row["time"].split(":"))
        name += f" {(hour % 12) or 12}{f':{minute:02d}' if minute else ''}{'am' if hour < 12 else 'pm'}"
    return name


def due_list(now=None):
    today = (now or dt.datetime.now(ZONE)).date()
    try:
        rows = [r for r in json.loads(TASKS.read_text())["open"] if isinstance(r, dict) and r.get("title")]
    except (OSError, ValueError, KeyError, TypeError):
        return "i can't see your list right now. it's at " + SITE + "/tasks"
    dated = []
    for r in rows:
        try:
            if r.get("due") and (dt.date.fromisoformat(r["due"]) - today).days < 7:
                dated.append(r)
        except ValueError:
            continue
    dated.sort(key=lambda r: (r["due"], r.get("time") or "99"))
    late = [r for r in dated if r["due"] < today.isoformat()]
    soon = [r for r in dated if r["due"] >= today.isoformat()]
    name = lambda r: (f"{r['course']} " if r.get("course") else "") + str(r["title"])[:90]
    lines = []
    if late:
        lines.append("late: " + "; ".join(name(r) for r in late[:4]) + (f" (+{len(late) - 4} more)" if len(late) > 4 else ""))
    lines += [f"{when(r, today)}: {name(r)}" for r in soon[:8]]
    rest = len(rows) - len(late[:4]) - len(soon[:8])
    if not lines:
        return f"nothing due this week. {len(rows)} thing{'s' if len(rows) != 1 else ''} on the list for later\n{SITE}/tasks"
    return ("this week:\n" if soon else "") + "\n".join(lines) + (f"\nand {rest} more for later" if rest > 0 else "") + f"\n{SITE}/tasks"


ALIASES = {"711": "7eleven", "seveneleven": "7eleven"}  # how he writes it vs how emails do


def squash(text):
    flat = re.sub(r"[^a-z0-9]", "", text.lower())
    return ALIASES.get(flat, flat)


def report_line(task):
    """The line in the newest admin reports that best matches a task, or "". "7eleven" finds "7-Eleven"."""
    keys = {squash(w) for w in re.split(r"\s+", task)}
    keys = {k for k in keys if k and k not in VAGUE and (len(k) >= 4 or any(c.isdigit() for c in k))}
    if not keys:
        return ""
    try:
        reports = sorted(p for p in REPORTS.glob("[0-9]*.md") if not p.name.endswith(".applied.md"))[-2:]
        lines = [l.strip(" -*#>\t") for p in reversed(reports) for l in p.read_text(errors="replace").splitlines()]
    except OSError:
        return ""
    best, score = "", 0
    for line in lines:
        flat = squash(line)
        got = sum(3 if any(c.isdigit() for c in k) else 1 for k in keys if k in flat)
        if got > score and len(line) > 15:
            best, score = line, got
    return best[:500] if score >= 2 or (score and len(keys) == 1) else ""


TITLE = {"type": "object", "additionalProperties": False, "required": ["title"],
         "properties": {"title": {"type": "string", "maxLength": 120}}}


def specific(chat, task):
    """A vague task ("the 7eleven thing") made specific from the admin report, by the local model. The task as it was
    if nothing matches or anything goes wrong."""
    line = report_line(task)
    if not line:
        return task
    ask = ("Aiden asked for this on his task list:\n" + task + "\n\nThis line from his admin report is about it:\n" + line +
           "\n\nWrite the task as he'd want it on his list: short, specific (what, which company or class, any deadline "
           "as a day like \"fri\" or \"11/25\"), at most 12 words. Only facts from those two.")
    try:
        title = json.loads(chat([{"role": "user", "content": ask}], temperature=0, max_tokens=80,
                                response_format={"type": "json_schema", "json_schema": {"schema": TITLE}}))["title"]
    except (ValueError, KeyError, TypeError):
        return task
    title = " ".join(str(title).split())[:120]
    return title or task


# adding needs him to ask, in his own words: "i need to get a poster" while venting is talk, not a request
ASKED_ADD = re.compile(r"\b(?:add|put|throw|stick|write|jot|note|save|track)\b[^.?!]{0,60}\b(?:list|lists|tasks?|to-?dos?|"
                       r"reminders?|it|that|this|those|them|both|down)\b|\bremind me\b|\bdon'?t let me forget\b|"
                       r"\breminder\b|\b(?:to|on) (?:my|the) (?:list|tasks|to-?do)", re.I)


def asked_to_add(text):
    return bool(ASKED_ADD.search(text.replace("\u2019", "'")))


class Offer(str):
    """Things he said he has to do, without asking for them to be added: she talks, and may offer."""
    offer = True


def significant(text):
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2 and w not in
            {"the", "and", "for", "with", "from", "into", "all", "get", "put", "onto", "due"}}


def on_list(task):
    """The open task this one already is, if any (most of its words in common either way)."""
    try:
        rows = json.loads(TASKS.read_text())["open"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    want = significant(task)
    for r in rows:
        if not isinstance(r, dict) or not r.get("title"):
            continue
        name = f"{r.get('course') or ''} {r['title']}".strip()
        have = significant(name)
        common = len(want & have)
        if want and have and common * 3 >= 2 * min(len(want), len(have)) and common >= 2:
            return name
    return None


def add_task(task, chat=None):
    if not task:
        return "what should i put on the list?"
    if chat:
        task = specific(chat, task)
    already = on_list(task)
    if already:
        return f"already on your list: {already}"
    name = secrets.token_hex(8)
    part = TASKS_IN / f".{name}.part"
    with open(part, "w", encoding="utf-8") as f:
        f.write(task)
        os.fchmod(f.fileno(), 0o640)  # the tasks page reads it through the folder's group
    part.replace(TASKS_IN / f"{name}.txt")
    return f"added to your list: {task}"


FOOD_TODAY = Path(os.environ.get("BOT_FOOD_TODAY", "/body-out/today.json"))


def food_today(today=None):
    """Today's food so far against his goals, from the fitness page's summary. Plain facts; she retells them."""
    today = today or dt.datetime.now(ZONE).date()
    try:
        data = json.loads(FOOD_TODAY.read_text())
    except (OSError, ValueError):
        return "i can't see your food log right now. try again in a bit?"
    if data.get("date") != today.isoformat() or not data.get("meals"):
        week = data.get("week_kcal") if isinstance(data, dict) else None
        return ("nothing logged today yet." + (f" this past week you averaged {week} kcal a day." if week else "")
                + f"\n{SITE}/fitness/today")
    eaten, goals = data.get("eaten", {}), data.get("targets", {})
    parts = []
    for key, name, unit in (("kcal", "calories", " kcal"), ("protein", "protein", "g"), ("carbs", "carbs", "g"), ("fat", "fat", "g")):
        have = eaten.get(key, 0)
        if key in goals:
            left = goals[key] - have
            parts.append(f"{name} {have}{unit} of {goals[key]}{unit} ({f'{left}{unit} left' if left >= 0 else f'{-left}{unit} over'})")
        else:
            parts.append(f"{name} {have}{unit}")
    meals = "; ".join(f"{m['what']} ({m['kcal']} kcal)" for m in data["meals"])
    return f"today so far: {', '.join(parts)}\nlogged: {meals}\n{SITE}/fitness/today"


TWICE = re.compile(r"\b(?:twice|two times|double|doubled|duplicate|again)\b", re.I)


def logged(task, recent):
    """The newest logged meal matching the food he named (its key word must match), or the newest of all if he named none."""
    want = significant(task)
    key = max((w for w in want if w.isalpha()), key=len, default=None)
    matching = ([m for m in recent if len(want & significant(m["what"])) * 2 >= len(want)
                 and (key is None or key in significant(m["what"]))] if want else recent)
    return max(matching, key=lambda m: (m["date"], m.get("added") or 0, m["id"])) if matching else None


def drop(data):
    name = secrets.token_hex(8)
    part = body.FOLDER / f".{name}.part"
    with open(part, "w", encoding="utf-8") as f:
        json.dump(data, f)
        os.fchmod(f.fileno(), 0o640)
    part.replace(body.FOLDER / f"{name}.json")


def redate(task, text, today=None):
    """Moves a meal he already logged to the day he says ("that was yesterday"): taken off, logged again on that day."""
    import meals  # the same day words as logging a meal
    today = today or dt.datetime.now(ZONE).date()
    to = meals.day(text, dt.datetime.combine(today, dt.time(12), ZONE).timestamp())
    try:
        recent = [m for m in json.loads(FOOD_TODAY.read_text()).get("recent", []) if isinstance(m.get("id"), int)]
    except (OSError, ValueError, AttributeError):
        return "i can't reach your food log right now. try again in a bit?"
    if to == today and not re.search(r"\btoday\b", text, re.I):
        return "which day should it go on? yesterday, or another day?"
    m = logged(task, [m for m in recent if m["date"] != to.isoformat()])
    if not m:
        return f"i couldn't find {task or 'that'} in your food log from today or yesterday.\n{SITE}/fitness/today"
    if "protein" not in m:
        return "i can't move that one, but you can on the log page.\n" + f"{SITE}/fitness/log"
    drop({"date": m["date"], "remove_meal": m["id"]})
    drop({"date": to.isoformat(), "meal": {k: m[k] for k in ("what", "kcal", "protein", "carbs", "fat")}})
    when = "yesterday" if to == today - dt.timedelta(days=1) else "today" if to == today else f"{to:%A}".lower()
    return f"moved {m['what']} ({m['kcal']} kcal) to {when}.\n{SITE}/fitness/today"


def unmeal(task, text, today=None):
    """Takes one logged meal off his food log (today's or yesterday's), the newest that matches what he named.
    The fitness page does the removing; this drops the request in its private folder."""
    today = today or dt.datetime.now(ZONE).date()
    try:
        data = json.loads(FOOD_TODAY.read_text())
        recent = [m for m in data.get("recent", []) if isinstance(m.get("id"), int)]
    except (OSError, ValueError, AttributeError):
        return "i can't reach your food log right now. try again in a bit?"
    if "yesterday" in text.lower():
        recent = [m for m in recent if m["date"] == (today - dt.timedelta(days=1)).isoformat()]
    want = significant(task)
    key = max((w for w in want if w.isalpha()), key=len, default=None)  # "sandwich" in "chicken sandwich"
    matching = ([m for m in recent if len(want & significant(m["what"])) * 2 >= len(want)
                 and (key is None or key in significant(m["what"]))] if want else recent)
    if not matching:
        return f"i couldn't find {task or 'that'} in your food log from today or yesterday.\n{SITE}/fitness/today"
    gone = max(matching, key=lambda m: (m["date"], m.get("added") or 0, m["id"]))  # the newest: the extra copy
    name = secrets.token_hex(8)
    part = body.FOLDER / f".{name}.part"
    with open(part, "w", encoding="utf-8") as f:
        json.dump({"date": gone["date"], "remove_meal": gone["id"]}, f)
        os.fchmod(f.fileno(), 0o640)
    part.replace(body.FOLDER / f"{name}.json")
    copies = sum(1 for m in matching if m["what"].lower() == gone["what"].lower() and m["date"] == gone["date"])
    left = " (one copy, the other stays)" if copies > 1 or TWICE.search(text) else ""
    return f"took {gone['what']} ({gone['kcal']} kcal) off your food log{left}.\n{SITE}/fitness/today"


class Voiced(str):
    """Text already in her voice (a plan she wrote), so it isn't retold."""
    voiced = True


GAME_IN = Path(os.environ.get("BOT_GAME_IN", "/game-in"))  # /game-in/<game>: one word for the root switch
STATUS = Path(os.environ.get("BOT_STATUS", "/status/status.json"))
GAMES = {"satisfactory": "it turns itself off after 30 minutes with nobody on",
         "minecraft": "it turns itself off after 3 days with nobody on"}


def game(task):
    """A game server: on, off, or how it is. A root job on hq does the flipping."""
    words = (task or "").strip().lower().split()
    which = [g for g in GAMES if g in words]
    word = next((w for w in words if w in ("on", "off")), "status")
    try:
        data = json.loads(STATUS.read_text())
        fresh = dt.datetime.now().timestamp() - data["time"] < 300
    except (OSError, ValueError, KeyError, TypeError):
        data, fresh = {}, False

    def row(name):
        got = data.get(name) if fresh else None
        return got if isinstance(got, dict) else None

    def how(name):
        got = row(name)
        if not got:
            return f"i can't tell if the {name} server is on right now"
        players = got.get("players")
        return (f"the {name} server is off" if got.get("value") != "on" else f"the {name} server is on" +
                (f", {players} playing" if players else ", nobody on" if players == 0 else ""))

    if word == "status" or not which:
        if word != "status" and not which:
            return "which one, satisfactory or minecraft?"
        return "\n".join(how(name) for name in (which or GAMES))
    name = which[0]
    got = row(name)
    on = bool(got) and got.get("value") == "on"
    if got and (word == "on") == on:
        return f"the {name} server is already {word}"
    if word == "off" and got and got.get("players"):
        return (f"{got['players']} {'person is' if got['players'] == 1 else 'people are'} on the {name} server "
                "right now. turn it off from http://hq if you're sure")
    part = GAME_IN / name / ".want.part"
    part.write_text(word)
    part.replace(GAME_IN / name / "want")
    return (f"turning the {name} server on. it takes a few minutes to be ready, and {GAMES[name]}" if word == "on"
            else f"turning the {name} server off. it saves first")


def act(chat, text, calendar=None, earlier="", look=None, meal=None, plan=None, more=None):
    """What she says after doing all of it, or None when none of it is something she can do (she answers normally).
    calendar: hands a calendar request off and returns what to say meanwhile. earlier: the last few texts.
    look: looks around the server for an answer to his text (bot.the assistant.look).
    meal: hands the food words off for an estimate and returns what to say meanwhile (bot.the assistant.ask_meal).
    more: {action: function(task) -> what to say} for the ones that need her store (reminders)."""
    said, offers = [], []
    for action, task in pick(chat, text, earlier):
        try:
            if action == "calendar" and calendar:
                said.append(calendar(task or text))
            elif action == "list":
                said.append(due_list())
            elif action == "plan":
                said.append(plan(text) if plan else due_list())
            elif action == "add":
                said.append(add_task(task, chat))
            elif action == "offer":
                offers.append(task)
            elif action == "body":
                said.append(body.log(text))
            elif action == "look" and look:
                said.append(look(text))
            elif action == "food":
                said.append(food_today())
            elif action == "unmeal":
                said.append(unmeal(task, text))
            elif action == "redate":
                said.append(redate(task, text))
            elif action == "meal" and meal:
                said.append(meal(task, text))
            elif action == "game":
                said.append(game(task))
            elif action == "jobs":
                import jobs
                said.append(jobs.status(task))
            elif more and action in more:
                said.append(more[action](task or text))
        except OSError:
            if action == "look":
                said.append("i can't see the server right now. the reader may be off (sudo bash /srv/hq/setup/look/install.sh)")
                continue
            said.append("i couldn't reach your fitness page just now. try again in a bit?" if action == "body"
                        else "i can't reach the game server's switch right now" if action == "game"
                        else "i couldn't reach your list just now. try again in a bit?")
    if offers and not said:
        return Offer("; ".join(offers))
    if said and all(isinstance(s, Voiced) for s in said):
        return Voiced("\n".join(said))
    return "\n".join(said) or None
