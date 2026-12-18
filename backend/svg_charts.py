"""Inline SVG charts for the self-contained reports. Pure Python; every chart is one `<svg role="img">` string with a
`<title>`, escaped text and no external reference, so a downloaded report works offline and prints.

Look (dataviz method): one blue series (#257de0), a second series in orange (#f47230) only where two are compared,
2 px lines, thin bars with 4 px rounded ends, recessive grey axes and grid, values labelled at bar ends, reference
lines dashed and named. Each mark carries a `<title>` so hovering shows its value without a script.
"""
from __future__ import annotations

import math
import time
from html import escape
from typing import Sequence

INK = "#191919"
INK2 = "#666666"
GRID = "#e6e6e6"
SERIES = ("#257de0", "#f47230")
REF = "#dc3c3d"
SEQ = ("#ffffff", "#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e")
FONT = "font-family=\"system-ui, -apple-system, 'Segoe UI', sans-serif\""


def hhmm(t: float) -> str:
    return time.strftime("%H:%M", time.localtime(t))


def _num(v: float) -> str:
    if abs(v) >= 100 or float(v).is_integer():
        return f"{v:.0f}"
    return f"{v:.1f}"


def _nice(lo: float, hi: float, n: int = 4) -> list[float]:
    if hi <= lo:
        hi = lo + 1
    raw = (hi - lo) / n
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    start = math.floor(lo / step) * step
    ticks, v = [], start
    while v <= hi + step * 0.5:
        ticks.append(round(v, 6))
        v += step
    return ticks


def _open(width: float, height: float, title: str) -> str:
    return (f'<svg role="img" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:.0f} {height:.0f}" '
            f'width="{width:.0f}" height="{height:.0f}" class="chart" {FONT} font-size="12">'
            f"<title>{escape(title)}</title>")


def _empty(width: float, height: float, title: str, text: str = "No data") -> str:
    return (_open(width, height, title) + f'<text x="{width / 2:.0f}" y="{height / 2:.0f}" text-anchor="middle" '
            f'fill="{INK2}">{escape(text)}</text></svg>')


def line_chart(series: list[tuple[str, list[tuple[float, float]]]], *, y_label: str, width=640, height=220,
               ref_lines: Sequence[tuple[float, str]] = (), x_is_time=True) -> str:
    title = f"{y_label} over time" if x_is_time else y_label
    pts = [p for _, s in series for p in s]
    if not pts:
        return _empty(width, height, title)
    left, right, top, bottom = 52, 92 if len(series) > 1 or ref_lines else 20, 14, 34
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts] + [v for v, _ in ref_lines]
    x0, x1 = min(xs), max(xs)
    if x1 <= x0:
        x1 = x0 + 1
    ticks = _nice(min(0.0, min(ys)) if min(ys) >= 0 and min(ys) < max(ys) * 0.3 else min(ys), max(ys))
    y0, y1 = ticks[0], ticks[-1]
    pw, ph = width - left - right, height - top - bottom
    sx = lambda x: left + (x - x0) / (x1 - x0) * pw  # noqa: E731
    sy = lambda y: top + ph - (y - y0) / (y1 - y0) * ph  # noqa: E731
    out = [_open(width, height, title)]
    for v in ticks:
        out.append(f'<line x1="{left}" x2="{left + pw}" y1="{sy(v):.1f}" y2="{sy(v):.1f}" stroke="{GRID}"/>'
                   f'<text x="{left - 6}" y="{sy(v) + 4:.1f}" text-anchor="end" fill="{INK2}">{_num(v)}</text>')
    out.append(f'<text x="12" y="{top + ph / 2:.0f}" fill="{INK2}" transform="rotate(-90 12 {top + ph / 2:.0f})" '
               f'text-anchor="middle">{escape(y_label)}</text>')
    for k in range(5):
        xv = x0 + (x1 - x0) * k / 4
        lab = hhmm(xv) if x_is_time else _num(xv)
        out.append(f'<text x="{sx(xv):.1f}" y="{height - 12}" text-anchor="middle" fill="{INK2}">{escape(lab)}</text>')
    for v, label in ref_lines:
        out.append(f'<line class="ref" x1="{left}" x2="{left + pw}" y1="{sy(v):.1f}" y2="{sy(v):.1f}" stroke="{REF}" '
                   f'stroke-dasharray="4 3" stroke-width="1"/><text x="{left + pw + 4}" y="{sy(v) + 4:.1f}" '
                   f'fill="{INK}">{escape(label)}</text>')
    for i, (name, s) in enumerate(series):
        if not s:
            continue
        color = SERIES[i % len(SERIES)]
        d = " ".join(f"{'M' if j == 0 else 'L'}{sx(x):.1f},{sy(y):.1f}" for j, (x, y) in enumerate(s))
        out.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="2" stroke-linejoin="round"/>')
        for x, y in s[:: max(1, len(s) // 40)]:
            lab = hhmm(x) if x_is_time else _num(x)
            out.append(f'<circle cx="{sx(x):.1f}" cy="{sy(y):.1f}" r="6" fill="transparent">'
                       f"<title>{escape(name)}: {_num(y)} at {escape(lab)}</title></circle>")
        if len(series) > 1:
            lx, ly = s[-1]
            out.append(f'<text x="{sx(lx) + 6:.1f}" y="{sy(ly) + 4:.1f}" fill="{INK}">{escape(name)}</text>')
    out.append("</svg>")
    return "".join(out)


def bar_chart(items: list[tuple[str, float]], *, unit: str, width=640) -> str:
    title = f"Bars: {unit}"
    if not items:
        return _empty(width, 60, title)
    bar, gap, left, right = 18, 8, 150, 70
    height = len(items) * (bar + gap) + 16
    top = max((v for _, v in items), default=0) or 1
    pw = width - left - right
    out = [_open(width, height, title)]
    for i, (label, v) in enumerate(items):
        y = 8 + i * (bar + gap)
        w = max(0.0, v / top * pw)
        out.append(f'<text x="{left - 8}" y="{y + bar * 0.7:.1f}" text-anchor="end" fill="{INK}">{escape(label)}</text>')
        if w > 0:
            out.append(f'<rect x="{left}" y="{y}" width="{w:.1f}" height="{bar}" rx="4" fill="{SERIES[0]}">'
                       f"<title>{escape(label)}: {_num(v)} {escape(unit)}</title></rect>")
        out.append(f'<text x="{left + w + 6:.1f}" y="{y + bar * 0.7:.1f}" fill="{INK}">{_num(v)} {escape(unit)}</text>')
    out.append("</svg>")
    return "".join(out)


def histogram(bins: list[tuple[str, int]], *, x_label: str, width=640, height=200) -> str:
    title = f"Histogram: {x_label}"
    if not bins or not any(n for _, n in bins):
        return _empty(width, height, title)
    left, right, top, bottom = 44, 12, 18, 44
    pw, ph = width - left - right, height - top - bottom
    peak = max(n for _, n in bins)
    bw = pw / len(bins)
    out = [_open(width, height, title)]
    out.append(f'<line x1="{left}" x2="{left + pw}" y1="{top + ph}" y2="{top + ph}" stroke="{INK2}"/>')
    for i, (label, n) in enumerate(bins):
        h = n / peak * ph
        x = left + i * bw + 1
        if h > 0:
            out.append(f'<rect x="{x:.1f}" y="{top + ph - h:.1f}" width="{bw - 2:.1f}" height="{h:.1f}" rx="2" '
                       f'fill="{SERIES[0]}"><title>{escape(label)}: {n}</title></rect>')
        out.append(f'<text x="{x + bw / 2 - 1:.1f}" y="{top + ph + 14}" text-anchor="middle" fill="{INK2}" '
                   f'font-size="10">{escape(label)}</text>')
    out.append(f'<text x="{left}" y="{top - 6}" fill="{INK2}">most: {peak}</text>')
    out.append(f'<text x="{left + pw / 2:.0f}" y="{height - 6}" text-anchor="middle" fill="{INK2}">'
               f"{escape(x_label)}</text></svg>")
    return "".join(out)


ROLE_WORD = {"both": "in / out", "entrance": "in", "exit": "out"}
DOOR_COLOUR = {"both": SERIES[1], "entrance": "#1a8a3a", "exit": "#c43a3a"}


def _arrow(x: float, y: float, nx: float, ny: float, inward: bool, s: float, colour: str) -> str:
    """A small arrow just inside the room at the door point (x, y) px: pointing in (inward) or out."""
    near, far = (x + nx * 0.1 * s, y + ny * 0.1 * s), (x + nx * 0.55 * s, y + ny * 0.55 * s)
    (fx, fy), (tx, ty) = (near, far) if inward else (far, near)
    ux, uy = (tx - fx), (ty - fy)
    L = math.hypot(ux, uy) or 1.0
    ux, uy = ux / L, uy / L
    h = min(7.0, 0.4 * L)
    return (f'<line x1="{fx:.1f}" y1="{fy:.1f}" x2="{tx:.1f}" y2="{ty:.1f}" stroke="{colour}" stroke-width="2"/>'
            f'<path d="M{tx - ux * h - uy * h * 0.7:.1f} {ty - uy * h + ux * h * 0.7:.1f}L{tx:.1f} {ty:.1f}'
            f'L{tx - ux * h + uy * h * 0.7:.1f} {ty - uy * h - ux * h * 0.7:.1f}" fill="none" stroke="{colour}" '
            f'stroke-width="2"/>')


def layout_marks(venue, s: float) -> str:
    """Doors (coloured by role, with in / out arrows), barriers (dashed) and closed areas (hatched) at scale s px/m."""
    out = []
    closed = list(getattr(venue, "closed", ()) or ())
    if closed:
        out.append('<defs><pattern id="lc-hatch" width="6" height="6" patternUnits="userSpaceOnUse" '
                   'patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="6" stroke="#888" stroke-width="1.5"/>'
                   '</pattern></defs>')
        for r in closed:
            out.append(f'<rect x="{r.x0 * s:.1f}" y="{r.y0 * s:.1f}" width="{(r.x1 - r.x0) * s:.1f}" '
                       f'height="{(r.y1 - r.y0) * s:.1f}" fill="url(#lc-hatch)" stroke="#888"><title>Closed area</title></rect>')
    for b in getattr(venue, "barriers", ()) or ():
        pts = " ".join(f"{x * s:.1f},{y * s:.1f}" for x, y in b)
        out.append(f'<polyline points="{pts}" fill="none" stroke="{INK}" stroke-width="2.5" stroke-dasharray="6 4">'
                   f'<title>Barrier</title></polyline>')
    doors = list(venue.doors)
    for i, d in enumerate(doors):
        x0, y0, x1, y1 = d.segment
        colour = DOOR_COLOUR[d.role]
        name = "Door" if len(doors) == 1 else f"Door {i + 1}"
        out.append(f'<line x1="{x0 * s:.1f}" y1="{y0 * s:.1f}" x2="{x1 * s:.1f}" y2="{y1 * s:.1f}" stroke="{colour}" '
                   f'stroke-width="5"><title>{name} ({ROLE_WORD[d.role]})</title></line>')
        mx, my = d.mid
        nx, ny = d.normal
        if d.role in ("both", "entrance"):
            out.append(_arrow(mx * s - ny * 6, my * s + nx * 6, nx, ny, True, s, colour))
        if d.role in ("both", "exit"):
            out.append(_arrow(mx * s + ny * 6, my * s - nx * 6, nx, ny, False, s, colour))
        lx, ly = mx * s + nx * (0.75 * s + 8), my * s + ny * (0.75 * s + 8)
        out.append(f'<text x="{lx:.1f}" y="{ly + 4:.1f}" text-anchor="middle" fill="{INK}" font-size="11" '
                   f'paint-order="stroke" stroke="#ffffff" stroke-width="3">{name} ({ROLE_WORD[d.role]})</text>')
    return "".join(out)


def floor_map(venue, grid: list[list[float]], cell: float, *, label: str, width=640, marks=None) -> str:
    """The room's floor with a per-cell value in blue; `marks`: ranked bottlenecks ({at, rank, near}) drawn as
    numbered red rings."""
    title = f"Floor map: {label}"
    s = width / venue.width
    height = venue.depth * s
    out = [_open(width, height + 24, title)]
    out.append(f'<rect x="0" y="0" width="{width}" height="{height:.1f}" fill="#f9f9f9" stroke="{INK2}"/>')
    top = max((v for row in grid for v in row), default=0.0)
    if top > 0:
        for iy, row in enumerate(grid):
            for ix, v in enumerate(row):
                if v <= 0:
                    continue
                k = min(len(SEQ) - 1, 1 + int(v / top * (len(SEQ) - 2)))
                out.append(f'<rect x="{ix * cell * s:.1f}" y="{iy * cell * s:.1f}" width="{cell * s:.1f}" '
                           f'height="{cell * s:.1f}" fill="{SEQ[k]}"><title>{_num(v)} {escape(label)}</title></rect>')
    for o in venue.obstacles:
        out.append(f'<rect x="{o.x0 * s:.1f}" y="{o.y0 * s:.1f}" width="{(o.x1 - o.x0) * s:.1f}" '
                   f'height="{(o.y1 - o.y0) * s:.1f}" fill="#d9d9d9"/>')
    for b in venue.booths:
        a = b.area
        out.append(f'<rect x="{a.x0 * s:.1f}" y="{a.y0 * s:.1f}" width="{(a.x1 - a.x0) * s:.1f}" '
                   f'height="{(a.y1 - a.y0) * s:.1f}" fill="none" stroke="{INK}" stroke-dasharray="3 2"/>'
                   f'<text x="{(a.x0 + a.x1) / 2 * s:.1f}" y="{(a.y0 + a.y1) / 2 * s:.1f}" text-anchor="middle" '
                   f'fill="{INK}" font-size="11" paint-order="stroke" stroke="#ffffff" stroke-width="3">'
                   f"{escape(b.name)}</text>")
    for poly in getattr(venue, "buildings", ()) or ():          # a festival ground: buildings around it (OSM)
        pts = " ".join(f"{x * s:.1f},{y * s:.1f}" for x, y in poly)
        out.append(f'<polygon points="{pts}" fill="#c4ccd6" stroke="#a9b4c2"><title>Building</title></polygon>')
    out.append(layout_marks(venue, s))
    for i, m in enumerate(marks or ()):
        mx, my = m["at"][0] * s, m["at"][1] * s
        rank = m.get("rank", i + 1)
        out.append(f'<g class="bn-mark"><title>Bottleneck {rank}: {escape(m.get("near", ""))}</title>'
                   f'<circle cx="{mx:.1f}" cy="{my:.1f}" r="11" fill="none" stroke="#c43a3a" stroke-width="3"/>'
                   f'<text x="{mx:.1f}" y="{my + 4:.1f}" text-anchor="middle" font-size="11" font-weight="700" '
                   f'fill="#c43a3a" paint-order="stroke" stroke="#ffffff" stroke-width="3">{rank}</text></g>')
    key = " Red rings: bottlenecks, numbered by rank." if marks else ""
    if getattr(venue, "attribution", ""):
        key += " Grey: off the ground. Building outlines © OpenStreetMap contributors."
    out.append(f'<text x="0" y="{height + 18:.1f}" fill="{INK2}">Darker blue: more {escape(label)} '
               f"(busiest cell {_num(top)}).{key}</text></svg>")
    return "".join(out)
