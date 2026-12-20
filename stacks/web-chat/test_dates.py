"""Smart dates for the task list, read with today fixed at Sunday 2026-11-22.  python3 -I -B test_dates.py"""
import sys, datetime as dt
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import tasks
now = dt.datetime(2026, 11, 22, 16, 0)  # a Sunday
D = lambda m, d, y=2026: dt.date(y, m, d)
cases = [
    ("314 report fri 5pm", ("314 report", None, D(11, 27), "17:00")),
    ("[[CS314H]] Read ch 19.8", ("Read ch 19.8", "CS314H", None, None)),
    ("[[CS109]] Think faire presentation (11/22)", ("Think faire presentation", "CS109", D(11, 22), None)),
    ("[[UGS303]] Poster presentation due 12/1 (25% of the semester grade)", ("Poster presentation (25% of the semester grade)", "UGS303", D(12, 1), None)),
    ("call mom tmrw", ("call mom", None, D(11, 23), None)),
    ("dentist next tue at 9:30am", ("dentist", None, D(11, 24), "09:30")),
    ("pset in 3 days", ("pset", None, D(11, 25), None)),
    ("register by jan 15", ("register", None, D(1, 15, 2027), None)),
    ("Prog 6 program due 5:00 pm tuesday november 10", ("Prog 6 program", None, D(11, 10), "17:00")),
    ("problem set #9 (11/13 @ 9PM)", ("problem set #9", None, D(11, 13), "21:00")),
    ("run before the sun goes down", ("run before the sun goes down", None, None, None)),
    ("pay rent on sat", ("pay rent", None, D(11, 28), None)),
    ("quiz today noon", ("quiz", None, D(11, 22), "12:00")),
    ("final 12/10 7pm", ("final", None, D(12, 10), "19:00")),
    ("buy 2 notebooks", ("buy 2 notebooks", None, None, None)),
    ("read 13/40 pages", ("read 13/40 pages", None, None, None)),
    ("essay #ugs303 due monday", ("essay", "UGS303", D(11, 23), None)),
    ("meeting 2026-12-03 14:00", ("meeting", None, D(12, 3), "14:00")),
    ("may 5 study group", ("study group", None, D(5, 5, 2027), None)),
    ("what i may do", ("what i may do", None, None, None)),
    ("CS314H read ch 4 fri", ("read ch 4", "CS314H", D(11, 27), None)),
    ("lab report ugs303 tmrw 9pm", ("lab report", "UGS303", D(11, 23), "21:00")),
    ("clean room 101", ("clean room 101", None, None, None)),
    ("cs 314h quiz", ("cs 314h quiz", None, None, None)),
]
bad = 0
for text, want in cases:
    got = tasks.parse(text, now)
    if got != want:
        bad += 1
        print("WRONG", repr(text), "->", got, "want", want)
print(len(cases) - bad, "of", len(cases), "read right")
mon = dt.datetime(2026, 11, 23, 9, 0)
assert tasks.parse("next tue", mon)[2] == D(12, 1), tasks.parse("next tue", mon)
assert tasks.parse("tue", mon)[2] == D(11, 24)
assert tasks.parse("mon", mon)[2] == D(11, 23)
print("weekday rules ok")
known = {"CS314H", "M408D"}
assert tasks.parse("cs 314h quiz tmrw", now, known) == ("quiz", "CS314H", D(11, 23), None), tasks.parse("cs 314h quiz tmrw", now, known)
assert tasks.parse("m408d hw", now, known)[:2] == ("hw", "M408D")
assert tasks.parse("m 408d hw", now, known)[:2] == ("hw", "M408D")
assert tasks.parse("read 100 pages", now, known)[1] is None
print("known courses ok")
sys.exit(bool(bad))
