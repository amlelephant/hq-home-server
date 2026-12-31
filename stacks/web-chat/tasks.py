"""The task list at /tasks: add with plain dates ("314 report fri 5pm"), check off, done.

One SQLite file. Tasks are schoolwork and errands, not private data, but they still live
under /srv/hq/private/web, which only this page's user can open.
"""
import datetime as dt
import html
import json
import os
import re
import sqlite3
import threading
import time

WEEKDAYS = {"mon": 0, "monday": 0, "tue": 1, "tues": 1, "tuesday": 1, "wed": 2, "weds": 2, "wednesday": 2,
            "thu": 3, "thur": 3, "thurs": 3, "thursday": 3, "fri": 4, "friday": 4, "sat": 5, "saturday": 5,
            "sun": 6, "sunday": 6}
MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"))}
DAY = r"(?:monday|mon|tuesday|tues|tue|wednesday|weds|wed|thursday|thurs|thur|thu|friday|fri|saturday|sat|sunday|sun)"
MONTH = (r"(?:january|february|march|april|may|june|july|august|september|october|november|december"
         r"|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)")
LEAD = r"(?:(?:due|by|on|until|before)\s+)?"
DATES = [
    ("iso", re.compile(LEAD + r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", re.I)),
    ("slash", re.compile(LEAD + r"\b(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?\b", re.I)),
    ("month", re.compile(LEAD + r"\b(" + MONTH + r")\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b(?:,?\s+(\d{4})\b)?", re.I)),
    ("in", re.compile(LEAD + r"\bin\s+(\d{1,2}|a|an|one|two|three)\s+(day|days|week|weeks)\b", re.I)),
    ("word", re.compile(LEAD + r"\b(today|tonight|tomorrow|tmrw|tmr|tomorow)\b", re.I)),
    ("day", re.compile(r"(?:\b(due|by|on|until|before|next|this)\s+)?\b(" + DAY + r")\b", re.I)),
]
TIMES = [
    re.compile(r"(?:\b(?:at|by)\s+|@\s*)?\b(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\.?(?![a-z])", re.I),
    re.compile(r"(?:\b(?:at|by)\s+|@\s*)?\b([01]?\d|2[0-3]):([0-5]\d)\b(?!\s*[ap]\.?m)", re.I),
    re.compile(r"(?:\b(?:at|by)\s+|@\s*)?\b(noon|midnight)\b", re.I),
]
COURSE = re.compile(r"\[\[([^\]\n]{1,40})\]\]|(?:^|\s)#([A-Za-z]{1,4}\d{3}[A-Za-z]?)\b")
CODE = re.compile(r"\b([A-Za-z]{1,4})(\s?)(\d{3}[A-Za-z]?)\b")
NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3}


def year_for(month, day, today):
    """A date without a year is this year, unless that is more than two months ago."""
    for year in (today.year, today.year + 1):
        try:
            when = dt.date(year, month, day)
        except ValueError:
            return None
        if when >= today - dt.timedelta(days=60):
            return when
    return when


def read_date(kind, m, today):
    g = m.groups()
    try:
        if kind == "iso":
            return dt.date(int(g[0]), int(g[1]), int(g[2]))
        if kind == "slash":
            month, day = int(g[0]), int(g[1])
            if g[2]:
                year = int(g[2]) + (2000 if len(g[2]) == 2 else 0)
                return dt.date(year, month, day)
            return year_for(month, day, today)
        if kind == "month":
            month = MONTHS[g[0][:3].lower()]
            return dt.date(int(g[2]), month, int(g[1])) if g[2] else year_for(month, int(g[1]), today)
    except ValueError:
        return None
    if kind == "in":
        count = NUMBERS.get(g[0].lower()) or int(g[0])
        return today + dt.timedelta(days=count * (7 if g[1].lower().startswith("week") else 1))
    if kind == "word":
        word = g[0].lower()
        return today if word in ("today", "tonight") else today + dt.timedelta(days=1)
    if kind == "day":
        word, lead = g[1].lower(), (g[0] or "").lower()
        if word in ("sun", "sat", "wed") and not lead:
            return None  # "the sun goes down", "sat with them", "got wed": only with due/by/on/next
        target = WEEKDAYS[word]
        if lead == "next":  # the one in next week, which starts Monday
            monday = today - dt.timedelta(days=today.weekday()) + dt.timedelta(days=7)
            return monday + dt.timedelta(days=target)
        return today + dt.timedelta(days=(target - today.weekday()) % 7)
    return None


def read_time(m):
    g = m.groups()
    if g[0].lower() in ("noon", "midnight"):
        return "12:00" if g[0].lower() == "noon" else "23:59"
    hour, minute = int(g[0]), int(g[1] or 0)
    if len(g) > 2 and g[2]:
        if not 1 <= hour <= 12 or minute > 59:
            return None
        hour = hour % 12 + (12 if g[2].lower() == "p" else 0)
    return f"{hour:02d}:{minute:02d}"


def tidy(text):
    text = re.sub(r"\(\s*[,\-–]*\s*\)", "", text)
    text = re.sub(r"\s+([,.;:)])", r"\1", text)
    text = re.sub(r"\(\s+", "(", text)
    text = re.sub(r"\s{2,}", " ", text).strip()
    text = re.sub(r"(?:\s+(?:due|by|on|at|@|until|before|-|–|,))+$", "", text, flags=re.I)
    return text.strip(" ,;:-–")


def find_course(text, courses=()):
    """(course, span) or (None, None). [[name]] and #code always count; so does a course already in use however
    it's typed ("cs 314h"), and a new one written solid like CS314H. "room 101" or "a100" stay words."""
    found = COURSE.search(text)
    if found:
        return (found[1] or found[2]).strip().upper().replace(" ", ""), found.span()
    for m in CODE.finditer(text):
        code = (m[1] + m[3]).upper()
        if code in courses or (not m[2] and len(m[1]) > 1):
            return code, m.span()
    return None, None


def parse(text, now=None, courses=()):
    """(title, course, due date or None, "HH:MM" or None). The first date and time win.
    courses: the ones already in use, so they match however they're typed."""
    today = (now or dt.datetime.now()).date()
    text = " ".join(text.split())
    course, span = find_course(text, courses)
    if course:
        text = (text[:span[0]] + " " + text[span[1]:]).strip()
    cut, when, clock = [], None, None
    for kind, pattern in DATES:
        for m in pattern.finditer(text):
            if any(a < m.end() and m.start() < b for a, b in cut):
                continue
            got = read_date(kind, m, today)
            if got and when is None:
                when = got
                cut.append(m.span())
                # "tuesday november 10": the weekday next to an explicit date goes too
                if kind in ("slash", "month", "iso"):
                    before = re.search(r"\b" + DAY + r",?\s*$", text[:m.start()], re.I)
                    if before:
                        cut.append((before.start(), m.start()))
    for pattern in TIMES:
        for m in pattern.finditer(text):
            if clock is None and not any(a < m.end() and m.start() < b for a, b in cut):
                got = read_time(m)
                if got:
                    clock = got
                    cut.append(m.span())
    title = text
    for a, b in sorted(cut, reverse=True):
        title = title[:a] + " " + title[b:]
    return tidy(title) or text, course, when, clock


class Tasks:
    def __init__(self, path, export=None):
        self.export_to = export
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        self.db.execute("pragma secure_delete=on")
        self.db.execute("create table if not exists tasks(id integer primary key, title text not null, course text, "
                        "due text, at text, added real not null, done real, source text default 'web')")
        if "notes" not in [c[1] for c in self.db.execute("pragma table_info(tasks)")]:
            self.db.execute("alter table tasks add column notes text not null default ''")

    def run(self, sql, *args):
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def export(self):
        """A copy for the admin pass: open tasks, and what was done in the last three weeks."""
        if not self.export_to:
            return
        stamp = lambda t: dt.datetime.fromtimestamp(t).isoformat(timespec="minutes")
        data = {"written": stamp(time.time()),
                "open": [{"id": r["id"], "title": r["title"], "course": r["course"], "due": r["due"], "time": r["at"],
                          "notes": r["notes"], "added": stamp(r["added"])} for r in self.open()],
                "done": [{"id": r["id"], "title": r["title"], "course": r["course"], "done": stamp(r["done"])}
                         for r in self.recent(21)]}
        tmp = self.export_to + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f, indent=1)
        os.chmod(tmp, 0o644)
        os.replace(tmp, self.export_to)

    def add(self, text, source="web"):
        title, course, when, clock = parse(text[:1000], courses=self.courses())
        with self.lock:
            number = self.db.execute(
                "insert into tasks(title,course,due,at,added,source) values(?,?,?,?,?,?)",
                (title, course, when.isoformat() if when else None, clock if when else None, time.time(), source)).lastrowid
        self.export()
        return number

    def courses(self):
        return {r["course"] for r in self.run("select distinct course from tasks where course is not null")}

    def get(self, number):
        rows = self.run("select * from tasks where id=?", number)
        return rows[0] if rows else None

    def save(self, number, title, course, due, notes):
        """due is typed like a new task's date ("fri 5pm"); blank clears it. False if it can't be read."""
        when, clock = None, None
        if due.strip():
            _, _, when, clock = parse(due)
            if not when:
                return False
        course = re.sub(r"[^A-Za-z0-9]", "", course).upper()[:12] or None
        self.run("update tasks set title=?, course=?, due=?, at=?, notes=? where id=?",
                 " ".join(title.split())[:1000] or "(untitled)", course,
                 when.isoformat() if when else None, clock if when else None, notes.replace("\r\n", "\n")[:20000], number)
        self.export()
        return True

    def toggle(self, number):
        self.run("update tasks set done = case when done is null then ? else null end where id=?", time.time(), number)
        self.export()

    def remove(self, number):
        self.run("delete from tasks where id=?", number)
        self.export()

    def open(self):
        return self.run("select * from tasks where done is null order by due is null, due, at is null, at, id")

    def recent(self, days=7):
        return self.run("select * from tasks where done > ? order by done desc", time.time() - days * 86400)

    def empty(self):
        return not self.run("select 1 from tasks limit 1")

    def load(self, markdown):
        """Imports an Obsidian checklist. Done lines keep their ✅ date; open ones get a due date read from the text."""
        count = 0
        for line in markdown.splitlines():
            m = re.match(r"\s*- \[([ xX])\]\s+(.*)$", line)
            if not m:
                continue
            body, done = m[2].strip(), None
            stamp = re.search(r"\s*✅\s*(\d{4}-\d{2}-\d{2})\s*$", body)
            if stamp:
                body = body[:stamp.start()].strip()
                done = time.mktime(dt.date.fromisoformat(stamp[1]).timetuple()) + 12 * 3600
            elif m[1] != " ":
                done = time.time()
            _, course, when, clock = parse(body)
            span = find_course(" ".join(body.split()))[1]
            title = " ".join(body.split())
            if span:
                title = (title[:span[0]] + " " + title[span[1]:]).strip()
            with self.lock:
                self.db.execute("insert into tasks(title,course,due,at,added,done,source) values(?,?,?,?,?,?,'import')",
                                (" ".join(title.split()), course, when.isoformat() if (when and not done) else None,
                                 clock if (when and not done) else None, time.time(), done))
            count += 1
        self.export()
        return count


def when_text(row, today):
    if not row["due"]:
        return ""
    day = dt.date.fromisoformat(row["due"])
    gap = (day - today).days
    if gap == 0:
        words = "Today"
    elif gap == 1:
        words = "Tomorrow"
    elif 1 < gap < 7:
        words = f"{day:%a}"
    else:
        words = f"{day:%a} {day:%b} {day.day}"
    if row["at"]:
        hour, minute = map(int, row["at"].split(":"))
        words += f", {(hour % 12) or 12}{f':{minute:02d}' if minute else ''} {'AM' if hour < 12 else 'PM'}"
    return words


def group(row, today):
    if not row["due"]:
        return "Someday"
    gap = (dt.date.fromisoformat(row["due"]) - today).days
    if gap < 0:
        return "Late"
    if gap == 0:
        return "Today"
    if gap == 1:
        return "Tomorrow"
    if gap <= 6 - today.weekday():
        return "This week"
    return "Later"


def line(row, today, done=False):
    late = not done and row["due"] and row["due"] < today.isoformat()
    course = f'<span class="course">{html.escape(row["course"])}</span>' if row["course"] else ""
    when = when_text(row, today) if not done else ""
    return (f'<li{" class=done" if done else ""}>'
            f'<form method="post" action="/tasks/toggle"><input type="hidden" name="id" value="{row["id"]}">'
            f'<button class="box" aria-label="{"Not done" if done else "Done"}: {html.escape(row["title"])}">'
            f'{"✓" if done else ""}</button></form>'
            f'<a class="what" href="/tasks/{row["id"]}">{course}{html.escape(row["title"])}'
            f'{"<span class=note> · notes</span>" if row["notes"].strip() else ""}</a>'
            f'<span class="when{" bad" if late else ""}">{html.escape(when)}</span>'
            f'<form method="post" action="/tasks/remove"><input type="hidden" name="id" value="{row["id"]}">'
            f'<button class="remove" aria-label="Remove: {html.escape(row["title"])}">remove</button></form></li>')


CSS = """main{max-width:40rem;margin:auto;padding:2.5rem 1.5rem 4rem}
.add{display:flex;gap:1.25rem;margin-bottom:.5rem}
.added{min-height:1.5rem;margin:0 0 2rem;font-size:.875rem}
h2{margin:2.25rem 0 .25rem;font-size:.875rem;font-weight:600}
ul{list-style:none;margin:0;padding:0}
li{display:flex;gap:.9rem;align-items:baseline;padding:.45rem 0}
li form{display:contents}
.box{flex:none;width:1rem;height:1rem;border:1px solid #111;font-size:.75rem;line-height:.9rem;text-align:center;
position:relative;top:.15rem}
.box:hover{text-decoration:none;background:#f2f2f2}
.what{flex:1;overflow-wrap:anywhere;text-decoration:none}
a.what:hover{text-decoration:underline}
.note{font-size:.8rem;color:#777}
label{display:block;margin:1.5rem 0 .25rem;font-size:.875rem;font-weight:600}
textarea{width:100%;min-height:14rem;padding:.6rem 0;border:0;border-bottom:1px solid #111;border-radius:0;
background:none;color:inherit;font:inherit;line-height:1.5;resize:vertical}
.hint{margin:.35rem 0 0;font-size:.8rem;color:#777}
.actions{display:flex;gap:1.5rem;align-items:baseline;margin-top:2rem}
.actions .remove{opacity:.55;font-size:.875rem}
.course{margin-right:.6rem;font-size:.8rem;letter-spacing:.02em}
.when{flex:none;font-size:.875rem;font-variant-numeric:tabular-nums}
.remove{flex:none;font-size:.75rem;opacity:0}
li:hover .remove,.remove:focus{opacity:.55}
.done .what,.done .course{color:#777}
.empty{color:#777}
.run{margin-bottom:2rem}
details{border-top:1px solid #e5e5e5}
details:last-of-type{border-bottom:1px solid #e5e5e5}
summary{padding:.8rem 0;cursor:pointer;list-style-position:inside}
summary .note{margin-left:.5rem}
.report{padding:0 0 1.5rem;overflow-wrap:anywhere;font-size:.9375rem;line-height:1.6}
.report h3{margin:1.5rem 0 .4rem;font-size:.9375rem;font-weight:600}
.report p{margin:.4rem 0}
.report ul,.report ol{margin:.3rem 0;padding-left:1.25rem}
.report ul{list-style:disc}.report ol{list-style:decimal}
.report li{display:list-item;padding:.15rem 0}
code{font:.875em ui-monospace,SFMono-Regular,Menlo,monospace}"""


def editable_due(row):
    """The due date written the way the add box reads it."""
    if not row["due"]:
        return ""
    day = dt.date.fromisoformat(row["due"])
    text = f"{day:%b} {day.day}, {day.year}"
    if row["at"]:
        hour, minute = map(int, row["at"].split(":"))
        text += f" {(hour % 12) or 12}{f':{minute:02d}' if minute else ''}{'am' if hour < 12 else 'pm'}"
    return text


def task_body(row, problem="", typed=None, now=None):
    today = (now or dt.datetime.now()).date()
    typed = typed or {}
    value = lambda key, default: html.escape(typed.get(key, default) or "", quote=True)
    due = when_text(row, today)
    state = "Done" if row["done"] else (f"Due {due}" if due else "No date")
    return (f'<main>{nav("Task", "Tasks")}'
            f'<form method="post" action="/tasks/save"><input type="hidden" name="id" value="{row["id"]}">'
            f'<label for="title">What</label><input id="title" type="text" name="title" maxlength="1000" required '
            f'value="{value("title", row["title"])}">'
            f'<label for="due">Due</label><input id="due" type="text" name="due" maxlength="100" autocomplete="off" '
            f'value="{value("due", editable_due(row))}" placeholder="Like: fri 5pm, 12/3, tmrw. Blank for none">'
            f'<p class="hint{" bad" if problem else ""}">{html.escape(problem) if problem else html.escape(state)}</p>'
            f'<label for="course">Course</label><input id="course" type="text" name="course" maxlength="12" '
            f'autocomplete="off" value="{value("course", row["course"])}" placeholder="Like: CS314H">'
            f'<label for="notes">Notes</label><textarea id="notes" name="notes" maxlength="20000">'
            f'{value("notes", row["notes"])}</textarea>'
            f'<div class="actions"><button>Save</button></form>'
            f'<form method="post" action="/tasks/toggle"><input type="hidden" name="id" value="{row["id"]}">'
            f'<input type="hidden" name="back" value="1"><button>{"Not done" if row["done"] else "Mark done"}</button></form>'
            f'<form method="post" action="/tasks/remove"><input type="hidden" name="id" value="{row["id"]}">'
            f'<button class="remove">Remove</button></form></div></main>')


NAV = (("hq", "http://hq/"), ("Tasks", "/tasks"), ("Fitness", "/fitness"), ("Chat", "/chat"))
# opened less often, so they're in every page's ☰ menu instead. Media is Jellyfin on vault, the storage server
MORE = (("Admin", "/tasks/admin"), ("Audiobooks", "/audiobooks"), ("Photos", "/photos"), ("Media", "https://vault." + os.environ.get("HQ_NAME", "hq.example.ts.net").split(".", 1)[-1]))


MENU_ICON = ('<svg width="18" height="14" viewBox="0 0 18 14" aria-hidden="true"><path d="M1 1h16M1 7h16M1 13h16" '
             'stroke="currentColor" stroke-width="1.75" stroke-linecap="round"/></svg>')


def nav(title, current, logout="/tasks/logout", menu=(), here="", extra=""):
    """The same header on every page: its name, the apps (hq, Tasks, Fitness, the assistant), and a ☰ menu holding
    the app's other pages, Admin, Audiobooks, Photos, Media and Sign out. menu: [(name, href)]; here: the name of the page shown. extra: more HTML
    for the menu, like a button. No script: the menu is a plain <details>."""
    links = "".join(f'<a href="{href}"{" aria-current=page" if name == current else ""}>{name}</a>' for name, href in NAV)
    items = "".join(f'<a href="{h}"{" aria-current=page" if n == here else ""}>{n}</a>' for n, h in (*menu, *MORE))
    return (f'<header><h1>{html.escape(title)}</h1><nav>{links}</nav>'
            f'<details class="menu"><summary aria-label="Menu">{MENU_ICON}</summary><div>{items}{extra}'
            f'<form method="post" action="{logout}"><button>Sign out</button></form></div></details></header>')


def inline(text):
    """Already-escaped text: **bold** and `code`."""
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", text)


def markdown(text):
    """The few pieces of markdown the reports use. Everything is escaped first, so nothing in them becomes a tag."""
    out, para, kind = [], [], None

    def flush():
        nonlocal para, kind
        if para:
            out.append("<p>" + "<br>".join(para) + "</p>")
            para = []
        if kind:
            out.append(f"</{kind}>")
            kind = None

    for raw in text.splitlines():
        line = html.escape(raw.rstrip())
        heading = re.match(r"\s*(#{1,6})\s+(.*)", line)
        bullet = re.match(r"\s*[-*•]\s+(.*)", line)
        number = re.match(r"\s*\d+[.)]\s+(.*)", line)
        if not line.strip():
            flush()
        elif heading:
            flush()
            out.append(f"<h3>{inline(heading[2].rstrip(' #'))}</h3>")
        elif bullet or number:
            want = "ul" if bullet else "ol"
            if para or kind != want:
                flush()
                out.append(f"<{want}>")
                kind = want
            out.append(f"<li>{inline((bullet or number)[1])}</li>")
        else:
            if kind:
                flush()
            para.append(inline(line.strip()))
    flush()
    return "".join(out)


def take_dropped(store, folder):
    """Tasks the assistant was asked to add: one file each, written whole, then renamed to .txt. Returns how many."""
    try:
        names = sorted(n for n in os.listdir(folder) if re.fullmatch(r"[0-9a-f]{16}\.txt", n))
    except OSError:
        return 0
    added = 0
    for name in names[:50]:
        path = os.path.join(folder, name)
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                text = " ".join(f.read(1000).split())
            os.remove(path)
        except OSError:
            continue
        if text:
            store.add(text, source="chat")
            added += 1
    return added


def ask_admin(folder, what):
    """Leaves a request for the admin runner ("run"). Returns False if it's already asked."""
    try:
        fd = os.open(os.path.join(folder, what), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o640)
    except FileExistsError:
        return False
    os.fchmod(fd, 0o640)  # the runner reads it through the folder's group
    os.close(fd)
    return True


def read(path, limit):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(limit)
    except OSError:
        return None


def admin_body(folder, requests=""):
    """The admin pass's reports, newest first, each folded until opened. They are its own words."""
    try:
        names = sorted((n for n in os.listdir(folder) if re.fullmatch(r"\d{4}-\d{2}-\d{2}-\d{4}\.md", n)), reverse=True)
    except OSError:
        names = []
    running = os.path.exists(os.path.join(folder, ".running")) or os.path.exists(os.path.join(requests, "run"))
    out = ["<main>", nav("Admin", "Admin", here="Admin", extra="" if running else
                         '<form method="post" action="/tasks/admin/run"><button>Run now</button></form>'),
           '<p class="hint">Running now. Refresh in a couple of minutes.</p>' if running else ""]
    if not names:
        out.append('<p class="empty">No reports yet.</p>')
    for name in names[:30]:
        when = dt.datetime.strptime(name[:-3], "%Y-%m-%d-%H%M").strftime("%a %b %-d, %-I:%M %p")
        report = read(os.path.join(folder, name), 200000)
        applied = read(os.path.join(folder, name[:-3] + ".applied.md"), 50000)
        busy = os.path.exists(os.path.join(folder, name[:-3] + ".applying"))
        undone = read(os.path.join(folder, name[:-3] + ".undone.md"), 50000)
        undoing = (os.path.exists(os.path.join(folder, name[:-3] + ".undoing"))
                   or os.path.exists(os.path.join(requests, "undo-" + name[:-3])))
        can_undo = os.path.exists(os.path.join(folder, name[:-3] + ".undo.json")) and not undone and not undoing
        state = (" · undoing" if undoing else " · undone" if undone else " · making changes" if busy
                 else " · changes made" if applied else "")
        out.append(f'<details><summary>{html.escape(when)}<span class="note">{state}</span></summary>'
                   f'<div class="report">{markdown(report) if report is not None else "<p>(couldn&#x27;t open this report)</p>"}'
                   + (f"<h3>Changes made</h3>{markdown(applied)}" if applied else "")
                   + (f'<form method="post" action="/tasks/admin/undo"><input type="hidden" name="name" '
                      f'value="{html.escape(name[:-3])}"><button>Undo these changes</button></form>' if can_undo else "")
                   + (f"<h3>Undone</h3>{markdown(undone)}" if undone else "") + "</div></details>")
    out.append("</main>")
    return "".join(out)


def page_body(tasks, added=None, now=None):
    today = (now or dt.datetime.now()).date()
    note = ""
    if added:
        row = tasks.get(added)
        if row:
            due = when_text(row, today)
            note = f'Added "{html.escape(row["title"])}"' + (f", due {html.escape(due)}" if due else ", no date")
    out = ['<main>' + nav("Tasks", "Tasks") +
           '<form class="add" method="post" action="/tasks/add">'
           '<input type="text" name="text" placeholder="Add a task, like: 314 report fri 5pm" aria-label="Add a task" '
           'maxlength="1000" autocomplete="off" required autofocus><button>Add</button></form>'
           f'<p class="added" role="status">{note}</p>']
    groups = {}
    for row in tasks.open():
        groups.setdefault(group(row, today), []).append(row)
    if not groups:
        out.append('<p class="empty">Nothing to do.</p>')
    for name in ("Late", "Today", "Tomorrow", "This week", "Later", "Someday"):
        if name in groups:
            out.append(f"<h2>{name}</h2><ul>" + "".join(line(r, today) for r in groups[name]) + "</ul>")
    done = tasks.recent()
    if done:
        out.append("<h2>Done this week</h2><ul>" + "".join(line(r, today, True) for r in done) + "</ul>")
    out.append("</main>")
    return "".join(out)
