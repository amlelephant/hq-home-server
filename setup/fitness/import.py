#!/usr/bin/python3 -I
"""Copies the old Fitness Dashboard spreadsheet into hq's fitness store, once. Prints counts, never values.

  sudo python3 -I /srv/hq/setup/fitness/import.py

Reads /srv/hq/private/fitness/*.xlsx (the newest one) and writes /srv/hq/private/web/fitness.db, which the web
pages use. Columns are found by their headings, so moved columns are fine. Refuses if the store already has data.
"""
import argparse
import datetime as dt
import os
import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
P = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def sheets(path):
    """{sheet name: [{column letter: value}]}, values are str or float."""
    out = {}
    with zipfile.ZipFile(path) as z:
        strings = []
        if "xl/sharedStrings.xml" in z.namelist():
            strings = ["".join(t.text or "" for t in si.iter(M + "t"))
                       for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall(M + "si")]
        rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels")).findall(P + "Relationship")}
        for sheet in ET.fromstring(z.read("xl/workbook.xml")).find(M + "sheets"):
            target = rels[sheet.get(R + "id")].lstrip("/")
            target = target if target.startswith("xl/") else "xl/" + target
            rows = []
            for row in ET.fromstring(z.read(target)).iter(M + "row"):
                cells = {}
                for c in row.findall(M + "c"):
                    kind, v = c.get("t"), c.find(M + "v")
                    if kind == "s":
                        value = strings[int(v.text)]
                    elif kind == "inlineStr":
                        value = "".join(t.text or "" for t in c.iter(M + "t"))
                    elif kind in ("str", "b", "e"):
                        value = v.text if v is not None and kind == "str" else None
                    else:
                        value = float(v.text) if v is not None and v.text else None
                    if value is not None and value != "":
                        cells[re.sub(r"\d", "", c.get("r", ""))] = value
                if cells:
                    rows.append(cells)
            out[sheet.get("name").strip()] = rows
    return out


def when(value):
    if isinstance(value, float):
        return dt.date(1899, 12, 30) + dt.timedelta(days=int(value))  # Excel's day count
    found = re.search(r"\d{4}-\d{2}-\d{2}", value or "")
    return dt.date.fromisoformat(found[0]) if found else None


def num(value):
    if isinstance(value, float):
        return value
    found = re.fullmatch(r"\s*~?(\d+(?:\.\d+)?)\s*", value or "")
    return float(found[1]) if found else None


def text(value):
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:g}"
    return " ".join(str(value).split())


def table(rows, *wanted):
    """Finds the heading row (the first holding every wanted heading) and gives back rows keyed by those words."""
    for i, row in enumerate(rows):
        lower = {col: str(v).lower() for col, v in row.items() if isinstance(v, str)}
        cols = {}
        for word in wanted:
            col = next((c for c, v in lower.items() if v.startswith(word.lower())), None)
            if col:
                cols[word] = col
        if len(cols) == len(wanted) or (cols and wanted[0] in cols and len(cols) >= len(wanted) - 2):
            return [{w: row.get(c) for w, c in cols.items()} for row in rows[i + 1:]]
    return []


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sheet", default=None)
    parser.add_argument("--db", default="/srv/hq/private/web/fitness.db")
    parser.add_argument("--app", default="/opt/hq/web-chat")
    args = parser.parse_args()
    sys.path.insert(0, args.app)
    import fitness

    if args.sheet:
        path = Path(args.sheet)
    else:
        found = sorted(Path("/srv/hq/private/fitness").glob("*.xlsx"), key=lambda p: p.stat().st_mtime)
        if not found:
            sys.exit("no .xlsx in /srv/hq/private/fitness")
        path = found[-1]
    book = sheets(path)
    store = fitness.Fitness(args.db)
    if not store.empty():
        sys.exit("the fitness store already has data. Nothing was imported.")
    counts = {}

    def count(what):
        counts[what] = counts.get(what, 0) + 1

    for row in table(book.get("Daily", []), "Date", "Weight", "kcal", "Protein", "Carbs", "Fat", "Session", "Notes"):
        date = when(row.get("Date"))
        if not date:
            continue
        weight = num(row.get("Weight"))
        if weight:
            store.weigh(date, weight)
            count("weigh-ins")
        if text(row.get("Session")) or text(row.get("Notes")):
            store.note_day(date, text(row.get("Session")), text(row.get("Notes")))
            count("day notes")
        macros = [num(row.get(k)) for k in ("kcal", "Protein", "Carbs", "Fat")]
        if macros[0]:
            store.eat(date, "Day total (spreadsheet)", *macros, source="sheet")
            count("days of food")

    for row in table(book.get("Measurements", []), "Date", "Waist", "Chest", "Arm", "Thigh", "Shoulders", "Notes"):
        date = when(row.get("Date"))
        values = {k: num(row.get(w)) for k, w in (("waist", "Waist"), ("chest", "Chest"), ("arm", "Arm"),
                                                  ("thigh", "Thigh"), ("shoulders", "Shoulders"))}
        if date and any(values.values()):
            store.measure(date, values, text(row.get("Notes")))
            count("measurements")

    day = ""
    for row in table(book.get("Program", []), "Day", "Exercise", "Sets", "Substitutes"):
        day = text(row.get("Day")) or day
        if day and text(row.get("Exercise")):
            store.run("insert into program(day, exercise, scheme, subs) values(?,?,?,?)", day,
                      text(row.get("Exercise")), text(row.get("Sets")), text(row.get("Substitutes")))
            count("program lines")

    for row in table(book.get("Lifts", []), "Day", "Exercise", "Sets", "Variant", "Best", "Date", "Next"):
        if text(row.get("Exercise")):
            date = when(row.get("Date"))
            store.run("insert or replace into bests values(?,?,?,?)", text(row.get("Exercise")),
                      text(row.get("Best")), date.isoformat() if date else "", text(row.get("Next")))
            count("lift bests")

    for row in table(book.get("Weekly", []), "Week of", "Notes"):
        date = when(row.get("Week of"))
        if date and text(row.get("Notes")):
            store.run("insert or replace into weeks values(?, ?)", fitness.monday(date).isoformat(), text(row.get("Notes")))
            count("week notes")

    targets = {}
    for row in book.get("Dashboard", []):
        label = str(row.get("B", "")).lower()
        value = next((row[c] for c in ("C", "D") if isinstance(row.get(c), float)), None)
        for key, word in (("kcal", "calor"), ("protein", "protein"), ("carbs", "carb"), ("fat", "fat")):
            if value and label.startswith(word) and key not in targets:
                targets[key] = value
    store.set_targets(targets)
    counts["targets"] = len(targets)

    if os.geteuid() == 0 and args.db.startswith("/srv/hq/private/web/"):
        import pwd
        user = pwd.getpwnam("hq-web")
        os.chown(args.db, user.pw_uid, user.pw_gid)
        os.chmod(args.db, 0o600)
    print("imported:", ", ".join(f"{n} {w}" for w, n in counts.items()))


if __name__ == "__main__":
    main()
