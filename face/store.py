"""Everything the assistant keeps: the archive, what she remembers and what's waiting to be sent.

One SQLite file under /srv/hq/private. Its contents never go to a log, and never to Claude.
"""
import json
import re
import secrets
import sqlite3
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from own import USER

SCHEMA = """
create table if not exists meta(key text primary key, value text);
create table if not exists messages(
  id integer primary key, event text unique, room text not null, who text not null,
  body text not null, at real not null, kind text default '',
  answered integer default 0, sent integer default 1, learned integer default 0);
create table if not exists replies(message integer, reply integer);
create table if not exists sources(fact integer, message integer);
create table if not exists facts(id integer primary key autoincrement, kind text, body text, at real);
create table if not exists feedback(event text, target text, key text, at real);
create virtual table if not exists search using fts5(body);
create table if not exists diary(date text primary key, body text not null, at real not null);
create table if not exists vectors(kind text not null, ref text not null, vec blob not null, primary key(kind, ref));
"""
ZONE = ZoneInfo("America/Chicago")
ME = USER  # how her own texts are marked in the archive
COMMON = set("""a an and are as at be been but by can could did do does for from get go going got had has have hey hi how i
if im i'm in is it its it's just like lol me my not now of ok okay on or really so that thats that's the them then there they
this to too was we were what whats when where which who why will with would you your youre you're yeah about out up some
think know remember tell said say dont don't aiden""".split()) | {USER}


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.db.execute("pragma secure_delete=on")  # forgotten means gone from the file
        self.db.executescript(SCHEMA)
        self.db.execute("insert into search(search, rank) values('secure-delete', 1)")
        columns = [c[1] for c in self.db.execute("pragma table_info(facts)")]
        if "due" not in columns:  # the day an open note happens, YYYY-MM-DD, and whether she's asked about it
            self.db.execute("alter table facts add column due text")
            self.db.execute("alter table facts add column asked integer not null default 0")
        if not self.get("id"):
            self.put("id", secrets.token_hex(4))

    def run(self, sql, *args):
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def get(self, key):
        rows = self.run("select value from meta where key=?", key)
        return rows[0][0] if rows else None

    def put(self, key, value):
        self.run("insert or replace into meta values(?,?)", key, value)

    def heard(self, event, room, body, at, kind=""):
        with self.lock:
            cur = self.db.execute(
                "insert or ignore into messages(event,room,who,body,at,kind) values(?,?,'aiden',?,?,?)",
                (event, room, body, at, kind))
            if cur.rowcount:
                self.db.execute("insert into search(rowid,body) values(?,?)", (cur.lastrowid, body))

    def undiary(self, at):
        """That day's diary entry was written from texts that changed, so it goes and is rewritten from what's left."""
        date = datetime.fromtimestamp(at, ZONE).date().isoformat()
        self.run("delete from diary where date=?", date)
        self.run("delete from vectors where kind='day' and ref=?", date)

    def edited(self, event, body):
        with self.lock:
            for row in self.run("select id, at from messages where event=? and who='aiden'", event):
                self.undiary(row["at"])
                self.run("delete from vectors where kind='text' and ref=?", str(row["id"]))
                self.run("update messages set body=? where id=?", body, row["id"])
                self.run("update search set body=? where rowid=?", body, row["id"])

    def removed(self, event):
        """A deleted text is forgotten, along with anything she learned from it."""
        with self.lock:
            for row in self.run("select id, at from messages where event=?", event):
                self.undiary(row["at"])
                self.run("delete from vectors where kind='text' and ref=?", str(row["id"]))
                for r in self.run("select fact from sources where message=?", row["id"]):
                    self.run("delete from vectors where kind='note' and ref=?", str(r["fact"]))
                self.unprofile({r["fact"] for r in self.run("select fact from sources where message=?", row["id"])})
                self.run("delete from facts where id in (select fact from sources where message=?)", row["id"])
                self.run("delete from sources where message=?", row["id"])
                self.run("delete from search where rowid=?", row["id"])
                # her answer often repeats what they said, so it goes too
                self.run("delete from messages where id in (select reply from replies where message=?)", row["id"])
                self.run("delete from replies where message=?", row["id"])
                self.run("delete from messages where id=?", row["id"])
            self.run("delete from feedback where event=?", event)

    def waiting(self):
        return self.run("select * from messages where who='aiden' and answered=0 order by id")

    def answer(self, rows, replies, kind, room):
        """In one transaction, so a power cut can't lose or double a reply."""
        with self.lock:
            self.db.execute("begin")
            try:
                for row in rows:
                    self.db.execute("update messages set answered=1, kind=? where id=?", (kind, row["id"]))
                for body in replies:
                    number = self.db.execute(
                        "insert into messages(room,who,body,at,kind,answered,sent) values(?,?,?,?,?,1,0)",
                        (room, ME, body, time.time(), kind)).lastrowid
                    for row in rows:
                        self.db.execute("insert into replies values(?,?)", (row["id"], number))
                self.db.execute("commit")
            except BaseException:
                self.db.execute("rollback")
                raise

    def unsent(self):
        return self.run("select * from messages where who=? and sent=0 order by id", ME)

    def was_sent(self, number, event):
        self.run("update messages set sent=1, event=? where id=?", event, number)

    def history(self, before, count=24, chars=7000):
        rows = self.run("select * from messages where id<? and kind not in('command','notice') "
                        "and (who=? or answered=1) order by id desc limit ?", before, ME, count)
        kept, used = [], 0
        for row in rows:
            used += min(len(row["body"]), 1500)
            if used > chars:
                break
            kept.append(row)
        return kept[::-1]

    def recent_replies(self, before):
        groups, last = [], None
        for row in self.run("select * from messages where id<? and kind not in('command','notice') "
                            "order by id desc limit 160", before)[::-1]:
            if row["who"] == ME:
                if last == ME:
                    groups[-1] += "\n" + row["body"]
                else:
                    groups.append(row["body"])
            last = row["who"]
        return groups[-40:]

    def recall(self, text, before, count=3):
        """Older texts of Aiden's that share words with this one."""
        found = list(dict.fromkeys(w for w in re.findall(r"[a-z0-9']{3,}", text.lower()) if w not in COMMON))[:12]
        if not found:
            return []
        return self.run(
            "select m.* from search join messages m on m.id=search.rowid where search match ? and m.id<? "
            "and m.kind not in('command','notice','crisis') order by bm25(search) limit ?",
            " OR ".join(f'"{w}"' for w in found), before, count)

    def facts(self):
        return self.run("select * from facts order by id")

    def remember(self, kind, body, sources, due=None):
        with self.lock:
            number = self.db.execute("insert into facts(kind,body,at,due) values(?,?,?,?)",
                                     (kind, body, time.time(), due)).lastrowid
            for message in sources:
                self.run("insert into sources values(?,?)", number, message)
            return number

    def profile(self):
        """{"built": time, "sections": [{"name", "lines": [{"text", "notes": [fact ids]}]}]} or None."""
        try:
            return json.loads(self.get("profile") or "null")
        except ValueError:
            return None

    def set_profile(self, profile):
        self.put("profile", json.dumps(profile))

    def unprofile(self, numbers):
        """Every profile line that came from these notes goes with them, right away."""
        numbers = set(numbers)
        with self.lock:
            profile = self.profile()
            if not profile or not numbers:
                return
            for section in profile["sections"]:
                section["lines"] = [l for l in section["lines"] if not numbers & set(l["notes"])]
            profile["sections"] = [s for s in profile["sections"] if s["lines"]]
            self.set_profile(profile)

    def forget(self, number):
        with self.lock:
            self.unprofile({number})
            self.run("delete from vectors where kind='note' and ref=?", str(number))
            found = bool(self.run("select 1 from facts where id=?", number))
            self.run("delete from facts where id=?", number)
            self.run("delete from sources where fact=?", number)
            return found
