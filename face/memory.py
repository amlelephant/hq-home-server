"""What the assistant knows going into a reply, and how she learns it afterwards."""
import json
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import meaning
from store import COMMON

ZONE = ZoneInfo("America/Chicago")


def day(moment):
    return f"{moment:%A %b} {moment.day}"


def clock(moment):
    return f"{moment:%I:%M %p}".lstrip("0").lower()


def ago(seconds):
    for size, name in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds >= size:
            number = int(seconds // size)
            return f"{number} {name}{'s' if number > 1 else ''} ago"
    return "just now"


def context(store, text, history, before, now):
    local = datetime.fromtimestamp(now, ZONE)
    lines = [f"It is {day(local)}, {clock(local)} where Aiden is."]
    if history:
        lines.append(f"You last texted each other {ago(now - history[-1]['at'])}.")
    facts = store.facts()
    portrait = profile_text(store.profile())
    # the profile carries the older notes, so only the newest go in as well
    known = [f for f in facts if f["kind"] == "fact"][-(12 if portrait else 35):]
    going = [f for f in facts if f["kind"] == "open"][-12:]
    oldest = history[0]["id"] if history else before
    asked = meaning.query(text) if len(text.split()) >= 3 else None  # None: the model is down, or there's little to go on
    shown = {f["id"] for f in known + going}
    related = []
    if asked:
        notes = store.run("select ref, vec from vectors where kind='note'")
        by_id = {str(f["id"]): f for f in facts}
        related = [by_id[r] for r in meaning.similar(asked, [(r["ref"], r["vec"]) for r in notes], 12)
                   if r in by_id and by_id[r]["id"] not in shown][:4]
    earlier = recall(store, text, oldest, asked)
    today = local.date()
    starting = not history or now - history[-1]["at"] > 3 * 3600  # a new conversation, after a gap
    if starting:
        for f in going:
            if f["due"] == today.isoformat():
                lines.append(f"Today, for Aiden: {f['body']} If it fits, wish him well or ask about it.")
        after = [f for f in going if f["due"] and not f["asked"]
                 and 1 <= (today - datetime.strptime(f["due"], "%Y-%m-%d").date()).days <= 7]
        if after:
            f = max(after, key=lambda f: f["due"])
            lines.append(f"Something you've been wondering about: {f['body']} That's past now, so if it fits, ask how it went.")
            store.run("update facts set asked=1 where id=?", f["id"])
    entries = diary_for(store, text, today, asked=asked)
    # what went in, so !why can say which of it the reply leaned on
    store.put("why_shown", json.dumps({"notes": [f["id"] for f in related + known + going],
                                       "diary": [d for d, _ in entries], "texts": [r["id"] for r in earlier]}))
    if entries:
        lines.append("Your diary of past days with him: your own short summaries, for continuity. They can be off, so "
                     "never quote them, and never tell him he said or felt something only because it's here:\n"
                     + "\n".join(f"- {day(datetime.strptime(d, '%Y-%m-%d'))}: {b}" for d, b in entries))
    if portrait:
        lines.append("Who Aiden is, as you've come to know him, summed up from your notes. Let it shape how you talk; "
                     "don't recite it:\n" + portrait)
    if known or going or earlier or related:
        lines.append("Your memory: notes from his own texts, and some of his older texts word for word. Use it only when "
                     "it fits, and don't recite it:")
        lines += [f"- {f['body']}" for f in related + known]
        lines += [f"- going on: {f['body']}" for f in going]
        for row in earlier:
            lines.append(f"- on {day(datetime.fromtimestamp(row['at'], ZONE))} Aiden texted: {row['body'][:300]}")
    elif not portrait:
        lines.append("You remember nothing from before this conversation.")
    return "\n".join(lines)


ASK = """You keep a friend's memory notes about Aiden. Read their new texts and decide what is worth remembering for weeks.

Keep: people in their life, preferences, plans, dates, deadlines, ongoing worries, things a friend would ask about later.
Skip: small talk, passing moods, jokes, anything only $NAME said, anything already in the notes.
kind is "open" for something coming up or unresolved, "fact" for anything lasting.
Write each note as one short plain sentence. Turn relative days into dates, using each text's date and this calendar:
{calendar}

date is the day an open note happens, as YYYY-MM-DD, or "" if it has no day.
quote must be copied exactly from one of Aiden's texts.
replaces is the number of a note this corrects or updates, or 0.
done lists numbers of open notes that Aiden says are over.
When nothing is worth keeping, return empty lists.

Notes now:
{notes}

New conversation:
{chat}"""
SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["remember", "done"],
    "properties": {
        "done": {"type": "array", "maxItems": 5, "items": {"type": "integer"}},
        "remember": {"type": "array", "maxItems": 6, "items": {
            "type": "object", "additionalProperties": False, "required": ["kind", "text", "quote", "replaces", "date"],
            "properties": {"kind": {"enum": ["fact", "open"]}, "text": {"type": "string"},
                           "quote": {"type": "string"}, "replaces": {"type": "integer"}, "date": {"type": "string"}}}}}}


def when(text, around):
    """A note's date if it's a real one near the texts it came from, else None."""
    try:
        date = datetime.strptime(str(text or "").strip(), "%Y-%m-%d").date()
    except ValueError:
        return None
    return date.isoformat() if -60 <= (date - around).days <= 400 else None


def plain(text):
    return " ".join(re.findall(r"[a-z0-9']+", text.lower().replace("’", "'")))


def due(store, now, idle=180, pile=30):
    rows = store.run("select count(*) n, max(at) last from messages where who='aiden' and learned=0 and answered=1")[0]
    return bool(rows["n"]) and (rows["n"] >= pile or now - rows["last"] >= idle)


def learn(store, chat, now):
    """chat is a function from messages to text. Returns how many notes changed."""
    rows = store.run("select * from messages where learned=0 and answered=1 order by id limit 60")
    usable = [r for r in rows if r["kind"] not in ("command", "notice", "crisis")]
    theirs = [r for r in usable if r["who"] == "aiden"]
    changed = 0
    if theirs:
        facts = store.facts()[-60:]
        start = datetime.fromtimestamp(theirs[0]["at"], ZONE)
        prompt = ASK.format(
            calendar="; ".join(day(start + timedelta(days=i)) for i in range(-1, 14)),
            notes="\n".join(f"{f['id']}. [{f['kind']}] {f['body']}" for f in facts) or "(none)",
            chat="\n".join(f"[{day(datetime.fromtimestamp(r['at'], ZONE))}] {r['who']}: {r['body'][:400]}"
                           for r in usable)[-9000:])
        raw = chat([{"role": "user", "content": prompt}], temperature=0, max_tokens=700,
                   response_format={"type": "json_schema", "json_schema": {"schema": SCHEMA}})
        try:
            got = json.loads(raw)
            notes, done = got["remember"], got["done"]
        except (ValueError, KeyError, TypeError):
            notes, done = [], []
        with store.lock:
            # only texts that still exist: they may have deleted one meanwhile
            alive = [r for r in theirs if store.run("select 1 from messages where id=?", r["id"])]
            by_id = {f["id"]: f for f in store.facts()}
            for note in notes:
                body, quote = note["text"].strip()[:240], plain(note["quote"])
                # no quote from Aiden, no memory: this is what stops invented ones
                source = [r["id"] for r in alive if quote and quote in plain(r["body"])]
                if not body or not source or any(plain(body) == plain(f["body"]) for f in by_id.values()):
                    continue
                old = note["replaces"]
                if old in by_id:
                    source += [s["message"] for s in store.run("select message from sources where fact=?", old)]
                    store.forget(old)
                    del by_id[old]
                due = when(note.get("date"), start.date()) if note["kind"] == "open" else None
                number = store.remember(note["kind"], body, set(source), due)
                by_id[number] = {"id": number, "kind": note["kind"], "body": body}
                changed += 1
            for number in done:
                if number in by_id and by_id[number]["kind"] == "open" and any(f["id"] == number for f in facts):
                    store.forget(number)
                    changed += 1
    for row in rows:
        store.run("update messages set learned=1 where id=?", row["id"])
    return changed


# Every night: tidy the notes, then rewrite the profile from them.

SECTIONS = ["People", "School", "Work and career", "Fitness and health", "Likes and dislikes", "Routines", "Going on lately"]
NIGHT_HOUR = 4  # when the nightly pass may run, local time, once she's been quiet a while

TIDY = """You keep a friend's memory notes about Aiden. Tidy them. Today is {today}.

merge: groups of notes that say the same thing, or where a newer note (higher number) changes an older one.
  text is one short plain sentence holding everything still true from the group. When they disagree, the higher
  number wins. Add nothing that isn't in the group.
done: numbers of "open" notes that are clearly over, like a date that passed more than two weeks ago.
Leave everything else alone. When nothing needs tidying, return empty lists.

Notes:
{notes}"""
TIDY_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["merge", "done"],
    "properties": {
        "done": {"type": "array", "maxItems": 20, "items": {"type": "integer"}},
        "merge": {"type": "array", "maxItems": 15, "items": {
            "type": "object", "additionalProperties": False, "required": ["notes", "text"],
            "properties": {"notes": {"type": "array", "minItems": 2, "maxItems": 8, "items": {"type": "integer"}},
                           "text": {"type": "string", "maxLength": 240}}}}}}

PORTRAIT = """From these memory notes only, write a short profile of Aiden for $NAME, who cares about him: who the people in
his life are, his school, work, fitness, what he likes and dislikes, his routines, and what's going on lately.
Each line is one short plain sentence and lists the numbers of the notes it comes from. Use only what the notes say,
and nothing about $NAME. When notes disagree, the higher number is newer and wins. At most 40 lines in all.

Notes:
{notes}"""
PORTRAIT_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["sections"],
    "properties": {"sections": {"type": "array", "maxItems": len(SECTIONS), "items": {
        "type": "object", "additionalProperties": False, "required": ["name", "lines"],
        "properties": {"name": {"enum": SECTIONS}, "lines": {"type": "array", "maxItems": 12, "items": {
            "type": "object", "additionalProperties": False, "required": ["text", "notes"],
            "properties": {"text": {"type": "string", "maxLength": 140},
                           "notes": {"type": "array", "minItems": 1, "maxItems": 6, "items": {"type": "integer"}}}}}}}}}}


def listed(facts, chars=16000):
    lines = [f"{f['id']}. [{f['kind']}] {f['body']}" for f in facts]
    while lines and sum(len(l) + 1 for l in lines) > chars:
        lines.pop(0)  # the oldest wait for the merges to make room
    return "\n".join(lines)


def ask_json(chat, prompt, schema, tokens):
    try:
        return json.loads(chat([{"role": "user", "content": prompt}], temperature=0, max_tokens=tokens,
                               response_format={"type": "json_schema", "json_schema": {"schema": schema}}))
    except (ValueError, TypeError):
        return None


def tidy(store, chat, now):
    """Merges repeats and settles changes. Returns how many notes changed."""
    facts = store.facts()
    if len(facts) < 2:
        return 0
    got = ask_json(chat, TIDY.format(today=day(datetime.fromtimestamp(now, ZONE)), notes=listed(facts)), TIDY_SCHEMA, 900)
    if not isinstance(got, dict):
        return 0
    changed = 0
    with store.lock:
        by_id = {f["id"]: f for f in store.facts()}
        for group in got.get("merge", []):
            ids = [n for n in dict.fromkeys(group["notes"]) if n in by_id]
            body = " ".join(group["text"].split())[:240]
            if len(ids) < 2 or not body:
                continue
            sources = {s["message"] for n in ids for s in store.run("select message from sources where fact=?", n)}
            kind = "open" if all(by_id[n]["kind"] == "open" for n in ids) else "fact"
            due = max((by_id[n]["due"] for n in ids if by_id[n]["due"]), default=None) if kind == "open" else None
            for n in ids:
                store.forget(n)
                del by_id[n]
            if sources:  # a note with no surviving text behind it isn't kept
                number = store.remember(kind, body, sources, due)
                by_id[number] = {"id": number, "kind": kind, "body": body, "due": due}
            changed += 1
        for n in got.get("done", []):
            if n in by_id and by_id[n]["kind"] == "open":
                store.forget(n)
                del by_id[n]
                changed += 1
    return changed


def build_profile(store, chat, now):
    """Rewrites the profile from the notes alone. Lines that cite no real note are dropped."""
    facts = store.facts()
    if not facts:
        store.set_profile({"built": now, "sections": []})
        return 0
    got = ask_json(chat, PORTRAIT.format(notes=listed(facts)), PORTRAIT_SCHEMA, 1400)
    if not isinstance(got, dict):
        return 0
    real = {f["id"] for f in store.facts()}  # a note deleted meanwhile doesn't count
    sections, seen, count = {}, set(), 0
    for section in got.get("sections", []):
        for line in section.get("lines", []):
            text = " ".join(str(line.get("text", "")).split())[:140]
            notes = sorted({n for n in line.get("notes", []) if n in real})
            if not text or not notes or plain(text) in seen or count >= 40:
                continue
            seen.add(plain(text))
            sections.setdefault(section["name"], []).append({"text": text, "notes": notes})
            count += 1
    store.set_profile({"built": now, "sections": [{"name": n, "lines": sections[n]} for n in SECTIONS if n in sections]})
    return count


def profile_text(profile):
    if not profile or not profile.get("sections"):
        return ""
    return "\n".join(f"{s['name']}:\n" + "\n".join(f"- {l['text']}" for l in s["lines"]) for s in profile["sections"])


def nightly_due(store, now, quiet=600):
    """Once a night after 4am, or right away if there are notes and no profile yet. Only when it's been quiet."""
    last = store.run("select max(at) at from messages")[0]["at"] or 0
    if now - last < quiet or not store.facts():
        return False
    local = datetime.fromtimestamp(now, ZONE)
    if store.get("nightly") == local.date().isoformat():
        return False  # at most once a day, even when a run fails
    return local.hour >= NIGHT_HOUR or not store.profile()


DIARY = """You are $NAME, writing your private diary about a day of texting with Aiden, {date}. In one to three short
plain sentences, write what he talked about and how he seemed. Only what the texts show. No feelings of yours, no
advice, nothing about $NAME's replies unless he reacted to them.

Texts:
{chat}"""
DIARY_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["entry"],
                "properties": {"entry": {"type": "string", "maxLength": 300}}}


def write_diary(store, chat, now, days=14, most=3):
    """Entries for recent days that have texts and no entry yet. Returns how many were written."""
    today = datetime.fromtimestamp(now, ZONE).date()
    written = 0
    for back in range(days, 0, -1):
        date = today - timedelta(days=back)
        if written >= most or store.run("select 1 from diary where date=?", date.isoformat()):
            continue
        start = datetime(date.year, date.month, date.day, tzinfo=ZONE).timestamp()
        rows = store.run("select * from messages where at>=? and at<? and kind not in('command','notice','crisis') "
                         "order by id", start, start + 86400)
        if sum(r["who"] == "aiden" for r in rows) < 2:
            continue
        got = ask_json(chat, DIARY.format(date=day(date), chat="\n".join(f"{r['who']}: {r['body'][:400]}" for r in rows)[-9000:]),
                       DIARY_SCHEMA, 250)
        body = " ".join(str((got or {}).get("entry", "")).split())[:300]
        if body:
            store.run("insert or replace into diary values(?,?,?)", date.isoformat(), body, now)
            written += 1
    return written


def recall(store, text, before, asked, count=3):
    """Older texts of Aiden's about the same thing: by meaning first, then by shared words."""
    found = []
    if asked:
        rows = store.run("select ref, vec from vectors where kind='text' and cast(ref as integer)<?", before)
        for ref in meaning.similar(asked, [(r["ref"], r["vec"]) for r in rows], count):
            found += store.run("select * from messages where id=?", int(ref))
    ids = {r["id"] for r in found}
    found += [r for r in store.recall(text, before) if r["id"] not in ids]
    return found[:count]


def diary_for(store, text, today, recent=3, matching=2, asked=None):
    """The last few days, plus older days about the same thing: by meaning, or by shared words when that's down."""
    rows = store.run("select date, body from diary where date<? and body!='' order by date desc limit ?", today.isoformat(), recent)
    seen = {r["date"] for r in rows}
    words = [w for w in dict.fromkeys(re.findall(r"[a-z0-9']{4,}", text.lower())) if w not in COMMON][:8]
    if asked:
        days = store.run("select ref, vec from vectors where kind='day' and ref<?", today.isoformat())
        picked = [d for d in meaning.similar(asked, [(r["ref"], r["vec"]) for r in days], matching + recent) if d not in seen]
        rows += [r for d in picked[:matching] for r in store.run("select date, body from diary where date=? and body!=''", d)]
    elif words:
        older = store.run("select date, body from diary where date<? and body!='' and (" + " or ".join("lower(body) like ?" for _ in words)
                          + ") order by date desc limit 20", today.isoformat(), *[f"%{w}%" for w in words])
        rows += [r for r in older if r["date"] not in seen][:matching]
    return sorted((r["date"], r["body"]) for r in rows)


def content_words(text):
    return {w for w in re.findall(r"[a-z0-9']{4,}", text.lower().replace("’", "'")) if w not in COMMON}


def leaned_on(store, reply):
    """Of what went into her last reply's prompt, what the reply shares words with: probably what it used.
    Saved for !why. Nothing leaves hq."""
    try:
        shown = json.loads(store.get("why_shown") or "{}")
    except ValueError:
        shown = {}
    store.put("why_shown", "")
    said = content_words(reply)
    def used(body):
        shared = said & content_words(body)
        return len(shared) >= 2 or (len(shared) == 1 and len(content_words(body)) <= 4)
    by_id = {f["id"]: f for f in store.facts()}
    notes = [n for n in shown.get("notes", []) if n in by_id and used(by_id[n]["body"])]
    days = [d for d in shown.get("diary", []) for r in store.run("select body from diary where date=?", d) if used(r["body"])]
    texts = [t for t in shown.get("texts", []) for r in store.run("select body from messages where id=?", t) if used(r["body"])]
    store.put("why", json.dumps({"notes": notes[:6], "diary": days[:3], "texts": texts[:3]}))


def why(store):
    """!why: what her last reply leaned on from her memory, with note numbers so he can !forget one."""
    try:
        got = json.loads(store.get("why") or "null")
    except ValueError:
        got = None
    if got is None:
        return "i haven't answered anything since i started keeping track. ask me again after my next text"
    by_id = {f["id"]: f for f in store.facts()}
    lines = [f"{n}. {by_id[n]['body']}" for n in got["notes"] if n in by_id]
    for d in got["diary"]:
        for r in store.run("select body from diary where date=?", d):
            lines.append(f"my diary, {day(datetime.strptime(d, '%Y-%m-%d'))}: {r['body']}")
    for t in got["texts"]:
        for r in store.run("select body, at from messages where id=?", t):
            lines.append(f"your text from {day(datetime.fromtimestamp(r['at'], ZONE))}: {r['body'][:200]}")
    if not lines:
        return "nothing from my memory. just what we've said in this conversation"
    return ("my last text leaned on:\n" + "\n".join(lines)
            + ("\n!forget and a number erases that note" if any(l[0].isdigit() for l in lines) else ""))


def nightly(store, chat, now):
    store.put("nightly", datetime.fromtimestamp(now, ZONE).date().isoformat())  # once, even if it fails
    merged = tidy(store, chat, now)
    lines = build_profile(store, chat, now)
    days = write_diary(store, chat, now)
    return merged, lines, days
