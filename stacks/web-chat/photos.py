"""Photos: the pages at /photos. The photos live in Immich on vault, the storage server, and its app on the phone does the backing up.
This page only looks and downloads: its key can't add, change or delete anything (install.sh checks that).
The grid and the full-screen view are photos.js. Immich's own site stays up for organizing (Manage photos in the ☰ menu).
"""
import datetime as dt
import html
import json
import os
from urllib.parse import quote, urlencode

import vault
from tasks import nav

MANAGE = os.environ.get("WEB_PHOTOS_URL", "https://vault." + os.environ.get("HQ_NAME", "hq.example.ts.net").split(".", 1)[-1] + ":8443")
MENU = (("Albums", "/photos/albums"), ("Favorites", "/photos?favorites=1"), ("Manage photos", MANAGE))
MOST = 5000  # photos in one zip


class Photos(vault.Store):
    missing = (400, 404, 416)  # Immich says 400 for a photo that isn't there

    def __init__(self, url, key):
        super().__init__(url, {"x-api-key": key})

    @staticmethod
    def only(album="", person="", favorites=False):
        """What a page shows, as Immich's filter. Archived and locked photos stay out, except inside an album."""
        if album:
            return {"albumId": album}
        return {"visibility": "timeline", **({"personId": person} if person else {}), **({"isFavorite": "true"} if favorites else {})}

    def months(self, only):
        return [(m["timeBucket"][:7], m["count"]) for m in self.ask("/api/timeline/buckets?" + urlencode(only))]

    def month(self, month, only):
        """[id, length in ms or 0, taken] for each photo, newest first. Short, because a month can hold thousands."""
        got = self.ask("/api/timeline/bucket?" + urlencode({**only, "timeBucket": month + "-01"}))
        return [[i, 0 if image else length or 1, local(when, hours)] for i, image, length, when, hours in
                zip(got["id"], got["isImage"], got["duration"], got["fileCreatedAt"], got["localOffsetHours"])]

    def today(self, day):
        got = self.ask(f"/api/memories?for={day.isoformat()}") or []
        years = [(m["data"]["year"], [brief(a) for a in m["assets"]]) for m in got if m.get("type") == "on_this_day" and m.get("assets")]
        return sorted(years, reverse=True)

    def albums(self):
        return [a for a in self.ask("/api/albums") if a.get("assetCount")]

    def album(self, number):
        for a in self.albums():
            if a["id"] == number:
                return a
        raise vault.Gone(number)

    def person(self, number):
        return self.ask(f"/api/people/{number}")

    def search(self, words):
        """People whose name matches, and photos that look like the words."""
        people = [p for p in self.ask("/api/search/person?" + urlencode({"name": words})) or [] if p.get("name")]
        found = self.ask("/api/search/smart", "POST", {"query": words, "size": 200})["assets"]["items"]
        return people, [brief(a) for a in found]

    def about(self, number):
        a = self.ask(f"/api/assets/{number}")
        exif = a.get("exifInfo") or {}
        size = exif.get("fileSizeInByte") or 0
        shape = f'{exif["exifImageWidth"]} × {exif["exifImageHeight"]}' if exif.get("exifImageWidth") and exif.get("exifImageHeight") else ""
        rows = (("People", ", ".join(p["name"] for p in a.get("people") or [] if p.get("name"))),
                ("Place", ", ".join(x for x in (exif.get("city"), exif.get("state"), exif.get("country")) if x)),
                ("Camera", exif.get("model") or ""), ("Size", " · ".join(x for x in (shape, file_size(size)) if x)),
                ("File", a.get("originalFileName") or ""))
        return {"id": number, "taken": (a.get("localDateTime") or "")[:19], "rows": [r for r in rows if r[1]]}

    def name(self, number):
        return self.ask(f"/api/assets/{number}").get("originalFileName") or "photo"

    def everything(self, only):
        return [p[0] for month, _ in self.months(only) for p in self.month(month, only)]


def local(when, hours):
    return (dt.datetime.fromisoformat(when[:19]) + dt.timedelta(hours=hours or 0)).isoformat()


def brief(a):
    return [a["id"], 0 if a.get("type") == "IMAGE" else a.get("duration") or 1, (a.get("localDateTime") or a["fileCreatedAt"])[:19]]


def month_name(month):
    return f"{dt.date.fromisoformat(month + '-01'):%B %Y}"


def count(n, what="photo"):
    return f"{n:,} {what}{'' if n == 1 else 's'}"


def data(items):
    return html.escape(json.dumps(items, separators=(",", ":")), quote=True)


def top(title="Photos", here="Photos"):
    return "<main>" + nav(title, "Photos", "/photos/logout", MENU, here)


def tools(q="", months=(), extra=""):
    jump = ""
    if len(months) > 3:
        jump = ('<select id="jump" aria-label="Jump to a month"><option value="">Jump to</option>'
                + "".join(f'<option value="{m}">{month_name(m)}</option>' for m, _ in months) + "</select>")
    return (f'<div class="tools"><form action="/photos" role="search"><input type="search" name="q" maxlength="200" value="{html.escape(q, quote=True)}" '
            f'placeholder="Search: beach, dog, a name" aria-label="Search photos" autocomplete="off"></form>{jump}{extra}'
            '<button id="pick">Select</button></div>')


def grid(months, only):
    """Empty months of the right height: photos.js fills each one when it comes near the screen, and empties it again after."""
    ask = html.escape(urlencode(only), quote=True)
    return "".join(f'<section class="month" id="m{m}" data-month="{m}" data-count="{n}" data-ask="{ask}"><h2>{month_name(m)}'
                   f'<button class="whole">Select all</button></h2><div class="grid"></div></section>' for m, n in months)


def home_body(store, now):
    months, years = store.months(store.only()), store.today(now.date())
    out = [top(), tools(months=months)]
    if not months:
        return "".join(out) + '<p class="empty">No photos yet. The Immich app on your phone puts them here.</p></main>'
    if years:
        out.append('<h2>On this day</h2><div class="years">')
        for year, items in years:
            ago = now.year - year
            out.append(f'<button class="year" data-items="{data(items)}"><img src="/photos/large/{items[0][0]}" alt="">'
                       f'<b>{ago} year{"" if ago == 1 else "s"} ago</b><span>{count(len(items))}</span></button>')
        out.append("</div>")
    return "".join(out) + grid(months, {}) + "</main>"


def part_body(store, album="", person="", favorites=False):
    """The grid for one album, one person, or the favorites."""
    only, ask, extra = store.only(album, person, favorites), {}, ""
    if album:
        name, ask = store.album(album)["albumName"] or "Untitled", {"album": album}
        extra = f'<a href="/photos/zip/{album}" download>Download album</a>'
    elif person:
        name, ask = store.person(person)["name"] or "Someone", {"person": person}
    else:
        name, ask = "Favorites", {"favorites": "1"}
    months = store.months(only)
    total = count(sum(n for _, n in months))
    return (top(name, "Favorites" if favorites else "") + tools(months=months, extra=extra) + f'<p class="note total">{total}</p>'
            + (grid(months, ask) or '<p class="empty">Nothing here yet.</p>') + "</main>")


def search_body(store, words):
    people, items = store.search(words)
    out = [top(), tools(words)]
    if people:
        out.append('<div class="people">' + "".join(f'<a href="/photos?person={p["id"]}"><img src="/photos/face/{p["id"]}" alt="">'
                                                    f'{html.escape(p["name"])}</a>' for p in people[:8]) + "</div>")
    if items:
        out.append(f'<section class="month" data-items="{data(items)}" data-count="{len(items)}"><h2>Closest matches'
                   '<button class="whole">Select all</button></h2><div class="grid"></div></section>')
    elif not people:
        out.append('<p class="empty">No photos match that.</p>')
    return "".join(out) + "</main>"


def albums_body(store):
    albums = sorted(store.albums(), key=lambda a: a.get("endDate") or "", reverse=True)
    if not albums:
        return top("Albums", "Albums") + '<p class="empty">No albums yet. Make them in the Immich app and they show up here.</p></main>'
    return top("Albums", "Albums") + '<div class="albums">' + "".join(
        f'<a href="/photos?album={a["id"]}"><span class="face">'
        + (f'<img src="/photos/large/{a["albumThumbnailAssetId"]}" alt="" loading="lazy">' if a.get("albumThumbnailAssetId") else "")
        + f'</span><b>{html.escape(a["albumName"] or "Untitled")}</b><span class="note">{count(a["assetCount"])}</span></a>' for a in albums) + "</div></main>"


def trouble_body(words):
    return f'{top()}<p class="bad">{words}</p></main>'


def icon(path):
    return f'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="{path}"/></svg>'


SAVE = icon("M12 4v11m-4.5-4.5L12 15l4.5-4.5M5 19.5h14")


def viewer():
    return ('<div id="viewer" role="dialog" aria-modal="true" aria-label="Photo" hidden><div id="stage"></div>'
            f'<div class="bar"><button id="shut" aria-label="Close">{icon("M6 6l12 12M18 6L6 18")}</button><p id="when"></p>'
            f'<button id="info" aria-label="Details" aria-expanded="false">{icon("M12 11v5.5M12 7.6v.1M12 3a9 9 0 1 0 .01 0")}</button>'
            f'<button id="save" aria-label="Download">{SAVE}<span id="saving"></span></button></div>'
            f'<button id="before" aria-label="Previous">{icon("M14.5 5l-7 7 7 7")}</button><button id="after" aria-label="Next">{icon("M9.5 5l7 7-7 7")}</button>'
            '<dl id="facts" hidden></dl></div>'
            f'<div id="picked" hidden><b id="many"></b><button id="get">{SAVE}<span>Download</span></button><button id="never">Cancel</button></div>'
            '<form id="zip" method="post" action="/photos/download" hidden><input type="hidden" name="ids"></form>'
            '<p id="trouble" role="status" hidden></p><script src="/photos/photos.js" defer></script>')


def file_size(n):
    return "" if not n else f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{n / 1e6:.1f} MB" if n >= 1e6 else f"{max(1, round(n / 1e3))} KB"


def zip_name(name, today):
    clean = "".join(c for c in name if c.isalnum() or c in " -_").strip()[:60]
    return f"{clean or 'photos'} {today.isoformat()}.zip"


def attachment(name):
    return "attachment; filename*=UTF-8''" + quote(name, safe="")


CSS = """main{max-width:72rem;margin:auto;padding:2.5rem 1.5rem 6rem}
h2{display:flex;align-items:baseline;gap:1rem;margin:0 0 .75rem;font-size:.875rem;font-weight:600}
p{margin:0}.note{font-size:.8rem;color:#777}.empty{color:#777}.total{margin:-1rem 0 1.5rem}
.tools{display:flex;align-items:baseline;gap:1.5rem;margin-bottom:2rem;font-size:.875rem}
.tools form{flex:1;max-width:22rem;margin-right:auto}.tools input:not([type=checkbox]){padding:.35rem 0;border-color:#d4d4d4;-webkit-appearance:none;appearance:none}
.tools a{text-decoration:none}.tools a:hover{text-decoration:underline}
#jump{padding:0;border:0;background:none;color:inherit;font:inherit;cursor:pointer;-webkit-appearance:none;appearance:none;field-sizing:content}
#jump option{background:#fff;color:#111}
.years{display:flex;gap:.6rem;margin:0 0 2.5rem;overflow-x:auto;scrollbar-width:none}
.year{position:relative;flex:none;width:11rem;aspect-ratio:3/4;overflow:hidden;border-radius:4px;background:#f2f2f2;text-align:left}
.year img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
.year::after{content:"";position:absolute;inset:50% 0 0;background:linear-gradient(transparent,rgba(0,0,0,.6))}
.year b,.year span{position:absolute;z-index:1;left:.8rem;color:white;line-height:1.3}.year b{bottom:1.75rem;font-weight:600}.year span{bottom:.7rem;font-size:.75rem;opacity:.85}
.month{margin-bottom:2rem;scroll-margin-top:1rem}
.grid{--n:7;display:grid;grid-template-columns:repeat(var(--n),1fr);gap:3px}
.tile{position:relative;display:block;aspect-ratio:1;overflow:hidden;background:#f2f2f2}
.tile img{display:block;width:100%;height:100%;object-fit:cover}
.tile span{position:absolute;right:.4rem;bottom:.3rem;color:white;font-size:.7rem;font-weight:600;text-shadow:0 0 3px rgba(0,0,0,.7);font-variant-numeric:tabular-nums}
.tile:focus-visible,.year:focus-visible{outline:2px solid #111;outline-offset:2px;z-index:1}
@media (hover:hover){.tile:hover img{opacity:.88}}
.whole{display:none;font-size:.8rem;font-weight:400;color:#777}.picking .whole{display:inline}
.picking .tile::after{content:"";position:absolute;top:.45rem;left:.45rem;width:1.1rem;height:1.1rem;border:1.5px solid white;border-radius:50%;box-shadow:0 0 3px rgba(0,0,0,.45)}
.picking .tile[aria-pressed=true]{padding:.55rem}.picking .tile[aria-pressed=true]::after{background:#111;border-color:#fff;border-width:3px}
.people{display:flex;flex-wrap:wrap;gap:1.25rem;margin-bottom:2rem;font-size:.875rem}
.people a{display:flex;align-items:center;gap:.6rem;text-decoration:none}.people a:hover{text-decoration:underline}
.people img{width:2.75rem;height:2.75rem;border-radius:50%;object-fit:cover;background:#f2f2f2}
.albums{display:grid;grid-template-columns:repeat(auto-fill,minmax(13rem,1fr));gap:2rem 1.25rem}
.albums a{text-decoration:none;font-size:.9375rem;line-height:1.4}.albums b{display:block;margin-top:.6rem;font-weight:600}.albums a:hover b{text-decoration:underline;text-underline-offset:.2em}
.face{display:block;aspect-ratio:1;overflow:hidden;border-radius:4px;background:#f2f2f2}.face img{display:block;width:100%;height:100%;object-fit:cover}
#picked{position:fixed;inset:auto 0 0;z-index:20;display:flex;align-items:center;gap:1.5rem;padding:.9rem max(1.5rem,calc(50vw - 34.5rem)) calc(.9rem + env(safe-area-inset-bottom));
background:#fff;border-top:1px solid #e5e5e5;font-size:.9375rem}
#picked b{margin-right:auto;font-weight:600;font-variant-numeric:tabular-nums}#never{color:#777}
#get{display:inline-flex;align-items:center;gap:.4rem;padding:.5rem 1.15rem .5rem .85rem;border-radius:2rem;background:#111;color:#fff}#get:hover{text-decoration:none;opacity:.85}
#get:disabled{opacity:.4;cursor:default}#get svg{width:1.2rem;height:1.2rem}
[hidden]{display:none!important}
#trouble{position:fixed;z-index:40;left:50%;bottom:5.5rem;transform:translateX(-50%);max-width:90vw;padding:.6rem 1rem;border-radius:4px;background:#111;color:#fff;font-size:.875rem}
#viewer{position:fixed;inset:0;z-index:30;background:black;color:white;overscroll-behavior:contain}
#stage{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;overflow:hidden;touch-action:pan-y pinch-zoom}
#stage img,#stage video{max-width:100%;max-height:100%;width:100%;height:100%;object-fit:contain;-webkit-user-drag:none;user-select:none}
#stage video{padding:3.5rem 0 1rem}
@media (hover:hover){#stage img{cursor:zoom-in}#stage img.near{cursor:zoom-out;transform:scale(2.5)}}
.bar{position:absolute;inset:0 0 auto;display:flex;align-items:center;gap:1.25rem;padding:calc(.9rem + env(safe-area-inset-top)) 1.25rem 2rem;background:linear-gradient(rgba(0,0,0,.55),transparent);font-size:.875rem;pointer-events:none}
.bar button{display:flex;align-items:center;gap:.4rem;pointer-events:auto;font-size:.8rem}.bar p{margin-right:auto}
#viewer svg{display:block;width:1.6rem;height:1.6rem}#viewer button:hover{opacity:.7;text-decoration:none}#viewer button:focus-visible{outline:2px solid white;outline-offset:4px}
#before,#after{position:absolute;top:50%;padding:1rem;transform:translateY(-50%)}#before{left:.25rem}#after{right:.25rem}
@media (hover:none){#before,#after{display:none}}
#facts{position:absolute;right:1.25rem;top:calc(3.75rem + env(safe-area-inset-top));width:min(20rem,calc(100vw - 2.5rem));margin:0;padding:1rem 1.2rem;border-radius:4px;background:rgba(20,20,20,.88);font-size:.8125rem;line-height:1.45}
#facts dt{opacity:.6}#facts dd{margin:0 0 .6rem;overflow-wrap:anywhere}#facts dd:last-child{margin:0}
@media (max-width:60rem){.grid{--n:5}}
@media (max-width:44rem){main{padding-left:1.1rem;padding-right:1.1rem}.grid{--n:4;gap:2px;margin:0 -1.1rem}.tools{flex-wrap:wrap;gap:.9rem 1.25rem}.tools form{flex:1 0 100%;max-width:none}.tools input:not([type=checkbox]){font-size:1rem}
.tools #pick{margin-left:auto}.year{width:8.5rem}.albums{grid-template-columns:1fr 1fr;gap:1.5rem 1rem}}"""
