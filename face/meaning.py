"""Search by meaning: "my mom" finds the night they said "my mother". All on hq.

A small embedding model (nomic-embed-text v1.5, in its own container with no network) turns a text into 256 numbers.
Texts that mean similar things get similar numbers. The assistant's texts, notes and diary days are turned into numbers in the
background, kept next to them in her database, and deleted with them. If the model is down, everything falls back
to the word search she had before.
"""
import array
import json
import math
import os
from operator import mul

from llm import UnixHTTP

URL = os.environ.get("BOT_EMBED", "unix:/sock/embed.sock")
SIZE = 256  # the model's first 256 numbers carry most of the meaning, and keep search quick
CLOSE = 0.72  # how alike two texts must be to count. Real model: mom~mother 0.80, mom~rain 0.64


def embed(texts, query=False, timeout=30):
    """One list of SIZE numbers per text, scaled to length 1. Raises OSError when the model can't be reached."""
    if not URL or not texts:
        raise OSError("no embedding model")
    prefix = "search_query: " if query else "search_document: "  # this model wants to know which is which
    body = json.dumps({"input": [prefix + t[:2000] for t in texts]}).encode()
    conn = UnixHTTP(URL.removeprefix("unix:"), timeout)
    try:
        conn.request("POST", "/v1/embeddings", body, {"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise OSError(f"embedding model returned {response.status}")
        data = json.loads(response.read())["data"]
    except (ValueError, KeyError, TypeError) as error:
        raise OSError("unreadable answer from the embedding model") from error
    finally:
        conn.close()
    out = []
    for item in sorted(data, key=lambda d: d.get("index", 0)):
        vector = [float(x) for x in item["embedding"][:SIZE]]
        length = math.sqrt(sum(x * x for x in vector)) or 1.0
        out.append([x / length for x in vector])
    if len(out) != len(texts):
        raise OSError("embedding model skipped a text")
    return out


def pack(vector):
    return array.array("f", vector).tobytes()


def unpack(blob):
    return array.array("f", blob)


def similar(query, rows, count, floor=CLOSE):
    """rows: (ref, blob). The refs most like the query, best first, above the floor."""
    scored = []
    for ref, blob in rows:
        score = sum(map(mul, query, unpack(blob)))
        if score >= floor:
            scored.append((score, ref))
    scored.sort(reverse=True)
    return [ref for _, ref in scored[:count]]


def query(text):
    """The text's numbers, or None when the model is down."""
    try:
        return embed([text], query=True)[0]
    except OSError:
        return None


def index(store, most=300, batch=32):
    """Turns whatever has no numbers yet into numbers. Returns how many, or -1 when the model is down."""
    todo = []
    for row in store.run("select id, body from messages where who='aiden' and kind not in('command','notice','crisis') "
                         "and cast(id as text) not in (select ref from vectors where kind='text') order by id desc limit ?", most):
        if len(row["body"].split()) >= 3:  # "ok" and "lol" mean nothing on their own
            todo.append(("text", str(row["id"]), row["body"]))
    todo += [("note", str(r["id"]), r["body"]) for r in store.run(
        "select id, body from facts where cast(id as text) not in (select ref from vectors where kind='note')")]
    todo += [("day", r["date"], r["body"]) for r in store.run(
        "select date, body from diary where body!='' and date not in (select ref from vectors where kind='day')")]
    todo = todo[:most]
    done = 0
    for start in range(0, len(todo), batch):
        part = todo[start:start + batch]
        try:
            vectors = embed([t for _, _, t in part])
        except OSError:
            return -1 if not done else done
        with store.lock:
            for (kind, ref, _), vector in zip(part, vectors):
                # it may have been deleted while the model was working
                table, column = {"text": ("messages", "id"), "note": ("facts", "id"), "day": ("diary", "date")}[kind]
                if store.run(f"select 1 from {table} where cast({column} as text)=?", ref):
                    store.run("insert or replace into vectors values(?,?,?)", kind, ref, pack(vector))
                    done += 1
    return done
