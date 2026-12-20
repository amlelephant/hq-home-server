"""Small charts drawn as plain SVG, so the pages still run no scripts. Black on white: one ink for the data, light gray
for the grid, muted gray for labels. Hovering any point or bar shows its exact value (the browser's own tooltip).

Every chart has one y-axis and one series in ink (a lighter gray for raw readings behind an average).
"""
import datetime as dt
import html
import math

W, H = 640, 200  # drawing units; the SVG scales to the page width
LEFT, RIGHT, TOP, BOTTOM = 40, 56, 12, 24
INK, SOFT, GRID, MUTED = "#111", "#c4c4c4", "#eee", "#777"


def nice_ticks(low, high, count=4):
    if high <= low:
        high = low + 1
    raw = (high - low) / count
    step = 10 ** math.floor(math.log10(raw))
    step *= next(m for m in (1, 2, 2.5, 5, 10) if step * m >= raw)
    first = math.floor(low / step) * step
    ticks, value = [], first
    while value <= high + step * 0.001:
        ticks.append(round(value, 6))
        value += step
    if ticks[-1] < high:
        ticks.append(round(ticks[-1] + step, 6))
    return ticks


def num(value, places=0):
    return f"{value:,.{places}f}".replace("-", "−")


def short(date):
    return f"{date:%b} {date.day}"


def frame(ticks, y, places, label):
    out = [f'<svg viewBox="0 0 {W} {H}" class="chart" role="img" aria-label="{html.escape(label, quote=True)}">']
    for t in ticks:
        out.append(f'<line x1="{LEFT}" x2="{W - RIGHT}" y1="{y(t):.1f}" y2="{y(t):.1f}" stroke="{GRID}"/>'
                   f'<text x="{LEFT - 8}" y="{y(t) + 4:.1f}" text-anchor="end" fill="{MUTED}">{num(t, places)}</text>')
    return out


def x_labels(first, last, x, extra=()):
    out = []
    for date, anchor in ((first, "start"), (last, "end"), *extra):
        out.append(f'<text x="{x(date):.1f}" y="{H - 6}" text-anchor="{anchor}" fill="{MUTED}">{short(date)}</text>')
    return out


def line(points, start, end, raw=(), unit="", places=1, label="", target=None):
    """points: [(date, value)] drawn as the line (an average, say). raw: [(date, value)] drawn as small gray dots."""
    values = [v for _, v in (*points, *raw)] + ([target] if target is not None else [])
    if not points and not raw:
        return ""
    low, high = min(values), max(values)
    pad = max((high - low) * 0.15, 0.5)
    ticks = nice_ticks(low - pad, high + pad)
    span = max((end - start).days, 1)
    x = lambda d: LEFT + (d - start).days / span * (W - LEFT - RIGHT)
    y = lambda v: TOP + (ticks[-1] - v) / (ticks[-1] - ticks[0]) * (H - TOP - BOTTOM)
    out = frame(ticks, y, places, label)
    if target is not None:
        out.append(f'<line x1="{LEFT}" x2="{W - RIGHT}" y1="{y(target):.1f}" y2="{y(target):.1f}" stroke="{INK}" '
                   f'stroke-dasharray="3 4" stroke-width="1"/><text x="{W - RIGHT + 6}" y="{y(target) + 4:.1f}" '
                   f'fill="{MUTED}">goal</text>')
    for d, v in raw:
        out.append(f'<circle cx="{x(d):.1f}" cy="{y(v):.1f}" r="2.5" fill="{SOFT}"><title>{short(d)}: {num(v, places)}{unit}</title></circle>')
    if len(points) > 1:
        path = " ".join(f"{'M' if i == 0 else 'L'}{x(d):.1f},{y(v):.1f}" for i, (d, v) in enumerate(points))
        out.append(f'<path d="{path}" fill="none" stroke="{INK}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>')
    for d, v in points:  # bigger than the mark, so it's easy to hover
        out.append(f'<circle cx="{x(d):.1f}" cy="{y(v):.1f}" r="7" fill="transparent"><title>{short(d)}: {num(v, places)}{unit}</title></circle>')
    if points:
        d, v = points[-1]
        out.append(f'<circle cx="{x(d):.1f}" cy="{y(v):.1f}" r="4" fill="{INK}" stroke="#fff" stroke-width="2"/>'
                   f'<text x="{x(d) + 8:.1f}" y="{y(v) + 4:.1f}" fill="{INK}" font-weight="600">{num(v, places)}</text>')
    out += x_labels(start, end, x)
    out.append("</svg>")
    return "".join(out)


def bars(items, unit="", places=0, label="", target=None, every=7):
    """items: [(date, value or None)], one bar per date, in order. A dashed line marks the goal."""
    if not items:
        return ""
    values = [v for _, v in items if v is not None] + ([target] if target is not None else [])
    ticks = nice_ticks(0, max(values or [1]) * 1.05)
    slot = (W - LEFT - RIGHT) / len(items)
    width = max(min(slot - 2, 22), 1.5)  # a 2-unit gap between bars
    y = lambda v: TOP + (ticks[-1] - v) / (ticks[-1] - ticks[0]) * (H - TOP - BOTTOM)
    base = y(0)
    out = frame(ticks, y, places, label)
    for i, (d, v) in enumerate(items):
        left = LEFT + i * slot + (slot - width) / 2
        tip = f"<title>{short(d)}: {num(v, places) + unit if v is not None else 'nothing logged'}</title>"
        if v:
            top = y(v)
            r = min(2, width / 2, base - top)
            # rounded at the data end, square on the baseline
            out.append(f'<path d="M{left:.1f},{base:.1f} V{top + r:.1f} Q{left:.1f},{top:.1f} {left + r:.1f},{top:.1f} '
                       f'H{left + width - r:.1f} Q{left + width:.1f},{top:.1f} {left + width:.1f},{top + r:.1f} V{base:.1f} Z" '
                       f'fill="{INK}"/>')
        out.append(f'<rect x="{LEFT + i * slot:.1f}" y="{TOP}" width="{slot:.1f}" height="{base - TOP:.1f}" fill="transparent">{tip}</rect>')
    if target is not None:
        out.append(f'<line x1="{LEFT}" x2="{W - RIGHT}" y1="{y(target):.1f}" y2="{y(target):.1f}" stroke="{INK}" '
                   f'stroke-dasharray="3 4" stroke-width="1"/><text x="{W - RIGHT + 6}" y="{y(target) + 4:.1f}" '
                   f'fill="{MUTED}">goal</text>')
    out.append(f'<line x1="{LEFT}" x2="{W - RIGHT}" y1="{base:.1f}" y2="{base:.1f}" stroke="{MUTED}"/>')
    for i, (d, _) in enumerate(items):
        if i == 0 or i == len(items) - 1 or (every and i % every == 0 and len(items) - 1 - i >= every / 2):
            anchor = "start" if i == 0 else "end" if i == len(items) - 1 else "middle"
            cx = LEFT + i * slot + (slot / 2 if anchor == "middle" else 0 if anchor == "start" else slot)
            out.append(f'<text x="{cx:.1f}" y="{H - 6}" text-anchor="{anchor}" fill="{MUTED}">{short(d)}</text>')
    out.append("</svg>")
    return "".join(out)


def spark(points, unit="", places=0, label=""):
    """A tiny line for one lift: [(date, value)]. Hover a point for its value."""
    if len(points) < 2:
        return ""
    w, h, pad = 160, 36, 4
    low, high = min(v for _, v in points), max(v for _, v in points)
    high = high if high > low else low + 1
    first, last = points[0][0], points[-1][0]
    span = max((last - first).days, 1)
    x = lambda d: pad + (d - first).days / span * (w - 2 * pad)
    y = lambda v: pad + (high - v) / (high - low) * (h - 2 * pad)
    path = " ".join(f"{'M' if i == 0 else 'L'}{x(d):.1f},{y(v):.1f}" for i, (d, v) in enumerate(points))
    out = [f'<svg viewBox="0 0 {w} {h}" class="spark" role="img" aria-label="{html.escape(label, quote=True)}">',
           f'<path d="{path}" fill="none" stroke="{INK}" stroke-width="1.5" stroke-linejoin="round" stroke-linecap="round"/>']
    for d, v in points:
        out.append(f'<circle cx="{x(d):.1f}" cy="{y(v):.1f}" r="6" fill="transparent"><title>{short(d)}: {num(v, places)}{unit}</title></circle>')
    d, v = points[-1]
    out.append(f'<circle cx="{x(d):.1f}" cy="{y(v):.1f}" r="2.5" fill="{INK}"/></svg>')
    return "".join(out)


def days_between(start, end):
    return [start + dt.timedelta(days=i) for i in range((end - start).days + 1)]
