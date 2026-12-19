"""Self-contained report pages: event report, booth report, personal summary.

`render(report, kind, tools=False)` is the downloaded file: one HTML document with inline CSS and inline SVG charts,
no script and no external URL, so it opens offline and prints (A4). `tools=True` is the page viewed on the server:
the same document plus a purpose line, a toolbar (Download HTML, Download JSON, Print) and a dismissible how-to hint.
Glossary terms are wrapped in `<abbr class="term" title="...">` so the explanations travel with the file.
"""
from __future__ import annotations

import re
import time
from html import escape
from typing import Literal

from backend import svg_charts as ch
from backend.demo_venue import load_venue
from backend.staff import ACT_AFTER_S

TERMS: dict[str, str] = {
    "CO₂": "Carbon dioxide that people breathe out; here it is estimated from the number of people, not measured, "
           "and shows how fresh the air is.",
    "ppm": "Parts per million: 1000 ppm means 0.1 % of the air.",
    "estimated": "Worked out from the number of people with a simple model; there are no air sensors in the room.",
    "dwell time": "How long a visitor stays at a booth.",
    "stoppers": "People who stopped at the booth for a visit (4 s or more in front of it).",
    "passers-by": "People who came within 1.5 m of the booth but did not stop.",
    "conversion rate": "The share of people near a booth who stopped for a visit.",
    "people per m²": "How many people stand on one square metre of floor; above 2 feels crowded, above 4 is unsafe.",
    "bottleneck": "A busy stretch of aisle where people move much slower than elsewhere.",
    "UWB": "Ultra-wideband radio: the tags and anchors that measure where each person is, to about 10-30 cm.",
    "density method": "The way the positions are turned into people per m² to find crowded spots (DBSCAN + Grid, "
                      "Grid, DBSCAN, KDE, Voronoi or k-NN).",
}

PURPOSE = {
    "event": "The organizer's report for this event: attendance, crowd behaviour, booths, safety, layout and air.",
    "booth": "Your booth's report for this event: visitors, stoppers and passers-by, dwell time, reviews and photos.",
    "person": "Your own summary of the event: the booths you visited, your time, distance walked, reviews and photos.",
}
TITLE = {"event": "Event report", "booth": "Booth report", "person": "Your event summary"}
HINT = ("Download HTML saves this report as one file you can open offline or print; Download JSON saves the numbers "
        "behind it. Dotted words explain themselves when you hover them.")

CSS = """
:root{--ink:#191919;--ink2:#666;--line:#e6e6e6;--accent:#257de0}
*{box-sizing:border-box}body{margin:0;background:#f9f9f9;color:var(--ink);
font:15px/1.5 system-ui,-apple-system,'Segoe UI',sans-serif}
main{max-width:860px;margin:0 auto;padding:24px 20px 48px;background:#fff}
h1{font-size:26px;margin:0 0 4px}h2{font-size:19px;margin:28px 0 8px;border-bottom:1px solid var(--line);padding-bottom:4px}
h3{font-size:15px;margin:16px 0 4px}.sub{color:var(--ink2);margin:0 0 12px}.purpose{margin:0 0 12px}
.report-tools{display:flex;gap:8px;flex-wrap:wrap;margin:0 0 12px}
.button,button{display:inline-block;padding:6px 12px;border:1px solid var(--accent);border-radius:6px;background:#fff;
color:var(--accent);font:inherit;text-decoration:none;cursor:pointer}
.howto{background:#eef5fd;border:1px solid #cce3fd;border-radius:6px;padding:8px 12px;margin:0 0 12px;display:flex;
gap:12px;align-items:flex-start}.howto[hidden]{display:none}.howto p{margin:0;flex:1}
.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px;margin:8px 0}
.tile{border:1px solid var(--line);border-radius:6px;padding:8px}.tile b{display:block;font-size:20px}
.tile span{color:var(--ink2);font-size:13px}
table{border-collapse:collapse;width:100%;font-size:14px}th,td{text-align:left;padding:4px 6px;border-bottom:1px solid var(--line)}
th{color:var(--ink2);font-weight:600}td.n,th.n{text-align:right}
abbr.term{text-decoration:underline dotted;cursor:help}
.empty{color:var(--ink2);font-style:italic}.chart{max-width:100%;height:auto;display:block;margin:8px 0}
.photos{display:flex;gap:8px;flex-wrap:wrap}.photos img{width:180px;height:135px;object-fit:cover;border-radius:6px}
blockquote{margin:6px 0;padding:4px 10px;border-left:3px solid var(--line)}
ul.assume{color:var(--ink2);font-size:14px}
@media print{@page{size:A4;margin:14mm}body{background:#fff}main{padding:0;max-width:none}
.report-tools,.howto{display:none!important}h2{break-after:avoid}.chart,table,.tile{break-inside:avoid}}
"""

SCRIPT = """
(function(){
  var KEY='locus.hint.report', hint=document.querySelector('.howto[data-hint="report"]');
  function get(){try{return localStorage.getItem(KEY);}catch(e){return null;}}
  function set(v){try{localStorage.setItem(KEY,v);}catch(e){}}
  if(hint){
    if(get()==='hidden'){hint.hidden=true;}
    var hide=hint.querySelector('button');
    if(hide){hide.addEventListener('click',function(){hint.hidden=true;set('hidden');});}
  }
  var p=document.getElementById('print');
  if(p){p.addEventListener('click',function(){window.print();});}
})();
"""


class _Text:
    """Escapes text and wraps the first occurrence of each glossary term in an <abbr>."""

    def __init__(self):
        self.used: set[str] = set()
        self._re = re.compile("|".join(re.escape(t) for t in sorted(TERMS, key=len, reverse=True)))

    def __call__(self, text: str) -> str:
        out, pos = [], 0
        for m in self._re.finditer(text):
            term = m.group(0)
            if term in self.used:
                continue
            self.used.add(term)
            out.append(escape(text[pos:m.start()]))
            out.append(f'<abbr class="term" title="{escape(TERMS[term])}">{escape(term)}</abbr>')
            pos = m.end()
        out.append(escape(text[pos:]))
        return "".join(out)


def _dur(s: float | None) -> str:
    if s is None:
        return "–"
    s = int(round(s))
    if s < 60:
        return f"{s} s"
    m, s = divmod(s, 60)
    if m < 60:
        return f"{m} min {s} s" if s else f"{m} min"
    h, m = divmod(m, 60)
    return f"{h} h {m} min"


def _when(t: float | None) -> str:
    return "–" if t is None else ch.hhmm(t)


def _pct(v: float | None) -> str:
    return "–" if v is None else f"{round(100 * v)} %"


ZONE_ROWS = 40


def _answer(z: dict) -> str:
    if z["who"] is None:
        return "Nobody"
    return f"{z['who']}, after {_dur(z['answer_s'])}" if z["answer_s"] is not None else z["who"]


def _zones(zones: list[dict]) -> list[str]:
    """Crowding per zone: one line of totals, a row per zone (most crowded time first), then every time it happened."""
    act = [z for z in zones if z["lasted_s"] >= ACT_AFTER_S]
    answered = [z for z in zones if z["who"] is not None]
    waits = [z["answer_s"] for z in answered if z["answer_s"] is not None]
    n = len(zones)
    line = (f"<p>Crowding alerts: <strong>{n}</strong>. {len(act)} lasted {ACT_AFTER_S:g} s or more. "
            f"Staff answered {len(answered)}")
    if waits:
        line += f", after {_dur(sum(waits) / len(waits))} on average"
    out = [line + ".</p>"]
    by: dict[str, list[dict]] = {}
    for z in zones:
        by.setdefault(z["where"], []).append(z)
    rows = sorted(by.items(), key=lambda kv: -sum(z["lasted_s"] for z in kv[1]))
    out.append('<h3>Crowded zones</h3><table><thead><tr><th>Zone</th><th class="n">Alerts</th>'
               '<th class="n">Crowded in total</th><th class="n">Longest</th><th class="n">Most people</th>'
               '<th class="n">Highest per m²</th></tr></thead><tbody>' + "".join(
                   f"<tr><td>{escape(name)}</td><td class=\"n\">{len(zs)}</td>"
                   f"<td class=\"n\">{_dur(sum(z['lasted_s'] for z in zs))}</td>"
                   f"<td class=\"n\">{_dur(max(z['lasted_s'] for z in zs))}</td>"
                   f"<td class=\"n\">{max(z['people'] for z in zs)}</td>"
                   f"<td class=\"n\">{max(z['density'] for z in zs):.1f}</td></tr>" for name, zs in rows) + "</tbody></table>")
    shown = sorted(sorted(zones, key=lambda z: -z["lasted_s"])[:ZONE_ROWS], key=lambda z: z["started"])
    out.append('<h3>Each alert</h3><table><thead><tr><th>Time</th><th>Zone</th><th class="n">Most people</th>'
               '<th class="n">Stayed crowded</th><th>Staff answered</th></tr></thead><tbody>' + "".join(
                   f"<tr><td>{_when(z['started'])}</td><td>{escape(z['where'])}</td><td class=\"n\">{z['people']}</td>"
                   f"<td class=\"n\">{_dur(z['lasted_s'])}{' (still crowded at the end)' if z['open'] else ''}</td>"
                   f"<td>{escape(_answer(z))}</td></tr>" for z in shown) + "</tbody></table>")
    note = "Most people counts those in the crowded part of the zone. Stayed crowded includes the 3 s an alert takes to clear. The answer time is when staff pressed I'm going or I'm there, not when they arrived."
    if n > len(shown):
        note = f"The {len(shown)} longest of {n} alerts are listed. " + note
    out.append(f'<p class="empty">{note}</p>')
    return out


def _tile(value: str, label: str, T) -> str:
    return f'<div class="tile"><b>{escape(value)}</b><span>{T(label)}</span></div>'


def _stars(n: int) -> str:
    return "★" * int(n) + "☆" * (5 - int(n))


def _reviews(reviews: list[dict], T, names: dict | None = None) -> str:
    if not reviews:
        return '<p class="empty">No reviews yet.</p>'
    out = []
    for r in reviews:
        where = f" · {escape(names.get(r['booth_id'], r['booth_id']))}" if names and r.get("booth_id") else ""
        out.append(f"<blockquote><b>{_stars(r['stars'])}</b> <span class=\"sub\">{_when(r['t'])}{where}</span>"
                   f"<br>{escape(r.get('text') or '')}</blockquote>")
    return "".join(out)


def _photos(uris: list[str], n: int) -> str:
    if not uris:
        return '<p class="empty">No photos yet.</p>' if not n else f'<p class="sub">{n} photos (too large to embed).</p>'
    more = f'<p class="sub">Showing {len(uris)} of {n} photos.</p>' if n > len(uris) else ""
    return '<div class="photos">' + "".join(f'<img alt="Booth photo" src="{u}">' for u in uris) + "</div>" + more


def _mode_line(meta: dict) -> str:
    sim = meta.get("mode") == "simulation"
    return ("Simulation · Positions from the simulated crowd" if sim else "Real-time · Positions from real tags")


def _analysis(an: dict | None, T, venue) -> str:
    """Stop & analyse (backend/analysis.py): suggestions first, then the evidence."""
    if not an:
        return ""
    out = ["<h2>Analysis</h2>"]
    if an.get("summary"):
        out.append(f'<p class="an-summary"><b>{escape(an["summary"])}</b></p>')
    out.append(f"<p>{T('What to change in the layout, from where people slowed down, stood still or crowded.')}</p>")
    out.append('<h3>Suggestions</h3><ul class="suggest">' + "".join(f"<li>{escape(x)}</li>" for x in an["suggestions"])
               + "</ul>")
    out.append("<h3>Bottlenecks</h3>")
    if an["bottlenecks"]:
        out.append("<p>Ranked by the person-minutes lost there: standing still in an aisle spot (8 s or more at a "
                   "time), or queuing at a door. An aisle spot counts when its people moved much slower than in the "
                   "other aisles, or when people stood still there for 20 s or more three times or more. Per m²: "
                   "people per square metre while the spot was in use.</p>")
        out.append('<table><thead><tr><th class="n">#</th><th>Where</th><th>Why</th><th class="n">Lost</th>'
                   '<th class="n">Stuck</th><th class="n">Width</th><th class="n">Per m²</th><th class="n">Speed</th>'
                   '</tr></thead><tbody>' + "".join(
                       f"<tr><td class=\"n\">{b.get('rank', i + 1)}</td>"
                       f"<td>{escape(b['near'][0].upper() + b['near'][1:])}</td><td>{escape(b.get('cause', ''))}</td>"
                       f"<td class=\"n\">{b.get('lost_min', b['person_min']):g} person-min</td>"
                       f"<td class=\"n\">{b.get('stuck', '–') if b['kind'] == 'aisle' else '–'}</td>"
                       f"<td class=\"n\">{b['width_m']:.1f} m</td><td class=\"n\">{b['density']}</td>"
                       f"<td class=\"n\">{b['speed_mps']} m/s</td></tr>" for i, b in enumerate(an["bottlenecks"]))
                   + "</tbody></table>")
    else:
        out.append('<p class="empty">No bottleneck: no door jammed and nobody stood still again and again in an aisle.</p>')
    if an.get("doors"):
        out.append("<h3>Doors</h3>")
        out.append(f"<p>{T('People in and out by each door, and the queue at it (slow, within 1.5 m, not at a booth); jammed: 4 or more queuing.')}</p>")
        out.append('<table><thead><tr><th>Door</th><th>Role</th><th class="n">In</th><th class="n">Out</th>'
                   '<th class="n">Queue (avg)</th><th class="n">Longest</th><th class="n">Jammed</th></tr></thead><tbody>' + "".join(
                       f"<tr><td>{escape(x['name'])}</td><td>{escape(x['role_text'])}</td><td class=\"n\">{x['in']}</td>"
                       f"<td class=\"n\">{x['out']}</td><td class=\"n\">{x['queue_avg']:.1f}</td>"
                       f"<td class=\"n\">{x['queue_max']}</td><td class=\"n\">{_dur(x['jam_s'])} ({_pct(x['jam_share'])})</td></tr>"
                       for x in an["doors"]) + "</tbody></table>")
    d = an["dwell"]
    out.append("<h3>Dwell heatmap: where people stood, and the bottlenecks</h3>")
    if venue is not None and (any(v for row in d["grid"] for v in row) or an["bottlenecks"]):
        out.append(ch.floor_map(venue, d["grid"], d["cell"], label="person-minutes standing",
                                marks=an["bottlenecks"]))
    else:
        out.append('<p class="empty">Nobody stood still long enough to show.</p>')
    out.append("<h3>Booths that blocked each other</h3>")
    if an["blocking"]:
        out.append("<ul>" + "".join(f"<li>{escape(p['a_name'])} and {escape(p['b_name'])}: {_dur(p['seconds'])} "
                                    f"({_pct(p['share'])} of the event)</li>" for p in an["blocking"]) + "</ul>")
    else:
        out.append('<p class="empty">No two full booths stood in each other\'s way.</p>')
    st = an["stuck"]
    out.append("<h3>Stuck and near-stuck spots</h3>")
    out.append(f"<p>Still in an aisle for {int(st['stuck_s'])} s or more (stuck): {st['stuck']} times; for "
               f"{int(st['near_stuck_s'])}–{int(st['stuck_s'])} s (near-stuck): {st['near_stuck']} times. Aisle chats "
               f"count too.</p>")
    if st["spots"]:
        out.append("<ul>" + "".join(f"<li>{escape(x['near'][0].upper() + x['near'][1:])}: {x['stuck']} stuck, "
                                    f"{x['near_stuck']} near-stuck, longest {_dur(x['longest_s'])}</li>"
                                    for x in st["spots"]) + "</ul>")
    c = an["crowded"]
    out.append("<h3>Crowded time</h3>")
    if c["periods"]:
        out.append(f"<p>{c['level']} or more people in the room (near the peak of {c['peak']}) for "
                   f"{_dur(c['crowded_s'])}: " + escape(", ".join(f"{_when(p['start'])}–{_when(p['end'])}"
                                                                    for p in c["periods"])) + ".</p>")
    else:
        out.append('<p class="empty">The room never filled up.</p>')
    out.append(f"<p>At or above 2 people per m² somewhere: {_dur(c['above2_s'])}; at or above 4: "
               f"{_dur(c['above4_s'])}; crowding alerts: {c['alerts']}.</p>")
    out.append("<h3>What each kind of visitor got</h3>")
    if an["intentions"]:
        out.append('<table><thead><tr><th>Visitors</th><th class="n">People</th><th>Outcome</th>'
                   '<th class="n">Booths per visit</th><th class="n">Time in the room</th></tr></thead><tbody>' + "".join(
                       f"<tr><td>{escape(x['label'])}</td><td class=\"n\">{x['people']}</td>"
                       f"<td>{escape(x['outcome']['text'])}</td><td class=\"n\">{x['booths_per_visit']:g}</td>"
                       f"<td class=\"n\">{_dur(x['avg_time_s'])}</td></tr>" for x in an["intentions"]) + "</tbody></table>")
    else:
        out.append('<p class="empty">Intentions are known only for the simulated crowd.</p>')
    return "".join(out)


def _event(r: dict, T, venue) -> str:
    m, a, c, s, lay, env = r["meta"], r["attendance"], r["crowd"], r["safety"], r["layout"], r["environment"]
    names = {b["id"]: b["name"] for b in r["booths"]}
    out = [f'<p class="sub">{escape(m.get("venue") or "")} · {escape(_mode_line(m))} · {_when(m["started"])}–'
           f'{_when(m.get("ended"))} ({_dur(m.get("duration_s"))})</p>']
    out.append(_analysis(r.get("analysis"), T, venue))
    out.append("<h2>Attendance</h2>")
    if not a["total_visitors"]:
        out.append('<p class="empty">No visitors were seen during this event.</p>')
    else:
        out.append('<div class="tiles">' + _tile(str(a["total_visitors"]), "visitors in total", T)
                   + _tile(str(a["peak"]), f"at the peak, {_when(a['peak_t'])}", T)
                   + _tile(_dur(a["avg_visit_s"]), "average time in the room", T) + "</div>")
        out.append(ch.line_chart([("People in the room", [(t, n) for t, n in a["curve"]])], y_label="people"))
    out.append("<h2>Crowd behaviour</h2>")
    if c["speed_hist"]:
        out.append(f"<p>{T('Walking speed between booths')}: mean {c['speed_mean']} m/s, median "
                   f"{c['speed_median']} m/s.</p>")
        out.append(ch.histogram([(f"{v:.1f}", n) for v, n in c["speed_hist"]], x_label="walking speed (m/s)"))
    else:
        out.append('<p class="empty">No walking was measured.</p>')
    out.append(f"<p>{c['groups_n']} groups walked together"
               + (f" ({_pct(c['group_share'])} of visitors)" if c["group_share"] is not None else "") + ".</p>")
    if c["flows_per_min"]:
        out.append(ch.bar_chart([(f"minute {mi + 1}", float(i)) for mi, i, _ in c["flows_per_min"]][:30],
                                unit="came in"))
    out.append("<h2>Booths</h2>")
    out.append(f"<p>{T('Visits, stoppers and passers-by, conversion rate and average dwell time per booth.')}</p>")
    out.append('<table><thead><tr><th>Booth</th><th class="n">Visits</th><th class="n">Stoppers / passers-by</th>'
               '<th class="n">Conversion</th><th class="n">Avg dwell</th><th class="n">★ Avg</th>'
               '<th class="n">Reviews</th><th class="n">Photos</th></tr></thead><tbody>')
    for b in r["booths"]:
        out.append(f"<tr><td>{escape(b['name'])}</td><td class=\"n\">{b['visits']}</td><td class=\"n\">{b['stoppers']}"
                   f" / {b['passers']}</td><td class=\"n\">{_pct(b['conversion'])}</td><td class=\"n\">"
                   f"{_dur(b['avg_dwell_s'])}</td><td class=\"n\">{b['rating_avg'] if b['rating_avg'] is not None else '–'}"
                   f"</td><td class=\"n\">{b['reviews_n']}</td><td class=\"n\">{b['photos_n']}</td></tr>")
    out.append("</tbody></table>")
    out.append(ch.bar_chart([(b["name"], float(b["visits"])) for b in r["booths"]], unit="visits"))
    out.append("<h2>Safety</h2>")
    thr = m.get("threshold") or 2.0
    if s["peak_density"] is not None:
        peak = s["peak_density"]
        near = names.get(s["peak_booth_id"], s["peak_booth_id"] or "")
        out.append(f"<p>{T(f'Peak {peak} people per m² near ')}{escape(near)} at {_when(s['peak_t'])}.</p>")
    out.append(f"<p>At or above 2 per m²: {_dur(s['above2_min'] * 60)} · at or above 4: {_dur(s['above4_min'] * 60)}. "
               f"If everyone had left at the peak: about {_dur(s['clear_s_at_peak'])} through the door "
               f"(estimated).</p>")
    if s.get("zones"):
        out += _zones(s["zones"])
    elif s["alerts"] and s.get("zones") is None:     # an event saved before alerts were per zone
        out.append("<table><thead><tr><th>Time</th><th>Near</th><th class=\"n\">People</th><th class=\"n\">"
                   "Per m²</th></tr></thead><tbody>" + "".join(
                       f"<tr><td>{_when(x['t'])}</td><td>{escape(names.get(x['booth_id'], x['booth_id']))}</td>"
                       f"<td class=\"n\">{x['people']}</td><td class=\"n\">{x['density']}</td></tr>"
                       for x in s["alerts"]) + "</tbody></table>")
    else:
        out.append(f'<p class="empty">No crowding alerts. No zone reached {thr:g} people per m² for long enough to alert.</p>')
    out.append("<h2>Layout</h2>")
    if venue is not None and any(v for row in lay["grid"] for v in row):
        out.append(ch.floor_map(venue, lay["grid"], lay["cell"], label="person-minutes"))
    if lay["busiest_aisles"]:
        out.append("<h3>Busiest aisles</h3><ul>" + "".join(
            f"<li>{escape(x['near'][0].upper() + x['near'][1:])}: {x['person_min']} person-minutes</li>"
            for x in lay["busiest_aisles"]) + "</ul>")
    else:
        out.append('<p class="empty">No aisle traffic was recorded.</p>')
    an_b = (r.get("analysis") or {}).get("bottlenecks")
    if an_b is not None:                     # the analysis has the full, ranked list (stuck spots and doors too)
        if an_b:
            out.append("<p>Bottlenecks (see Analysis): " + escape("; ".join(x["near"] for x in an_b)) + ".</p>")
    elif lay["bottlenecks"]:
        near = sorted({x["near"] for x in lay["bottlenecks"]})
        out.append("<p>Bottlenecks: " + escape(", ".join(near)) + ".</p>")
    if lay["unused_share"] is not None:
        out.append(f"<p>Unused floor: {_pct(lay['unused_share'])} of the walkable area was almost never used.</p>")
    if lay["blocking"]:
        out.append("<p>Booths whose crowds blocked each other: " + escape("; ".join(
            f"{names.get(x['a'], x['a'])} and {names.get(x['b'], x['b'])} ({_dur(x['seconds'])})"
            for x in lay["blocking"])) + ".</p>")
    out.append("<h2>Environment</h2>")
    out.append(f"<p>{T('Air values are estimated: CO₂ in ppm and temperature from the number of people.')} "
               f"Peak {env['peak_co2']} ppm and {env['peak_temp']} °C; above 1000 ppm for "
               f"{_dur(env['above_1000_min'] * 60)}, above 1400 ppm for {_dur(env['above_1400_min'] * 60)}.</p>")
    curve = env["curve"]
    out.append(ch.line_chart([("CO₂", [(t, c2) for t, c2, _ in curve])], y_label="CO₂ (ppm, estimated)",
                             ref_lines=[(1000, "1000 ppm"), (1400, "1400 ppm")]))
    out.append(ch.line_chart([("Temperature", [(t, tc) for t, _, tc in curve])], y_label="°C (estimated)"))
    out.append('<ul class="assume">' + "".join(f"<li>{escape(x)}</li>" for x in env["assumptions"]) + "</ul>")
    out.append("<h2>Assumptions</h2>")
    out.append('<ul class="assume">' + "".join(f"<li>{T(x)}</li>" for x in r["assumptions"]) + "</ul>")
    return "".join(out)


def _booth(r: dict, T) -> str:
    m = r["meta"]
    out = [f'<p class="sub">{escape(r["booth"]["name"])} · {escape(_mode_line(m))} · {_when(m["started"])}–'
           f'{_when(m.get("ended"))}</p>']
    out.append("<h2>Visitors</h2>")
    out.append('<div class="tiles">' + _tile(str(r["visitors"]), "visits", T) + "</div>")
    if not r["visitors"]:
        out.append('<p class="empty">No visitors were seen during this event.</p>')
    out.append("<h2>Stoppers vs passers-by</h2>")
    conv = _pct(r["conversion"])
    sentence = f"{r['stoppers']} stoppers and {r['passers']} passers-by: a conversion rate of {conv}."
    out.append(f"<p>{T(sentence)}</p>")
    out.append("<h2>Dwell time</h2>")
    out.append(f"<p>{T('Average dwell time')}: {_dur(r['avg_dwell_s'])}.</p>")
    out.append(ch.histogram([(lab, n) for lab, n in r["dwell_bins"]], x_label="dwell time"))
    out.append("<h2>Peak time</h2>")
    out.append(f"<p>Busiest at {_when(r['peak_t'])}.</p>" if r["peak_t"] is not None
               else '<p class="empty">Nobody stood at the booth.</p>')
    out.append("<h2>Ratings and reviews</h2>")
    rt = r["rating"]
    if rt["n"]:
        out.append(f"<p>{rt['avg']} ★ from {rt['n']} reviews.</p>")
    out.append(_reviews(r["reviews"], T))
    out.append("<h2>Photos</h2>" + _photos(r["photos"], r["photos_n"]))
    cmp_ = r["compare"]
    avg = cmp_["avg_booth"]
    out.append("<h2>Compared with the average booth</h2>")
    out.append(f"<p>Your booth is in the <b>{escape(cmp_['rank_band'])}</b> of booths by visits.</p>")
    out.append('<table><thead><tr><th></th><th class="n">Your booth</th><th class="n">Average booth</th></tr></thead>'
               f'<tbody><tr><td>Visits</td><td class="n">{r["visitors"]}</td><td class="n">'
               f'{"–" if avg["visits"] is None else round(avg["visits"], 1)}</td></tr>'
               f'<tr><td>Conversion</td><td class="n">{_pct(r["conversion"])}</td><td class="n">{_pct(avg["conversion"])}'
               f'</td></tr><tr><td>Avg dwell</td><td class="n">{_dur(r["avg_dwell_s"])}</td><td class="n">'
               f'{_dur(avg["avg_dwell_s"])}</td></tr></tbody></table>')
    out.append(f'<ul class="assume"><li>{escape(_mode_line(m))}; UWB noise was On for '
               f'{_pct(m.get("noise_on_share"))} of the event.</li><li>Only counts and averages: no positions or tag '
               f"ids.</li></ul>")
    return "".join(out)


def _person(r: dict, T) -> str:
    m = r["meta"]
    names = {b["booth_id"]: b["name"] for b in r["booths"]}
    out = [f'<p class="sub">{escape(m.get("venue") or "")} · {escape(_mode_line(m))} · tag {escape(r["tag"])}</p>']
    out.append("<h2>Booths you visited</h2>")
    if r["booths"]:
        out.append("<table><thead><tr><th>Booth</th><th class=\"n\">Time there</th></tr></thead><tbody>" + "".join(
            f"<tr><td>{escape(b['name'])}</td><td class=\"n\">{_dur(b['seconds'])}</td></tr>" for b in r["booths"])
                   + "</tbody></table>")
        out.append(ch.bar_chart([(b["name"], b["seconds"] / 60) for b in r["booths"]], unit="min"))
    else:
        out.append('<p class="empty">You did not stop at any booth.</p>')
    lost = (" Your tag's signal was lost, so the time counts up to its last reading."
            if m.get("left_reason") == "signal lost" else "")
    out.append(f"<h2>Time</h2><p>You were at the event for {_dur(r['total_s'])}.{lost}</p>")
    out.append(f"<h2>Distance walked</h2><p>About {r['distance_m']} m, measured by {T('UWB')} positions.</p>")
    out.append("<h2>Your reviews and photos</h2>")
    out.append(_reviews(r["reviews"], T, names) + _photos(r["photos"], r["photos_n"]))
    return "".join(out)


def render(report: dict, kind: Literal["event", "booth", "person"], *, tools: bool,
           links: dict[str, str] | None = None, venue=None, note: str | None = None) -> str:
    T = _Text()
    if kind == "event" and venue is None:
        try:
            venue = load_venue()
        except (OSError, ValueError, KeyError):
            venue = None
    body = (f'<p class="sub layout-note">{escape(note)}</p>' if note and kind == "event" else "") + {"event": lambda: _event(report, T, venue), "booth": lambda: _booth(report, T),
            "person": lambda: _person(report, T)}[kind]()
    title = TITLE[kind] + (f" · {report['booth']['name']}" if kind == "booth" else "")
    head = [f"<h1>{escape(title)}</h1>"]
    if tools:
        links = links or {}
        head.append(f'<p class="purpose">{escape(PURPOSE[kind])}</p>')
        head.append('<nav class="report-tools" aria-label="Report actions">'
                    f'<a class="button" id="dl-html" href="{escape(links.get("html", "#"))}" download '
                    'title="Save this report as one HTML file you can open offline or print.">Download HTML</a>'
                    f'<a class="button" id="dl-json" href="{escape(links.get("json", "#"))}" download '
                    'title="Save the numbers behind this report as JSON.">Download JSON</a>'
                    '<button type="button" id="print" title="Print this report or save it as PDF.">Print</button>'
                    "</nav>")
        head.append(f'<aside class="howto" data-hint="report"><p>{escape(HINT)}</p>'
                    '<button type="button" title="Hide this tip; it stays hidden on this device.">Hide</button></aside>')
    script = f"<script>{SCRIPT}</script>" if tools else ""
    return ("<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            f"<title>{escape(title)} · LocusConnect</title><style>{CSS}</style></head><body><main>"
            + "".join(head) + body + f'<p class="sub">Made by LocusConnect, {escape(time.strftime("%Y-%m-%d %H:%M"))}.</p>'
            + "</main>" + script + "</body></html>")
