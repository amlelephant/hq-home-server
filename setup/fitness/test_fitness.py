"""Fitness store, math, forms, pages and the spreadsheet import, all on made-up numbers.

  python3 -I -B test_fitness.py
"""
import datetime as dt
import os
import json
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parent.parent / "stacks" / "web-chat"
sys.path.insert(0, str(APP))
import fitness  # noqa: E402

EVIL = "<script>x</script>"
failed = []


def check(what, ok):
    if not ok:
        failed.append(what)
        print("FAIL", what)


def col(n):
    return "ABCDEFGHIJKLMNOP"[n]


def workbook(path, books):
    """A real .xlsx with shared strings and number cells. books: {sheet: [[cell, ...], ...]}"""
    strings, sheets = [], []
    for name, rows in books.items():
        xml = []
        for r, row in enumerate(rows, 1):
            cells = []
            for c, value in enumerate(row):
                ref = f"{col(c)}{r}"
                if value is None:
                    continue
                if isinstance(value, str):
                    strings.append(value)
                    cells.append(f'<c r="{ref}" t="s"><v>{len(strings) - 1}</v></c>')
                else:
                    cells.append(f'<c r="{ref}"><v>{value}</v></c>')
            xml.append(f'<row r="{r}">{"".join(cells)}</row>')
        sheets.append((name, "".join(xml)))
    esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/workbook.xml", '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                   + "".join(f'<sheet name="{n}" sheetId="{i}" r:id="rId{i}"/>' for i, (n, _) in enumerate(sheets, 1))
                   + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   + "".join(f'<Relationship Id="rId{i}" Target="worksheets/sheet{i}.xml"/>' for i in range(1, len(sheets) + 1))
                   + "</Relationships>")
        z.writestr("xl/sharedStrings.xml", '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                   + "".join(f"<si><t>{esc(s)}</t></si>" for s in strings) + "</sst>")
        for i, (_, xml) in enumerate(sheets, 1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                       f"<sheetData>{xml}</sheetData></worksheet>")


def serial(date):
    return (date - dt.date(1899, 12, 30)).days


TODAY = dt.date(2026, 11, 22)  # a Sunday
MADE_UP = {
    "Dashboard": [[None, "Fitness Dashboard"], [None, "TARGETS (hub-controlled)", None, None, "TODAY"],
                  [None, "Calories / day", 3000, None, "Date"], [None, "Protein / day (g)", 180],
                  [None, "Carbs / day (g)", 350], [None, "Fat / day (g)", 90]],
    "Daily": [["Date", "Weight AM (lb)", "7-day avg", "kcal", "Protein (g)", "Carbs (g)", "Fat (g)", "kcal left",
               "Protein left", "Session", "Notes"]]
             + [[serial(TODAY - dt.timedelta(days=i)), 150 + i * 0.1, 150, 2800, 170, 300, 80, 200, 10,
                 "Push" if i == 2 else None, "made up note" if i == 2 else None] for i in range(1, 15)],
    "Weekly": [["Week of (Mon)", "Avg weight", "Δ vs prior wk", "Avg kcal", "Avg protein", "Protein days hit", "Lift days",
                "Waist", "Notes / changes"], [serial(dt.date(2026, 11, 9)), 150, None, None, None, None, None, None, "made up week"]],
    "Measurements": [["Date", "Waist @ navel (in)", "Chest (in)", "Arm flexed (in)", "Thigh (in)", "Shoulders (in)", "Notes"],
                     ["2026-11-01", 30, 38, 13, 21, 44, "made up"], ["2026-11-08", "illegible", None, None, None, None, "x"]],
    "Lifts": [["Day", "Exercise", "Sets × reps", "Variant used", "Best working set (lb × reps)", "Date", "Next target"],
              ["Push", "Incline DB press", "3 × 8–12", "machine", "40 x 10", "2026-11-16", "40 x 12 all sets"]],
    "Program": [["Program v1 — made up"], ["Lift at night"], ["Day", "Exercise", "Sets × reps", "Substitutes (in order)"],
                ["Push", "Incline DB press", "3 × 8–12", "machine"], ["Push", "Machine chest press", "3 × 8–12", ""],
                ["Pull", "Lat pulldown", "3 × 10–12", ""], ["Legs", "Squat", "3 × 6–8", ""]],
}

with tempfile.TemporaryDirectory() as folder:
    sheet, db = os.path.join(folder, "made-up.xlsx"), os.path.join(folder, "fitness.db")
    workbook(sheet, MADE_UP)
    r = subprocess.run([sys.executable, "-I", "-B", str(HERE / "import.py"), "--sheet", sheet, "--db", db, "--app", str(APP)],
                       capture_output=True, text=True)
    check("import runs", r.returncode == 0)
    check("import prints counts only", "imported:" in r.stdout and "made up" not in r.stdout + r.stderr
          and "150" not in r.stdout and "3000" not in r.stdout)
    print(r.stdout.strip() or r.stderr[-500:])
    again = subprocess.run([sys.executable, "-I", "-B", str(HERE / "import.py"), "--sheet", sheet, "--db", db, "--app", str(APP)],
                           capture_output=True, text=True)
    check("import refuses twice", again.returncode != 0 and "already" in again.stderr)

    store = fitness.Fitness(db)
    check("targets read", store.targets() == {"kcal": 3000, "protein": 180, "carbs": 350, "fat": 90})
    check("weigh-ins read", len(store.weights(TODAY - dt.timedelta(days=30))) == 14)
    check("excel dates read", (TODAY - dt.timedelta(days=1)).isoformat() in store.weights(TODAY - dt.timedelta(days=30)))
    check("day totals read", store.totals(TODAY - dt.timedelta(days=1), TODAY)[(TODAY - dt.timedelta(days=1)).isoformat()]["kcal"] == 2800)
    check("sessions read", store.days(TODAY - dt.timedelta(days=3))[(TODAY - dt.timedelta(days=2)).isoformat()]["session"] == "Push")
    check("measurements read, junk skipped", len(store.measures()) == 1 and store.measures()[0]["waist"] == 30)
    check("program read", [r["exercise"] for r in store.program()] == ["Incline DB press", "Machine chest press", "Lat pulldown", "Squat"])
    check("bests read", store.bests()["Incline DB press"]["target"] == "40 x 12 all sets")
    check("week notes read", store.week_notes() == {"2026-11-09": "made up week"})
    check("spreadsheet totals don't go in the food list", not store.foods())

    # math
    check("7-day average", abs(fitness.average({"2026-11-20": 150, "2026-11-21": 152}, TODAY) - 151) < 1e-9)
    check("average ignores older days", fitness.average({"2026-11-01": 150}, TODAY) is None)
    rows = lambda *s: [{"weight": w, "reps": r} for w, r in s]
    check("progress: hit the top on every set, add 5", fitness.next_target("3 × 8–12", rows((40, 12), (40, 12), (40, 12))) == "45 × 8")
    check("progress: not yet, same weight", fitness.next_target("3 × 8–12", rows((40, 12), (40, 10), (40, 9))) == "40 × 12 all sets")
    check("progress: plain dash", fitness.rep_range("3 x 6-8") == (6, 8))
    check("best set", fitness.best_set(rows((40, 12), (45, 8), (45, 6))) == "45 × 8")
    check("sunday is rest", fitness.today_session(store, TODAY) == "Rest")
    check("monday follows push with pull", fitness.today_session(store, dt.date(2026, 11, 23)) == "Pull")
    check("tuesday is legs", fitness.today_session(store, dt.date(2026, 11, 24)) == "Legs")
    weeks = fitness.weekly(store, TODAY)
    check("weekly rows", weeks and weeks[0]["week"] == dt.date(2026, 11, 16) and weeks[0]["kcal"] == 2800)
    check("weekly protein days use the target", weeks[0]["protein_days"] == 0)
    check("weekly change", weeks[0]["change"] is not None and weeks[0]["change"] < 0)
    check("weekly lift days", weeks[0]["lift_days"] == 1)

    # forms
    def bad(path, form, word):
        try:
            fitness.handle(store, path, form, TODAY)
        except fitness.Bad as problem:
            return word.lower() in str(problem).lower()
        return False

    check("weight saved", fitness.handle(store, "/weight", {"weight": "151.2"}, TODAY) and store.weights(TODAY)[TODAY.isoformat()] == 151.2)
    check("weight must be a number", bad("/weight", {"weight": "heavy"}, "number"))
    check("weight must be sane", bad("/weight", {"weight": "15"}, "looks off"))
    check("weight is needed", bad("/weight", {"weight": ""}, "missing"))
    check("date in the future refused", bad("/weight", {"weight": "150", "date": "2027-06-01"}, "too far"))
    check("bad date refused", bad("/weight", {"weight": "150", "date": "tuesday"}, "doesn't read"))
    check("other date saved", fitness.handle(store, "/weight", {"weight": "150", "date": "2026-11-21"}, TODAY)
          and store.weights(TODAY - dt.timedelta(days=1))["2026-11-21"] == 150)
    check("new meal needs numbers", bad("/meal", {"what": "made up bowl"}, "new"))
    check("meal needs calories", bad("/meal", {"what": "made up bowl", "protein": "40"}, "calories"))
    fitness.handle(store, "/meal", {"what": "Made-up  bowl", "kcal": "700", "protein": "45", "carbs": "80", "fat": "20"}, TODAY)
    fitness.handle(store, "/meal", {"what": "made up bowl"}, TODAY)
    eaten = store.totals(TODAY, TODAY)[TODAY.isoformat()]
    check("known meal fills itself in", eaten["kcal"] == 1400 and eaten["protein"] == 90)
    check("food list remembers", [r["what"] for r in store.foods()] == ["made up bowl"])
    check("lift needs pairs", bad("/lift", {"exercise": "Squat", "w1": "100"}, "both"))
    check("lift needs a set", bad("/lift", {"exercise": "Squat"}, "at least"))
    fitness.handle(store, "/lift", {"exercise": "Lat pulldown", "w1": "100", "r1": "12", "w2": "100", "r2": "12", "w3": "100", "r3": "12"}, TODAY)
    check("lift saved", len(store.sets_on(TODAY)) == 3 and fitness.next_target("3 × 10–12", store.last_session("Lat pulldown")[1]) == "105 × 10")
    check("measure needs one", bad("/measure", {"notes": "x"}, "at least"))
    fitness.handle(store, "/measure", {"waist": "30.5", "notes": "made up"}, TODAY)
    check("measure saved", store.measures()[0]["waist"] == 30.5)
    fitness.handle(store, "/targets", {"kcal": "3100", "protein": "180", "carbs": "", "fat": "90"}, TODAY)
    check("targets saved, blank clears", store.targets() == {"kcal": 3100, "protein": 180, "fat": 90})
    fitness.handle(store, "/day", {"session": "Pull", "notes": EVIL}, TODAY)
    meal = store.meals(TODAY)[0]["id"]
    store.remove("meal", meal)
    check("meal removed", len(store.meals(TODAY)) == 1)

    # weight and measurements texted to the assistant
    drop = Path(tempfile.mkdtemp())
    store.measure(TODAY - dt.timedelta(days=1), {"waist": 31.0, "chest": 39.0}, "made up note")
    (drop / "aaaaaaaaaaaaaaaa.json").write_text(json.dumps({"date": (TODAY - dt.timedelta(days=40)).isoformat(), "weight": 149.6}))
    (drop / "bbbbbbbbbbbbbbbb.json").write_text(json.dumps({"date": (TODAY - dt.timedelta(days=1)).isoformat(), "waist": 30.5}))
    (drop / "cccccccccccccccc.json").write_text(json.dumps({"date": TODAY.isoformat(), "weight": 9999, "chest": True}))
    (drop / "dddddddddddddddd.json").write_text("not json")
    (drop / "eeeeeeeeeeeeeeee.json").write_text(json.dumps({"date": "2030-01-01", "weight": 150}))
    (drop / "other.json").write_text(json.dumps({"date": TODAY.isoformat(), "weight": 151}))
    check("texted numbers taken", fitness.take_body(store, drop, TODAY) == 3)
    check("weight logged", store.weights(TODAY - dt.timedelta(days=40))[(TODAY - dt.timedelta(days=40)).isoformat()] == 149.6)
    row = store.run("select * from measures where date=?", (TODAY - dt.timedelta(days=1)).isoformat())[0]
    check("a measurement keeps the rest of that day", row["waist"] == 30.5 and row["chest"] == 39.0 and row["notes"] == "made up note")
    check("odd and future files dropped, others left", sorted(p.name for p in drop.iterdir()) == ["other.json"])

    # pages
    store.eat(TODAY, EVIL, 1, 1, 1, 1)
    now = dt.datetime(2026, 11, 22, 12)
    for name, body in (("home", fitness.home_body(store, now)), ("dashboard", fitness.dashboard_body(store, now)),
                       ("history", fitness.history_body(store, now)),
                       ("log", fitness.log_body(store, "saved", now=now)), ("log problem", fitness.log_body(store, problem=EVIL, now=now))):
        check(f"{name} page escapes", "<script>" not in body and ("&lt;script&gt;" in body or name == "dashboard"))
        check(f"{name} page has the header", 'aria-current=page>Fitness' in body and "/fitness/logout" in body)
    home = fitness.home_body(store, now)
    check("home shows calories vs target", "of 3,100" in home and "Calories" in home)
    check("home shows weight", "151.2 lb" in home and "7-day average" in home)
    dash, hist = fitness.dashboard_body(store, now), fitness.history_body(store, now)
    check("history has every table", all(w in hist for w in ("Weekly", "Daily", "Measurements", "Lifts", "Earlier days")))
    check("dashboard is charts, not tables of days", "<svg" in dash and "Daily" not in dash and 'class="hero"' in dash
          and "aria-current=page>Dashboard" in dash and 'href="/fitness/history"' in dash)
    check("charts carry no script or handlers", "<script" not in dash and " on" not in "".join(re.findall(r"<svg.*?</svg>", dash, re.S)))
    check("dashboard shows new best over the old sheet", "100 × 12" in dash and "105 × 10" in dash)
    check("dashboard keeps the sheet's target until logged", "40 x 12 all sets" in dash)
    store.run("insert into program(day, exercise, scheme) values('Push', ?, '3 × 8')", EVIL)
    store.lift(TODAY - dt.timedelta(days=3), EVIL, [(50, 8)])
    store.lift(TODAY, EVIL, [(55, 8)])
    dash = fitness.dashboard_body(store, now)
    check("lift names escaped in charts", "<script>" not in dash and "&lt;script&gt;" in dash and 'class="spark"' in dash)
    store.run("delete from program where exercise=?", EVIL)
    store.run("delete from sets where exercise=?", EVIL)
    store.lift(TODAY, "Made-up curl", [(30, 10)])
    check("history shows lifts outside the program", "Made-up curl" in fitness.history_body(store, now))
    log = fitness.log_body(store, now=now)
    check("log suggests foods and exercises", '<option value="made up bowl">' in log and '<option value="Squat">' in log)

print("fitness ok" if not failed else f"{len(failed)} failed")
sys.exit(bool(failed))
