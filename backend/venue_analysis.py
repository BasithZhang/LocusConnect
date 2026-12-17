"""Venue replay analysis: the Live demo's Stop & analyse (backend/analysis.py), applied to a replayed venue-sim run.

Large venues are polygons, not the classroom's rectangles, so the floor is cut into square grid cells (CELL_M) over
the run's walkable area (map.json "walkable", minus buildings and the stage / stall footprints). From the exact
simulated positions of every frame (one sample per STEP_S):

* bottlenecks: walkway cells among the busiest tenth whose people moved at under 0.6 x the walkways' median speed
  (the classroom rule), grouped into spots, with the walkway's width measured on the polygons;
* where people stood: person-minutes standing per cell (moving under STILL_MPS);
* stuck spots: still for 8 s or more (near-stuck) or 20 s or more (stuck) on a walkway (not in a stage audience
  and not at a stall's front, where standing is expected);
* crowded time: when the venue was near its peak, and time with some cell at 2 or 4 or more people per m2;
* visitor types: only when the run carries personas (meta.json "personas", one per person); otherwise left out;
* suggestions in plain words.

Counts and averages only, never a tag id. Pure standard library, like backend/venue.py.
"""
from __future__ import annotations

import json
import math
import threading
from math import floor

from backend import venue as venue_mod
from backend.event_stats import NEAR_STUCK_S, STILL_R_M, STUCK_S
from backend.reports import BOTTLENECK_PCT, BOTTLENECK_SPEED, percentile, regions

CELL_M = 2.0            # grid cell side over the walkable area
STEP_S = 1.0            # one sample per simulated second
STILL_MPS = 0.1         # slower than this counts as standing
WALK_MPS = 1.2
BN_MIN_DENSITY = 0.5    # a bottleneck spot holds at least this many people per m2 while in use
WALKWAY_GOOD_M = 3.0    # a busy walkway at a large venue should be at least this wide
OPEN_M = 15.0           # wider than this is an open area, not a walkway
STALL_FRONT_M = 1.5     # standing this close to a stall is visiting it (not a walkway)
CROWDED_SHARE = 0.8
SCAN_STEP_M = 0.25
SCAN_MAX_M = 60.0
MAX_SPOTS = 5
UNTAGGED = 0xFFFFFFFF
NO_PERSONAS = ("This replay has no visitor types (personas), so what each kind of visitor got is left out. "
               "The venue-sim Studio has visitor types, but its exported runs do not carry them yet.")


def _pct(v: float) -> str:
    return f"{round(100 * v)} %"


def _dur(s: float) -> str:
    s = int(round(s))
    if s < 60:
        return f"{s} s"
    m, s = divmod(s, 60)
    return f"{m} min {s} s" if s and m < 10 else f"{m} min"


def clock(t: float) -> str:
    s = max(0, int(round(t)))
    return f"{s // 60:02d}:{s % 60:02d}"


def _bbox(rings):
    pts = [p for r in rings for p in r["outer"]]
    return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))


def _inside(item, x, y):
    x0, y0, x1, y1 = item["bbox"]
    return x0 <= x <= x1 and y0 <= y <= y1 and venue_mod._in_polygons(x, y, item["rings"])


class Site:
    """The run's geometry: walkable area, what blocks it, the stage audience areas and the place names."""

    def __init__(self, run):
        self.run = run
        m = run.map
        self.bounds = m["bounds"]
        self.walkable = [{"rings": [p], "bbox": _bbox([p])} for p in m.get("walkable") or []]
        self.buildings = [{"rings": [b], "bbox": _bbox([b])} for b in m.get("buildings") or []]
        names = {}
        booths = venue_mod.run_dir(run.id) / "booths.json"
        if booths.exists():
            try:
                names = {k: v.get("name") for k, v in json.loads(booths.read_text(encoding="utf-8")).get("booths", {}).items()}
            except (ValueError, AttributeError):
                names = {}
        self.footprints, self.audience, self.stalls = [], [], []
        for item in m.get("layout") or []:
            rings = item.get("rings") or []
            if not rings:
                continue
            entry = {"rings": rings, "bbox": _bbox(rings), "name": self._name(item, names)}
            if item.get("part") == "footprint" and item.get("type") in ("booth", "stage"):
                self.footprints.append(entry)
                if item.get("type") == "booth":
                    self.stalls.append(entry)
            elif item.get("part") == "audience":
                self.audience.append(entry)
        self._free, self._aisle = {}, {}

    @staticmethod
    def _name(item, names):
        if item.get("type") == "booth":
            n = names.get(item["id"])
            num = item["id"].rsplit("_", 1)[-1]
            return n or (f"stall {num}" if num.isdigit() else "a stall")
        if item.get("type") == "stage":
            nm = item.get("name") or ""
            return nm if nm and nm != item["id"] else "the stage"
        return item.get("name") or item["id"]

    def free(self, x, y) -> bool:
        return (any(_inside(w, x, y) for w in self.walkable) and not any(_inside(f, x, y) for f in self.footprints))

    def at_stall(self, x, y) -> bool:
        m = STALL_FRONT_M
        return any(f["bbox"][0] - m <= x <= f["bbox"][2] + m and f["bbox"][1] - m <= y <= f["bbox"][3] + m
                   for f in self.stalls)

    def aisle(self, x, y) -> bool:
        return (self.free(x, y) and not any(_inside(a, x, y) for a in self.audience)
                and not self.at_stall(x, y))

    def cell_free(self, c):
        if c not in self._free:
            x, y = self.centre(c)
            self._free[c] = self.free(x, y)
        return self._free[c]

    def cell_aisle(self, c):
        if c not in self._aisle:
            x, y = self.centre(c)
            self._aisle[c] = self.aisle(x, y)
        return self._aisle[c]

    def centre(self, c):
        iy, ix = c
        return self.bounds[0] + (ix + 0.5) * CELL_M, self.bounds[1] + (iy + 0.5) * CELL_M

    def blocker(self, x, y):
        """What stands at (x, y): None on the walkable floor, else a stall or stage name, 'a building' or the edge."""
        for f in self.footprints:
            if _inside(f, x, y):
                return f["name"]
        if any(_inside(w, x, y) for w in self.walkable):
            return None
        if any(_inside(b, x, y) for b in self.buildings):
            return "a building"
        return "the edge of the site"

    def width(self, x, y) -> dict:
        """The walkway through (x, y): its narrower span (east-west or north-south) and what is on each side."""
        best = None
        for dx, dy in ((1.0, 0.0), (0.0, 1.0)):
            span, sides = 0.0, []
            for sgn in (-1.0, 1.0):
                d, hit = 0.0, None
                while d < SCAN_MAX_M and hit is None:
                    d += SCAN_STEP_M
                    hit = self.blocker(x + sgn * dx * d, y + sgn * dy * d)
                lo, hi = d - SCAN_STEP_M, d
                for _ in range(5):
                    mid = (lo + hi) / 2
                    if self.blocker(x + sgn * dx * mid, y + sgn * dy * mid) is None:
                        lo = mid
                    else:
                        hi = mid
                span += (lo + hi) / 2
                sides.append(hit or "open ground")
            if best is None or span < best[0]:
                best = (span, sides)
        return {"width_m": round(best[0], 2), "sides": best[1]}

    def place(self, x, y) -> str:
        k = self.run.zone_of(x, y)
        if k >= 0:
            z = self.run.zones[k]
            return z.get("name") or z["id"]
        for o in self.run.org:
            if venue_mod._in_zone(o, x, y):
                return o["name"]
        return f"around ({x:.0f} m, {y:.0f} m)"

    def in_audience(self, x, y) -> bool:
        return any(_inside(a, x, y) for a in self.audience)


def _walkway(sides, place, width):
    if width >= OPEN_M:
        return f"open area in {place}"
    a, b = sides
    if a == b == "the edge of the site":
        return f"walkway in {place}"
    side = f"beside {a}" if a == b else f"between {a} and {b}"
    return f"walkway {side} in {place}"


def analyse_run(run) -> dict:
    """The whole analysis of one replayed run (exact simulated positions)."""
    site = Site(run)
    dt = run.dt
    step = max(1, int(round(STEP_S / dt)))
    h = step * dt
    x0, y0 = site.bounds[0], site.bounds[1]
    area = CELL_M * CELL_M
    occ, busy, spd, spw, still = {}, {}, {}, {}, {}
    last, anchors, seen_s = {}, {}, {}
    spells = []                       # (x, y, seconds, tag)
    curve, above2, above4 = [], 0.0, 0.0
    peak_density, peak_density_t = 0.0, None

    def close(k):
        ax, ay, t0, tl = anchors.pop(k)
        if tl - t0 >= NEAR_STUCK_S - 1e-9:
            spells.append((ax, ay, tl - t0, k))

    for i in range(0, run.n_times, step):
        t = i * dt
        tags, xs, ys = run.samples(i)        # exact positions; a Real-time recording's measured positions
        frame = {}
        here = set()
        for k, x, y in zip(tags, xs, ys):
            c = (floor((y - y0) / CELL_M), floor((x - x0) / CELL_M))
            frame[c] = frame.get(c, 0) + 1
            occ[c] = occ.get(c, 0.0) + h
            if k == UNTAGGED:
                continue
            here.add(k)
            seen_s[k] = seen_s.get(k, 0.0) + h
            p = last.get(k)
            if p is not None and p[0] == i - step:
                v = math.hypot(x - p[1], y - p[2]) / h
                spd[c] = spd.get(c, 0.0) + v * h
                spw[c] = spw.get(c, 0.0) + h
                if v < STILL_MPS:
                    still[c] = still.get(c, 0.0) + h
            last[k] = (i, x, y)
            a = anchors.get(k)
            if a is not None and math.hypot(x - a[0], y - a[1]) <= STILL_R_M:
                anchors[k] = (a[0], a[1], a[2], t)
            else:
                if a is not None:
                    close(k)
                anchors[k] = (x, y, t, t)
        for k in [k for k in anchors if k not in here]:
            close(k)
        for c in frame:
            busy[c] = busy.get(c, 0.0) + h
        top = max(frame.values(), default=0) / area
        if top >= 2:
            above2 += h
        if top >= 4:
            above4 += h
        if top > peak_density:
            peak_density, peak_density_t = top, t
        curve.append((t, sum(frame.values())))
    for k in list(anchors):
        close(k)

    duration = float(run.duration)
    a = {"run": run.id, "title": run.meta.get("title"), "venue": run.meta.get("venue"),
         "behaviour": run.meta.get("behaviour"), "people": run.meta.get("people"), "duration_s": round(duration, 1),
         "cell_m": CELL_M, "source": ("exact simulated positions, one sample per second" if run.has_truth else
                                      "measured positions (a Real-time recording has no exact ones), one sample per second")}
    a["bottlenecks"] = _bottlenecks(site, occ, busy, spd, spw, duration)
    a["dwell"] = _dwell(site, still)
    a["stuck"] = _stuck(site, spells)
    a["crowded"] = _crowded(curve, h, duration, above2, above4, peak_density, peak_density_t)
    a["intentions"] = _intentions(run, seen_s, spells)
    a["suggestions"] = _suggestions(a)
    return a


def _bottlenecks(site, occ, busy, spd, spw, duration):
    used = [c for c in occ if occ[c] > 0 and spw.get(c, 0) > 0 and site.cell_aisle(c)]
    if not used:
        return []
    speeds = {c: spd[c] / spw[c] for c in used}
    med = percentile(list(speeds.values()), 50)
    p90 = percentile([occ[c] for c in used], BOTTLENECK_PCT)
    cells = {c for c in used if occ[c] >= p90 and speeds[c] < BOTTLENECK_SPEED * med
             and occ[c] / busy[c] / (CELL_M * CELL_M) >= BN_MIN_DENSITY}
    out = []
    for members in regions(cells):
        pk = max(members, key=lambda c: occ[c])
        tot = sum(occ[c] for c in members)
        w = sum(spw.get(c, 0) for c in members)
        speed = sum(spd.get(c, 0) for c in members) / w if w else 0.0
        density = occ[pk] / busy[pk] / (CELL_M * CELL_M)
        x, y = site.centre(pk)
        wd = site.width(x, y)
        place = site.place(x, y)
        out.append({"at": [round(x, 2), round(y, 2)], "place": place, "open": wd["width_m"] >= OPEN_M,
                    "near": _walkway(wd["sides"], place, wd["width_m"]),
                    "sides": wd["sides"], "width_m": wd["width_m"], "cells": len(members),
                    "density": round(density, 2), "speed_mps": round(speed, 2),
                    "busy_share": round(min(1.0, busy[pk] / duration), 3) if duration > 0 else 0.0,
                    "person_min": round(tot / 60.0, 1),
                    "score": round(density * max(0.0, 1.0 - speed / WALK_MPS), 2)})
    out.sort(key=lambda b: (-b["score"], -b["person_min"]))
    return out[:MAX_SPOTS]


def _dwell(site, still):
    cells = [[c[1], c[0], round(v / 60.0, 2)] for c, v in sorted(still.items()) if v > 0]
    top, seen = [], set()
    for c, v in sorted(still.items(), key=lambda kv: (-kv[1], kv[0])):
        x, y = site.centre(c)
        where = site.place(x, y)
        if site.in_audience(x, y):
            where = f"stage audience, {where}"
        if where in seen:
            continue
        seen.add(where)
        top.append({"where": where, "person_min": round(v / 60.0, 1), "at": [round(x, 2), round(y, 2)]})
        if len(top) == 3:
            break
    return {"cell": CELL_M, "origin": [site.bounds[0], site.bounds[1]], "cells": cells, "top": top}


def _stuck(site, spells):
    spots = {}
    for x, y, secs, _ in spells:
        if not site.aisle(x, y):
            continue
        place = site.place(x, y)
        s = spots.setdefault(place, {"stuck": 0, "near_stuck": 0, "seconds": 0.0, "longest_s": 0.0, "sx": 0.0, "sy": 0.0})
        s["stuck" if secs >= STUCK_S - 1e-9 else "near_stuck"] += 1
        s["seconds"] += secs
        s["sx"] += x * secs
        s["sy"] += y * secs
        s["longest_s"] = max(s["longest_s"], secs)
    out = []
    for place, s in spots.items():
        w = s["seconds"] or 1.0
        out.append({"at": [round(s["sx"] / w, 2), round(s["sy"] / w, 2)], "place": place, "near": f"walkway in {place}",
                    "stuck": s["stuck"], "near_stuck": s["near_stuck"], "seconds": round(s["seconds"], 1),
                    "longest_s": round(s["longest_s"], 1)})
    out.sort(key=lambda s: (-s["stuck"], -s["seconds"]))
    return {"stuck": sum(s["stuck"] for s in out), "near_stuck": sum(s["near_stuck"] for s in out),
            "stuck_s": STUCK_S, "near_stuck_s": NEAR_STUCK_S, "spots": out[:MAX_SPOTS]}


def _crowded(curve, h, duration, above2, above4, peak_density, peak_density_t):
    peak = max((n for _, n in curve), default=0)
    peak_t = next((t for t, n in curve if n == peak), None) if peak else None
    level = max(2, math.ceil(CROWDED_SHARE * peak)) if peak else None
    periods = []
    if level is not None:
        for t, n in curve:
            if n >= level:
                if periods and t - periods[-1]["end"] <= 1e-6:
                    periods[-1]["end"] = t + h
                    periods[-1]["people_max"] = max(periods[-1]["people_max"], n)
                else:
                    periods.append({"start": t, "end": t + h, "people_max": n})
    for p in periods:
        p["start"], p["end"] = round(p["start"], 1), round(min(p["end"], duration), 1)
    crowded = sum(p["end"] - p["start"] for p in periods)
    return {"peak": peak, "peak_t": peak_t, "level": level, "periods": periods[:10], "crowded_s": round(crowded, 1),
            "crowded_share": round(crowded / duration, 3) if duration > 0 else 0.0,
            "above2_s": round(above2, 1), "above4_s": round(above4, 1), "density_cell_m": CELL_M,
            "peak_density": round(peak_density, 2), "peak_density_t": peak_density_t}


def _intentions(run, seen_s, spells):
    personas = run.meta.get("personas")
    if not isinstance(personas, list) or not personas:
        return {"available": False, "note": run.meta.get("personas_note") or NO_PERSONAS, "rows": []}
    labels = run.meta.get("persona_labels") or {}
    stops = {}
    for _, _, _, k in spells:
        stops[k] = stops.get(k, 0) + 1
    groups = {}
    for k, p in enumerate(personas):
        if p:
            groups.setdefault(p, []).append(k)
    rows = []
    for p, ks in groups.items():
        n = len(ks)
        rows.append({"persona": p, "label": labels.get(p) or str(p).replace("_", " ").capitalize(), "people": n,
                     "avg_time_s": round(sum(seen_s.get(k, 0.0) for k in ks) / n, 1),
                     "stops_each": round(sum(stops.get(k, 0) for k in ks) / n, 2),
                     "stopped_share": round(sum(1 for k in ks if stops.get(k)) / n, 3)})
    rows.sort(key=lambda r: -r["people"])
    return {"available": True, "note": f"Stopped: stood still for {int(NEAR_STUCK_S)} s or more somewhere.",
            "rows": rows}


def _suggestions(a):
    out = []
    for b in a["bottlenecks"][:3]:
        w = b["width_m"]
        moved = "barely moved" if b["speed_mps"] < 0.1 else f"moved at only {b['speed_mps']:.1f} m/s"
        size = "" if b["open"] else f" is {w:.1f} m wide and"
        text = (f"The {b['near']}{size} was busy {_pct(b['busy_share'])} of the time; people there "
                f"{moved} at about {b['density']:.1f} people per m².")
        if b["open"]:
            text += " Spread the crowd: move a popular stall, its queue or the stage audience apart, or add space."
        elif w < WALKWAY_GOOD_M:
            text += f" Widen it to at least {WALKWAY_GOOD_M:g} m, or open another way round."
        else:
            text += " Spread the crowd: move a popular stall or its queue away from here, or open another route."
        out.append(text)
    for s in a["stuck"]["spots"][:2]:
        if s["stuck"]:
            out.append(f"People stood still on a walkway for {int(STUCK_S)} s or more {s['stuck']} times in "
                       f"{s['place']}: keep it clear, for example move a queue, a sign or a seating spot away.")
    c = a["crowded"]
    if c["above4_s"] > 0:
        out.append(f"Some {CELL_M:g} m × {CELL_M:g} m spot held 4 or more people per m² for {_dur(c['above4_s'])}: "
                   f"that is unsafe. Open more space there or let fewer people in at once.")
    elif c["above2_s"] >= 60:
        when = ""
        if c["periods"]:
            p = max(c["periods"], key=lambda p: p["end"] - p["start"])
            when = f", mostly {clock(p['start'])}–{clock(p['end'])} into the run"
        out.append(f"Some {CELL_M:g} m × {CELL_M:g} m spot held 2 or more people per m² for {_dur(c['above2_s'])}"
                   f"{when}: spread the most popular spots apart or cap the crowd at about "
                   f"{max(1, math.floor(CROWDED_SHARE * c['peak'])):,} people.")
    rows = a["intentions"]["rows"]
    for r in rows:
        if r["people"] >= 3 and r["stopped_share"] < 0.3 and r["avg_time_s"] >= 120:
            out.append(f"Only {_pct(r['stopped_share'])} of {r['label'].lower()}s stopped anywhere: check that what "
                       f"they come for is easy to reach.")
    if not out:
        out.append("No layout problems stood out in this run: walkways kept moving and nobody got stuck.")
    return out


# ------------------------------------------------------------------ cache (one analysis per run and export)

_RESULTS: dict = {}
_LOCK = threading.Lock()
MAX_RESULTS = 8


def clear_cache():
    with _LOCK:
        _RESULTS.clear()


def analysis_for(run_id: str) -> dict:
    """The analysis of a run, computed once per export (meta.json's modification time)."""
    if run_id not in venue_mod.run_ids():
        raise KeyError(run_id)
    d = venue_mod.run_dir(run_id)
    key = (str(d), run_id, (d / "meta.json").stat().st_mtime_ns)
    with _LOCK:
        if key in _RESULTS:
            return _RESULTS[key]
        result = analyse_run(venue_mod.VenueRun.get(run_id))
        while len(_RESULTS) >= MAX_RESULTS:
            _RESULTS.pop(next(iter(_RESULTS)))
        _RESULTS[key] = result
        return result
