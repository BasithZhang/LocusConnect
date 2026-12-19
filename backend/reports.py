"""After-event report builders: the event report (organizer), booth reports (exhibitors) and personal summaries
(attendees). Pure Python; they read a frozen EventStats and the mode's reviews and photos once.

Event and booth reports hold only counts and averages: never a tag id, a position trail or a path. `find_private`
checks that before a report is written.
"""
from __future__ import annotations

import base64
import math
from typing import Literal

from backend.crowd_metrics import percentile
from backend.demo_venue import nearest_booth, venue_snapshot
from backend.density import LABELS
from backend.event_stats import SPEED_BIN, EventStats

REPORT_SCHEMA = 1
PRIVATE_KEYS = frozenset({"tag", "tags", "path", "paths", "trail", "trails", "positions"})
BLOCK_LIST_S = 30.0
AISLE_PCT = 75
BOTTLENECK_PCT = 90
BOTTLENECK_SPEED = 0.6
UNUSED_SHARE = 0.01


def _r(v, nd=1):
    return None if v is None else round(v, nd)


def _since(items: list[dict], started: float) -> list[dict]:
    return [r for r in items if float(r.get("t", 0)) >= started]


# ---------------------------------------------------------------- layout

def aisle_cells(stats: EventStats) -> tuple[set, set]:
    """(walkable cells, aisle cells): layout-grid cells (iy, ix) whose centre is walkable, and those of them outside
    every booth's presence strip."""
    venue, c = stats.venue, stats.layout_cell
    free, aisle = set(), set()
    for iy in range(stats.rows):
        for ix in range(stats.cols):
            x, y = (ix + 0.5) * c, (iy + 0.5) * c
            if not stats.room.free(x, y):
                continue
            free.add((iy, ix))
            if not any(b.area.contains(x, y) for b in venue.booths):
                aisle.add((iy, ix))
    return free, aisle


def regions(cells: set) -> list[list[tuple[int, int]]]:
    """Groups of touching cells (8-neighbours), in a stable order."""
    out, seen = [], set()
    for start in sorted(cells):
        if start in seen:
            continue
        stack, members = [start], []
        seen.add(start)
        while stack:
            iy, ix = stack.pop()
            members.append((iy, ix))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    nb = (iy + dy, ix + dx)
                    if nb in cells and nb not in seen:
                        seen.add(nb)
                        stack.append(nb)
        out.append(members)
    return out


def bottleneck_cells(stats: EventStats, aisle: set) -> list[tuple[int, int]]:
    """Aisle cells among the busiest tenth whose people moved at under 0.6 x the aisles' median speed."""
    occ, spd = stats.occ, stats.spd
    used = [(iy, ix) for iy, ix in aisle if occ[iy][ix] > 0]
    if not used:
        return []
    speeds = {k: spd[k[0]][k[1]] / occ[k[0]][k[1]] for k in used}
    med = percentile(list(speeds.values()), 50)
    p90 = percentile([occ[iy][ix] for iy, ix in aisle], BOTTLENECK_PCT)
    return [(iy, ix) for iy, ix in used if occ[iy][ix] >= p90 and speeds[(iy, ix)] < BOTTLENECK_SPEED * med]


def _layout(stats: EventStats) -> dict:
    venue, c, rows, cols = stats.venue, stats.layout_cell, stats.rows, stats.cols
    occ = stats.occ
    free, aisle = aisle_cells(stats)
    grid = [[round(occ[iy][ix] / 60.0, 2) for ix in range(cols)] for iy in range(rows)]
    top = max((occ[iy][ix] for iy, ix in free), default=0.0)
    out = {"cell": c, "grid": grid, "busiest_aisles": [], "bottlenecks": [], "unused_share": None, "blocking": []}
    if top <= 0:
        return out
    out["unused_share"] = round(sum(1 for iy, ix in free if occ[iy][ix] < UNUSED_SHARE * top) / len(free), 3)
    used = [(iy, ix) for iy, ix in aisle if occ[iy][ix] > 0]
    if used:
        p75 = percentile([occ[iy][ix] for iy, ix in aisle], AISLE_PCT)
        hot = {(iy, ix) for iy, ix in used if occ[iy][ix] >= p75}
        found = []
        for members in regions(hot):
            total = sum(occ[iy][ix] for iy, ix in members)
            cx = sum((ix + 0.5) * c * occ[iy][ix] for iy, ix in members) / total
            cy = sum((iy + 0.5) * c * occ[iy][ix] for iy, ix in members) / total
            found.append((total, cx, cy))
        found.sort(reverse=True)
        names = {b.id: b.name for b in venue.booths}
        out["busiest_aisles"] = [{"near": f"aisle near {names[nearest_booth(venue, x, y)]}",
                                  "person_min": round(tot / 60.0, 1), "at": [round(x, 2), round(y, 2)]}
                                 for tot, x, y in found[:3]]
        out["bottlenecks"] = [{"near": f"aisle near {names[nearest_booth(venue, (ix + .5) * c, (iy + .5) * c)]}",
                               "at": [round((ix + 0.5) * c, 2), round((iy + 0.5) * c, 2)]}
                              for iy, ix in sorted(bottleneck_cells(stats, aisle))]
    out["blocking"] = [{"a": a, "b": b, "seconds": round(s, 1)}
                       for (a, b), s in sorted(stats.block_s.items(), key=lambda kv: -kv[1]) if s >= BLOCK_LIST_S]
    return out


# ---------------------------------------------------------------- event

def _speed_stats(stats: EventStats) -> tuple[float | None, float | None]:
    n = sum(stats.speed_hist.values())
    if not n:
        return None, None
    mean = stats._speed_sum / stats._speed_n if stats._speed_n else None
    half, acc = n / 2.0, 0
    median = None
    for b in sorted(stats.speed_hist):
        acc += stats.speed_hist[b]
        if acc >= half:
            median = (b + 0.5) * SPEED_BIN
            break
    return _r(mean, 2), _r(median, 2)


def event_report(stats: EventStats, now: float, *, venue, event_id: str, mode: str, reviews: list[dict],
                 photos: list[dict], talks=(), layout_name: str | None = None) -> dict:
    """`talks`: (start, end) of each Startup Alley talk on the event's clock, for the pitch listeners' outcome."""
    from backend.analysis import analyse   # analysis builds on this module's layout helpers
    started = stats.started
    ended = stats.ended if stats.ended is not None else now
    duration = max(0.0, ended - started)
    reviews, photos = _since(reviews, started), _since(photos, started)
    live = stats.live(ended)
    mean, median = _speed_stats(stats)
    groups = stats.groups()
    sizes: dict[int, int] = {}
    for g in groups:
        sizes[len(g)] = sizes.get(len(g), 0) + 1
    total = stats.so_far()
    rows = []
    for b in venue.booths:
        bs = stats.booths[b.id]
        stars = [r["stars"] for r in reviews if r["booth_id"] == b.id]
        conv, avg = bs.conversion(), bs.avg_dwell()
        rows.append({"id": b.id, "name": b.name, "visits": bs.visits, "stoppers": bs.stoppers, "passers": bs.passers,
                     "conversion": _r(conv, 3), "avg_dwell_s": _r(avg), "dwell_bins": [list(x) for x in bs.bins()],
                     "peak_t": bs.peak_t, "rating_avg": round(sum(stars) / len(stars), 2) if stars else None,
                     "reviews_n": len(stars), "photos_n": sum(1 for p in photos if p["booth_id"] == b.id)})
    pk = stats.peak_density
    method = stats.method
    curve = [[round(t, 1), c, tc] for t, c, tc in stats.air_curve]
    co2s = [c for _, c, _ in stats.air_curve] + [stats.air.co2_ppm]
    temps = [tc for _, _, tc in stats.air_curve] + [stats.air.temp_c]
    noise_share = stats.noise_on_s / duration if duration > 0 else None
    assumptions = [
        f"UWB noise was On for {0 if noise_share is None else round(100 * noise_share)} % of the event "
        "(On: positions carry simulated UWB error; Off: exact positions).",
        f"Crowding uses the {LABELS.get(method, method) if method else 'Grid'} density method with an alert at "
        f"{stats.threshold if stats.threshold is not None else 2.0:g} people per m².",
        "Walking speeds come from 1-second windows of UWB fixes, only while a person is not at a booth.",
        "A visit is 4 s or more in a booth's strip; a passer-by came within 1.5 m of the booth without a visit.",
        "The time to clear the room assumes 1.3 people per metre of door per second.",
    ]
    layout = _layout(stats)
    return {
        "schema": REPORT_SCHEMA,
        "meta": {"event_id": event_id, "mode": mode, "venue": venue.name, "layout": layout_name, "started": started,
                 "ended": stats.ended, "ended_by": stats.ended_by, "duration_s": round(duration, 1),
                 "noise_on_share": _r(noise_share, 3), "density_method": method, "threshold": stats.threshold},
        "attendance": {"curve": [[round(t, 1), n] for t, n in stats.curve], "peak": stats.peak,
                       "peak_t": stats.peak_t, "total_visitors": total,
                       "avg_visit_s": live["attendance"]["avg_visit_s"]},
        "crowd": {"speed_hist": [[round(b * SPEED_BIN, 1), n] for b, n in sorted(stats.speed_hist.items())],
                  "speed_mean": mean, "speed_median": median, "groups_n": len(groups),
                  "group_sizes": [[k, v] for k, v in sorted(sizes.items())],
                  "group_share": round(sum(len(g) for g in groups) / total, 3) if total else None,
                  "flows_per_min": live["flows"]["per_min"]},
        "booths": rows,
        "safety": {"peak_density": pk["density"] if pk else None, "peak_booth_id": pk["booth_id"] if pk else None,
                   "peak_t": pk["t"] if pk else None, "above2_min": round(stats.above2_s / 60, 2),
                   "above4_min": round(stats.above4_s / 60, 2), "alerts": [dict(a) for a in stats.alerts],
                   "zones": None if stats.zones is None else [dict(z) for z in stats.zones],
                   "clear_s_at_peak": round(stats.clear_s(stats.peak), 1)},
        "layout": layout,
        "venue_map": venue_snapshot(venue),   # the geometry this event ran on: its report draws this, not today's layout
        "environment": {"curve": curve, "above_1000_min": round(stats.above_1000_s / 60, 2),
                        "above_1400_min": round(stats.above_1400_s / 60, 2), "peak_co2": round(max(co2s)),
                        "peak_temp": round(max(temps), 1), "assumptions": stats.air.assumptions()},
        "assumptions": assumptions,
        "analysis": analyse(stats, now=ended, talks=talks, layout=layout),
    }


# ---------------------------------------------------------------- booth

def rank_band(rows: list[dict], booth_id: str) -> Literal["top third", "middle", "bottom third"]:
    n = len(rows)
    mine = next(r["visits"] for r in rows if r["id"] == booth_id)
    i = sum(1 for r in rows if r["visits"] > mine)   # tied booths share the better band
    if i < n / 3:
        return "top third"
    if i >= 2 * n / 3:
        return "bottom third"
    return "middle"


def _mean(vals):
    vals = [v for v in vals if v is not None]
    return sum(vals) / len(vals) if vals else None


def booth_report(event: dict, booth_id: str, *, reviews: list[dict], photos: list[dict],
                 photo_uris: list[str]) -> dict:
    started = event["meta"]["started"]
    rows = event["booths"]
    row = next(r for r in rows if r["id"] == booth_id)
    mine = sorted((r for r in _since(reviews, started) if r["booth_id"] == booth_id), key=lambda r: r["t"])
    stars = [r["stars"] for r in mine]
    return {
        "schema": REPORT_SCHEMA,
        "meta": dict(event["meta"]),
        "booth": {"id": booth_id, "name": row["name"]},
        "visitors": row["visits"], "stoppers": row["stoppers"], "passers": row["passers"],
        "conversion": row["conversion"], "dwell_bins": row["dwell_bins"], "avg_dwell_s": row["avg_dwell_s"],
        "peak_t": row["peak_t"],
        "rating": {"avg": round(sum(stars) / len(stars), 2) if stars else None, "n": len(stars)},
        "reviews": [{"stars": r["stars"], "text": r["text"], "t": r["t"]} for r in mine],
        "photos": list(photo_uris),
        "photos_n": sum(1 for p in _since(photos, started) if p["booth_id"] == booth_id),
        "compare": {"avg_booth": {"visits": _mean([r["visits"] for r in rows]),
                                  "conversion": _r(_mean([r["conversion"] for r in rows]), 3),
                                  "avg_dwell_s": _r(_mean([r["avg_dwell_s"] for r in rows]))},
                    "rank_band": rank_band(rows, booth_id)},
    }


# ---------------------------------------------------------------- person

def person_report(stats: EventStats, tag: str, now: float, *, venue, event_id: str, mode: str, reviews: list[dict],
                  photos: list[dict], photo_uris: list[str]) -> dict:
    p = stats.people[tag]
    clock = stats.ended if stats.ended is not None else now
    names = {b.id: b.name for b in venue.booths}
    times = sorted(p.time_at(clock).items(), key=lambda kv: -kv[1])
    started = stats.started
    mine = sorted((r for r in _since(reviews, started) if r["tag"] == tag), key=lambda r: r["t"])
    my_photos = [r for r in _since(photos, started) if r["tag"] == tag]
    return {
        "schema": REPORT_SCHEMA,
        "meta": {"event_id": event_id, "mode": mode, "venue": venue.name, "started": started,
                 "left_at": p.left_at, "left_reason": p.left_reason, "first_seen": p.first_seen},
        "tag": tag,
        "booths": [{"booth_id": bid, "name": names.get(bid, bid), "seconds": round(s, 1)} for bid, s in times],
        "total_s": round(p.total_s(clock), 1),
        "distance_m": round(p.distance_m, 1),
        "reviews": [{"booth_id": r["booth_id"], "stars": r["stars"], "text": r["text"], "t": r["t"]} for r in mine],
        "photos": list(photo_uris),
        "photos_n": len(my_photos),
    }


def photo_uris(store, photos: list[dict], limit: int = 4, max_bytes: int = 512 * 1024) -> list[str]:
    out = []
    for rec in photos:
        if len(out) >= limit:
            break
        path = store.photo_path(rec.get("id"))
        if path is None:
            continue
        try:
            if path.stat().st_size > max_bytes:
                continue
            data = path.read_bytes()
        except OSError:
            continue
        out.append("data:image/jpeg;base64," + base64.b64encode(data).decode("ascii"))
    return out


def find_private(obj, tags: set[str], path: str = "$") -> list[str]:
    """JSON paths where a private key, or a string equal to one of `tags`, appears."""
    found: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            here = f"{path}.{k}"
            if k in PRIVATE_KEYS:
                found.append(here)
            found += find_private(v, tags, here)
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            found += find_private(v, tags, f"{path}[{i}]")
    elif isinstance(obj, str) and obj in tags:
        found.append(path)
    elif isinstance(obj, float) and not math.isfinite(obj):
        pass
    return found
