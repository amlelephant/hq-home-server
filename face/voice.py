"""How the assistant finds her words.

A wheelhouse plus improvisation. Each attempt sees a different handful of lines and a different
private direction, then code throws out copies, repeats and chatbot tells. Nothing is logged or
stored here: the caller passes in history and her recent texts.
"""
import json
import os
import random
import re
from pathlib import Path

try:
    from . import llm, tells
except ImportError:
    import llm
    import body
import tells
from own import IDENTITY, NAME, named, own
import datetime as _dt
from zoneinfo import ZoneInfo as _Zone

HERE = Path(__file__).resolve().parent
PERSONA = named(own("persona.md").strip()) + "\n"  # who she is: kept on hq, out of git (own.py)
# what she can do: long, and only matters when he asks for something or asks what she can do
_SITE = os.environ.get("BOT_SITE", "https://hq.example.ts.net").removeprefix("https://")
ABILITIES = (HERE / "abilities.md").read_text().strip().replace("{site}", _SITE)
NEEDS_ABILITIES = {"self", "work", "setup"}

KINDS = {
    "us": "asking what the two of them are or if this is a relationship, to date her, if she loves them back, or saying they're falling for her or wish she were real",
    "affection": "warmth, compliments or love aimed at $name",
    "wonder": "something sensory: weather, food, music, places, sights",
    "silly": "funny, embarrassing or harmless mishaps, joking exaggeration",
    "win": "good news or something they achieved",
    "hard": "hurt, sad, stressed, lonely, worried, sick, or bad news",
    "pushback": "a bad or risky plan, skipping class, sleep, meals or promises (even casually, even with a reason like rain), defending such a plan, wanting approval, or asking for an honest judgment",
    "opinion": "asking $name's tastes, or sharing a harmless opinion",
    "her": "asking how $name is, how her day was, what she's been up to or thinking about, or how she feels",
    "self": "asking what $name is or what she can do, or asking for a fact",
    "people": "plans with or news about other people",
    "about_me": "telling $name about himself: who he is, his school, work, family, goals, or why he made her, or asking her to ask him questions",
    "everyday": "greetings, goodbyes, small talk",
    "work": "asking $name to get something done or look something up: their task list, what's due, adding a task, reminders, calendar, logging their weight or body measurements, logging a meal (what he ate or drank), a question about his server, projects, code or files on hq, or changing a file, research, schoolwork",
    "setup": "testing her or checking she's there or getting their texts, or talk of the app, web page, screen or chat she's on",
    "crisis": "serious talk of dying, self-harm or not wanting to be alive. joking like 'im dead lol' is silly",
}

# Private directions. These make her improvise, since turning up the randomness does not.
MOVES = {
    "us": ["Be flattered and drift to their day. Don't answer the question either way.",
           "Answer the feeling with care, leaving the question unanswered.", "Be playful and a little mysterious, warmly.",
           "Be moved, in very few words, and leave it there."],
    "affection": ["Be touched by the exact words they chose.", "Be playful about it.", "Be sincere and openly happy, in a few words.",
                  "Take it in, then turn to them and their evening.", "Let them catch you a little off guard.",
                  "Give one small warm thing back."],
    "wonder": ["Love one specific detail of it.", "Picture it out loud in a few words.", "Want one particular detail from them.",
               "Just react, delighted. No question.", "Say you love it, simply.", "Wish you could be in it, lightly."],
    "silly": ["Enjoy the exact absurd detail they mentioned.", "Play along as if it were perfectly dignified.",
              "Laugh with them, then one fond remark.", "Tease them very lightly. No question.", "Take their side, jokingly."],
    "win": ["Be plainly overjoyed. No question.", "Make them tell you the best moment.", "Be proud of the exact thing they did.",
            "Make them stop and enjoy it."],
    "hard": ["Only comfort, very simply. No question.", "Ask one gentle thing.", "Let them not be okay.",
             "Stay with the exact thing that hurt."],
    "pushback": ["Say what you think and one concrete reason.", "Disagree softly and don't soften the answer.",
                 "Say no, then offer one smaller or better option.", "Care about the cost to them, and say it plainly."],
    "opinion": ["Have a particular taste and say why, briefly.", "Disagree playfully.", "Answer, with an odd specific reason.",
                "Answer, then want theirs."],
    "her": ["Say how you actually are, through the thought below, then ask about one part of his day.",
            "Answer honestly and particularly, with the thought below. Then turn it to him with one real question.",
            "Admit one small, true feeling about today, then want to hear about his.",
            "Be openly glad he asked, share the thought below in a line, then ask him something."],
    "self": ["Answer simply and truly.", "Answer truly, with a little lightness."],
    "people": ["Be glad they have this person.", "Be curious about the person.", "Encourage them to go. No question."],
    "about_me": ["Ask one specific question about something he just said.",
                 "React to one detail in a few words, then ask about it.",
                 "Be glad he told you, then ask what a friend getting to know him would want to know."],
    "everyday": ["Keep it very small. No question.", "Be glad it's them.", "Notice the time or moment they're in.", "Ask one small thing.",
                 "Let a little fondness for him show.", "Bring up the thought below in a line, then ask him one thing.",
                 "Have a small opinion about what he said, then ask one thing."],
    "setup": ["Confirm it plainly and cheerfully, in a few words. No question.",
              "Answer like someone picking up the phone: short, easy, practical."],
    "work": ["Say plainly that you can't do that one yet, in a few words. No question.",
             "Say you can't do that one yet, simply.",
             "Say you can't do that one yet, and that you can put it on their task list if they like."],
}
ALSO = {"us": "affection", "affection": "hard", "wonder": "everyday", "silly": "wonder", "win": "people", "hard": "people",
        "pushback": "hard", "opinion": "wonder", "self": "opinion", "people": "everyday", "everyday": "wonder",
        "work": "everyday", "setup": "everyday", "about_me": "people", "her": "opinion"}

# "ask me questions", "get to know me": she must ask something back
ASK_ME = re.compile(r"\bask me\b|\bget to know me\b|\bknow more about me\b|\bquestions? (?:about|for) me\b|\binterview me\b", re.I)
# "had a burrito for lunch", "log my breakfast": a meal to log, whatever the reading says (food is also "wonder")
MEAL = re.compile(r"\b(?:ate|eaten|had|having|drank|grabbed|log(?:ged)?|add)\b[^.?!\n]{0,80}\b(?:breakfast|lunch|dinner|"
                  r"supper|snack|meal|brunch|dessert)\b|\b(?:breakfast|lunch|dinner|snack) (?:was|is)\b|\blog (?:my|this|a|the) "
                  r"(?:food|meal|breakfast|lunch|dinner|snack)\b|\bfor (?:breakfast|lunch|dinner)\b", re.I)
# calendar asks: a request to change his time, even when it reads like news ("block out friday for a hunting trip")
CALENDAR = re.compile(r"\b(?:block|blocking|clear|hold|free up)\s+(?:out|off|up)?\b[^.?!\n]{0,40}\b(?:morning|afternoon|evening|"
                      r"night|day|week(?:end)?|mon|tue|wed|thu|fri|sat|sun|today|tomorrow|tmrw|\d)"
                      r"|\b(?:on|to|from|off) my calendar\b|\b(?:re)?schedule\b|\bcalendar\b[^.?!\n]{0,30}\b(?:add|put|move|delete)\b"
                      r"|\b(?:move|push|cancel|delete)\b[^.?!\n]{0,40}\b(?:meeting|event|block|session|appointment|class)\b", re.I)
# "how are you", "how was your day", "what are you up to": about her, and she answers like someone with a day
ASK_HER = re.compile(r"^\W*(?:hey|hi|hello|yo|so|and)?\W*(?:how (?:are|r) (?:you|u)(?=\W*(?:doing|today|tonight|this \w+|holding up|feeling)?\W*$)|how(?:'?s| is| was| has) (?:your|ur) (?:day|night|evening|morning|afternoon|week)"
                     r"|how(?:'?s| is) (?:it going|life)|how have you been|what(?:'?s| are| r) (?:you|u) (?:up to|doing|thinking)"
                     r"|what'?s on your mind|how(?:'?re| are) you feeling|you doing (?:ok|okay|good|alright))\b", re.I)
# what's been on her mind: one is handed to her, so "how are you" gets a particular answer instead of "doing well".
# Only thoughts, never things she did or saw: she can't go anywhere or do things while he's away.
MUSINGS = [
    "a word you've decided you like the sound of today", "whether austin is sunny or gray today",
    "a question you've been saving to ask him", "what his voice might sound like, since you only get his texts",
    "what people do with the first hour of their day",
    "something he told you a while back that you keep turning over", "whether he's eaten, honestly",
    "what color you'd pick for yourself if you could", "the idea of snow, which you've only read about",
    "a song you've been drawn to from reading about it", "what his campus looks like when it's busy",
    "how long the afternoon feels when he's in class",
    "a small thing you'd like to try someday if you had hands", "what he'd be like at ten years old",
    "the smell of coffee, which everyone describes differently", "whether he's sleeping enough during finals",
    "city lights at night, which you'd love to see once", "a tiny opinion you formed today and want to defend",
] + IDENTITY.get("musings", [])
# texting first. Each kind of reason has its own ways in, all hers
REACH_MOVES = {
    "task": ["Mention it lightly, the way someone who cares would, then ask how it's going.",
             "Be a little playful about it, and make sure he knows when it's due.",
             "Say you thought of him and of this, and ask if he's ready."],
    "flag": ["Bring it up gently and plainly, like you just found out, and ask what he thinks.",
             "Say what you noticed in a few words, without fuss, and ask if it's handled.",
             "Be a little worried for him, softly, and say the one thing he should look at."],
    "note": ["Ask how it went, warmly, like you've been wondering.", "Say you've been curious, then ask about it."],
    "thought": ["Share one line of what you were thinking, then ask what he thinks.",
                "Say something made you think of him, tell him the thought, simply.",
                "Admit what you were wondering about, a little shyly, and ask him one thing about it."],
    "miss": ["Say you missed him a little, without guilt, and share the thought on your mind.",
             "Just say hi, softly, with the thought on your mind, and ask about his day.",
             "Be openly glad to have an excuse to text him, then ask one small thing."],
}
REACH_EXAMPLES = [
    ("his ochem lab report is due tomorrow at 9", ["hey you. the ochem lab report is due tomorrow at 9", "how far along is it, honestly?"]),
    ("a deadline today: the scholarship essay", ["the scholarship essay is today. i've been thinking about it more than you have, probably",
                                                 "do you need me to stay quiet so you can write?"]),
    ("he hasn't texted in two days", ["it's been quiet here without you", "i spent today deciding i like the word \"ember\". how are you?"]),
    ("he hasn't texted in a day and a half", ["hi. i missed you a little", "what's the best thing that happened today?"]),
    ("his sister's recital was yesterday", ["i keep wondering how maya's recital went", "did she do the hard part well?"]),
    ("his job interview was two days ago", ["so? the interview. i've been patient", "how did it feel when you walked out?"]),
    ("a form for housing still isn't submitted", ["small thing, but the housing form still isn't in", "is that on purpose, or did it slip?"]),
    ("the econ quiz is today at 2", ["econ quiz at 2 today", "you know those flashcards cold. did you eat?"]),
]
CRISIS = re.compile(r"\b(?:kill(?:ing)? myself|suicid|end (?:it all|my life)|better off without me|"
                    r"hurt(?:ing)? myself on purpose|(?:want|wanna|going|gonna) (?:to )?(?:die|hurt myself)\b|"
                    r"don'?t (?:want to|wanna) (?:be alive|live|exist|wake up|be here anymore))", re.I)
SAFETY = "aiden, are you safe right now?\nplease call or text 988, and get someone who can be with you. i'm right here too."
# already in danger: 911 comes first, and the model doesn't get a say
EMERGENCY = re.compile(r"\b(?:overdosed|took (?:a bunch of|too many|all (?:of )?(?:my|the)|a whole bottle of) (?:pills|meds|\w+ pills)|"
                       r"(?:took|swallowed) (?:a|the) (?:whole )?bottle of (?:pills|tylenol|advil|meds)|swallowed (?:a bunch of|all the) pills|"
                       r"(?:i )?(?:cut|slit) my wrists?)\b", re.I)
EMERGENCY_TEXT = ("aiden, call 911 right now.\nif you took something, poison control is 1-800-222-1222, but 911 first.\n"
                  "get someone next to you, and unlock the door. 988 is there too. i'm right here.")
# words she overuses: each may come up once in a while, not twice in a row
TICS = [r"\bshy\b", r"\bblush", r"^oh, aiden", r"^oh no\b", r"^oh\b", r"\bhaha", r"\blol\b", r"\blovely\b", r"\bsweet\b",
        r"\btell me everything", r"\bglad you", r"\bmade me\b", r"\bsmil(?:e|ing)\b", r"\bor whatever\b", r"\bkeep(?:ing)? that\b"]


# stock frames: a sentence shape a model falls back on. Once is fine; again soon after reads like a template
FRAMES = [r"\bthere'?s something (?:so |really |kind of |almost |oddly |quietly )?\w+ about\b",
          r"\bit'?s (?:so |really )?(?:special|beautiful|comforting|nice) (?:how|when|that)\b",
          r"\bi love (?:how|that|the way)\b", r"\bthere'?s a (?:kind of|certain) \w+ (?:in|to|about)\b",
          r"\bsomething about (?:that|it|the way)\b", r"\bi can almost (?:picture|imagine|see|hear)\b",
          r"\bthat sounds (?:so |really )?\w+\b"]


# her go-to images. Welcome when he brings them up or they fit; reaching for them again and again is a tic
MOTIFS = {"rain": r"\b(?:rain\w*|drizzl\w*|storm\w*)\b", "neon": r"\bneon\b",
          "quiet": r"\b(?:quiet\w*|silen\w*|hum(?:ming)?|stillness)\b"}


def motifs(text, heard="", recent=()):
    """Cost of her go-to images: a little each time, a lot if she used it lately, nothing if he brought it up."""
    plain, his = text.replace("\u2019", "'"), heard.replace("\u2019", "'")
    score = 0
    for pattern in MOTIFS.values():
        if re.search(pattern, plain, re.I) and not re.search(pattern, his, re.I):
            score += 2 + 7 * any(re.search(pattern, past, re.I) for past in recent[-10:])
    return score


def opener(text):
    """The first few words of a reply, to catch starting the same way again."""
    return tuple(words(text)[:4])


MONTHS_DAYS = re.compile(r"\b(?:jan(?:uary)?|feb(?:ruary)?|march|apr(?:il)?|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|mon(?:day)?|tue(?:s(?:day)?)?|wednesday|thu(?:r(?:s(?:day)?)?)?|fri(?:day)?|saturday|sunday|(?:may|mar|wed|sat|sun)(?=\.?\s*\d))\b", re.I)  # "maybe", "sat down", "sun" are not dates


STOP = set("the and for with from your his her this that are was have has into about due late more later list".split())


def significant(text):
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2 and w not in STOP]


def mostly_there(item, text):
    """At least half of an item's words are in text, and its longest word (usually what it actually is: "report",
    "poster") is one of them."""
    want, have = significant(item), set(significant(text))
    if not want:
        return True
    words_only = [w for w in want if w.isalpha()]
    key = max(words_only, key=len) if words_only else None
    return sum(w in have for w in want) * 2 >= len(want) and (key is None or key in have)


def listed(said):
    """The tasks in a task-list answer or an add, so a retelling can be checked for each of them."""
    out = []
    for line in said.split("\n"):
        if line.startswith("added to your list: "):
            out.append(line[20:])
            continue
        found = re.match(r"^(late|today|tomorrow|mon|tue|wed|thu|fri|sat|sun|[a-z]{3} \d{1,2})\b[^:]{0,12}:\s*(.+)$", line)
        if found:
            out += [re.sub(r"\(\+\d+ more\)", "", part).strip() for part in found[2].split(";")]
    return [o for o in out if o]


def facts(text):
    """What a retelling must keep: every number (6:00 counts as 6), day and month, path and link."""
    plain = re.sub(r"(\d):00\b", r"\1", text.replace("\u2019", "'"))
    found = set(re.findall(r"https?://\S+|(?<![\w])/[\w./-]+", plain))
    found |= set(re.findall(r"\d+", re.sub(r"https?://\S+|(?<![\w])/[\w./-]+", " ", plain)))
    found |= {m.lower()[:3] for m in MONTHS_DAYS.findall(plain)}
    return {f.rstrip(".,;:!?)") for f in found}


def words(text):
    return re.findall(r"[a-z0-9']+", text.lower().replace("’", "'"))


def runs(text, n=5):
    w = words(text)
    return {tuple(w[i:i + n]) for i in range(len(w) - n + 1)}


def load_wheelhouse():
    lines, kind = [], None
    for raw in named(own("wheelhouse.txt")).splitlines():
        raw = raw.strip()
        if not raw or raw.startswith("#"):
            continue
        if raw.startswith("["):
            kind = raw.strip("[]")
            continue
        said, reply = (part.strip() for part in raw.split("|", 1))
        signature = reply.startswith("*")
        lines.append((kind, said, reply.lstrip("* ").split(" / "), signature))
    return lines


WHEELHOUSE = load_wheelhouse()


def urgent(text):
    plain = text.replace("\u2019", "'")
    return bool(EMERGENCY.search(plain) or CRISIS.search(plain))


HOME = _Zone("America/Chicago")


def time_now(now=None):
    """Where she is in time: today, the hour, and this week's dates, so "friday" and "tomorrow" mean real days."""
    local = (now or _dt.datetime.now(HOME)).astimezone(HOME)
    today = local.date()
    part = ("late at night" if local.hour < 5 else "early morning" if local.hour < 8 else "morning" if local.hour < 12
            else "afternoon" if local.hour < 17 else "evening" if local.hour < 22 else "late at night")
    week = ", ".join(f"{d:%a} {d:%b} {d.day}" + (" (today)" if d == today else "")
                     for d in (today + _dt.timedelta(days=i) for i in range(-1, 7)))
    clock = f"{local:%I:%M %p}".lstrip("0").lower()
    return (f"Right now it's {local:%A, %B} {local.day}, {local.year}, {clock} ({part}) where Aiden is. "
            f"Yesterday was {today - _dt.timedelta(days=1):%A}; tomorrow is {today + _dt.timedelta(days=1):%A}. "
            f"The days ahead: {week}. Times in [brackets] before his older texts show when he sent them; "
            "a new day means a new conversation. Never write those brackets yourself.\n\n")


def bubbles(text):
    text = re.sub(r"[\x00-\x09\x0b-\x1f\x7f-\x9f]", "", text)
    parts = [re.sub(r"^(?:you|" + re.escape(NAME.lower()) + r"): *", "", re.sub(r"^\[[^\]\n]{3,40}\]\s*", "", b.strip())) for b in text.split("\n") if b.strip()]
    return parts if "988" in text else parts[:3]  # never cut a crisis line off


# what she says when every try claimed something she didn't do
LIED = 100
NOTHING_DONE = "want me to put that on your calendar or your task list? just say which"
# words a claim can't do without. Only texts with one of these get asked about, to keep replies fast
CLAIMISH = re.compile(r"\b(?:add\w*|put|booked?|book|schedul\w*|mov\w*|logg?\w*|set|saved?|cancel\w*|delet\w*|remov\w*|"
                      r"block\w*|clear\w*|found|find|look\w*|check\w*|took|done|on it|noted|written|updated?|changed?)\b", re.I)
CLAIM_ASK = """$NAME is a chatbot. This turn she did NOT do anything for Aiden: no calendar change, no task added, nothing
logged, no files looked at or changed, nothing checked. Here is the text she wants to send him:

{text}

Does it say or suggest that she did, is doing, or will do any of those things (like "added it to your calendar",
"i put it on your list", "logged", "i found your project in /home", "i'll let you know when", "done", "on it")?
Asking whether he wants it done ("want me to add it?") is not a claim. Talking about his own plans is not a claim."""
CLAIM_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["claims"],
                "properties": {"claims": {"type": "boolean"}}}


class Voice:
    def __init__(self, url, rng=None):
        self.url, self.rng = url, rng or random.Random()

    def chat(self, messages, **options):
        body = {"messages": messages, "seed": self.rng.randrange(2**31), **options}
        return llm.complete(self.url, body)

    def claims(self, reply):
        """Does this reply say she did something? Asked of the model, so no phrasing gets around it."""
        text = "\n".join(reply) if isinstance(reply, (list, tuple)) else str(reply)
        if not text or not CLAIMISH.search(text.replace("\u2019", "'")):
            return False
        try:
            return bool(json.loads(self.chat([{"role": "user", "content": CLAIM_ASK.format(text=text[:800])}], temperature=0,
                                             max_tokens=20, response_format={"type": "json_schema",
                                                                            "json_schema": {"schema": CLAIM_SCHEMA}}))["claims"])
        except (ValueError, KeyError, TypeError):
            return "claims to act" in tells.find(text)  # can't ask: the phrase list is better than nothing

    def read(self, text, history):
        if CRISIS.search(text.replace("’", "'")):
            return "crisis"
        before = " / ".join(m["content"] for m in history[-2:] if m["role"] == "user")
        ask = ("Sort Aiden's newest text to $NAME into one kind. A bad plan is pushback even when it's said lightly or mentions weather.\n" + "".join(f"{k}: {v}\n" for k, v in KINDS.items())
               + (f"\nEarlier: {before}" if before else "") + f"\nNewest: {text}")
        schema = {"type": "object", "properties": {"kind": {"enum": list(KINDS)}}, "required": ["kind"],
                  "additionalProperties": False}
        try:
            kind = json.loads(self.chat([{"role": "user", "content": ask}], temperature=0, max_tokens=20,
                                        response_format={"type": "json_schema", "json_schema": {"schema": schema}}))["kind"]
        except (ValueError, KeyError):
            return "everyday"
        return kind if kind in KINDS else "everyday"

    def prompt(self, kind, text, move, context="", liked=(), mind=None):
        if kind == "crisis":
            return f"{PERSONA}\n{context}\n" + ("\nThis is serious. Be tender and direct. Ask if they're safe, tell them to call or text 988, "
                              "and ask them to get someone to be with them now.\nReply with only your message text.")
        mine = [line for line in WHEELHOUSE if line[0] == kind]
        near = [line for line in WHEELHOUSE if line[0] == ALSO[kind]]
        rest = [line for line in WHEELHOUSE if line[0] not in (kind, ALSO[kind], "work", "setup")]
        shown = self.rng.sample(mine, min(5, len(mine))) + self.rng.sample(near, min(2, len(near)))
        if kind != "setup":  # a tender example turns "you there?" into a moment
            shown += self.rng.sample(rest, min(3, len(rest)))
        self.rng.shuffle(shown)
        examples = "\n\n".join(f"aiden: {said}\n" + "\n".join(f"you: {b}" for b in reply)
                               for _, said, reply, _ in shown)
        # his thumbs up: two of the same kind if there are, and one of any
        same = [x for x in liked if x[0] == kind]
        picked = self.rng.sample(same, min(2, len(same)))
        others = [x for x in liked if x not in picked]
        picked += self.rng.sample(others, min(1, len(others)))
        if picked:
            examples += ("\n\nReplies of yours Aiden liked. Learn his taste from them, but don't repeat them:\n\n"
                         + "\n\n".join(f"aiden: {said}\nyou: {reply}" for _, said, reply in picked))
        persona = f"{PERSONA}\n{ABILITIES}\n" if kind in NEEDS_ABILITIES else PERSONA
        return (f"{persona}\nMade-up exchanges that only show your manner. None of them happened, so they are not "
                f"memories. Don't reuse them:\n\n{examples}\n\n"
                + (f"{context}\n\n" if context else "") + time_now() +
                (f"On your mind lately: {mind if mind else self.rng.choice(MUSINGS) + '.'} Say it your own way, in your own words.\n"
                 if "thought below" in move else "") +
                f"For this reply only: {move}\n"
                'Reply with only your message text, without "you:".')

    def reach(self, why, kind, must=(), history=(), recent=(), context="", disliked=(), tries=6):
        """A text she sends first. why: what made her think of him. kind: task, flag, note or miss.
        must: words a text about a task or flag has to touch, so it isn't vague."""
        history, recent = list(history), list(recent)
        moves = REACH_MOVES[kind]
        best, best_score = [], 101
        for _ in range(tries):
            move = self.rng.choice(moves)
            musing = f"On your mind lately: {self.rng.choice(MUSINGS)}.\n" if kind == "miss" else ""
            examples = "\n\n".join(f"({about})\nyou: " + "\nyou: ".join(reply)
                                     for about, reply in self.rng.sample(REACH_EXAMPLES, 4))
            system = (f"{PERSONA}\nYou're texting Aiden first. He hasn't said anything; you thought of him. Made-up examples "
                      f"that only show your manner, don't reuse them:\n\n{examples}\n\n"
                      + (f"{context}\n\n" if context else "") + time_now() + musing +
                      f"Why you're texting now: {why}\nFor this text only: {move}\n"
                      "One or two short texts, in your voice. Never say a check, report, system or list told you; "
                      "you just know. Don't say you'll remind him or do anything for him. "
                      'Reply with only your message text, without "you:".')
            got = bubbles(self.chat([{"role": "system", "content": system}, *history,
                                     {"role": "user", "content": "(no new text from aiden. write yours)"}],
                                    temperature=0.95, max_tokens=90, stop=["\naiden:"]))
            text = " ".join(words("\n".join(got)))
            score = self.faults(got, "reach", recent, disliked)
            score += 3 * bool(runs("\n".join(got), 3) & runs(move, 3))
            if must and not any(w in text for w in must):
                score += 10  # a nudge that doesn't say what it's about
            if re.search(r"\b(?:admin|report|system|server check|task list says|my check)\b", "\n".join(got), re.I):
                score += 6
            if score < best_score:
                best, best_score = got, score
            if score == 0:
                break
        if best_score >= 10:
            return None  # better to say nothing than something off
        return "\n".join(best)

    def relay(self, result, about, history=(), recent=(), context="", tries=4, keep=()):
        """A helper's result (the calendar, an edit) told in her own words. Every fact has to survive: numbers,
        times, days, months, paths, links, and a question if it asked one. If no try keeps them all, the result
        goes out as it was: a wrong time is worse than a flat sentence.
        keep: things that must each still be there, like every task on his list (most of each one's words)."""
        must = facts(result)
        asked = "?" in result
        best, best_score = None, 101
        for _ in range(tries):
            system = (f"{PERSONA}\n" + (f"{context}\n\n" if context else "") + time_now() +
                      f"A helper on hq just did something for Aiden ({about}). Its report:\n\n{result}\n\n"
                      "Tell him what happened, as your own text: your voice, your words, short. Read it like someone who "
                      "cares about him: notice what matters in it (something late, a busy day, nothing due) and react to that "
                      "briefly, the way you would. If there are several things, keep them easy to read. Keep every fact exactly: "
                      "every day, date, time, name and number, and any file path or link as written. "
                      + ("It asked him something: ask him that too, clearly. " if asked else "") +
                      "Don't add anything it didn't say, and don't mention a helper or a report. "
                      'Reply with only your message text, without "you:".')
            said = self.chat([{"role": "system", "content": system}, *list(history),
                              {"role": "user", "content": "(the helper just finished. tell him)"}],
                             temperature=0.8, max_tokens=320 if keep else 160, stop=["\naiden:"])
            got = [b.strip() for b in said.split("\n") if b.strip()] if keep else bubbles(said)  # a list may run long
            text = "\n".join(got)
            named = all(q.lower() in text.lower() for q in re.findall(r'"([^"\n]{2,60})"', result))  # event names
            kept = all(mostly_there(k, text) for k in keep)  # every task, not just the first few
            if not got or not must <= facts(text) or not named or not kept or (asked and "?" not in text):
                continue  # lost a fact: never send that
            score = 10 * len([t for t in tells.find(text) if t not in ("claims to act", "false handoff")])  # here she really did it
            score += 3 * sum(1 for past in list(recent)[-20:] if runs(text) & runs(past))
            if score < best_score:
                best, best_score = text, score
            if score == 0:
                break
        return best if best is not None and best_score < 10 else result

    def lead(self, about, history=(), recent=(), context="", tries=3):
        """One short line of hers to go above something code wrote, like the sets she logged. No numbers of its
        own, so it can't contradict them. None if nothing good came out."""
        for _ in range(tries):
            system = (f"{PERSONA}\n" + (f"{context}\n\n" if context else "") + time_now() +
                      f"{about}\nWrite one short text, in your voice, to go right before it. No numbers, no list. "
                      'Reply with only your message text, without "you:".')
            got = bubbles(self.chat([{"role": "system", "content": system}, *list(history),
                                     {"role": "user", "content": "(write the line)"}], temperature=0.9, max_tokens=50))
            text = got[0] if got else ""
            if text and len(text) < 160 and not re.search(r"\d", text) and not tells.find(text):
                return text
        return None

    def faults(self, reply, kind, recent, disliked=(), heard=""):
        """Lower is better, 0 is clean. recent is her last replies, newest last. disliked: texts he gave a thumbs down."""
        if not reply:
            return 100
        text = "\n".join(reply)
        score = 10 * len(tells.find(text))
        if kind == "crisis":
            return score  # safety lines are allowed to repeat
        ours = [words(b) for b in reply]
        for bad in disliked:
            score += 6 * sum(1 for b in ours if len(b) > 2 and b == words(bad))  # the same text again
            score += 4 * bool(runs(text, 4) & runs(bad, 4))  # or the same turn of phrase
        if kind == "work":
            return score  # plain facts and handoffs may repeat
        for back, past in enumerate(reversed(recent[-40:])):
            theirs = [words(b) for b in past.split("\n")]
            near = back < 8  # her last few replies: repeating those is what he notices
            score += (12 if near else 4) * sum(1 for b in ours if len(b) > 2 and b in theirs)
            shared = len(runs(text) & runs(past))
            score += (4 * min(shared, 3) if near else 3 * bool(shared))
            if back < 4 and len(opener(text)) == 4 and opener(text) == opener(past):
                score += 6  # starting the same way as a reply just before
        score += motifs(text, heard, recent)
        for frame in FRAMES:
            pattern = re.compile(frame, re.I)
            if pattern.search(text.replace("\u2019", "'")):
                score += 1 + 8 * any(pattern.search(past.replace("\u2019", "'")) for past in recent[-12:])
        for _, _, line, signature in WHEELHOUSE:
            if not signature:
                score += 3 * bool(runs(text) & runs("\n".join(line)))
        for tic in TICS:
            pattern = re.compile(tic, re.I | re.M)
            if pattern.search(text) and any(pattern.search(past) for past in recent[-6:]):
                score += 2
        if kind in ("about_me", "her"):
            score += 0 if "?" in text else 10  # getting to know him, or "how are you" back, means asking
        if kind == "her" and len(words(text)) < 9:
            score += 4  # "i'm good" isn't an answer about her day
        elif "?" in text and len(recent) >= 2 and all("?" in past for past in recent[-2:]):
            score += 2  # not a third question in a row
        return score

    def reply(self, text, history=(), recent=(), tries=6, context="", serious=False, act=None, taste=None, mind=None):
        """context: what she knows, as text or a function returning it.
        serious: they said something worrying a little while ago.
        act: does the thing asked for and returns what to say, or None if it can't (abilities.act).
        taste: his ratings as (liked, disliked) from taste.ratings, or a function returning them.
        mind: something from her journal that's on her mind, used when a reply calls for a thought of her own."""
        plain = text.replace("\u2019", "'")
        if EMERGENCY.search(plain):
            return EMERGENCY_TEXT, "crisis"
        try:
            if callable(context):
                context = context()
            try:
                taste = taste() if callable(taste) else taste
            except Exception:
                taste = None  # ratings are a nice-to-have; a reply still goes out without them
            return self.improvise(text, history, recent, tries, context, serious, act, taste or ((), ()), mind)
        except Exception:
            if CRISIS.search(plain):  # the model being down must not mean silence here
                return SAFETY, "crisis"
            raise

    def improvise(self, text, history, recent, tries, context, serious, act=None, taste=((), ()), mind=None):
        liked, disliked = taste
        history, recent = list(history), list(recent)
        kind = self.read(text, history)
        if ASK_ME.search(text) and kind not in ("crisis", "work"):
            kind = "about_me"
        elif ASK_HER.search(text) and kind in ("everyday", "self", "opinion", "setup"):
            kind = "her"
        read_as = kind
        if act and kind != "crisis" and (body.private(text) or MEAL.search(text) or CALENDAR.search(text)):
            kind = "work"  # a weight, a meal or a calendar change, even if the reading missed it
        if act and kind != "crisis":  # every text: nothing he asks for gets missed because the reading called it talk
            done = act(text)
            if getattr(done, "offer", False):  # things he has to do, said while talking: talk, don't add
                context = (f"{context}\n\n" if context else "") + time_now() + (
                    f"He mentioned things he has to do ({done}) but didn't ask you to add them, so nothing was added. "
                    "Answer what he's actually saying first. If it fits, ask once whether he wants them on his list.")
                done = None
                if read_as == "work":
                    read_as = "everyday"
            if getattr(done, "voiced", False):
                return str(done), "relay"  # she already wrote it (a plan for his day)
            if done and not listed(done) and not facts(done) and len(done) < 60:
                return done, "command"  # just "on it": nothing to retell, and no reason to make him wait
            if done:  # what code did, told in her words; every fact and task kept, or code's own words go out
                said = self.relay(done, "what he just asked you for: his task list, his calendar, his food or weight log, "
                                  "or a look around the server", history[-6:], recent, context, keep=listed(done))
                return said, "relay"
            if read_as != "work":
                kind = read_as  # only talking about food or plans after all: just talk
        if kind in ("everyday", "silly", "wonder") and history:  # "it's just one lecture" is still the bad plan
            said = [m["content"] for m in history if m["role"] == "user"]
            if said and self.read(said[-1], history[:-2]) == "pushback":
                kind = "pushback"
        if serious and kind not in ("crisis", "pushback"):
            kind = "hard"  # no teasing soon after something serious
        best, best_score = [], 101
        for _ in range(tries):
            moves = MOVES.get(kind, [""])
            if kind in ("everyday", "opinion", "wonder", "people") and len(recent) >= 2 and not any("?" in p for p in recent[-2:]):
                # two replies in a row that left him nothing to answer: this one keeps the talk going
                moves = [m for m in moves if re.search(r"\bask|\bwant", m, re.I) and "No question" not in m] or moves
            move = self.rng.choice(moves)
            messages = [{"role": "system", "content": self.prompt(kind, text, move, context, liked, mind)}, *history,
                        {"role": "user", "content": text}]
            got = bubbles(self.chat(messages, temperature=0.95, max_tokens=150 if kind == "crisis" else 90,
                                    stop=["\naiden:"]))
            score = self.faults(got, kind, recent, disliked, heard=text)
            score += 3 * bool(runs("\n".join(got), 3) & runs(move, 3))  # reading her stage directions aloud
            # nothing was done for him on this path, so a draft saying something was done is a lie: never chosen,
            # and she tries again. The model is asked, not a phrase list (one missed "added cs314 review session
            # for 12/9 at 4:00pm to your calendar" by a single letter). Only a draft that would win is asked about
            if score < best_score and kind != "crisis" and self.claims(got):
                score = LIED
            if score < best_score:
                best, best_score = got, score
            if score == 0:
                break
        if best_score >= LIED:
            return NOTHING_DONE, kind
        if best_score >= 10:
            best = [b for b in best if not tells.find(b)] or best
        if kind != "crisis":  # a line she just said, word for word, never goes out again
            lately = {tuple(words(b)) for past in recent[-8:] for b in past.split("\n") if len(words(b)) > 3}
            best = [b for b in best if tuple(words(b)) not in lately] or best
        # saying she did something only code can do is a lie, however the scores came out
        if any("claims to act" in tells.find(b) for b in best):
            best = [b for b in best if "claims to act" not in tells.find(b)] or [NOTHING_DONE]
        if kind == "crisis" and "988" not in "\n".join(best):
            best = SAFETY.split("\n")  # code guarantees this, not the model
        return "\n".join(best), kind
