"""Stop & analyse: what went wrong in the room, and what to change in the layout.

Built from a frozen (or running) EventStats, on the event's own clock (simulated time under fast-forward), with the
layout helpers of backend/reports.py and the aisle check of the layout planner (backend/layout_planner.py):

* bottlenecks: aisle spots that were both busy and slow (density x low speed), with the aisle's width, and doors
  that jammed (kind "door": DOOR_JAM_N or more people queuing at them);
* doors: per door, people in and out, the queue at it (average, longest) and how long it was jammed;
* dwell heatmap: where people stood still (person-minutes per 0.5 m cell);
* blocking: booth pairs whose full crowds stood in each other's way;
* stuck spots: still for 8 s or more (near-stuck) or 20 s or more (stuck) in an aisle, aisle chats included;
* crowded time: when the room was near its peak, and time above 2 and 4 people per m2;
* intentions: per kind of simulated visitor, did they get what they came for;
* suggestions: plain-words layout advice.

Counts and averages only: never a tag id or a path (the event report is checked by reports.find_private).
"""
from __future__ import annotations

import math

from backend import svg_charts as ch
from backend.crowd_rules import PITCH_BOOTH
from backend.demo_venue import RectIndex, door_label, nearest_booth
from backend.event_stats import DOOR_JAM_N, DOOR_QUEUE_M, NEAR_STUCK_S, SAMPLE_S, STUCK_S, EventStats
from backend.layout_planner import AISLE_MIN_M, check, plan_of
from backend.reports import aisle_cells, bottleneck_cells, regions

SECTIONS = ("bottlenecks", "doors", "dwell", "blocking", "stuck", "crowded", "intentions", "planner", "suggestions")
ROLE_WORD = {"both": "in and out", "entrance": "entrance", "exit": "exit"}
DOOR_JAM_MIN_S = 10.0    # a door jammed at least this long (and 2 % of the run) is a bottleneck
WALK_MPS = 1.2          # free walking speed: a spot moving at this has no congestion
AISLE_GOOD_M = 1.2      # a busy aisle should be at least this wide (two people pass)
SCAN_STEP_M = 0.05
SCAN_MAX_M = 15.0
CROWDED_SHARE = 0.8     # "crowded time": at least this share of the peak in the room
TALK_HEARD_S = 60.0     # a pitch listener heard a talk: at Startup Alley this long while it ran (or half the talk)
TALKED_S = 30.0         # an exhibitor talker talked: one visit this long
MAX_SPOTS = 5
STUCK_SPOT_N = 3        # an aisle spot where people stood still (STUCK_S or more) this often is a bottleneck too
UNUSED_MIN_S = 300.0    # unused floor is only worth a suggestion after a run this long
INTENTS = (("pitch", "Pitch listeners"), ("talker", "Exhibitor talkers"), ("browser", "Browsers / lookers"),
           ("goal", "Goal-directed"), ("social", "Social"))


def _r(v, nd=1):
    return None if v is None else round(v, nd)


def _pct(v: float) -> str:
    return f"{round(100 * v)} %"


def _dur(s: float) -> str:
    s = int(round(s))
    if s < 60:
        return f"{s} s"
    m, s = divmod(s, 60)
    return f"{m} min {s} s" if s and m < 10 else f"{m} min"


# ------------------------------------------------------------------ geometry

def _edge(venue) -> str:
    """The venue's boundary as a report names it: an outdoor ground has an edge, a room a wall."""
    return "the ground's edge" if getattr(venue, "outdoor", False) else "the wall"


class _Solids:
    """A venue's rectangles in RectIndex buckets, for _blocker: the analysis scans thousands of points across the
    aisles, and on a ground with 80 booths checking every rectangle at each point took seconds."""

    def __init__(self, venue):
        self.venue = venue
        self.outside = RectIndex([(o, o) for o in getattr(venue, "outside", ())])
        self.tables = RectIndex([(b, b.table) for b in venue.booths])
        self.closed = RectIndex([(o, o) for o in getattr(venue, "closed", ())])
        self.blocks = RectIndex([(o, o) for o in getattr(venue, "blocks", ())])
        self.obstacles = RectIndex([(o, o) for o in venue.obstacles])
        self.areas = RectIndex([(b, b.area) for b in venue.booths])


_SOLIDS: list[_Solids] = []          # the last few venues analysed (a venue is not hashable)


def _solids(venue) -> _Solids:
    for s in _SOLIDS:
        if s.venue is venue:
            return s
    s = _Solids(venue)
    _SOLIDS[:] = [s] + _SOLIDS[:3]
    return s


def _blocker(venue, x: float, y: float) -> str | None:
    """What stands at (x, y): a wall, a table, the stage or a booth's visitor area (by booth name); None if walkway."""
    if not (0.0 <= x <= venue.width and 0.0 <= y <= venue.depth):
        return _edge(venue)
    sd = _solids(venue)
    for o in sd.outside.near(x, y):        # a polygon venue: beyond its outline (also in obstacles)
        if o.x0 < x < o.x1 and o.y0 < y < o.y1:
            return _edge(venue)
    for b in sd.tables.near(x, y):
        t = b.table
        if t.x0 < x < t.x1 and t.y0 < y < t.y1:
            return b.name
    for o in sd.closed.near(x, y):
        if o.x0 < x < o.x1 and o.y0 < y < o.y1:
            return "a closed area"
    for o in sd.blocks.near(x, y):
        if o.x0 < x < o.x1 and o.y0 < y < o.y1:
            return "an obstacle"
    for o in sd.obstacles.near(x, y):
        if o.x0 < x < o.x1 and o.y0 < y < o.y1:
            return "the stage"
    for pts in getattr(venue, "barriers", ()):
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            dx, dy = bx - ax, by - ay
            L2 = dx * dx + dy * dy
            u = 0.0 if L2 == 0 else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / L2))
            if math.hypot(x - ax - u * dx, y - ay - u * dy) < 0.05:
                return "a barrier"
    for b in sd.areas.near(x, y):
        if b.area.contains(x, y):
            return b.name
    return None


def aisle_width(venue, x: float, y: float) -> dict:
    """The walkway through (x, y): its narrower span (left-right or front-back) to the nearest wall, table, stage or
    booth visitor area (where a booth's crowd stands), and what is on each side."""
    best = None
    for dx, dy in ((1.0, 0.0), (0.0, 1.0)):
        span, sides = 0.0, []
        for sgn in (-1.0, 1.0):
            d, hit = 0.0, None
            while d < SCAN_MAX_M and hit is None:
                d += SCAN_STEP_M
                hit = _blocker(venue, x + sgn * dx * d, y + sgn * dy * d)
            lo, hi = d - SCAN_STEP_M, d                       # the edge lies between: halve the gap a few times
            for _ in range(5):
                mid = (lo + hi) / 2
                if _blocker(venue, x + sgn * dx * mid, y + sgn * dy * mid) is None:
                    lo = mid
                else:
                    hi = mid
            span += (lo + hi) / 2
            sides.append(hit or _edge(venue))
        if best is None or span < best[0]:
            best = (span, sides)
    return {"width_m": round(best[0], 2), "sides": best[1]}


def _between(sides: list[str]) -> str:
    a, b = sides
    if a == b:
        return f"aisle beside {a}"
    return f"aisle between {a} and {b}"


def _planner(venue) -> dict:
    try:
        res = check(plan_of(venue))
    except (ValueError, TypeError):
        return {"warnings": [], "narrow": [], "errors": []}
    return {"warnings": list(res["warnings"]), "narrow": [list(b) for b in res["narrow"]],
            "errors": list(res["errors"])}


def _in_band(band, x: float, y: float, pad: float = 0.3) -> bool:
    return band[0] - pad <= x <= band[2] + pad and band[1] - pad <= y <= band[3] + pad


# ------------------------------------------------------------------ sections

def _spells_by_cell(stats: EventStats) -> dict[tuple[int, int], list[tuple[float, float, float]]]:
    """Aisle still spells by layout cell, leaving out those in a door's queue zone (counted as the door's jam)."""
    c, out = stats.layout_cell, {}
    for x, y, secs in stats.still_spells:
        if any(d.distance(x, y) <= DOOR_QUEUE_M for d in stats.venue.doors):
            continue
        out.setdefault((int(y // c), int(x // c)), []).append((x, y, secs))
    return out


def _bottlenecks(stats: EventStats, duration: float, planner: dict) -> list[dict]:
    """Aisle spots that were busy and slower than the other aisles, or where people stood still for STUCK_S or more
    again and again (STUCK_SPOT_N times; a room jammed everywhere has no relatively slow spot, but its stuck spots
    still show where it jams), and the doors that jammed. Ranked by the person-minutes lost there: standing still
    in the aisle spot (8 s or more at a time), queuing at the door."""
    venue, c, occ, spd, busy = stats.venue, stats.layout_cell, stats.occ, stats.spd, stats.busy
    _, aisle = aisle_cells(stats)
    slow = set(bottleneck_cells(stats, aisle))
    spells = _spells_by_cell(stats)
    stuck_cells = set()
    for members in regions(set(spells)):
        if sum(1 for k in members for *_, secs in spells[k] if secs >= STUCK_S - 1e-9) >= STUCK_SPOT_N:
            stuck_cells.update(members)
    cells = slow | stuck_cells
    rows, cols = stats.rows, stats.cols
    out = []
    for members in regions(cells):
        mine = [sp for k in members for sp in spells.get(k, ())]
        n_stuck = sum(1 for *_, secs in mine if secs >= STUCK_S - 1e-9)
        still_s = sum(secs for *_, secs in mine)
        if mine:                                     # placed where people stood, time-weighted
            iy, ix = max(members, key=lambda k: sum(sp[2] for sp in spells.get(k, ())))
        else:
            iy, ix = max(members, key=lambda k: occ[k[0]][k[1]])
        iy, ix = max(members, key=lambda k: occ[k[0]][k[1]])
        tot = sum(occ[a][b] for a, b in members)
        speed = sum(spd[a][b] for a, b in members) / tot if tot > 0 else 0.0
        around = [(a, b) for a in range(iy - 1, iy + 2) for b in range(ix - 1, ix + 2) if 0 <= a < rows and 0 <= b < cols]
        in_use = busy[iy][ix]
        density = sum(occ[a][b] for a, b in around) / in_use / (len(around) * c * c) if in_use > 0 else 0.0
        score = density * max(0.0, 1.0 - speed / WALK_MPS)
        if mine:
            w_ = still_s or 1.0
            x, y = sum(sp[0] * sp[2] for sp in mine) / w_, sum(sp[1] * sp[2] for sp in mine) / w_
        else:
            x, y = (ix + 0.5) * c, (iy + 0.5) * c
        wx, wy = (ix + 0.5) * c, (iy + 0.5) * c
        if mine and _blocker(venue, wx, wy) is not None:   # the cell's centre is in a booth strip: measure the aisle
            wx, wy = (x, y) if _blocker(venue, x, y) is None else max(mine, key=lambda sp: sp[2])[:2]   # where they stood
        w = aisle_width(venue, wx, wy)
        narrow = any(_in_band(b, x, y) for b in planner["narrow"])
        cause = ("slow and stuck" if any(k in slow for k in members) and n_stuck >= STUCK_SPOT_N
                 else "stuck" if n_stuck >= STUCK_SPOT_N else "slow")
        out.append({"kind": "aisle", "at": [round(x, 2), round(y, 2)], "near": _between(w["sides"]), "sides": w["sides"],
                    "width_m": w["width_m"], "density": round(density, 2), "speed_mps": round(speed, 2),
                    "busy_share": round(min(1.0, in_use / duration), 3) if duration > 0 else 0.0,
                    "person_min": round(tot / 60.0, 1), "score": round(score, 2), "planner_narrow": narrow,
                    "cause": cause, "stuck": n_stuck, "near_stuck": len(mine) - n_stuck,
                    "longest_s": round(max((sp[2] for sp in mine), default=0.0), 1),
                    "lost_min": round(still_s / 60.0, 1)})
    for d in _door_jams(stats, duration):
        d.update(cause="door jam", lost_min=d["person_min"])
        out.append(d)
    out.sort(key=lambda b: (-b["lost_min"], -b["score"], -b["person_min"]))
    for i, b in enumerate(out):
        b["rank"] = i + 1
    return out[:MAX_SPOTS]


def _summary(bottlenecks: list[dict]) -> str:
    """One line for the top of the analysis: the top bottlenecks, ranked."""
    if not bottlenecks:
        return "No bottlenecks: no door jammed and nobody stood still again and again in an aisle."
    parts = []
    for b in bottlenecks[:3]:
        if b["kind"] == "door":
            parts.append(f"{b['rank']}) {b['near']}: jammed {_dur(b['jam_s'])}, {b['lost_min']:g} person-min queuing")
        else:
            what = f"{b['stuck']} times stuck" if b["stuck"] else f"moved at {b['speed_mps']:g} m/s"
            parts.append(f"{b['rank']}) {b['near']}: {what}, {b['lost_min']:g} person-min standing")
    return "Top bottlenecks: " + "; ".join(parts) + "."


def _doors(stats: EventStats, duration: float) -> list[dict]:
    """Per door: people in and out (and per minute), the queue at it and how long it was jammed."""
    venue = stats.venue
    out = []
    mins = duration / 60.0 if duration > 0 else 0.0
    for i, (d, st) in enumerate(zip(venue.doors, stats.doors)):
        out.append({"door": i, "name": door_label(venue, i), "role": d.role, "role_text": ROLE_WORD[d.role],
                    "wall": d.wall, "width_m": round(d.width, 2), "at": [round(v, 2) for v in d.mid],
                    "in": st["in"], "out": st["out"],
                    "in_per_min": round(st["in"] / mins, 1) if mins else None,
                    "out_per_min": round(st["out"] / mins, 1) if mins else None,
                    "queue_avg": round(st["queue_ps"] / duration, 2) if duration > 0 else 0.0,
                    "queue_max": st["queue_max"], "jam_s": round(st["jam_s"], 1),
                    "jam_share": round(st["jam_s"] / duration, 3) if duration > 0 else 0.0})
    return out


def _door_jams(stats: EventStats, duration: float) -> list[dict]:
    """Doors that jammed (DOOR_JAM_N or more queuing) long enough to count as a bottleneck."""
    out = []
    for row in _doors(stats, duration):
        st = stats.doors[row["door"]]
        if st["jam_s"] < max(DOOR_JAM_MIN_S, 0.02 * duration):
            continue
        waiting = st["queue_ps"] / duration if duration > 0 else 0.0
        density = waiting / (row["width_m"] * DOOR_QUEUE_M + math.pi * DOOR_QUEUE_M ** 2 / 2) * 2   # half disc + strip
        out.append({"kind": "door", "door": row["door"], "at": row["at"],
                    "near": f"{row['name']} ({row['role_text']})", "sides": [], "width_m": row["width_m"],
                    "density": round(density, 2), "speed_mps": 0.0, "busy_share": row["jam_share"],
                    "person_min": round(st["queue_ps"] / 60.0, 1), "score": round(max(density, 0.1) + row["jam_share"], 2),
                    "planner_narrow": False, "queue_max": row["queue_max"], "jam_s": row["jam_s"]})
    return out


def _dwell(stats: EventStats) -> dict:
    venue, c = stats.venue, stats.layout_cell
    grid = [[round(v / 60.0, 2) for v in row] for row in stats.still_occ]
    cells = sorted(((v, iy, ix) for iy, row in enumerate(stats.still_occ) for ix, v in enumerate(row) if v > 0),
                   reverse=True)
    names = {b.id: b.name for b in venue.booths}
    top, seen = [], set()
    for v, iy, ix in cells:
        x, y = (ix + 0.5) * c, (iy + 0.5) * c
        bid = nearest_booth(venue, x, y)
        b = next(b for b in venue.booths if b.id == bid)
        where = f"at {names[bid]}" if b.area.contains(x, y) else f"aisle near {names[bid]}"
        if where in seen:
            continue
        seen.add(where)
        top.append({"where": where, "person_min": round(v / 60.0, 1), "at": [round(x, 2), round(y, 2)]})
        if len(top) == 3:
            break
    return {"cell": c, "grid": grid, "top": top}


def _blocking(stats: EventStats, duration: float) -> list[dict]:
    names = {b.id: b.name for b in stats.venue.booths}
    return [{"a": a, "b": b, "a_name": names.get(a, a), "b_name": names.get(b, b), "seconds": round(s, 1),
             "share": round(s / duration, 3) if duration > 0 else 0.0}
            for (a, b), s in sorted(stats.block_s.items(), key=lambda kv: -kv[1]) if s > 0]


def _stuck(stats: EventStats) -> dict:
    """Still spells grouped by the aisle they happened in (its two sides), placed at their time-weighted centre."""
    venue, c = stats.venue, stats.layout_cell
    where: dict[tuple[int, int], str] = {}
    spots: dict[str, dict] = {}
    for x, y, secs in stats.still_spells:
        cell = (int(y // c), int(x // c))
        if cell not in where:
            where[cell] = _between(aisle_width(venue, (cell[1] + 0.5) * c, (cell[0] + 0.5) * c)["sides"])
        s = spots.setdefault(where[cell], {"stuck": 0, "near_stuck": 0, "seconds": 0.0, "longest_s": 0.0,
                                           "sx": 0.0, "sy": 0.0})
        s["stuck" if secs >= STUCK_S - 1e-9 else "near_stuck"] += 1
        s["seconds"] += secs
        s["sx"] += x * secs
        s["sy"] += y * secs
        s["longest_s"] = max(s["longest_s"], secs)
    out = []
    for near, s in spots.items():
        w = s["seconds"] or 1.0
        out.append({"at": [round(s["sx"] / w, 2), round(s["sy"] / w, 2)], "near": near,
                    "stuck": s["stuck"], "near_stuck": s["near_stuck"], "seconds": round(s["seconds"], 1),
                    "longest_s": round(s["longest_s"], 1)})
    out.sort(key=lambda s: (-s["stuck"], -s["seconds"]))
    return {"stuck": sum(s["stuck"] for s in out), "near_stuck": sum(s["near_stuck"] for s in out),
            "stuck_s": STUCK_S, "near_stuck_s": NEAR_STUCK_S, "spots": out[:MAX_SPOTS]}


def _crowded(stats: EventStats, duration: float) -> dict:
    peak = stats.peak
    level = max(2, math.ceil(CROWDED_SHARE * peak)) if peak else None
    periods: list[dict] = []
    if level is not None:
        for t, n in stats.curve:
            if n >= level:
                if periods and t - periods[-1]["end"] <= SAMPLE_S + 1e-6:
                    periods[-1]["end"] = t + SAMPLE_S
                    periods[-1]["people_max"] = max(periods[-1]["people_max"], n)
                else:
                    periods.append({"start": t, "end": t + SAMPLE_S, "people_max": n})
    end = stats.ended
    for p in periods:
        if end is not None:
            p["end"] = min(p["end"], end)
        p["start"], p["end"] = round(p["start"], 1), round(p["end"], 1)
    crowded = sum(p["end"] - p["start"] for p in periods)
    pk = stats.peak_density
    return {"peak": peak, "peak_t": stats.peak_t, "level": level, "periods": periods[:10],
            "crowded_s": round(crowded, 1), "crowded_share": round(crowded / duration, 3) if duration > 0 else 0.0,
            "above2_s": round(stats.above2_s, 1), "above4_s": round(stats.above4_s, 1), "alerts": len(stats.alerts if stats.zones is None else stats.zones),
            "peak_density": pk["density"] if pk else None, "peak_density_t": pk["t"] if pk else None}


def _heard(visits: list, talks, pitch: str = PITCH_BOOTH) -> bool:
    for bid, a, b in visits:
        if bid != pitch or b is None:
            continue
        for t0, t1 in talks:
            need = min(TALK_HEARD_S, 0.5 * (t1 - t0))
            if min(b, t1) - max(a, t0) >= need - 1e-9:
                return True
    return False


def _intentions(stats: EventStats, end: float, talks) -> list[dict]:
    pitch = getattr(stats.venue, "pitch_booth", PITCH_BOOTH)
    pname = next((b.name for b in stats.venue.booths if b.id == pitch), "Startup Alley")
    groups: dict[str, list] = {}
    for tag, p in stats.people.items():
        intent = stats.intents.get(tag)
        if intent:
            groups.setdefault(intent, []).append(p)
    talks = list(talks or [])
    out = []
    for intent, label in INTENTS:
        people = groups.get(intent)
        if not people:
            continue
        n = len(people)
        visits = [v for p in people for v in p.visits if v[2] is not None]
        booths = [len({v[0] for v in p.visits}) for p in people]
        row = {"intent": intent, "label": label, "people": n, **({"booth": pname} if intent == "pitch" else {}),
               "avg_time_s": round(sum(p.total_s(end) for p in people) / n, 1),
               "booths_per_visit": round(sum(booths) / n, 2),
               "avg_dwell_s": round(sum(v[2] - v[1] for v in visits) / len(visits), 1) if visits else None,
               "left_share": round(sum(1 for p in people if p.left_at is not None) / n, 3)}
        if intent == "pitch":
            if talks:
                k = sum(1 for p in people if _heard(p.visits, talks, pitch))
                row["outcome"] = {"label": f"heard a talk at {pname}", "share": round(k / n, 3)}
            else:
                k = sum(1 for p in people if any(v[0] == pitch for v in p.visits))
                row["outcome"] = {"label": f"reached {pname}", "share": round(k / n, 3)}
        elif intent == "talker":
            k = sum(1 for p in people if any(v[2] is not None and v[2] - v[1] >= TALKED_S for v in p.visits))
            row["outcome"] = {"label": f"talked with an exhibitor ({int(TALKED_S)} s or more)", "share": round(k / n, 3)}
        elif intent == "goal":
            k = sum(1 for p in people if p.visits)
            row["outcome"] = {"label": "reached a booth they came for", "share": round(k / n, 3)}
        elif intent == "browser":
            row["outcome"] = {"label": "booths per visit", "value": row["booths_per_visit"]}
        else:
            row["outcome"] = {"label": "time in the room", "value": row["avg_time_s"]}
        o = row["outcome"]
        if "share" in o:
            o["text"] = f"{_pct(o['share'])} {o['label']}"
        elif intent == "browser":
            o["text"] = f"{o['value']:g} booths per visit, {_dur(row['avg_dwell_s'] or 0)} each on average"
        else:
            o["text"] = f"{_dur(o['value'])} in the room on average"
        out.append(row)
    return out


# ------------------------------------------------------------------ suggestions

def _suggestions(a: dict, layout: dict | None) -> list[str]:
    out: list[str] = []
    tied = set()
    for b in a["bottlenecks"][:3]:
        if b.get("kind") == "door":
            text = (f"{b['near']} was jammed ({DOOR_JAM_N} or more people queuing) for {_dur(b['jam_s'])}, "
                    f"{_pct(b['busy_share'])} of the run, with up to {b['queue_max']} waiting.")
            doors = a.get("doors") or []
            if len(doors) == 1:
                text += " Add a second door, and make one the entrance and the other the exit (Edit layout)."
            elif b["near"].endswith("(in and out)"):
                text += " Make it an entrance or an exit only, so people coming in and going out do not meet there."
            else:
                text += " Widen it, or add another door for the same direction."
            out.append(text)
            continue
        w = b["width_m"]
        size = f"under 1 m ({w:.1f} m)" if w < 1.0 else f"{w:.1f} m wide"
        moved = ("barely moved" if b["speed_mps"] < 0.1 else f"moved at only {b['speed_mps']:.1f} m/s")
        if b.get("stuck", 0) >= STUCK_SPOT_N:
            text = (f"The {b['near']} is {size} and busy {_pct(b['busy_share'])} of the time, and it jammed again "
                    f"and again: people stood still there for {int(STUCK_S)} s or more {b['stuck']} times (longest "
                    f"{_dur(b['longest_s'])}).")
        else:
            text = f"The {b['near']} is {size} and busy {_pct(b['busy_share'])} of the time; people there {moved}."
        if w < AISLE_GOOD_M:
            text += f" Widen it to at least {AISLE_GOOD_M:g} m, or move one of the booths."
        else:
            text += " Spread the crowd: move a popular booth away from this aisle or give it more standing room."
        if b["planner_narrow"]:
            text += " Edit layout marks this aisle as narrow too."
            tied.add(b["near"])
        out.append(text)
    for p in a["blocking"]:
        if p["seconds"] >= 30:
            out.append(f"The crowds at {p['a_name']} and {p['b_name']} blocked each other for {_dur(p['seconds'])} "
                       f"({_pct(p['share'])} of the event): move them at least 2 m apart or turn one to face "
                       f"another aisle.")
    st = a["stuck"]
    named = {b["near"] for b in a["bottlenecks"] if b.get("stuck", 0) >= STUCK_SPOT_N}
    for s in st["spots"][:2]:
        if s["stuck"] and s["near"] not in named:
            out.append(f"People stood still for {int(STUCK_S)} s or more {s['stuck']} times in the {s['near']} "
                       f"(aisle chats included): keep that spot clear, for example move a queue or a sign away.")
    c = a["crowded"]
    if c["above2_s"] >= 60:
        when = ""
        if c["periods"]:
            p = max(c["periods"], key=lambda p: p["end"] - p["start"])
            when = f", mostly {ch.hhmm(p['start'])}–{ch.hhmm(p['end'])}"
        out.append(f"Some spot held 2 or more people per m² for {_dur(c['above2_s'])}{when}: cap the crowd at about "
                   f"{max(1, math.floor(CROWDED_SHARE * c['peak']))} people or spread the most popular booths apart.")
    rows = {r["intent"]: r for r in a["intentions"]}
    pr = rows.get("pitch")
    if pr and pr["people"] >= 3 and pr["outcome"].get("share", 1) < 0.7:
        out.append(f"Only {_pct(pr['outcome']['share'])} of pitch listeners {pr['outcome']['label']}: give "
                   f"{pr.get('booth', 'Startup Alley')} more standing room or keep the way to it clear.")
    tr = rows.get("talker")
    if tr and tr["people"] >= 3 and tr["outcome"].get("share", 1) < 0.7:
        out.append(f"Only {_pct(tr['outcome']['share'])} of exhibitor talkers talked for {int(TALKED_S)} s or more: "
                   f"the booths they wanted were often full. Add standing room at the busiest booths.")
    for w in a["planner"]["warnings"]:
        out.append(f"Edit layout warns: {w}")
    if (layout and layout.get("unused_share") is not None and layout["unused_share"] > 0.4
            and a["duration_s"] >= UNUSED_MIN_S):
        out.append(f"{_pct(layout['unused_share'])} of the walkable floor was almost never used: booths could move "
                   f"into it to widen the busy aisles.")
    if not out:
        out.append("No layout problems stood out in this run: no aisle or door jammed and no booths blocked each other.")
    return out


# ------------------------------------------------------------------ entry point

def analyse(stats: EventStats, *, now: float | None = None, talks=(), layout: dict | None = None) -> dict:
    """The whole analysis. `now` is used while the event still runs; `talks` are the Startup Alley talks as
    (start, end) on the event's clock; `layout` is the event report's layout section (unused floor)."""
    end = stats.ended if stats.ended is not None else (now if now is not None else stats.started)
    duration = max(0.0, end - stats.started)
    a: dict = {"duration_s": round(duration, 1)}
    a["planner"] = _planner(stats.venue)
    a["doors"] = _doors(stats, duration)
    a["bottlenecks"] = _bottlenecks(stats, duration, a["planner"])
    a["dwell"] = _dwell(stats)
    a["blocking"] = _blocking(stats, duration)
    a["stuck"] = _stuck(stats)
    a["crowded"] = _crowded(stats, duration)
    a["intentions"] = _intentions(stats, end, talks)
    a["suggestions"] = _suggestions(a, layout)
    a["summary"] = _summary(a["bottlenecks"])
    return a
