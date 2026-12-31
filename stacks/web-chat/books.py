"""Audiobooks: the pages at /audiobooks. The books, covers and his place in each one live in Audiobookshelf on vault, the
storage server. This only shows them, so the iPhone apps and this page always agree on where he is.
The player is books.js. Audiobookshelf's own site stays up for fixing book details (Manage books in the ☰ menu).
"""
import html
import json
import os
import re
import urllib.error
import urllib.request

from tasks import nav

ITEM = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
RANGE = re.compile(r"bytes=\d{0,15}-\d{0,15}")
VAULT = "https://vault." + os.environ.get("HQ_NAME", "hq.example.ts.net").split(".", 1)[-1]
MANAGE = os.environ.get("WEB_BOOKS_URL", VAULT + ":8444")
MENU = (("Manage books", MANAGE),)


class NoShelf(Exception):
    """Audiobookshelf didn't answer, or refused the key."""


class Gone(Exception):
    """No such book."""


class Shelf:
    def __init__(self, url, key):
        self.url, self.key, self.library, self.lengths = url, key, None, {}

    def open(self, path, method="GET", body=None, headers=None, timeout=20):
        """The raw answer. The key goes in a header, never in a link, so it can't end up in a log or a page."""
        data = None if body is None else json.dumps(body).encode()
        ask = urllib.request.Request(self.url + path, data, {"Authorization": f"Bearer {self.key}",
                                     "Content-Type": "application/json", **(headers or {})}, method=method)
        try:
            return urllib.request.urlopen(ask, timeout=timeout)
        except urllib.error.HTTPError as error:
            error.close()
            raise (Gone if error.code in (404, 416) else NoShelf)(error.code) from None
        except OSError:
            raise NoShelf("no answer") from None

    def ask(self, path, method="GET", body=None):
        with self.open(path, method, body) as answer:
            data = answer.read()
        try:
            return json.loads(data)
        except ValueError:
            return None  # "OK" after a change

    def places(self):
        return {p["libraryItemId"]: p for p in self.ask("/api/me")["mediaProgress"] if not p.get("episodeId")}

    def books(self):
        """Every book with his place in it, by title."""
        if not self.library:
            found = [x["id"] for x in self.ask("/api/libraries")["libraries"] if x.get("mediaType") == "book"]
            if not found:
                return []
            self.library = found[0]
        try:
            items = self.ask(f"/api/libraries/{self.library}/items?limit=0&minified=1&sort=media.metadata.title")["results"]
        except Gone:
            self.library = None  # it was removed and made again
            raise NoShelf("library gone") from None
        places = self.places()
        return [summary(item, places.get(item["id"])) for item in items if not item.get("isMissing")]

    def book(self, number):
        """One book with its files and chapters. Everything the player needs is in here."""
        item = self.ask(f"/api/items/{number}?expanded=1")
        if item.get("mediaType") != "book":
            raise Gone(number)
        media, book = item["media"], summary(item, self.places().get(number))
        book["tracks"] = [{"ino": t["ino"], "start": t["startOffset"], "length": t["duration"]} for t in media["tracks"]]
        # a book without chapters gets one per file, so there's always something to jump to
        book["chapters"] = [{"title": c["title"], "start": c["start"], "end": c["end"]} for c in media["chapters"]] or [
            {"title": f"Part {i}", "start": t["start"], "end": t["start"] + t["length"]} for i, t in enumerate(book["tracks"], 1)]
        names = [c["title"] for c in book["chapters"]]
        # only the number differs, and it starts over in each file or is really a file name (01_my-book): plain numbers read better
        if len(names) > 1 and len({re.sub(r"\d+", "", n) for n in names}) == 1 and (
                len(set(names)) < len(names) or re.search(r"[_-]", names[0])):
            for i, c in enumerate(book["chapters"], 1):
                c["title"] = f"Chapter {i}"
        elif len(names) > 1 and all(re.match(r"\d+ *[-.:] *\S", n) for n in names):
            for c in book["chapters"]:  # "03 - A Title": the list is in order anyway
                c["title"] = re.sub(r"^\d+ *[-.:] *", "", c["title"])
        about = media["metadata"].get("descriptionPlain") or re.sub(r"<[^>]+>", "", media["metadata"].get("description") or "")
        book["about"] = html.unescape(about).strip()
        self.lengths[number] = book["length"]
        return book

    def save(self, number, at, finished):
        length = self.lengths.get(number) or self.book(number)["length"]
        if not length:
            raise Gone(number)
        at = length if finished else min(at, length)
        self.ask(f"/api/me/progress/{number}", "PATCH", {
            "currentTime": at, "duration": length, "progress": 1 if finished else at / length, "isFinished": finished})


def summary(item, place):
    media, place = item["media"], place or {}
    about, length = media["metadata"], media.get("duration") or 0
    finished = bool(place.get("isFinished"))
    return {"id": item["id"], "title": about.get("title") or "Untitled", "author": about.get("authorName") or "",
            "reader": about.get("narratorName") or "", "length": length, "finished": finished,
            "at": 0 if finished else min(place.get("currentTime") or 0, length), "updated": place.get("lastUpdate") or 0,
            "hidden": bool(place.get("hideFromContinueListening")),
            "cover": f"/audiobooks/cover/{item['id']}?v={item.get('updatedAt', 0)}" if media.get("coverPath") else ""}


def span(seconds):
    minutes = max(1, round(seconds / 60))
    hours, minutes = divmod(minutes, 60)
    return " ".join(p for p in (f"{hours} hr" if hours else "", f"{minutes} min" if minutes else "") if p)


def clock(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"


def state_of(book):
    if book["finished"]:
        return "Finished"
    return f"{span(book['length'] - book['at'])} left" if book["at"] else span(book["length"])


def cover(book, kind=""):
    title = html.escape(book["title"], quote=True)
    if book["cover"]:
        return f'<span class="cover {kind}"><img src="{html.escape(book["cover"], quote=True)}" alt="" loading="lazy"></span>'
    return f'<span class="cover blank {kind}" aria-hidden="true"><b>{title}</b><i>{html.escape(book["author"])}</i></span>'


def bar(book):
    return f'<div class="line"><i style="width:{100 * book["at"] / (book["length"] or 1):.1f}%"></i></div>'


PLAY = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5.5v13l10.5-6.5z" fill="currentColor"/></svg>'
PAUSE = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5.5v13M16 5.5v13" stroke="currentColor" stroke-width="3.5"/></svg>'
ARROW = ('<svg viewBox="0 0 24 24" aria-hidden="true"><g{}><path d="M12 4.5a8 8 0 1 0 8 8" fill="none" stroke="currentColor" '
         'stroke-width="1.6" stroke-linecap="round"/><path d="M11.5 1.5l3.5 3-3.5 3z" fill="currentColor"/></g>'
         '<text x="12" y="15.4" text-anchor="middle" font-size="7.5" font-weight="600" fill="currentColor">30</text></svg>')
AHEAD, BACK = ARROW.format(""), ARROW.format(' transform="matrix(-1 0 0 1 24 0)"')
STEP = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 6.5v11l8-5.5z" fill="currentColor"/><path d="M17 6.5v11" stroke="currentColor" stroke-width="2"/></svg>'


def player():
    """Stays at the bottom while he moves between pages: books.js swaps <main> and leaves this alone."""
    speeds = "".join(f'<option value="{s}"{" selected" if s == "1" else ""}>{s}×</option>'
                     for s in ("0.8", "0.9", "1", "1.1", "1.2", "1.3", "1.5", "1.75", "2", "2.5", "3"))
    naps = "".join(f'<option value="{v}">{t}</option>' for v, t in (
        ("", "Sleep"), ("5", "5 min"), ("15", "15 min"), ("30", "30 min"), ("45", "45 min"), ("60", "1 hour"), ("end", "End of chapter")))
    return ('<section id="player" aria-label="Player" hidden>'
            '<div class="scrub"><span id="gone">0:00</span>'
            '<input type="range" id="seek" min="0" max="1" step="1" value="0" aria-label="Place in this chapter"><span id="left">0:00</span></div>'
            '<a id="what" href="/audiobooks"><span class="cover blank" id="art"></span><span><b id="title"></b><i id="chapter"></i></span></a>'
            f'<div class="keys"><button id="prev" class="step" aria-label="Previous chapter">{STEP}</button>'
            f'<button id="back" aria-label="Back 30 seconds">{BACK}</button>'
            f'<button id="toggle" aria-label="Play"><span class="on">{PLAY}</span><span class="off">{PAUSE}</span></button>'
            f'<button id="ahead" aria-label="Ahead 30 seconds">{AHEAD}</button>'
            f'<button id="next" class="step" aria-label="Next chapter">{STEP}</button></div>'
            f'<div class="more"><select id="speed" aria-label="Speed">{speeds}</select><select id="nap" aria-label="Sleep timer">{naps}</select></div>'
            '<p id="trouble" role="status" hidden></p></section>'
            '<script src="/audiobooks/books.js" defer></script>')


def top():
    return "<main>" + nav("Audiobooks", "Audiobooks", "/audiobooks/logout", MENU, "Audiobooks")


def play(book, words):
    return f'<button class="play" data-play="{book["id"]}">{PLAY}<span>{words}</span></button>'


def home_body(books):
    out = [top()]
    going = sorted((b for b in books if b["at"] and not b["hidden"]), key=lambda b: -b["updated"])[:3]
    if going:
        out.append('<h2>Continue listening</h2><div class="going">')
        for i, b in enumerate(going):
            out.append(f'<article class="{"first" if not i else "other"}"><a href="/audiobooks/book/{b["id"]}" tabindex="-1">{cover(b)}</a><div>'
                       f'<h3><a href="/audiobooks/book/{b["id"]}">{html.escape(b["title"])}</a></h3>'
                       f'<p>{html.escape(b["author"])}</p>{bar(b)}<p class="note">{state_of(b)}</p>{play(b, "Continue")}</div></article>')
        out.append("</div>")
    if not books:
        out.append(f'<p class="empty">No books yet. Put them in the Audiobooks folder on the network drive, one folder per book. '
                   f'If they\'re there, check <a href="{MANAGE}">Audiobookshelf</a> has a library.</p></main>')
        return "".join(out)
    out.append(f'<div class="all"><h2>All books</h2><input type="search" id="find" placeholder="Search" aria-label="Search books" autocomplete="off"></div>'
               '<ul class="shelf">')
    for b in books:
        words = html.escape(f'{b["title"]} {b["author"]} {b["reader"]}'.lower(), quote=True)
        out.append(f'<li data-words="{words}"><a href="/audiobooks/book/{b["id"]}">{cover(b)}{bar(b) if b["at"] else ""}'
                   f'<b>{html.escape(b["title"])}</b><i>{html.escape(b["author"])}</i><i class="note">{state_of(b)}</i></a></li>')
    out.append('</ul><p class="empty" id="none" hidden>No books match.</p></main>')
    return "".join(out)


def book_body(book):
    number, at = book["id"], book["at"]
    here = next((i for i, c in enumerate(book["chapters"]) if c["start"] <= at < c["end"]), 0) if at else -1
    words = "Listen again" if book["finished"] else "Continue" if at else "Listen"
    facts = [span(book["length"])] + ([f'Read by {html.escape(book["reader"])}'] if book["reader"] else [])
    out = [top(), f'<div class="book" data-book="{number}">{cover(book, "big")}<div><h2>{html.escape(book["title"])}</h2>'
                  f'<p>{html.escape(book["author"])}</p><p class="note">{" · ".join(facts)}</p>']
    where = f'{html.escape(book["chapters"][here]["title"])}, {state_of(book)}' if at else state_of(book) if book["finished"] else ""
    # books.js keeps this moving while it plays
    out.append(f'<div class="place"{"" if where else " hidden"}>{bar(book)}<p class="note where">{where}</p></div>')
    mark = ("0", "Mark not finished") if book["finished"] else ("1", "Mark finished")
    out.append(f'<div class="acts">{play(book, words)}<form method="post" action="/audiobooks/finished">'
               f'<input type="hidden" name="id" value="{number}"><button name="value" value="{mark[0]}">{mark[1]}</button></form></div>')
    if book["about"]:
        parts = "".join(f"<p>{html.escape(p.strip())}</p>" for p in re.split(r"\n+", book["about"]) if p.strip())
        out.append(f'<div class="about">{parts}</div>' if len(book["about"]) < 420
                   else f'<details class="about"><summary>About this book</summary>{parts}</details>')
    out.append('</div></div><h2>Chapters</h2><ol class="chapters">')
    for i, c in enumerate(book["chapters"]):
        kind = "now" if i == here else "past" if i < here or book["finished"] else ""
        out.append(f'<li class="{kind}"><button data-play="{number}" data-at="{c["start"]:.3f}"><span>{html.escape(c["title"])}</span>'
                   f'<time>{clock(c["end"] - c["start"])}</time></button></li>')
    out.append("</ol></main>")
    return "".join(out)


def trouble_body(words):
    return f'{top()}<p class="bad">{words}</p></main>'


CSS = """main{max-width:52rem;margin:auto;padding:2.5rem 1.5rem 4rem}
body.playing main{padding-bottom:14rem}
h2{margin:0 0 1rem;font-size:.875rem;font-weight:600}
h3{margin:0;font-size:1rem;font-weight:600;line-height:1.35}
h3 a{text-decoration:none}h3 a:hover{text-decoration:underline}
p{margin:0}.note,.empty{color:#777}.note{font-size:.8rem}
.going a{text-decoration:none}
.cover{display:block;position:relative;aspect-ratio:1;overflow:hidden;background:#f2f2f2;border-radius:3px}
.cover img{display:block;width:100%;height:100%;object-fit:cover}
.blank{display:flex;flex-direction:column;justify-content:space-between;padding:.8rem;line-height:1.3}
.blank b{font-weight:600;font-size:.95rem;overflow-wrap:anywhere}.blank i{font-style:normal;font-size:.75rem;color:#777}
.line{height:2px;margin:.6rem 0 .5rem;background:#e5e5e5}.line i{display:block;height:100%;background:#111}
.play{display:inline-flex;align-items:center;gap:.35rem;padding:.5rem 1.15rem .5rem .8rem;border-radius:2rem;background:#111;color:#fff;
font-size:.9375rem;line-height:1.5rem}
.play svg{width:1.25rem;height:1.25rem}.play:hover{text-decoration:none;opacity:.85}
button:focus-visible,select:focus-visible,.shelf a:focus-visible{outline:2px solid #111;outline-offset:3px}
.going{display:grid;grid-template-columns:1fr 1fr;gap:1.5rem 2rem;margin-bottom:3rem}
.going article{display:grid;grid-template-columns:5.5rem 1fr;gap:1.1rem;align-items:start;font-size:.875rem}
.going .first{grid-column:1/-1;grid-template-columns:11rem 1fr;gap:1.75rem;align-items:center;font-size:.9375rem}
.going .first h3{font-size:1.5rem;letter-spacing:-.015em}.going .first .line{margin:1.1rem 0 .5rem}
.going .first .play{margin-top:1.1rem}.going .other .play{padding:0;background:none;color:inherit;font-size:.875rem}
.going .other .play svg{width:1rem;height:1rem;margin-left:-.2rem}
.going .blank{padding:.6rem}.going .other .blank b{font-size:.7rem}.going .other .blank i{display:none}
.all{display:flex;align-items:baseline;gap:2rem;margin-bottom:1.25rem}.all h2{margin:0 auto 0 0}
.all input:not([type=checkbox]){width:14rem;padding:.3rem 0;font-size:.875rem;border-color:#d4d4d4;-webkit-appearance:none;appearance:none}
.shelf{display:grid;grid-template-columns:repeat(auto-fill,minmax(10rem,1fr));gap:2rem 1.5rem;margin:0;padding:0;list-style:none}
.shelf li[hidden]{display:none}.shelf a{display:block;text-decoration:none;font-size:.875rem;line-height:1.4}
.shelf a>b{display:block;margin-top:.65rem;font-weight:600}.shelf .line+b{margin-top:0}
.shelf a>i{display:block;font-style:normal}.shelf a:hover>b{text-decoration:underline;text-underline-offset:.2em}
.book{display:grid;grid-template-columns:17rem 1fr;gap:2.25rem;align-items:start;margin-bottom:3rem}
.book h2{margin:0 0 .25rem;font-size:1.75rem;line-height:1.2;letter-spacing:-.02em}
.book .big b{font-size:1.4rem;line-height:1.2}.book .big i{font-size:.875rem}.book .big{border-radius:4px}.big.blank{padding:1.25rem}
.book p+.note{margin-top:.35rem}.place{margin-top:1.25rem}
.acts{display:flex;align-items:center;gap:1.5rem;margin:1.25rem 0 1.5rem;font-size:.875rem}.acts form button{color:#777}
.about{font-size:.9375rem;line-height:1.6}.about p{margin:.6rem 0 0}.about summary{cursor:pointer;font-size:.875rem}
.chapters{margin:0;padding:0;list-style:none}.chapters li{border-top:1px solid #e5e5e5}.chapters li:last-child{border-bottom:1px solid #e5e5e5}
.chapters button{display:flex;gap:1rem;justify-content:space-between;width:100%;padding:.7rem 0;text-align:left;font-size:.9375rem}
.chapters time{flex:none;color:#777;font-size:.875rem;font-variant-numeric:tabular-nums}
.chapters .past{color:#777}.chapters .now button{font-weight:600}.chapters .now time{font-weight:400}
#player{position:fixed;inset:auto 0 0;z-index:20;display:grid;grid-template-columns:1fr auto 1fr;gap:.5rem 1.5rem;align-items:center;
padding:.65rem max(1.5rem,calc(50vw - 24.5rem)) calc(.8rem + env(safe-area-inset-bottom));background:#fff;border-top:1px solid #e5e5e5}
#player[hidden],#trouble[hidden]{display:none}
.scrub{grid-column:1/-1;display:flex;align-items:center;gap:.75rem;font-size:.75rem;color:#777;font-variant-numeric:tabular-nums}
.scrub span{min-width:3.1rem}.scrub span:last-child{text-align:right}
#seek{--at:0%;flex:1;height:1.25rem;margin:0;padding:0;border:0;-webkit-appearance:none;appearance:none;cursor:pointer;
background:linear-gradient(#111,#111) 0 50%/var(--at) 2px no-repeat,linear-gradient(#d4d4d4,#d4d4d4) 0 50%/100% 2px no-repeat}
#seek::-webkit-slider-thumb{-webkit-appearance:none;width:12px;height:12px;border-radius:50%;background:#111}
#seek::-moz-range-thumb{width:12px;height:12px;border:0;border-radius:50%;background:#111}
#what{display:flex;align-items:center;gap:.8rem;min-width:0;text-decoration:none;font-size:.8125rem;line-height:1.35}
#what>span:last-child{min-width:0}#art{flex:none;width:2.75rem;padding:0}
#what b,#what i{display:block;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}#what b{font-weight:600}#what i{font-style:normal;color:#777}
.keys{display:flex;align-items:center;gap:1rem}.keys button{display:block;line-height:0}.keys button:hover{opacity:.7}
.keys svg{width:1.9rem;height:1.9rem}.keys .step svg{width:1.4rem;height:1.4rem}#prev svg{transform:scaleX(-1)}
#toggle{padding:.45rem;border-radius:50%;background:#111;color:#fff}#toggle svg{width:1.7rem;height:1.7rem}
#player.busy #toggle{animation:busy 1.2s ease-in-out infinite}@keyframes busy{50%{opacity:.35}}
@media (prefers-reduced-motion:reduce){#player.busy #toggle{animation:none;opacity:.5}}
#toggle .off,#player.on #toggle .on{display:none}#player.on #toggle .off{display:inline}
.more{display:flex;justify-content:flex-end;gap:1.1rem}
.more select{max-width:7.5rem;padding:.25rem 0;border:0;background:#fff;color:#111;font:inherit;font-size:.8125rem;cursor:pointer;-webkit-appearance:none;appearance:none;text-align:right;field-sizing:content}
#trouble{grid-column:1/-1;font-size:.8rem;color:#a65050;text-align:center}
@media (max-width:44rem){.going,.book{grid-template-columns:1fr}.going .first{grid-template-columns:7.5rem 1fr;gap:1.1rem}.going .first h3{font-size:1.15rem}
.shelf{grid-template-columns:1fr 1fr;gap:1.75rem 1.1rem}.all input:not([type=checkbox]){width:9rem;font-size:1rem}
.book{gap:1.5rem}.big{width:min(17rem,75vw);margin:auto}.book h2{font-size:1.5rem}
#player{grid-template-columns:1fr auto;gap:.6rem 1rem;padding-left:1.25rem;padding-right:1.25rem}.keys{grid-column:1/-1;grid-row:3;justify-content:center;gap:1.75rem}
.keys svg{width:2.3rem;height:2.3rem}.more select{font-size:1rem;max-width:6rem}}"""
