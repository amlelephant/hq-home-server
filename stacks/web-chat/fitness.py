"""Fitness: weight, measurements, meals and lifts, kept on hq. Plain numbers in, plain math out.

Nothing here talks to anything outside hq. The pages are built from the store, the store is one sqlite file in
/srv/hq/private/web, and the old spreadsheet comes in once through setup/fitness/import.py.
"""
import datetime as dt
import html
import json
import os
import re
import sqlite3
import threading
import time

import charts
from tasks import nav

SESSIONS = ("Push", "Pull", "Legs", "Run", "Rest")
# Program: legs Tue/Fri, Wed run, Sun rest, Mon/Thu/Sat alternate push and pull. "alt" = the other one from last time.
SCHEDULE = {0: "alt", 1: "Legs", 2: "Run", 3: "alt", 4: "Legs", 5: "alt", 6: "Rest"}
MACROS = (("kcal", "Calories", ""), ("protein", "Protein", "g"), ("carbs", "Carbs", "g"), ("fat", "Fat", "g"))
MEASURES = (("waist", "Waist at navel"), ("chest", "Chest"), ("arm", "Arm, flexed"), ("thigh", "Thigh"),
            ("shoulders", "Shoulders"))
LIMITS = {"weight": (60, 500), "kcal": (0, 20000), "protein": (0, 1000), "carbs": (0, 2000), "fat": (0, 1000),
          "measure": (3, 100), "lift": (0, 2000), "reps": (1, 100)}


class Bad(ValueError):
    """A form value that doesn't make sense. The message is shown to Aiden."""


def number(text, kind, what, needed=False):
    text = (text or "").strip().replace(",", "")
    if not text:
        if needed:
            raise Bad(f"{what} is missing.")
        return None
    try:
        value = float(text)
    except ValueError:
        raise Bad(f"{what} should be a number.") from None
    low, high = LIMITS[kind]
    if not low <= value <= high:
        raise Bad(f"{what} looks off ({text}).")
    return value


def day(text, today=None):
    today = today or dt.date.today()
    text = (text or "").strip()
    if not text:
        return today
    try:
        value = dt.date.fromisoformat(text)
    except ValueError:
        raise Bad("That date doesn't read.") from None
    if not today - dt.timedelta(days=800) <= value <= today + dt.timedelta(days=1):
        raise Bad("That date is too far off.")
    return value


def food_key(text):
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", text.lower()).split())


class Fitness:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        for sql in ("pragma secure_delete=on",
                    "create table if not exists days(date text primary key, weight real, session text not null default '', "
                    "notes text not null default '')",
                    "create table if not exists meals(id integer primary key, date text not null, what text not null, "
                    "kcal real, protein real, carbs real, fat real, source text not null default 'web', added real not null)",
                    "create table if not exists foods(key text primary key, what text not null, kcal real, protein real, "
                    "carbs real, fat real, used real not null)",
                    "create table if not exists measures(date text primary key, waist real, chest real, arm real, "
                    "thigh real, shoulders real, notes text not null default '')",
                    "create table if not exists sets(id integer primary key, date text not null, exercise text not null, "
                    "weight real not null, reps integer not null, added real not null)",
                    "create table if not exists program(id integer primary key, day text not null, exercise text not null, "
                    "scheme text not null default '', subs text not null default '')",
                    "create table if not exists bests(exercise text primary key, best text not null default '', "
                    "date text not null default '', target text not null default '')",
                    "create table if not exists weeks(week text primary key, notes text not null default '')",
                    "create table if not exists targets(key text primary key, value real not null)",
                    "create table if not exists imports(name text primary key, at real not null)"):
            self.db.execute(sql)

    def run(self, sql, *args):
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def empty(self):
        return not any(self.run(f"select 1 from {t} limit 1") for t in ("days", "meals", "measures", "sets"))

    # writing
    def weigh(self, date, weight):
        self.run("insert into days(date, weight) values(?, ?) on conflict(date) do update set weight=excluded.weight",
                 date.isoformat(), weight)

    def note_day(self, date, session, notes):
        self.run("insert into days(date, session, notes) values(?, ?, ?) on conflict(date) do update set "
                 "session=excluded.session, notes=excluded.notes", date.isoformat(), session, notes)

    def eat(self, date, what, kcal, protein, carbs, fat, source="web"):
        self.run("insert into meals(date, what, kcal, protein, carbs, fat, source, added) values(?,?,?,?,?,?,?,?)",
                 date.isoformat(), what, kcal, protein, carbs, fat, source, time.time())
        if source != "sheet" and food_key(what):
            self.run("insert into foods values(?,?,?,?,?,?,?) on conflict(key) do update set what=excluded.what, "
                     "kcal=excluded.kcal, protein=excluded.protein, carbs=excluded.carbs, fat=excluded.fat, used=excluded.used",
                     food_key(what), what, kcal, protein, carbs, fat, time.time())

    def food(self, what):
        rows = self.run("select * from foods where key=?", food_key(what))
        return rows[0] if rows else None

    def foods(self):
        return self.run("select what from foods order by used desc limit 200")

    def measure(self, date, values, notes):
        keys = [k for k, _ in MEASURES]
        self.run(f"insert or replace into measures(date, {', '.join(keys)}, notes) values(?, {', '.join('?' * len(keys))}, ?)",
                 date.isoformat(), *[values.get(k) for k in keys], notes)

    def lift(self, date, exercise, sets):
        for weight, reps in sets:
            self.run("insert into sets(date, exercise, weight, reps, added) values(?,?,?,?,?)",
                     date.isoformat(), exercise, weight, int(reps), time.time())

    def replace_sets(self, date, exercise, sets):
        """A photo of the logbook is the record for that exercise that day, so a re-sent page doesn't double up."""
        with self.lock:
            self.db.execute("begin")
            try:
                self.db.execute("delete from sets where date=? and exercise=?", (date.isoformat(), exercise))
                for weight, reps in sets:
                    self.db.execute("insert into sets(date, exercise, weight, reps, added) values(?,?,?,?,?)",
                                    (date.isoformat(), exercise, weight, int(reps), time.time()))
                self.db.execute("commit")
            except BaseException:
                self.db.execute("rollback")
                raise

    def remove(self, kind, number):
        self.run(f"delete from {'meals' if kind == 'meal' else 'sets'} where id=?", number)

    def set_targets(self, values):
        for key, value in values.items():
            if value is None:
                self.run("delete from targets where key=?", key)
            else:
                self.run("insert or replace into targets values(?, ?)", key, value)

    # reading
    def targets(self):
        return {r["key"]: r["value"] for r in self.run("select * from targets")}

    def days(self, since):
        return {r["date"]: r for r in self.run("select * from days where date>=? order by date", since.isoformat())}

    def meals(self, date):
        return self.run("select * from meals where date=? order by added", date.isoformat())

    def totals(self, since, until=None):
        """{date: {kcal, protein, carbs, fat}} for days with any meal."""
        until = until or dt.date.today()
        rows = self.run("select date, sum(kcal) kcal, sum(protein) protein, sum(carbs) carbs, sum(fat) fat from meals "
                        "where date between ? and ? group by date", since.isoformat(), until.isoformat())
        return {r["date"]: dict(r) for r in rows}

    def weights(self, since):
        return {r["date"]: r["weight"] for r in self.run("select date, weight from days where weight is not null and date>=?",
                                                         since.isoformat())}

    def measures(self):
        return self.run("select * from measures order by date desc")

    def sets_on(self, date):
        return self.run("select * from sets where date=? order by added", date.isoformat())

    def last_session(self, exercise):
        rows = self.run("select date from sets where exercise=? order by date desc limit 1", exercise)
        if not rows:
            return None, []
        return rows[0]["date"], self.run("select weight, reps from sets where exercise=? and date=? order by added",
                                         exercise, rows[0]["date"])

    def program(self):
        return self.run("select * from program order by id")

    def bests(self):
        return {r["exercise"]: r for r in self.run("select * from bests")}

    def week_notes(self):
        return {r["week"]: r["notes"] for r in self.run("select * from weeks")}

    def lift_days(self, since):
        rows = self.run("select distinct date from sets where date>=?", since.isoformat())
        lifted = {r["date"] for r in rows}
        lifted |= {d for d, r in self.days(since).items() if r["session"] in ("Push", "Pull", "Legs")}
        return lifted


# workout photos, read on hq by the reader (setup/fitness/hq-workout)

def take_photos(store, folder, today=None):
    """Imports what the reader wrote that isn't imported yet. Returns how many files were taken."""
    try:
        names = sorted(n for n in os.listdir(folder) if re.fullmatch(r"[0-9a-f]{16}\.json", n))
    except OSError:
        return 0
    done = {r["name"] for r in store.run("select name from imports")}
    taken = 0
    for name in names:
        if name in done:
            continue
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                got = json.loads(f.read(200000))
        except (OSError, ValueError):
            continue
        if isinstance(got, dict) and got.get("status") == "ok":
            for s in (got.get("sessions") or [])[:14]:
                try:
                    date = day(str(s.get("date")), today)
                    work = []
                    for e in (s.get("exercises") or [])[:30]:
                        sets = [(number(str(x.get("weight", 0)), "lift", "weight") or 0, number(str(x.get("reps")), "reps", "reps", True))
                                for x in (e.get("sets") or [])[:15]]
                        name_ = " ".join(str(e.get("name") or "").split())[:120]
                        if name_ and sets:
                            work.append((name_, sets))
                except (Bad, AttributeError, TypeError):
                    continue  # a malformed day is skipped whole
                for exercise, sets in work:
                    store.replace_sets(date, exercise, sets)
                session = str(s.get("session") or "")
                if session in SESSIONS:
                    store.run("insert into days(date, session) values(?, ?) on conflict(date) do update set "
                              "session=excluded.session where days.session=''", date.isoformat(), session)
        store.run("insert or replace into imports values(?, ?)", name, time.time())
        taken += 1
    store.run("delete from imports where at<?", time.time() - 90 * 86400)
    return taken


def take_body(store, folder, today=None):
    """Weight, measurements and meals the assistant was texted: one JSON file each. Checked against the same limits as the Log page;
    a measurement keeps the others already logged that day. Returns how many files."""
    try:
        names = sorted(n for n in os.listdir(folder) if re.fullmatch(r"[0-9a-f]{16}\.json", n))
    except OSError:
        return 0
    today, taken = today or dt.date.today(), 0
    for name in names[:50]:
        path = os.path.join(folder, name)
        try:
            with open(path, encoding="utf-8") as f:
                got = json.loads(f.read(2000))
            os.remove(path)
            date = dt.date.fromisoformat(got["date"])
        except (OSError, ValueError, KeyError, TypeError):
            try:
                os.remove(path)
            except OSError:
                pass
            continue
        if date > today or (today - date).days > 60:
            continue
        ok = lambda v, kind: isinstance(v, (int, float)) and not isinstance(v, bool) and LIMITS[kind][0] <= v <= LIMITS[kind][1]
        if ok(got.get("weight"), "weight"):
            store.weigh(date, float(got["weight"]))
        gone = got.get("remove_meal")
        if isinstance(gone, int) and not isinstance(gone, bool):
            # only a meal on that same date, so a stale id can't take something else
            if store.run("select 1 from meals where id=? and date=?", gone, date.isoformat()):
                store.remove("meal", gone)
        meal = got.get("meal")
        if isinstance(meal, dict) and isinstance(meal.get("what"), str) and meal["what"].strip():
            values = [float(meal[k]) if ok(meal.get(k), k) else None for k in ("kcal", "protein", "carbs", "fat")]
            if values[0] is not None:  # a meal she logged needs at least its calories
                store.eat(date, " ".join(meal["what"].split())[:200], *values, source="chat")
        parts = {k: float(got[k]) for k, _ in MEASURES if ok(got.get(k), "measure")}
        if parts:
            old = store.run("select * from measures where date=?", date.isoformat())
            values = {k: old[0][k] for k, _ in MEASURES} if old else {}
            store.measure(date, {**values, **parts}, old[0]["notes"] if old else "")
        taken += 1
    return taken


def week_summary(store, today):
    """The last 7 days next to the 7 before, for her Sunday look back. Averages only, rounded."""
    def avg(values):
        values = [v for v in values if v]
        return round(sum(values) / len(values), 1) if values else None
    this, last = today - dt.timedelta(days=6), today - dt.timedelta(days=13)
    weights = store.weights(last)
    food = store.totals(this, today)
    return {"weight_avg": avg(w for d, w in weights.items() if d >= this.isoformat()),
            "weight_avg_before": avg(w for d, w in weights.items() if d < this.isoformat()),
            "weigh_ins": sum(1 for d in weights if d >= this.isoformat()),
            "lift_days": len([d for d in store.lift_days(this)]),
            "protein_avg": round(avg(t["protein"] for t in food.values()) or 0) or None,
            "kcal_avg": round(avg(t["kcal"] for t in food.values()) or 0) or None,
            "days_logged": len(food)}


def export_today(store, path, today=None):
    """Today's food for the assistant to read (private folder, her group can read): totals, targets, what was logged, and the
    7-day calorie average. Rewritten only when it changes."""
    today = today or dt.date.today()
    eaten = store.totals(today, today).get(today.isoformat(), {})
    week = [t["kcal"] or 0 for d, t in store.totals(today - dt.timedelta(days=6), today - dt.timedelta(days=1)).items()]
    data = json.dumps({"date": today.isoformat(),
                       "eaten": {k: round(eaten.get(k) or 0) for k in ("kcal", "protein", "carbs", "fat")},
                       "targets": {k: round(v) for k, v in store.targets().items() if k in ("kcal", "protein", "carbs", "fat")},
                       "meals": [{"what": m["what"][:80], "kcal": round(m["kcal"] or 0)} for m in store.meals(today)][-12:],
                       # today's and yesterday's with their ids, so she can take one off when he asks
                       "recent": [{"id": m["id"], "date": d.isoformat(), "what": m["what"][:200], "kcal": round(m["kcal"] or 0),
                                   **{k: round(m[k] or 0) for k in ("protein", "carbs", "fat")}, "added": m["added"]}
                                  for d in (today - dt.timedelta(days=1), today) for m in store.meals(d)][-30:],
                       "week_kcal": round(sum(week) / len(week)) if week else None,
                       "week": week_summary(store, today)}, indent=1)
    try:
        with open(path, encoding="utf-8") as f:
            if f.read() == data:
                return
    except OSError:
        pass
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(data)
    os.chmod(tmp, 0o640)
    os.replace(tmp, path)


def export_program(store, path):
    """The program's exercise names, so the reader can match what's written in the logbook."""
    data = json.dumps([{"day": r["day"], "exercise": r["exercise"], "subs": r["subs"]} for r in store.program()], indent=1)
    try:
        with open(path, encoding="utf-8") as f:
            if f.read() == data:
                return
    except OSError:
        pass
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(data)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


# math

def average(weights, date, span=7):
    got = [weights[d] for d in ((date - dt.timedelta(days=i)).isoformat() for i in range(span)) if d in weights]
    return sum(got) / len(got) if got else None


def monday(date):
    return date - dt.timedelta(days=date.weekday())


def weekly(store, today, count=12):
    """One row per week, newest first, like the old Weekly sheet."""
    first = monday(today) - dt.timedelta(weeks=count)
    weights, totals, days = store.weights(first), store.totals(first, today), store.days(first)
    lifted, notes, targets = store.lift_days(first), store.week_notes(), store.targets()
    waists = [(r["date"], r["waist"]) for r in store.measures() if r["waist"]]
    rows, previous = [], None
    for i in range(count, -1, -1):
        start = monday(today) - dt.timedelta(weeks=i)
        dates = [(start + dt.timedelta(days=n)).isoformat() for n in range(7)]
        got = [weights[d] for d in dates if d in weights]
        eaten = [totals[d] for d in dates if d in totals]
        avg = sum(got) / len(got) if got else None
        protein_goal = targets.get("protein")
        row = {"week": start, "weight": avg, "change": avg - previous if avg is not None and previous is not None else None,
               "kcal": sum(t["kcal"] or 0 for t in eaten) / len(eaten) if eaten else None,
               "protein": sum(t["protein"] or 0 for t in eaten) / len(eaten) if eaten else None,
               "protein_days": sum(1 for t in eaten if protein_goal and (t["protein"] or 0) >= protein_goal) if eaten else None,
               "lift_days": sum(1 for d in dates if d in lifted),
               "waist": next((w for d, w in waists if dates[0] <= d <= dates[-1]), None),
               "notes": notes.get(dates[0], "")}
        if avg is not None:
            previous = avg
        if got or eaten or row["lift_days"] or row["notes"]:
            rows.append(row)
    return rows[::-1]


def today_session(store, today):
    plan = SCHEDULE[today.weekday()]
    if plan != "alt":
        return plan
    rows = store.run("select session from days where session in ('Push', 'Pull') and date<? order by date desc limit 1",
                     today.isoformat())
    return "Pull" if rows and rows[0]["session"] == "Push" else "Push"


def rep_range(scheme):
    found = re.search(r"(\d+)\s*[–-]\s*(\d+)", scheme or "")
    if found:
        return int(found[1]), int(found[2])
    found = re.search(r"×\s*(\d+)", scheme or "")
    return (int(found[1]), int(found[1])) if found else (None, None)


def next_target(scheme, sets):
    """Double progression: hit the top of the rep range on every set, then add 5 lb and start at the bottom."""
    low, high = rep_range(scheme)
    if not sets or not high:
        return ""
    top = max(s["weight"] for s in sets)
    working = [s for s in sets if s["weight"] == top]
    if all(s["reps"] >= high for s in working):
        return f"{top + 5:g} × {low}"
    return f"{top:g} × {high} all sets"


def best_set(sets):
    if not sets:
        return ""
    top = max(s["weight"] for s in sets)
    return f"{top:g} × {max(s['reps'] for s in sets if s['weight'] == top)}"


# pages

def fmt(value, places=0, sign=False):
    if value is None:
        return ""
    text = f"{value:{'+' if sign else ''},.{places}f}"
    return text.replace("-", "−")


MENU = (("Dashboard", "/fitness"), ("Today", "/fitness/today"), ("Log", "/fitness/log"), ("History", "/fitness/history"))


def top(current):
    return "<main>" + nav("Fitness" if current == "Dashboard" else current, "Fitness", "/fitness/logout", MENU, current)


def home_body(store, now=None):
    today = (now or dt.datetime.now()).date()
    targets, eaten = store.targets(), store.totals(today, today).get(today.isoformat(), {})
    out = [top("Today"), f'<h2>{today:%A, %B} {today.day}</h2><table class="stats">']
    for key, name, unit in MACROS:
        have, want = eaten.get(key) or 0, targets.get(key)
        left = f'<td class="note">{fmt(want - have)}{unit} left</td>' if want and want > have else (
            f'<td class="note good">done</td>' if want else "<td></td>")
        out.append(f"<tr><th>{name}</th><td>{fmt(have)}{unit}</td>"
                   f"<td class='note'>{f'of {fmt(want)}{unit}' if want else ''}</td>{left}</tr>")
    out.append("</table>")
    weights = store.weights(today - dt.timedelta(days=21))
    now_avg, before = average(weights, today), average(weights, today - dt.timedelta(days=7))
    out.append("<h2>Weight</h2>")
    if weights:
        latest = max(weights)
        change = now_avg - before if now_avg is not None and before is not None else None
        out.append(f'<p>{fmt(weights[latest], 1)} lb <span class="note">{"today" if latest == today.isoformat() else latest}'
                   f'</span></p><p class="note">7-day average {fmt(now_avg, 1)} lb'
                   + (f", {fmt(change, 1, True)} lb vs last week" if change is not None else "") + "</p>")
    else:
        out.append('<p class="empty">No weigh-ins yet. <a href="/fitness/log">Log one</a></p>')
    session = today_session(store, today)
    out.append(f"<h2>{session}</h2>")
    lifts = [r for r in store.program() if r["day"] == session]
    if lifts:
        bests = store.bests()
        out.append('<table class="stats">')
        for r in lifts:
            _, sets = store.last_session(r["exercise"])
            target = next_target(r["scheme"], sets) or (bests[r["exercise"]]["target"] if r["exercise"] in bests else "")
            out.append(f"<tr><th>{html.escape(r['exercise'])}</th><td class='note'>{html.escape(r['scheme'])}</td>"
                       f"<td>{html.escape(target)}</td></tr>")
        out.append('</table><p class="note"><a href="/fitness/log#lift">Log a lift</a></p>')
    elif session == "Rest":
        out.append('<p class="note">Rest day.</p>')
    meals = store.meals(today)
    if meals:
        out.append("<h2>Eaten today</h2><ul>" + "".join(
            f"<li><span class='what'>{html.escape(m['what'])}</span><span class='when'>{fmt(m['kcal'])} kcal · "
            f"{fmt(m['protein'])}g</span></li>" for m in meals) + "</ul>")
    out.append("</main>")
    return "".join(out)


def table(head, rows):
    return ('<div class="scroll"><table><thead><tr>' + "".join(f"<th>{h}</th>" for h in head) + "</tr></thead><tbody>"
            + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows) + "</tbody></table></div>")


def one_rep(weight, reps):
    """Estimated one-rep max (Epley), so sessions with different reps compare."""
    return weight * (1 + reps / 30) if reps > 1 else weight


def lift_line(store, exercise, since):
    best = {}
    for r in store.run("select date, weight, reps from sets where exercise=? and date>=? and weight>0", exercise, since.isoformat()):
        best[r["date"]] = max(best.get(r["date"], 0), one_rep(r["weight"], r["reps"]))
    return [(dt.date.fromisoformat(d), v) for d, v in sorted(best.items())]


def figure(title, note, chart):
    return f'<h2>{title}</h2><p class="note">{note}</p>{chart}' if chart else ""


def measure_tabs(store, today):
    """One chart with a tab per measurement. Plain radio buttons and CSS, so the page still runs no scripts."""
    rows = store.measures()[::-1]
    found = [(k, name, [(dt.date.fromisoformat(r["date"]), r[k]) for r in rows if r[k]]) for k, name in MEASURES]
    found = [f for f in found if f[2]]
    if not found:
        return ""
    radios, labels, panels = [], [], []
    for i, (k, name, points) in enumerate(found):
        radios.append(f'<input type="radio" name="measure" id="m-{k}" class="tab"{" checked" if i == 0 else ""}>')
        labels.append(f'<label for="m-{k}">{html.escape(name.split(",")[0].replace(" at navel", ""))}</label>')
        since = f"Since {charts.short(points[0][0])}: {fmt(points[-1][1] - points[0][1], 1, True)} in." if len(points) > 1 else "Only one so far."
        panels.append(f'<div class="panel p-{k}"><p class="note">{html.escape(name)}, inches. {since}</p>'
                      f'{charts.line(points, min(points[0][0], today - dt.timedelta(days=1)), today, (), " in", 1, name)}</div>')
    return ('<h2>Measurements</h2><div class="measures">' + "".join(radios) +
            '<div class="tablist">' + "".join(labels) + "</div>" + "".join(panels) + "</div>")


def dashboard_body(store, now=None):
    today = (now or dt.datetime.now()).date()
    targets = store.targets()
    out = [top("Dashboard")]
    week = [today - dt.timedelta(days=i) for i in range(7)]
    weights = store.weights(today - dt.timedelta(days=97))
    totals = store.totals(today - dt.timedelta(days=27), today)
    now_avg, before = average(weights, today), average(weights, today - dt.timedelta(days=7))
    eaten = [totals[d.isoformat()] for d in week if d.isoformat() in totals]
    kcal = sum(t["kcal"] or 0 for t in eaten) / len(eaten) if eaten else None
    protein = sum(t["protein"] or 0 for t in eaten) / len(eaten) if eaten else None
    lifted = store.lift_days(monday(today))
    stat = lambda big, small, name: f'<div><p class="big">{big}</p><p class="note">{name}{small}</p></div>'
    out.append('<div class="hero">'
               + stat(f"{fmt(now_avg, 1)} lb" if now_avg is not None else "–",
                      f" · {fmt(now_avg - before, 1, True)} vs last week" if now_avg is not None and before is not None else "", "Weight, 7-day avg")
               + stat(fmt(kcal) if kcal is not None else "–", f" · goal {fmt(targets['kcal'])}" if "kcal" in targets else "", "Calories, 7-day avg")
               + stat(f"{fmt(protein)}g" if protein is not None else "–", f" · goal {fmt(targets['protein'])}g" if "protein" in targets else "", "Protein, 7-day avg")
               + stat(str(len(lifted)), "", "Lift days this week") + "</div>")
    out.append(measure_tabs(store, today))  # one of the main things he tracks, so right under the numbers

    start = today - dt.timedelta(days=90)
    raw = [(dt.date.fromisoformat(d), w) for d, w in sorted(weights.items()) if d >= start.isoformat()]
    smooth = [(d, average(weights, d)) for d, _ in raw]
    out.append(figure("Weight", "Last 90 days, lb. The line is the 7-day average; dots are weigh-ins.",
                      charts.line(smooth, start, today, raw, " lb", 1, "Weight, last 90 days")))
    if not raw:
        out.append('<h2>Weight</h2><p class="empty">No weigh-ins yet. <a href="/fitness/log">Log one</a></p>')
    month = charts.days_between(today - dt.timedelta(days=27), today)
    for key, name, unit in MACROS[:2]:
        items = [(d, (totals.get(d.isoformat()) or {}).get(key)) for d in month]
        if any(v for _, v in items):
            out.append(figure(name, f"Last 4 weeks{', ' + unit if unit else ''}. The dashed line is your goal.",
                              charts.bars(items, unit, 0, f"{name}, last 4 weeks", targets.get(key))))
    weeks = [monday(today) - dt.timedelta(weeks=i) for i in range(11, -1, -1)]
    days_lifted = store.lift_days(weeks[0])
    counts = [(w, sum(1 for n in range(7) if (w + dt.timedelta(days=n)).isoformat() in days_lifted)) for w in weeks]
    if any(c for _, c in counts):
        out.append(figure("Training", "Lift days per week, last 12 weeks. Hover a bar for its week.",
                          charts.bars(counts, " days", 0, "Lift days per week", None, every=4)))

    rows, bests = [], store.bests()
    for r in store.program():
        old = bests.get(r["exercise"])
        points = lift_line(store, r["exercise"], today - dt.timedelta(days=180))
        _, sets = store.last_session(r["exercise"])
        change = f"{fmt(points[-1][1] - points[0][1], 0, True)} lb" if len(points) > 1 else ""
        rows.append(f"<tr><th>{html.escape(r['exercise'])}</th>"
                    f"<td>{charts.spark(points, ' lb', 0, r['exercise']) or '<span class=note>not enough yet</span>'}</td>"
                    f"<td>{change}</td><td class='note'>{html.escape(best_set(sets) or (old['best'] if old else ''))}</td>"
                    f"<td>{html.escape(next_target(r['scheme'], sets) or (old['target'] if old else ''))}</td></tr>")
    out.append("<h2>Lifts</h2>")
    out.append('<p class="note">Estimated 1-rep max over the last 6 months, from your best set each day.</p>'
               '<div class="scroll"><table class="lifts"><thead><tr><th>Exercise</th><th>Trend</th><th>Change</th>'
               '<th>Last best</th><th>Next</th></tr></thead><tbody>' + "".join(rows) + "</tbody></table></div>"
               if rows else '<p class="empty">No program yet.</p>')
    out.append('<p class="note more"><a href="/fitness/history">Every day and week in numbers</a></p></main>')
    return "".join(out)


def history_body(store, now=None):
    today = (now or dt.datetime.now()).date()
    targets = store.targets()
    out = [top("History")]
    if targets:
        out.append('<p class="note">Targets: ' + " · ".join(
            f"{name} {fmt(targets[k])}{unit}" for k, name, unit in MACROS if k in targets) + "</p>")
    weeks = weekly(store, today)
    out.append("<h2>Weekly</h2>")
    out.append(table(("Week of", "Avg weight", "Change", "Avg kcal", "Avg protein", "Protein days", "Lift days", "Waist", "Notes"), [
        (f"{w['week']:%b} {w['week'].day}", fmt(w["weight"], 1), fmt(w["change"], 1, True), fmt(w["kcal"]), fmt(w["protein"]),
         "" if w["protein_days"] is None else w["protein_days"], w["lift_days"] or "", fmt(w["waist"], 1),
         f'<span class="note">{html.escape(w["notes"])}</span>') for w in weeks]) if weeks else '<p class="empty">Nothing yet.</p>')
    since = today - dt.timedelta(days=120)
    days, totals, weights = store.days(since), store.totals(since, today), store.weights(since - dt.timedelta(days=7))
    dates = sorted(set(days) | set(totals), reverse=True)
    rows = []
    for d in dates:
        date, eaten, info = dt.date.fromisoformat(d), totals.get(d, {}), days.get(d)
        left = lambda k: fmt(targets[k] - (eaten.get(k) or 0)) if eaten and k in targets else ""
        rows.append((f"{date:%a %b} {date.day}", fmt(weights.get(d), 1), fmt(average(weights, date), 1),
                     fmt(eaten.get("kcal")), fmt(eaten.get("protein")), fmt(eaten.get("carbs")), fmt(eaten.get("fat")),
                     left("kcal"), left("protein"), html.escape(info["session"]) if info else "",
                     f'<span class="note">{html.escape(info["notes"])}</span>' if info else ""))
    head = ("Date", "Weight", "7-day avg", "kcal", "Protein", "Carbs", "Fat", "kcal left", "Protein left", "Session", "Notes")
    out.append("<h2>Daily</h2>")
    out.append(table(head, rows[:14]) if rows else '<p class="empty">Nothing yet.</p>')
    if len(rows) > 14:
        out.append(f"<details><summary>Earlier days</summary>{table(head, rows[14:])}</details>")
    out.append("<h2>Measurements</h2>")
    measures = store.measures()
    out.append(table(("Date", *(n for _, n in MEASURES), "Notes"), [
        (r["date"], *(fmt(r[k], 2).rstrip("0").rstrip(".") for k, _ in MEASURES), f'<span class="note">{html.escape(r["notes"])}</span>')
        for r in measures]) if measures else '<p class="empty">Nothing yet.</p>')
    out.append('<p class="note">Inches.</p><h2>Lifts</h2>')
    bests, rows = store.bests(), []
    for r in store.program():
        when, sets = store.last_session(r["exercise"])
        old = bests.get(r["exercise"])
        rows.append((html.escape(r["day"]), html.escape(r["exercise"]), html.escape(r["scheme"]),
                     html.escape(best_set(sets) or (old["best"] if old else "")),
                     html.escape(when or (old["date"] if old else "")),
                     html.escape(next_target(r["scheme"], sets) or (old["target"] if old else ""))))
    named = {r["exercise"] for r in store.program()}
    others = store.run("select distinct exercise from sets where date>=? order by exercise",
                       (today - dt.timedelta(days=60)).isoformat())
    for r in others:
        if r["exercise"] not in named:
            when, sets = store.last_session(r["exercise"])
            rows.append(("", html.escape(r["exercise"]), '<span class="note">not in the program</span>',
                         html.escape(best_set(sets)), html.escape(when or ""), ""))
    out.append(table(("Day", "Exercise", "Sets × reps", "Last best", "Date", "Next target"), rows) if rows else
               '<p class="empty">No program yet.</p>')
    out.append("</main>")
    return "".join(out)


def field(name, label, kind="number", value="", extra=""):
    step = ' step="any" inputmode="decimal"' if kind == "number" else ""
    return (f'<label>{label}<input type="{kind}" name="{name}" value="{html.escape(str(value), quote=True)}"'
            f'{step} autocomplete="off" {extra}></label>')


def log_body(store, saved="", problem="", now=None):
    today = (now or dt.datetime.now()).date()
    iso = today.isoformat()
    date = lambda: field("date", "Date", "date", iso, f'max="{(today + dt.timedelta(days=1)).isoformat()}"')
    targets = store.targets()
    exercises = sorted({r["exercise"] for r in store.program()})
    status = (f'<p class="added bad" role="status">{html.escape(problem)}</p>' if problem else
              f'<p class="added" role="status">{html.escape(saved)}</p>')
    out = [top("Log"), status,
           '<datalist id="foods">' + "".join(f'<option value="{html.escape(r["what"], quote=True)}">' for r in store.foods()) + "</datalist>"
           '<datalist id="exercises">' + "".join(f'<option value="{html.escape(e, quote=True)}">' for e in exercises) + "</datalist>"
           '<datalist id="sessions">' + "".join(f'<option value="{s}">' for s in SESSIONS) + "</datalist>",
           '<h2 id="meal">Meal</h2><form method="post" action="/fitness/meal">',
           field("what", "What", "text", "", 'list="foods" maxlength="300" required'),
           '<div class="grid">' + "".join(field(k, f"{n}{f' ({u})' if u else ''}") for k, n, u in MACROS) + "</div>",
           '<p class="hint">Leave the numbers blank for something you have logged before.</p>',
           f'<div class="grid">{date()}</div><button>Add meal</button></form>',
           '<h2 id="weight">Weight</h2><form method="post" action="/fitness/weight"><div class="grid">',
           field("weight", "Morning weight (lb)", extra="required"), date(), '</div><button>Save weight</button></form>',
           '<h2 id="lift">Lift</h2><form method="post" action="/fitness/lift">',
           field("exercise", "Exercise", "text", "", 'list="exercises" maxlength="120" required'),
           '<div class="grid sets">' + "".join(field(f"w{i}", f"Set {i} lb") + field(f"r{i}", "reps") for i in range(1, 6)) + "</div>",
           f'<div class="grid">{date()}</div><button>Save sets</button></form>',
           '<h2 id="day">Day</h2><form method="post" action="/fitness/day"><div class="grid">',
           field("session", "Session", "text", "", 'list="sessions" maxlength="40"'), date(), "</div>",
           field("notes", "Notes", "text", "", 'maxlength="1000"'), '<button>Save day</button></form>',
           '<h2 id="measure">Measurements</h2><form method="post" action="/fitness/measure"><div class="grid">',
           "".join(field(k, f"{n} (in)") for k, n in MEASURES), date(), "</div>",
           field("notes", "Notes", "text", "", 'maxlength="1000"'), '<button>Save measurements</button></form>',
           '<h2 id="targets">Targets</h2><form method="post" action="/fitness/targets"><div class="grid">',
           "".join(field(k, f"{n}{f' ({u})' if u else ''}", value=fmt(targets.get(k)).replace(",", "")) for k, n, u in MACROS),
           '</div><button>Save targets</button></form>']
    meals, sets = store.meals(today), store.sets_on(today)
    if meals or sets:
        out.append("<h2>Logged today</h2><ul>")
        for m in meals:
            out.append(f"<li><span class='what'>{html.escape(m['what'])}</span><span class='when'>{fmt(m['kcal'])} kcal · "
                       f"{fmt(m['protein'])}g</span>{remove('meal', m['id'])}</li>")
        for s in sets:
            out.append(f"<li><span class='what'>{html.escape(s['exercise'])}</span><span class='when'>{s['weight']:g} × "
                       f"{s['reps']}</span>{remove('set', s['id'])}</li>")
        out.append("</ul>")
    out.append("</main>")
    return "".join(out)


def remove(kind, number):
    return (f'<form method="post" action="/fitness/remove"><input type="hidden" name="kind" value="{kind}">'
            f'<input type="hidden" name="id" value="{number}"><button class="remove">Remove</button></form>')


def handle(store, path, form, today=None):
    """A logging form. Returns the line to show after saving. Raises Bad with what to fix."""
    date = day(form.get("date"), today)
    if path == "/weight":
        store.weigh(date, number(form.get("weight"), "weight", "Weight", True))
        return "Weight saved."
    if path == "/meal":
        what = " ".join((form.get("what") or "").split())[:300]
        if not what:
            raise Bad("What did you eat?")
        values = [number(form.get(k), k, n) for k, n, _ in MACROS]
        if all(v is None for v in values):
            known = store.food(what)
            if not known:
                raise Bad("That one is new. Enter its calories and protein (lookup is coming).")
            values = [known[k] for k, _, _ in MACROS]
        elif values[0] is None:
            raise Bad("Calories are missing.")
        store.eat(date, what, *values)
        return f"Added {what}: {fmt(values[0])} kcal."
    if path == "/lift":
        exercise = " ".join((form.get("exercise") or "").split())[:120]
        if not exercise:
            raise Bad("Which exercise?")
        sets = []
        for i in range(1, 6):
            weight = number(form.get(f"w{i}"), "lift", f"Set {i} weight")
            reps = number(form.get(f"r{i}"), "reps", f"Set {i} reps")
            if (weight is None) != (reps is None):
                raise Bad(f"Set {i} needs both weight and reps.")
            if weight is not None:
                sets.append((weight, reps))
        if not sets:
            raise Bad("Enter at least one set.")
        store.lift(date, exercise, sets)
        return f"Saved {len(sets)} set{'s' if len(sets) > 1 else ''} of {exercise}."
    if path == "/day":
        session = (form.get("session") or "").strip()[:40]
        store.note_day(date, session, (form.get("notes") or "").strip()[:1000])
        return "Day saved."
    if path == "/measure":
        values = {k: number(form.get(k), "measure", n) for k, n in MEASURES}
        if all(v is None for v in values.values()):
            raise Bad("Enter at least one measurement.")
        store.measure(date, values, (form.get("notes") or "").strip()[:1000])
        return "Measurements saved."
    if path == "/targets":
        store.set_targets({k: number(form.get(k), k, n) for k, n, _ in MACROS})
        return "Targets saved."
    raise KeyError(path)


SAVED = {"weight": "Weight saved.", "meal": "Meal added.", "lift": "Sets saved.", "day": "Day saved.",
         "measure": "Measurements saved.", "targets": "Targets saved."}

CSS = """main{max-width:52rem;margin:auto;padding:2.5rem 1.5rem 4rem}
h2{margin:2.25rem 0 .5rem;font-size:.875rem;font-weight:600}
p{margin:.25rem 0}
.note,.hint{font-size:.8rem;color:#777}
.good{color:#4f7d5a}
.empty{color:#777}
.added{min-height:1.25rem;font-size:.875rem}
.scroll{overflow-x:auto}
table{border-collapse:collapse;font-size:.875rem;font-variant-numeric:tabular-nums}
th,td{padding:.4rem 1.25rem .4rem 0;text-align:left;vertical-align:baseline;border-bottom:1px solid #eee;white-space:nowrap}
thead th{font-weight:600;font-size:.8rem}
tbody th{font-weight:400}
td:last-child{white-space:normal;min-width:12rem}
.stats td:last-child{min-width:0}
details{margin-top:1rem}summary{cursor:pointer;font-size:.875rem}
form{margin:0 0 .5rem}
label{display:block;font-size:.8rem;color:#555;margin:.75rem 0 0}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(9rem,1fr));gap:0 1.25rem}
.sets{grid-template-columns:repeat(2,minmax(6rem,9rem))}
form>button{margin-top:1rem}
ul{list-style:none;margin:0;padding:0}
li{display:flex;gap:.9rem;align-items:baseline;padding:.4rem 0}
li form{display:contents}
.what{flex:1;overflow-wrap:anywhere}
.when{flex:none;font-size:.875rem;font-variant-numeric:tabular-nums}
.remove{flex:none;font-size:.75rem;opacity:.5}
.hero{display:grid;grid-template-columns:repeat(auto-fit,minmax(10rem,1fr));gap:1.5rem 2rem;margin:0 0 1rem}
.big{font-size:1.75rem;font-weight:600;letter-spacing:-.02em;font-variant-numeric:tabular-nums;margin:0}
.measures .tab{position:absolute;opacity:0;pointer-events:none}
.tablist{display:flex;flex-wrap:wrap;gap:1.25rem;font-size:.875rem;margin:0 0 .5rem}
.tablist label{cursor:pointer;color:#777;text-underline-offset:.25em}.tablist label:hover{color:#111}
.panel{display:none}
.tab#m-waist:checked~.p-waist{display:block}.tab#m-waist:checked~.tablist [for=m-waist]{color:#111;text-decoration:underline}.tab#m-waist:focus-visible~.tablist [for=m-waist]{outline:2px solid #111;outline-offset:3px}
.tab#m-chest:checked~.p-chest{display:block}.tab#m-chest:checked~.tablist [for=m-chest]{color:#111;text-decoration:underline}.tab#m-chest:focus-visible~.tablist [for=m-chest]{outline:2px solid #111;outline-offset:3px}
.tab#m-arm:checked~.p-arm{display:block}.tab#m-arm:checked~.tablist [for=m-arm]{color:#111;text-decoration:underline}.tab#m-arm:focus-visible~.tablist [for=m-arm]{outline:2px solid #111;outline-offset:3px}
.tab#m-thigh:checked~.p-thigh{display:block}.tab#m-thigh:checked~.tablist [for=m-thigh]{color:#111;text-decoration:underline}.tab#m-thigh:focus-visible~.tablist [for=m-thigh]{outline:2px solid #111;outline-offset:3px}
.tab#m-shoulders:checked~.p-shoulders{display:block}.tab#m-shoulders:checked~.tablist [for=m-shoulders]{color:#111;text-decoration:underline}.tab#m-shoulders:focus-visible~.tablist [for=m-shoulders]{outline:2px solid #111;outline-offset:3px}
.chart{display:block;width:100%;height:auto;margin:.75rem 0 0;font-size:11px;font-variant-numeric:tabular-nums}
.spark{display:block;width:160px;height:36px}
.lifts td,.lifts th{vertical-align:middle}
.more{margin-top:2.5rem}"""
