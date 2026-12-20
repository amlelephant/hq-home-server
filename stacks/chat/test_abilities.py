"""Tasks made specific from the admin reports, on a temp folder with a made-up report and a fake model.

  python3 -I -B test_abilities.py
"""
import sys; sys.dont_write_bytecode = True  # no __pycache__ next to the code: install.sh copies only plain files
import json
import os
import sys
import tempfile
from pathlib import Path

reports, tasks_in = tempfile.mkdtemp(), tempfile.mkdtemp()
os.environ["BOT_REPORTS"], os.environ["BOT_TASKS_IN"] = reports, tasks_in
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "face"))
import abilities  # noqa: E402

failed = []


def check(what, ok):
    if not ok:
        failed.append(what)
        print("FAIL", what)


Path(reports, "2026-11-21-0730.md").write_text("- Made up Corp application due 12/1\n")
Path(reports, "2026-11-22-0730.md").write_text("## Internships\n- 7-Eleven HireVue is still not submitted. A second reminder came 11/20.\n")
Path(reports, "2026-11-22-0730.applied.md").write_text("- 7eleven: made up applied note\n")
line = "7-Eleven HireVue is still not submitted. A second reminder came 11/20."
check("7/11 finds 7-Eleven", abilities.report_line("the 7/11 thing from the admin run") == line)
check("7eleven finds 7-Eleven", abilities.report_line("7eleven internship thing") == line)
check("older report too", abilities.report_line("made up corp app") == "Made up Corp application due 12/1")
check("nothing for unrelated", abilities.report_line("buy milk") == "" and abilities.report_line("the thing") == "")

asked = []


def chat(messages, **options):
    asked.append(messages[0]["content"])
    return json.dumps({"title": "Submit 7-Eleven HireVue (2nd reminder 11/20)"})


check("made specific", abilities.add_task("the 7/11 thing", chat) == "added to your list: Submit 7-Eleven HireVue (2nd reminder 11/20)")
check("the model saw the report line", line in asked[-1])
dropped = list(Path(tasks_in).glob("*.txt"))
check("handed to the tasks page", len(dropped) == 1 and dropped[0].read_text() == "Submit 7-Eleven HireVue (2nd reminder 11/20)")
check("plain tasks stay as said, no model", abilities.add_task("buy milk", chat) == "added to your list: buy milk" and len(asked) == 1)
check("model trouble keeps his words", abilities.add_task("7eleven thing", lambda m, **o: "nonsense") == "added to your list: 7eleven thing")

print("abilities ok" if not failed else f"{len(failed)} failed")
sys.exit(bool(failed))
