"""What Aiden thought of her replies: a 👍 or 👎 on one of her texts, from the chat page or Element.

Only reads the feedback table the bot already keeps (a reaction he takes back is deleted from it). Nothing new is
stored, nothing is logged, and none of it leaves hq. Liked replies show her his taste as examples; a new reply
that sounds like a disliked one counts against itself.
"""
from own import USER

GOOD = {"👍", "❤️", "❤", "⭐"}  # ⭐ and 🤖 are what !help used to suggest
BAD = {"👎", "🤖"}


def ratings(store, most=300):
    """(liked, disliked): liked is [(kind, what he said, her text)], disliked is [her text]. Newest first."""
    rows = store.run(
        "select f.key, f.target, m.body, m.kind, "
        "(select group_concat(h.body, char(10)) from replies r join messages h on h.id=r.message where r.reply=m.id) said "
        "from feedback f join messages m on m.event=f.target "
        "where m.who=? and m.kind not in ('command','notice','crisis') order by f.at", USER)
    latest = {}
    for row in rows:  # rated twice: the last one counts
        if row["key"] in GOOD | BAD:
            latest.pop(row["target"], None)
            latest[row["target"]] = row
    newest = list(latest.values())[::-1][:most]
    liked = [(r["kind"], (r["said"] or "")[-300:], r["body"]) for r in newest if r["key"] in GOOD and r["said"]]
    disliked = [r["body"] for r in newest if r["key"] in BAD]
    return liked, disliked
