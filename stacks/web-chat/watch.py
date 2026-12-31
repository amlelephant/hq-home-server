"""Media: the movies and shows pages at /watch. Jellyfin on vault, the storage server, keeps the library and the place in each one, so
its TV apps carry on where this page stopped when they use the same account. That account is an ordinary one: install.sh refuses one
that could change settings or delete anything.
The player is watch.js. It plays the files as they are. What a browser can't play opens in Jellyfin's own site, which can convert.
"""
import datetime as dt
import html
import os
import re
from urllib.parse import urlencode

import vault
from books import PAUSE, PLAY
from photos import file_size, icon
from tasks import nav

MANAGE = os.environ.get("WEB_WATCH_URL", "https://vault." + os.environ.get("HQ_NAME", "hq.example.ts.net").split(".", 1)[-1])
MENU = (("Manage media", MANAGE),)
ITEM = re.compile(r"[0-9a-f]{32}")
TICKS = 10_000_000  # Jellyfin counts time in these, per second
# how a browser is asked "can you play this?"
VIDEO = {"h264": "avc1.640028", "hevc": "hvc1.1.6.L120.90", "av1": "av01.0.08M.08", "vp9": "vp09.00.40.08"}
AUDIO = {"aac": "mp4a.40.2", "mp3": "mp3", "ac3": "ac-3", "eac3": "ec-3", "opus": "opus", "flac": "flac"}


class Watch(vault.Store):
    missing = (400, 404, 416)

    def __init__(self, url, key):
        super().__init__(url, {"Authorization": f'MediaBrowser Token="{key}"', "Accept": 'application/json;profile="PascalCase"'})

    def items(self, path, **ask):
        return (self.ask(f"{path}?{urlencode(ask)}") or {}).get("Items") or []

    def library(self):
        """(movies, shows), by name."""
        every = [title(i) for i in self.items("/Items", Recursive="true", IncludeItemTypes="Movie,Series", SortBy="SortName")]
        return [t for t in every if not t["show"]], [t for t in every if t["show"]]

    def going(self):
        """What to carry on with: half-watched things, then the next episode of shows that were started."""
        half = [title(i) for i in self.items("/UserItems/Resume", MediaTypes="Video", Limit=8, Fields="MediaSources")]
        shows = {t["series"] for t in half if t["series"]}
        after = [title(i) for i in self.items("/Shows/NextUp", Limit=8, Fields="MediaSources", EnableResumable="false")]
        return (half + [t for t in after if t["series"] not in shows])[:8]

    def title(self, number):
        got = self.ask(f"/Items/{number}")
        if not got or got.get("Type") not in ("Movie", "Series", "Episode"):
            raise vault.Gone(number)
        return title(got)

    def episodes(self, series):
        return [title(i) for i in self.items(f"/Shows/{series}/Episodes", Fields="Overview,MediaSources") if i.get("LocationType") != "Virtual"]

    def state(self, number):
        """What the player needs besides the file."""
        t = self.title(number)
        after = None
        if t["series"]:
            all_of_it = self.episodes(t["series"])
            i = next((i for i, e in enumerate(all_of_it) if e["id"] == number), None)
            after = all_of_it[i + 1] if i is not None and i + 1 < len(all_of_it) else None
        return {"id": number, "title": t["showname"] or t["name"], "sub": f'{t["code"]} · {t["name"]}' if t["code"] else "", "length": t["length"],
                "words": t["words"], "next": {"id": after["id"], "name": f'{after["code"]} · {after["name"]}', "kind": after["kind"], "at": after["at"]} if after else None}

    def save(self, number, at, finished):
        if finished:
            return self.watched(number, True)
        now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        # a few seconds in doesn't count as started. "Watched" is left alone, so seeing something again doesn't undo it
        self.ask(f"/UserItems/{number}/UserData", "POST", {"PlaybackPositionTicks": int(at * TICKS) if at >= 20 else 0, "LastPlayedDate": now})

    def watched(self, number, yes):
        self.ask(f"/UserPlayedItems/{number}", "POST" if yes else "DELETE")


def title(i):
    """One movie, show or episode, as the pages use it."""
    mine, source = i.get("UserData") or {}, (i.get("MediaSources") or [{}])[0]
    episode, show = i["Type"] == "Episode", i["Type"] == "Series"
    season, number = i.get("ParentIndexNumber"), i.get("IndexNumber")
    length, at = (i.get("RunTimeTicks") or 0) / TICKS, (mine.get("PlaybackPositionTicks") or 0) / TICKS
    path = (source.get("Path") or "").replace("\\", "/")
    return {
        "id": i["Id"], "name": i.get("Name") or "Untitled", "show": show, "year": i.get("ProductionYear"), "rating": i.get("OfficialRating") or "",
        "about": i.get("Overview") or "", "genres": i.get("Genres") or [], "length": length, "at": 0 if show else at, "watched": bool(mine.get("Played")),
        "cast": [(p.get("Name") or "", p.get("Role") or "") for p in i.get("People") or [] if p.get("Type") == "Actor"][:12],
        "by": [p.get("Name") or "" for p in i.get("People") or [] if p.get("Type") == "Director"][:3],
        "series": i.get("SeriesId") if episode else None, "showname": i.get("SeriesName") or "" if episode else "", "season": season if season is not None else 1,
        "code": (f"S{season} E{number}" if season is not None and number is not None else "Episode") if episode else "",
        "poster": (i.get("ImageTags") or {}).get("Primary"),
        # a wide picture: an episode's own, otherwise the movie's or show's backdrop
        "wide": (f'/watch/still/{i["Id"]}' if episode and (i.get("ImageTags") or {}).get("Primary") else f'/watch/wide/{i["Id"]}' if i.get("BackdropImageTags")
                 else f'/watch/wide/{i["ParentBackdropItemId"]}' if i.get("ParentBackdropItemId") else ""),
        "kind": kind(source), "size": source.get("Size") or 0, "file": path.rsplit("/", 1)[-1],
        "words": [{"index": s["Index"], "name": s.get("Title") or s.get("LocalizedLanguage") or s.get("Language") or "Subtitles", "lang": (s.get("Language") or "und")[:8]}
                  for s in source.get("MediaStreams") or [] if s.get("Type") == "Subtitle" and s.get("IsTextSubtitleStream")]}


def kind(source):
    """The file's type the way browsers name it, or "" for what none of them plays."""
    streams = source.get("MediaStreams") or []
    video = next((s for s in streams if s.get("Type") == "Video"), None)
    sound = next((s for s in streams if s.get("Type") == "Audio"), None)
    box = {"mp4": "video/mp4", "m4v": "video/mp4", "mov": "video/mp4", "webm": "video/webm"}.get((source.get("Container") or "").split(",")[0])
    if not box or not video or video.get("Codec") not in VIDEO or sound and sound.get("Codec") not in AUDIO:
        return ""
    if video["Codec"] == "h264" and (video.get("BitDepth") or 8) > 8:
        return ""
    return f'{box}; codecs="{VIDEO[video["Codec"]]}{", " + AUDIO[sound["Codec"]] if sound else ""}"'


def span(seconds):
    m = max(1, round(seconds / 60))
    return f"{m // 60} hr {m % 60} min" if m >= 60 and m % 60 else f"{m // 60} hr" if m >= 60 else f"{m} min"


def esc(words):
    return html.escape(str(words), quote=True)


def top(name="Media", here="Media"):
    return "<main>" + nav(name, "Media", "/watch/logout", MENU, here)


def bar(t):
    return f'<span class="line"><i style="width:{min(100, 100 * t["at"] / t["length"]):.1f}%"></i></span>' if t["at"] and t["length"] else ""


def starts(t, at=None):
    """What a button needs to start the player straight from the tap: iPhones don't allow it after waiting for an answer."""
    return f'data-play="{t["id"]}" data-at="{t["at"] if at is None else at:.0f}" data-kind="{esc(t["kind"])}"'


def play(t, words):
    # watch.js shows one of the two, depending on whether this browser can play the file
    return (f'<button class="play" {starts(t)}>{PLAY}<span>{words}</span></button>'
            f'<a class="play other" href="{MANAGE}/web/#/details?id={t["id"]}" hidden>{PLAY}<span>Open in Jellyfin</span></a>')


def poster(t):
    name = f'<span class="blank">{html.escape(t["name"])}</span>'
    return f'<span class="poster">{name if not t["poster"] else ""}{picture(t) if t["poster"] else ""}{"" if t["show"] else bar(t)}</span>'


def picture(t):
    return f'<img src="/watch/poster/{t["id"]}?v={esc(t["poster"])[:40]}" alt="" loading="lazy">'


def shelf(name, items):
    out = [f'<section class="group"><h2>{name}</h2><ul class="shelf">']
    for t in items:
        note = " · ".join(str(x) for x in (t["year"], "Watched" if t["watched"] else "") if x)
        out.append(f'<li data-words="{esc(t["name"].lower())}"><a href="/watch/title/{t["id"]}">{poster(t)}<b>{html.escape(t["name"])}</b>'
                   f'<i class="note">{note}</i></a></li>')
    return "".join(out) + "</ul></section>"


def home_body(store):
    (movies, shows), going = store.library(), store.going()
    if not movies and not shows:
        return (f'{top()}<p class="empty">Nothing here yet. Put movies in the Movies folder on the network drive, one folder each, and shows in Shows. '
                f'They turn up here once <a href="{MANAGE}">Jellyfin</a> has found them.</p></main>')
    out = [top(), '<div class="tools"><input type="search" id="find" placeholder="Search" aria-label="Search movies and shows" autocomplete="off"></div>']
    if going:
        out.append('<section id="going"><h2>Continue watching</h2><div class="row">')
        for t in going:
            name, left = t["showname"] or t["name"], f'{span(t["length"] - t["at"])} left' if t["at"] else span(t["length"])
            note = f'{t["code"]} · {left}' if t["code"] else left
            face = f'<img src="{t["wide"]}" alt="">' if t["wide"] else ""
            out.append(f'<article><button class="wide" {starts(t)} aria-label="Play {esc(name)}">{face}<span class="dot">{PLAY}</span>{bar(t)}</button>'
                       f'<a href="/watch/title/{t["series"] or t["id"]}"><b>{html.escape(name)}</b><i class="note">{html.escape(note)}</i></a></article>')
        out.append("</div></section>")
    out += [shelf("Movies", movies) if movies else "", shelf("Shows", shows) if shows else ""]
    return "".join(out) + '<p class="empty" id="none" hidden>Nothing matches.</p></main>'


def mark(t, what=""):
    return (f'<form method="post" action="/watch/watched"><input type="hidden" name="id" value="{t["id"]}"><button name="value" '
            f'value="{0 if t["watched"] else 1}">{"Mark not watched" if t["watched"] else f"Mark {what}watched"}</button></form>')


def facts(t):
    return " · ".join(html.escape(str(x)) for x in (t["year"], t["rating"], span(t["length"]) if t["length"] and not t["show"] else "", ", ".join(t["genres"][:3])) if x)


def about(t):
    out = [f'<p class="about">{html.escape(t["about"])}</p>' if t["about"] else ""]
    rows = [("Director", ", ".join(t["by"])), ("Cast", ", ".join(n for n, _ in t["cast"][:8]))]
    out += [f"<dt>{k}</dt><dd>{html.escape(v)}</dd>" for k, v in rows if v]
    return out[0] + (f'<dl>{"".join(out[1:])}</dl>' if out[1:] else "")


def title_body(store, number, season=None):
    t = store.title(number)
    if t["series"]:
        t, season = store.title(t["series"]), t["season"] if season is None else season
    head = f'{top(here="")}<div class="title">{poster(t)}<div><h2>{html.escape(t["name"])}</h2><p class="note">{facts(t)}</p>'
    if not t["show"]:
        again = f'<button data-again {starts(t, 0)}>Start over</button>' if t["at"] else ""
        words = f'Continue, {span(t["length"] - t["at"])} left' if t["at"] else "Watch again" if t["watched"] else "Play"
        size = f' ({file_size(t["size"])})' if t["size"] else ""
        return (f'{head}<div class="acts">{play(t, words)}{again}{mark(t)}<a href="/watch/download/{t["id"]}" download>Download{size}</a></div>'
                f'{about(t)}</div></div></main>')
    every = store.episodes(t["id"])
    # carry on with the half-watched one, else the first unwatched one after the last watched one, else the first
    last = max((i for i, e in enumerate(every) if e["watched"]), default=-1)
    here = next((e for e in every if e["at"]), None) or next((e for e in every[last + 1:] if not e["watched"]), None) or (every[0] if every else None)
    if here:
        words = ("Continue " if here["at"] else "Play ") + here["code"]
        head += f'<div class="acts">{play(here, words)}{mark(t, "all ")}</div>'
    out = [head, about(t), "</div></div>"]
    seasons = sorted({e["season"] for e in every}, key=lambda s: (s == 0, s))
    if not seasons:
        return "".join(out) + '<p class="empty">No episodes yet.</p></main>'
    season = season if season in seasons else here["season"]
    name = lambda s: f"Season {s}" if s else "Specials"
    out.append('<nav class="seasons">' + "".join(f'<a href="/watch/title/{t["id"]}?season={s}"{" aria-current=true" if s == season else ""}>{name(s)}</a>' for s in seasons) + "</nav>")
    out.append('<ol class="episodes">')
    for e in (e for e in every if e["season"] == season):
        state = "Watched" if e["watched"] and not e["at"] else f'{span(e["length"] - e["at"])} left' if e["at"] else span(e["length"])
        face = f'<img src="{e["wide"]}" alt="" loading="lazy">' if e["wide"] else ""
        out.append(f'<li><button class="wide" {starts(e)} aria-label="Play {esc(e["code"])}">{face}<span class="dot">{PLAY}</span>{bar(e)}</button><div>'
                   f'<h3>{html.escape(e["code"].split(" ")[-1].lstrip("E"))}. {html.escape(e["name"])}</h3><p class="note">{state}</p>'
                   f'{"<p class=plot>" + html.escape(e["about"]) + "</p>" if e["about"] else ""}<div class="small">{mark(e)}'
                   f'<a href="/watch/download/{e["id"]}" download>Download</a></div></div></li>')
    return "".join(out) + "</ol></main>"


def trouble_body(words):
    return f'{top()}<p class="bad">{words}</p></main>'


def skip(way, label):
    if way > 0:
        turn, tip = "M12 5a7.5 7.5 0 1 0 7.5 7.5", "M12 2l3 3-3 3"
    else:
        turn, tip = "M12 5a7.5 7.5 0 1 1-7.5 7.5", "M12 2L9 5l3 3"
    return (f'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            f'<path d="{turn}"/><path d="{tip}"/><text x="12" y="15.4" text-anchor="middle" font-size="7.5" font-weight="600" fill="currentColor" stroke="none">{label}</text></svg>')


def player():
    speeds = "".join(f'<option value="{s}"{" selected" if s == "1" else ""}>{s}×</option>' for s in ("0.75", "1", "1.25", "1.5", "1.75", "2"))
    return ('<div id="cinema" role="dialog" aria-modal="true" aria-label="Player" hidden><video id="film" playsinline preload="auto"></video>'
            f'<div class="over"><div class="bar"><button id="shut" aria-label="Close">{icon("M6 6l12 12M18 6L6 18")}</button><p><b id="name"></b><span id="sub"></span></p></div>'
            f'<div class="keys"><button id="back" aria-label="Back 10 seconds">{skip(-1, "10")}</button>'
            f'<button id="toggle" aria-label="Play"><span class="on">{PLAY}</span><span class="off">{PAUSE}</span></button>'
            f'<button id="ahead" aria-label="Ahead 10 seconds">{skip(1, "10")}</button></div>'
            '<div class="foot"><div class="scrub"><span id="gone">0:00</span><input type="range" id="seek" min="0" max="1" step="1" value="0" aria-label="Place">'
            '<span id="left">0:00</span></div><div class="more"><button id="after" hidden>Next episode</button>'
            '<select id="words" aria-label="Subtitles" hidden></select>'
            f'<select id="speed" aria-label="Speed">{speeds}</select><button id="full" aria-label="Full screen">{icon("M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5")}</button></div></div></div>'
            '<div id="upnext" hidden><p>Next: <b id="nextname"></b></p><button id="nextnow"></button><button id="nextno">Cancel</button></div>'
            '<p id="trouble" role="status" hidden></p></div><script src="/watch/watch.js" defer></script>')


CSS = """main{max-width:66rem;margin:auto;padding:2.5rem 1.5rem 5rem}
h2{margin:0 0 .9rem;font-size:.875rem;font-weight:600}h3{margin:0;font-size:.9375rem;font-weight:600}p{margin:0}
.note{font-size:.8rem;color:#777;font-style:normal}.empty{color:#777}[hidden]{display:none!important}
.tools{max-width:22rem;margin-bottom:2rem;font-size:.875rem}.tools input{padding:.35rem 0;border-color:#d4d4d4;-webkit-appearance:none;appearance:none}
.group,#going{margin-bottom:2.75rem}
.row{display:flex;gap:1.1rem;overflow-x:auto;scrollbar-width:none;scroll-snap-type:x proximity}.row article{flex:none;width:17rem;scroll-snap-align:start}
.row a{display:block;margin-top:.55rem;font-size:.9375rem;line-height:1.4;text-decoration:none}.row b,.shelf b{display:block;font-weight:600}.row a:hover b,.shelf a:hover b{text-decoration:underline;text-underline-offset:.2em}
.wide{position:relative;display:block;width:100%;aspect-ratio:16/9;overflow:hidden;border-radius:4px;background:#f2f2f2}
.wide img,.poster img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
.dot{position:absolute;inset:0;margin:auto;display:flex;align-items:center;justify-content:center;width:2.9rem;height:2.9rem;border-radius:50%;background:rgba(0,0,0,.55);color:white}.dot svg{width:1.25rem;height:1.25rem}
@media (hover:hover){.wide .dot{opacity:0;transition:opacity .15s}.wide:hover .dot,.wide:focus-visible .dot{opacity:1}}
.wide:focus-visible{outline:2px solid #111;outline-offset:2px}
.line{position:absolute;inset:auto 0 0;height:4px;background:rgba(0,0,0,.45)}.line i{display:block;height:100%;background:white}
.shelf{display:grid;grid-template-columns:repeat(auto-fill,minmax(9.5rem,1fr));gap:1.75rem 1.1rem;margin:0;padding:0;list-style:none}
.shelf a{display:block;font-size:.9375rem;line-height:1.4;text-decoration:none}.shelf b{margin-top:.55rem}
.poster{position:relative;display:block;aspect-ratio:2/3;overflow:hidden;border-radius:4px;background:#f2f2f2}
.blank{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;padding:1rem;text-align:center;font-size:.875rem;color:#777}
.title{display:grid;grid-template-columns:15rem 1fr;gap:2.25rem;margin-bottom:3rem}.title h2{margin:0 0 .3rem;font-size:1.6rem;letter-spacing:-.02em;line-height:1.2}
.acts{display:flex;flex-wrap:wrap;align-items:center;gap:1rem 1.4rem;margin:1.4rem 0;font-size:.9375rem}.acts a{text-decoration:none}.acts a:hover{text-decoration:underline}
.play{display:inline-flex;align-items:center;gap:.45rem;padding:.55rem 1.25rem .55rem .95rem;border-radius:2rem;background:#111;color:#fff}.play:hover,.acts .play:hover{opacity:.85;text-decoration:none}.play svg{width:1.1rem;height:1.1rem}
.about{max-width:38rem;line-height:1.6}.title dl{display:grid;grid-template-columns:auto 1fr;gap:.35rem 1.25rem;max-width:38rem;margin:1.4rem 0 0;font-size:.875rem}.title dt{color:#777}.title dd{margin:0}
.seasons{display:flex;flex-wrap:wrap;gap:.5rem 1.4rem;margin-bottom:1.25rem;font-size:.9375rem}.seasons a{color:#777;text-decoration:none}.seasons a[aria-current],.seasons a:hover{color:#111;text-decoration:underline;text-underline-offset:.35em}
.episodes{margin:0;padding:0;list-style:none}.episodes li{display:grid;grid-template-columns:13rem 1fr;gap:1.4rem;padding:1.1rem 0;border-top:1px solid #e5e5e5}
.plot{max-width:36rem;margin-top:.4rem;font-size:.875rem;line-height:1.5}.small{display:flex;gap:1.25rem;margin-top:.5rem;font-size:.8rem;color:#777}.small a{text-decoration:none}.small a:hover{text-decoration:underline}
#cinema{position:fixed;inset:0;z-index:30;background:black;color:white;overscroll-behavior:contain}
#film{position:absolute;inset:0;width:100%;height:100%;object-fit:contain}
#film::cue{background:rgba(0,0,0,.6);font-family:inherit}
.over{position:absolute;inset:0;transition:opacity .2s;background:linear-gradient(rgba(0,0,0,.6),transparent 22%,transparent 68%,rgba(0,0,0,.75))}
#cinema.quiet{cursor:none}#cinema.quiet .over{opacity:0;pointer-events:none}
#cinema button,#cinema select{color:white}#cinema button:hover{opacity:.7;text-decoration:none}#cinema :focus-visible{outline:2px solid white;outline-offset:4px}
#cinema svg{display:block;width:1.6rem;height:1.6rem}
.bar{position:absolute;inset:0 0 auto;display:flex;align-items:center;gap:1.1rem;padding:calc(1rem + env(safe-area-inset-top)) 1.25rem}
.bar p{overflow:hidden;font-size:.9375rem;line-height:1.35}.bar b,.bar p span{display:block;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}.bar b{font-weight:600}.bar p span{font-size:.8rem;opacity:.75}
.keys{position:absolute;inset:0;margin:auto;display:flex;align-items:center;justify-content:center;gap:3rem;width:max-content;height:max-content}
#cinema .keys svg{width:2.3rem;height:2.3rem}#cinema #toggle svg{width:3.4rem;height:3.4rem}
#toggle .off,.going #toggle .on{display:none}.going #toggle .off{display:block}.busy #toggle{animation:wait 1s infinite alternate}@keyframes wait{to{opacity:.35}}
.foot{position:absolute;inset:auto 0 0;padding:0 1.25rem calc(1rem + env(safe-area-inset-bottom));font-size:.8125rem}
.scrub{display:flex;align-items:center;gap:.9rem;font-variant-numeric:tabular-nums}
#seek{flex:1;height:1.5rem;margin:0;padding:0;border:0;background:none;cursor:pointer;-webkit-appearance:none;appearance:none}
#seek::-webkit-slider-runnable-track{height:4px;border-radius:2px;background:linear-gradient(to right,white var(--at,0%),rgba(255,255,255,.3) var(--at,0%))}
#seek::-moz-range-track{height:4px;border-radius:2px;background:linear-gradient(to right,white var(--at,0%),rgba(255,255,255,.3) var(--at,0%))}
#seek::-webkit-slider-thumb{width:14px;height:14px;margin-top:-5px;border-radius:50%;background:white;-webkit-appearance:none}#seek::-moz-range-thumb{width:14px;height:14px;border:0;border-radius:50%;background:white}
.more{display:flex;align-items:center;justify-content:flex-end;gap:1.5rem;margin-top:.35rem}.more #after{margin-right:auto}
.more select{padding:0;border:0;background:none;font:inherit;cursor:pointer;-webkit-appearance:none;appearance:none;field-sizing:content}.more option{background:black;color:white}
#upnext{position:absolute;right:1.25rem;bottom:7rem;display:flex;flex-wrap:wrap;align-items:center;gap:.75rem 1.25rem;max-width:min(24rem,calc(100vw - 2.5rem));padding:1rem 1.2rem;border-radius:4px;background:rgba(20,20,20,.92);font-size:.875rem}
#upnext p{flex:1 0 100%}#nextnow{padding:.45rem 1.1rem;border-radius:2rem;background:white}#cinema #nextnow{color:black}
#trouble{position:absolute;left:50%;top:5rem;transform:translateX(-50%);max-width:90vw;padding:.6rem 1rem;border-radius:4px;background:rgba(20,20,20,.92);font-size:.875rem}
@media (max-width:44rem){main{padding-left:1.1rem;padding-right:1.1rem}.shelf{grid-template-columns:repeat(3,1fr);gap:1.25rem .75rem}.shelf a{font-size:.8125rem}.row{margin:0 -1.1rem;padding:0 1.1rem;scroll-padding:0 1.1rem}.row article{width:14.5rem}
.tools{max-width:none}.tools input{font-size:1rem}.title{grid-template-columns:6.5rem 1fr;gap:1.1rem}.title>div{display:contents}.title h2,.title .note{grid-column:2}.title .poster{grid-row:1/4}.title h2{align-self:end;font-size:1.25rem}
.acts,.about,.title dl{grid-column:1/-1}.acts{margin:.4rem 0}.title dl{margin:0}.episodes li{grid-template-columns:8.5rem 1fr;gap:.9rem}.plot{display:none}.keys{gap:2.25rem}}"""
