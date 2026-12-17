"""The Venue replay analysis as a self-contained report page, in the event report's style (backend/report_html.py):
inline CSS and an inline SVG map, no external URL; `tools=True` adds the Download HTML / Download JSON / Print bar
and the dismissible hint, `tools=False` is the downloaded file (no script)."""
from __future__ import annotations

import time
from html import escape

from backend.report_html import CSS, HINT, SCRIPT, _dur, _pct, _Text
from backend.venue_analysis import clock

PURPOSE = ("What slowed people down in this replayed venue run, where they stood and got stuck, when it was crowded, "
           "and what to change in the layout.")
EXTRA_CSS = (".vmap{width:100%;height:auto;display:block;margin:8px 0;background:#f4f4f4;border:1px solid #e6e6e6}"
             ".vmap .walk{fill:#fff;stroke:#bbb;stroke-width:.3}.vmap .bld{fill:#d9d9d9}.vmap .fp{fill:#c9b8a6}"
             ".vmap .bn circle{fill:#d62728;stroke:#fff;stroke-width:.4}.vmap .bn text{fill:#fff;font:bold 3px sans-serif;"
             "text-anchor:middle}.vmap .stuck{fill:#ff7f0e;stroke:#fff;stroke-width:.3}"
             ".key span{display:inline-block;width:12px;height:12px;margin:0 4px 0 12px;vertical-align:-2px}")


def floor_svg(site, an) -> str:
    """The venue's walkable area, buildings and stalls, with where people stood (blue), bottlenecks (red, numbered)
    and stuck spots (orange). Local metres, y up (flipped for SVG)."""
    x0, y0, x1, y1 = site.bounds
    W, H = x1 - x0, y1 - y0
    P = lambda x, y: f"{x - x0:.1f} {y1 - y:.1f}"   # noqa: E731
    path = lambda rings: "".join("".join("M" + "L".join(P(*p) for p in r) + "Z" for r in [g["outer"], *g.get("holes", [])])
                                 for g in rings)  # noqa: E731
    out = [f'<svg class="vmap" viewBox="0 0 {W:.1f} {H:.1f}" role="img" aria-label="Venue map: where people stood, '
           f'bottlenecks and stuck spots">']
    for b in site.buildings:
        out.append(f'<path class="bld" d="{path(b["rings"])}"/>')
    for w in site.walkable:
        out.append(f'<path class="walk" fill-rule="evenodd" d="{path(w["rings"])}"/>')
    for f in site.footprints:
        out.append(f'<path class="fp" d="{path(f["rings"])}"><title>{escape(f["name"])}</title></path>')
    d = an["dwell"]
    top = max((c[2] for c in d["cells"]), default=0)
    c, (ox, oy) = d["cell"], d["origin"]
    for ix, iy, v in d["cells"]:
        k = min(1.0, v / top) ** 0.5 if top else 0      # square root: the hottest cells do not wash out the rest
        out.append(f'<rect x="{ox + ix * c - x0:.1f}" y="{y1 - (oy + (iy + 1) * c):.1f}" width="{c}" height="{c}" '
                   f'fill="rgba(35,112,205,{0.12 + 0.78 * k:.2f})"><title>{v} person-minutes standing</title></rect>')
    r = max(1.5, min(W, H) / 60)
    for s in an["stuck"]["spots"]:
        x, y = s["at"][0] - x0, y1 - s["at"][1]
        out.append(f'<path class="stuck" d="M{x:.1f} {y - r:.1f}L{x + r:.1f} {y:.1f}L{x:.1f} {y + r:.1f}L{x - r:.1f} '
                   f'{y:.1f}Z"><title>Stuck spot: {escape(s["place"])}</title></path>')
    for i, b in enumerate(an["bottlenecks"]):
        x, y = b["at"][0] - x0, y1 - b["at"][1]
        out.append(f'<g class="bn"><circle cx="{x:.1f}" cy="{y:.1f}" r="{r * 1.3:.1f}"><title>Bottleneck {i + 1}: '
                   f'{escape(b["near"])}</title></circle><text x="{x:.1f}" y="{y + 1:.1f}" '
                   f'style="font-size:{r * 1.6:.1f}px">{i + 1}</text></g>')
    out.append("</svg>")
    return "".join(out)


def _body(an: dict, T, site) -> str:
    out = [f'<p class="sub">{escape(an.get("venue") or "")} · {escape(an.get("behaviour") or "")} · '
           f'{an.get("people") or 0:,} people · {_dur(an["duration_s"])} simulated · from the {escape(an["source"])}</p>']
    out.append('<h2>Suggestions</h2><ul class="suggest">' + "".join(f"<li>{escape(x)}</li>" for x in an["suggestions"])
               + "</ul>")
    out.append("<h2>Map</h2>")
    if site is not None:
        out.append(floor_svg(site, an))
        out.append('<p class="key"><span style="background:rgba(35,112,205,.7)"></span>Where people stood (darker: '
                   'longer)<span style="background:#d62728;border-radius:50%"></span>Bottleneck'
                   '<span style="background:#ff7f0e"></span>Stuck spot</p>')
    out.append("<h2>Bottlenecks</h2>")
    if an["bottlenecks"]:
        out.append(f"<p>{T('Each bottleneck: a busy stretch of walkway where people moved much slower than elsewhere (people per m² while in use, and how fast they moved). Widths are measured on the venue map.')}</p>")
        out.append('<table><thead><tr><th>#</th><th>Where</th><th class="n">Width</th><th class="n">Busy</th>'
                   '<th class="n">Per m²</th><th class="n">Speed</th></tr></thead><tbody>' + "".join(
                       f"<tr><td>{i + 1}</td><td>{escape(b['near'][0].upper() + b['near'][1:])}</td>"
                       f"<td class=\"n\">{b['width_m']:.1f} m</td><td class=\"n\">{_pct(b['busy_share'])}</td>"
                       f"<td class=\"n\">{b['density']}</td><td class=\"n\">{b['speed_mps']} m/s</td></tr>"
                       for i, b in enumerate(an["bottlenecks"])) + "</tbody></table>")
    else:
        out.append('<p class="empty">No bottleneck: the busy walkways kept moving.</p>')
    d = an["dwell"]
    out.append("<h2>Where people stood</h2>")
    if d["top"]:
        out.append("<ul>" + "".join(f"<li>{escape(t['where'])}: {t['person_min']:g} person-minutes</li>"
                                    for t in d["top"]) + "</ul>")
    else:
        out.append('<p class="empty">Nobody stood still long enough to show.</p>')
    st = an["stuck"]
    out.append("<h2>Stuck and near-stuck spots</h2>")
    out.append(f"<p>Still on a walkway for {int(st['stuck_s'])} s or more (stuck): {st['stuck']} times; for "
               f"{int(st['near_stuck_s'])}–{int(st['stuck_s'])} s (near-stuck): {st['near_stuck']} times. Standing in a "
               f"stage audience does not count.</p>")
    if st["spots"]:
        out.append("<ul>" + "".join(f"<li>{escape(x['place'])}: {x['stuck']} stuck, {x['near_stuck']} near-stuck, "
                                    f"longest {_dur(x['longest_s'])}</li>" for x in st["spots"]) + "</ul>")
    c = an["crowded"]
    out.append("<h2>Crowded time</h2>")
    if c["periods"]:
        out.append(f"<p>{c['level']:,} or more people in the venue (near the peak of {c['peak']:,}) for "
                   f"{_dur(c['crowded_s'])}: " + escape(", ".join(f"{clock(p['start'])}–{clock(p['end'])}"
                                                                    for p in c["periods"])) + " into the run.</p>")
    else:
        out.append('<p class="empty">The venue never filled up.</p>')
    cm = c["density_cell_m"]
    out.append(f"<p>{T(f'Some {cm:g} m × {cm:g} m spot at or above 2 people per m²')}: "
               f"{_dur(c['above2_s'])}; at or above 4: {_dur(c['above4_s'])}; highest: {c['peak_density']:g} people per "
               f"m²{' at ' + clock(c['peak_density_t']) if c['peak_density_t'] is not None else ''}.</p>")
    it = an["intentions"]
    out.append("<h2>What each kind of visitor got</h2>")
    if it["available"]:
        out.append('<table><thead><tr><th>Visitors</th><th class="n">People</th><th class="n">Stopped</th>'
                   '<th class="n">Stops each</th><th class="n">Time in the venue</th></tr></thead><tbody>' + "".join(
                       f"<tr><td>{escape(r['label'])}</td><td class=\"n\">{r['people']:,}</td>"
                       f"<td class=\"n\">{_pct(r['stopped_share'])}</td><td class=\"n\">{r['stops_each']:g}</td>"
                       f"<td class=\"n\">{_dur(r['avg_time_s'])}</td></tr>" for r in it["rows"]) + "</tbody></table>")
        out.append(f'<p class="sub">{escape(it["note"])}</p>')
    else:
        out.append(f'<p class="empty">{escape(it["note"])}</p>')
    return "".join(out)


def render(an: dict, *, tools: bool, links: dict | None = None, site=None) -> str:
    T = _Text()
    title = f"Venue run analysis · {an.get('title') or an['run']}"
    head = [f"<h1>{escape(title)}</h1>"]
    if tools:
        links = links or {}
        head.append(f'<p class="purpose">{escape(PURPOSE)}</p>')
        head.append('<nav class="report-tools" aria-label="Report actions">'
                    f'<a class="button" id="dl-html" href="{escape(links.get("html", "#"))}" download '
                    'title="Save this report as one HTML file you can open offline or print.">Download HTML</a>'
                    f'<a class="button" id="dl-json" href="{escape(links.get("json", "#"))}" download '
                    'title="Save the numbers behind this report as JSON.">Download JSON</a>'
                    '<button type="button" id="print" title="Print this report or save it as PDF.">Print</button>'
                    "</nav>")
        head.append(f'<aside class="howto" data-hint="report"><p>{escape(HINT)}</p>'
                    '<button type="button" title="Hide this tip; it stays hidden on this device.">Hide</button></aside>')
    body = _body(an, T, site)
    script = f"<script>{SCRIPT}</script>" if tools else ""
    return ("<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            f"<title>{escape(title)} · LocusConnect</title><style>{CSS}{EXTRA_CSS}</style></head><body><main>"
            + "".join(head) + body + f'<p class="sub">Made by LocusConnect, {escape(time.strftime("%Y-%m-%d %H:%M"))}.</p>'
            + "</main>" + script + "</body></html>")
