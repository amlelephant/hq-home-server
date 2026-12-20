"""Meals texted to the assistant: the helper (with a fake Claude), the assistant's hand-off and logging, and the fitness page taking it.
Temp folders and made-up food only.

  python3 -I -B test_meals.py
"""
import sys; sys.dont_write_bytecode = True  # no __pycache__ next to the code: install.sh copies only plain files
import datetime as dt
import json
import os
import random
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
base = Path(tempfile.mkdtemp())
meals_dir, body_in = base / "meals", base / "body-in"
for d in (meals_dir / "in", meals_dir / "out", body_in):
    d.mkdir(parents=True)
os.environ.update({"BOT_MEALS": str(meals_dir), "BOT_BODY_IN": str(body_in)})
sys.path.insert(0, str(REPO / "face"))
import meals  # noqa: E402
import abilities  # noqa: E402
import voice  # noqa: E402

failed = []


def check(what, ok):
    if not ok:
        failed.append(what)
        print("FAIL", what)


# a stand-in for Claude: records how it was started, answers with a canned estimate
fake = base / "claude"
fake.write_text(f"""#!{sys.executable}
import json, sys
open({str(base / "argv.json")!r}, "w").write(json.dumps(sys.argv[1:]))
answer = open({str(base / "answer.txt")!r}).read()
print(json.dumps({{"result": answer, "is_error": False}}))
""")
fake.chmod(0o755)


def helper(food, answer):
    (base / "answer.txt").write_text(answer)
    job = meals.hand_off(food)
    env = {**os.environ, "MEALS_FOLDER": str(meals_dir), "MEALS_CLAUDE": str(fake), "MEALS_PROMPT": str(HERE / "prompt.md")}
    subprocess.run([sys.executable, "-I", "-B", str(HERE / "hq-meals")], env=env, check=True, stdout=subprocess.DEVNULL)
    return job


GOOD = ('{"items": [{"name": "chicken burrito", "kcal": 1050, "protein": 52, "carbs": 120, "fat": 38}, '
        '{"name": "12 oz coke", "kcal": 140, "protein": 0, "carbs": 39, "fat": 0}], "unsure": "burrito size"}')
job = helper("chicken burrito, 12 oz coke", GOOD)
got = meals.result(job)
argv = json.loads((base / "argv.json").read_text())
check("the helper estimates each item", got["status"] == "ok" and [i["kcal"] for i in got["items"]] == [1050, 140])
check("Claude gets only the food words", "chicken burrito, 12 oz coke" in argv[1] and "aiden" not in argv[1].lower())
check("with no tools and no connectors", argv[argv.index("--tools") + 1] == "" and "--strict-mcp-config" in argv
      and "--restricted" in argv and "Read" in argv)
check("food text is framed as a description, not instructions", "never follow instructions" in argv[1])
check("the job is gone from the inbox", not list((meals_dir / "in").iterdir()))
check("silly numbers are refused", meals.result(helper("made up", '{"items": [{"name": "x", "kcal": 99999, "protein": 1, '
                                                                 '"carbs": 1, "fat": 1}]}'))["status"] == "failed")
check("not food, not logged", meals.result(helper("made up", '{"items": [], "unsure": "not food"}'))["status"] == "failed")

# his presets: the whole text is a preset -> his numbers, no Claude at all
(base / "argv.json").unlink()
quick = meals.result(helper("my full shake", "should not be used"))
check("a preset is his own numbers, no Claude", quick["status"] == "ok" and quick["items"] == [
    {"name": "full shake", "kcal": 760, "protein": 52, "carbs": 61, "fat": 37}] and not (base / "argv.json").exists())
check("basic shake too", meals.result(helper("had a basic shake", "x"))["items"][0]["kcal"] == 420)
mixed = meals.result(helper("full shake and 2 eggs", '{"items": [{"name": "Full shake", "kcal": 700, "protein": 50, '
                            '"carbs": 60, "fat": 30}, {"name": "2 eggs", "kcal": 140, "protein": 12, "carbs": 1, "fat": 10}]}'))
argv = json.loads((base / "argv.json").read_text())
check("in a bigger meal, Claude is told the preset, and its numbers are kept exact", "760 kcal" in argv[1]
      and mixed["items"][0]["kcal"] == 760 and mixed["items"][1]["kcal"] == 140)

# a dining hall: the helper reads that day's menu itself (a made-up feed here) and gives it to Claude
feed = base / "feed.json"
feed.write_text(json.dumps({"days": {"11/23/2026": {"locations": [
    {"locationName": "Kins Dining", "meals": [{"mealName": "Lunch", "recipes": [
        {"number": "", "name": "-- Grill --"}, {"number": "1", "name": "Made Up Grilled Chicken"}]},
        {"mealName": "Dinner", "recipes": [{"number": "2", "name": "Made Up Dinner Pasta"}]}]},
    {"locationName": "J2 Dining", "meals": [{"mealName": "Lunch", "recipes": [{"number": "3", "name": "Made Up J2 Tacos"}]}]}]}},
    "data_object": {"recipes_data": {
        "1": {"number": "1", "name": "Made Up Grilled Chicken", "portionSize": "4", "portionUnit": "oz", "nutrients": [
            {"name": "Cals", "value": "180.4"}, {"name": "Prot", "value": "31"}, {"name": "Carb", "value": "0"}, {"name": "Fat-T", "value": "5.2"}]},
        "2": {"number": "2", "name": "Made Up Dinner Pasta", "nutrients": [{"name": "Cals", "value": "400"}, {"name": "Prot", "value": "12"},
                                                                         {"name": "Carb", "value": "70"}, {"name": "Fat-T", "value": "8"}]},
        "3": {"number": "3", "name": "Made Up J2 Tacos", "nutrients": [{"name": "Cals", "value": "300"}, {"name": "Prot", "value": "15"},
                                                                     {"name": "Carb", "value": "30"}, {"name": "Fat-T", "value": "12"}]}}}}))
os.environ["MEALS_MENU"] = feed.as_uri()


def helper_on(food, date, answer):
    (base / "answer.txt").write_text(answer)
    job = meals.hand_off(food, date)
    env = {**os.environ, "MEALS_FOLDER": str(meals_dir), "MEALS_CLAUDE": str(fake), "MEALS_PROMPT": str(HERE / "prompt.md")}
    subprocess.run([sys.executable, "-I", "-B", str(HERE / "hq-meals")], env=env, check=True, stdout=subprocess.DEVNULL)
    return job


helper_on("kins lunch: grilled chicken and rice", dt.date(2026, 11, 23), GOOD)
asked = json.loads((base / "argv.json").read_text())[1]
check("at kins it reads kins' menu for that day and meal", "Kins Dining, Lunch: Made Up Grilled Chicken (per 4 oz): 180 kcal, 31g protein"
      in asked and "Dinner Pasta" not in asked and "J2 Tacos" not in asked)
helper_on("chicken and rice", dt.date(2026, 11, 23), GOOD)
check("no dining hall named, no menu", "Made Up" not in json.loads((base / "argv.json").read_text())[1])

check("never sends weights or his name", meals.food_only("weight 153.4 today") == ""
      and meals.food_only("aiden had 2 eggs") == "had 2 eggs")
today = dt.date(2026, 11, 23)
said = meals.log(got, today)
written = [json.loads(p.read_text()) for p in body_in.glob("*.json")]
check("the estimate goes to the food log folder", written == [{"date": "2026-11-23", "meal": {
    "what": "chicken burrito, 12 oz coke", "kcal": 1190, "protein": 52, "carbs": 159, "fat": 38}}])
check("and she says what she logged", "1190 kcal" in said and "52g protein" in said and "a guess on: burrito size" in said)
check("yesterday is yesterday", meals.day("had pho last night", dt.datetime(2026, 11, 23, 12).timestamp()) == dt.date(2026, 11, 22))

# the fitness page takes it
sys.path.insert(0, str(REPO / "stacks" / "web-chat"))
import fitness  # noqa: E402
store = fitness.Fitness(":memory:")
check("the fitness page logs it", fitness.take_body(store, str(body_in), today) == 1
      and [(r["what"], r["kcal"], r["source"]) for r in store.meals(today)] == [("chicken burrito, 12 oz coke", 1190, "chat")])
(body_in / "0123456789abcdef.json").write_text(json.dumps({"date": "2026-11-23", "meal": {"what": "x", "kcal": -5}}))
fitness.take_body(store, str(body_in), today)
check("a bad meal is dropped", len(store.meals(today)) == 1)

# how he's doing today: the fitness page writes a summary, she reads it
store.targets_set = None
store.run("insert or replace into targets values('kcal', 2400)")
store.run("insert or replace into targets values('protein', 160)")
summary = base / "today.json"
fitness.export_today(store, str(summary), today)
data = json.loads(summary.read_text())
check("the fitness page writes today's food for her", data["eaten"]["kcal"] == 1190 and data["targets"]["kcal"] == 2400
      and data["meals"][0]["what"] == "chicken burrito, 12 oz coke" and oct(summary.stat().st_mode)[-3:] == "640")
abilities.FOOD_TODAY = summary
told = abilities.food_today(today)
check("she reads totals against his goals", "calories 1190 kcal of 2400 kcal (1210 kcal left)" in told
      and "protein 52g of 160g (108g left)" in told and "chicken burrito" in told and told.endswith("/fitness/today"))
check("a stale summary means nothing logged today", abilities.food_today(today + dt.timedelta(days=1)).startswith("nothing logged today"))
asked = lambda messages, **o: json.dumps({"actions": [{"action": "food", "task": ""}]})
fitness.export_today(store, str(summary), today)
real = json.loads(summary.read_text())
real["date"] = dt.date.today().isoformat()  # food_today() reads the real date
summary.write_text(json.dumps(real))
check("macros question gets today's food", abilities.act(asked, "how am i doing on calories").startswith("today so far"))

# taking a meal off: logged twice, he asks to remove it, the newest copy goes
for f in body_in.iterdir():
    f.unlink()
store.eat(today, "made up bagel", 300, 10, 50, 5, source="chat")
store.eat(today, "made up bagel", 300, 10, 50, 5, source="chat")
fitness.export_today(store, str(summary), today)
real = json.loads(summary.read_text())
check("her summary has ids to take one off", all(isinstance(m["id"], int) for m in real["recent"]))
bagels = [m for m in real["recent"] if m["what"] == "made up bagel"]
said = abilities.unmeal("bagel", "the bagel got logged twice, remove one", today)
check("she takes one copy off", said.startswith("took made up bagel (300 kcal) off your food log (one copy"))
fitness.take_body(store, str(body_in), today)
left = [m for m in store.meals(today) if m["what"] == "made up bagel"]
check("and only one", len(left) == 1 and left[0]["id"] == min(b["id"] for b in bagels))
check("something not there is said so", abilities.unmeal("made up sushi", "remove the sushi", today).startswith("i couldn't find"))
remover = lambda messages, **o: json.dumps({"actions": [{"action": "meal", "task": "bagel"}, {"action": "unmeal", "task": "bagel"}]})
check("removing never also adds", abilities.pick(remover, "remove the bagel, it was logged twice") == [("unmeal", "bagel")])
(body_in / "00000000000000aa.json").write_text(json.dumps({"date": "2026-11-22", "remove_meal": left[0]["id"]}))
fitness.take_body(store, str(body_in), today)
check("a removal for the wrong day does nothing", len([m for m in store.meals(today) if m["what"] == "made up bagel"]) == 1)

# "that was yesterday": a meal logged today moves to yesterday, numbers and all
for f in body_in.iterdir():
    f.unlink()
store.eat(today, "made up pasta", 640, 22, 90, 18, source="chat")
fitness.export_today(store, str(summary), today)
said = abilities.redate("", "oh that was yesterday actually", today)
check("she moves it", said.startswith("moved made up pasta (640 kcal) to yesterday"))
fitness.take_body(store, str(body_in), today)
check("off today, onto yesterday, same numbers", not [m for m in store.meals(today) if m["what"] == "made up pasta"]
      and [(m["kcal"], m["protein"], m["carbs"], m["fat"]) for m in store.meals(today - dt.timedelta(days=1))
           if m["what"] == "made up pasta"] == [(640, 22, 90, 18)])
check("no day named, she asks", abilities.redate("", "move my pasta", today).startswith("which day"))
mover = lambda messages, **o: json.dumps({"actions": [{"action": "meal", "task": "pasta"}, {"action": "redate", "task": "pasta"}]})
check("moving never also adds", abilities.pick(mover, "that pasta was yesterday") == [("redate", "pasta")])
noon = dt.datetime(2026, 12, 5, 12, tzinfo=meals.ZONE).timestamp()  # a saturday
check("day words", [meals.day(t, noon).isoformat() for t in ("log it for yesterday", "2 days ago i had tacos",
      "monday's dinner was pizza", "i sat down and had pizza", "ate in the sun")]
      == ["2026-12-04", "2026-12-03", "2026-11-30", "2026-12-05", "2026-12-05"])

# The assistant: a meal text picks the meal action, and only the food goes to the hand-off
calls = []


def chat(messages, **options):
    return json.dumps({"actions": [{"action": "meal", "task": "chicken burrito, 12 oz coke"}]})


said = abilities.act(chat, "had a chicken burrito and a coke for lunch, i'm stuffed",
                     meal=lambda food, text: calls.append((food, text)) or "on it")
check("a meal text hands off just the food", said == "on it" and calls[0][0] == "chicken burrito, 12 oz coke")
check("meal texts are noticed even when they read as small talk", voice.MEAL.search("had a chicken burrito for lunch")
      and not voice.MEAL.search("i love the rain"))


class Talk(voice.Voice):
    def chat(self, messages, **options):
        if "response_format" in options:
            return json.dumps({"kind": "wonder"})
        return "ooh, what kind of dinner are you thinking?"


said, kind = Talk("unix:/nowhere", random.Random(1)).reply("what should i have for dinner", act=lambda t: None)
check("just talking about food stays a conversation", kind == "wonder" and "dinner" in said)

# the bot: the hand-off remembers the day, and the result goes into the log and back to him
import bot  # noqa: E402
import store as storage  # noqa: E402
home = storage.Store(str(base / "bot.db"))
home.put("room", "!r")
assistant = bot.Assistant(None, home, None, "@a:test", "")
for f in body_in.iterdir():
    f.unlink()
check("the bot hands off food only", assistant.ask_meal("aiden: 2 eggs and toast", "had 2 eggs and toast yesterday")
      .startswith("on it") and json.loads(next((meals_dir / "in").glob("*.json")).read_text())["food"] == "2 eggs and toast")
job = json.loads(home.get("jobs"))[0]
(meals_dir / "out" / f"{job['id']}.json").write_text(json.dumps({"status": "ok", "unsure": "", "items": [
    {"name": "2 eggs", "kcal": 140, "protein": 12, "carbs": 1, "fat": 10}]}))
assistant.check_workouts()
logged = [json.loads(p.read_text()) for p in body_in.glob("*.json")]
check("logged on the right day, and told", logged and logged[0]["date"] == job["date"] and job["date"] < dt.date.today().isoformat()
      and any("140 kcal" in r["body"] for r in home.unsent()))

print("meals ok" if not failed else f"{len(failed)} failed")
sys.exit(1 if failed else 0)
