"""Canvas feed parsing on a made-up feed.  python3 -I -B test_canvas.py"""
import datetime as dt
import importlib.util
from importlib.machinery import SourceFileLoader
from pathlib import Path

loader = SourceFileLoader("c", str(Path(__file__).with_name("hq-canvas")))
c = importlib.util.module_from_spec(importlib.util.spec_from_loader("c", loader))
loader.exec_module(c)
FEED = "\r\n".join([
    "BEGIN:VCALENDAR", "BEGIN:VEVENT", "DTSTART:20261202T055900Z", "SUMMARY:Prog 7 [CS 314H Fall 2026]",
    "URL;VALUE=URI:https://utexas.instructure.com/courses/1/assignments/2", "END:VEVENT",
    "BEGIN:VEVENT", "DTSTART;VALUE=DATE:20261201", "SUMMARY:Poster presentation\\, final [UGS 303]", "END:VEVENT",
    "BEGIN:VEVENT", "DTSTART;TZID=America/New_York:20261203T120000", "SUMMARY:Long title that is fol",
    " ded over two lines", "URL:javascript:alert(1)", "END:VEVENT",
    "BEGIN:VEVENT", "DTSTART:20250101T000000Z", "SUMMARY:Old thing", "END:VEVENT",
    "BEGIN:VEVENT", "DTSTART:garbage", "SUMMARY:Broken date", "END:VEVENT",
    "END:VCALENDAR"])
now = dt.datetime(2026, 11, 22, 16, tzinfo=c.HOME)
items = c.parse(FEED, now)
titles = [i["title"] for i in items]
assert titles == ["Poster presentation, final", "Prog 7", "Long title that is folded over two lines"], titles
assert items[1]["course"] == "CS 314H Fall 2026" and items[1]["due"] == "2026-12-01T23:59:00-06:00", items[1]
assert items[0]["all_day"] and items[0]["due"].startswith("2026-12-01")
assert items[2]["due"] == "2026-12-03T11:00:00-06:00" and items[2]["url"] == ""
print("canvas parsing ok")
