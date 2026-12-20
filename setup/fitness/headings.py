#!/usr/bin/python3 -I
"""Prints only the sheet names and the text in the top rows of each fitness spreadsheet, so Claude can see
the layout without the numbers. Every digit is shown as #, and number cells are never printed.

  sudo python3 -I /srv/hq/setup/fitness/headings.py
"""
import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

FOLDER = Path("/srv/hq/private/fitness")
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "p": "http://schemas.openxmlformats.org/package/2006/relationships"}
ROWS = 4  # how many of the first non-empty rows to show per sheet


def mask(text):
    return re.sub(r"\d", "#", " ".join(text.split()))[:60]


def show(path):
    with zipfile.ZipFile(path) as z:
        strings = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS):
                strings.append("".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t")))
        book = ET.fromstring(z.read("xl/workbook.xml"))
        rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels")).findall("p:Relationship", NS)}
        print(f"== {mask(path.name)}")
        for sheet in book.find("m:sheets", NS):
            target = rels[sheet.get(f"{{{NS['r']}}}id")].lstrip("/")
            target = target if target.startswith("xl/") else "xl/" + target
            root = ET.fromstring(z.read(target))
            rows = root.findall("m:sheetData/m:row", NS)
            print(f"\n-- sheet: {mask(sheet.get('name'))}   ({len(rows)} rows)")
            shown = 0
            for row in rows:
                cells = []
                for c in row.findall("m:c", NS):
                    kind, ref = c.get("t"), re.sub(r"\d", "", c.get("r", ""))
                    if kind == "s":
                        text = strings[int(c.find("m:v", NS).text)]
                    elif kind == "inlineStr":
                        text = "".join(t.text or "" for t in c.iter(f"{{{NS['m']}}}t"))
                    else:
                        continue  # numbers, dates and formula results are never printed
                    if text.strip():
                        cells.append(f"{ref}: {mask(text)}")
                if cells:
                    print(f"   row: " + " | ".join(cells))
                    shown += 1
                    if shown >= ROWS:
                        break


if __name__ == "__main__":
    files = sorted(FOLDER.glob("*.xlsx"))
    if not files:
        sys.exit(f"no .xlsx file in {FOLDER}")
    for f in files:
        show(f)
