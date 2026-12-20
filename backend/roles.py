"""Role-filtered views of the organizer snapshot. Pure Python.

The organizer gets the whole snapshot. The attendee and exhibitor frames are built field by field from a whitelist,
never by copying a snapshot sub-dict whole, so a new snapshot field can never leak to them:
  * attendee: their own position, room totals, hotspot outlines and the estimated air; no other person's position
    or tag id;
  * exhibitor: counts and averages for one booth plus its reviews and photos; no position and no tag id;
  * security staff: crowded zones as totals, the room's head count and air; no position and no tag id.
Exhibitor access is a random 6-character code per booth, made when the server starts.
"""
from __future__ import annotations

import hmac
import math
import random
import secrets
from typing import Iterable

from backend.density_geom import Room, free_area
from backend.staff import ACT_AFTER_S

CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LEN = 6
QUIET_PER_M2 = 0.3
BUSY_PER_M2 = 0.6
MAX_REVIEWS = 50
MAX_PHOTOS = 24


def new_codes(booth_ids: Iterable[str], rng: random.Random | None = None) -> dict[str, str]:
    r = rng if rng is not None else secrets.SystemRandom()
    out: dict[str, str] = {}
    used: set[str] = set()
    for bid in booth_ids:
        while True:
            code = "".join(r.choice(CODE_ALPHABET) for _ in range(CODE_LEN))
            if code not in used:
                break
        used.add(code)
        out[bid] = code
    return out


def check_code(codes: dict[str, str], booth_id, code) -> bool:
    if not isinstance(booth_id, str) or not isinstance(code, str) or len(code) != CODE_LEN:
        return False
    want = codes.get(booth_id)
    if want is None:
        return False
    return hmac.compare_digest(want.encode("ascii"), code.encode("ascii", "replace"))


def busyness(per_m2: float) -> str:
    if per_m2 < QUIET_PER_M2:
        return "Quiet"
    if per_m2 < BUSY_PER_M2:
        return "Busy"
    return "Very busy"


_FREE: dict[Room, float] = {}


def _free(room: Room) -> float:
    a = _FREE.get(room)
    if a is None:
        a = _FREE[room] = free_area([(0.0, 0.0), (room.width, 0.0), (room.width, room.depth), (0.0, room.depth)], room)
    return a


def room_view(venue, room: Room, fixes_n: int, density: dict, env: dict) -> dict:
    per = fixes_n / _free(room) if _free(room) > 0 else 0.0
    exits = venue.exits or list(venue.doors)
    return {
        "people": fixes_n,
        "busyness": busyness(per),
        "density_per_m2": round(per, 2),
        "hotspots": [{"outline": [[float(x), float(y)] for x, y in a["outline"]], "density": a["density"],
                      "booth_id": a["booth_id"]} for a in density.get("alerts", [])],
        "exit": {"x": round(exits[0].mid[0], 3), "y": round(exits[0].mid[1], 3)},
        "exits": [{"x": round(d.mid[0], 3), "y": round(d.mid[1], 3), "wall": d.wall} for d in exits],
        "air": {"air": env.get("air"), "co2_ppm": env.get("co2_ppm"), "temp_c": env.get("temp_c"), "estimated": True,
                "assumptions": list(env.get("assumptions", []))},
    }


def _event(snap: dict) -> dict:
    ev = snap.get("event") or {}
    return {"id": ev.get("id"), "started": ev.get("started"), "ended": ev.get("ended")}


def _speed(snap: dict) -> int:
    """The Simulation's fast-forward factor (1 in Real-time): phones and exhibitor pages say "Simulation running at xN"."""
    return int((snap.get("speed") or {}).get("requested") or 1)


def _queue(snap: dict, booth_id: str) -> dict:
    """Aggregate only: how many wait beside the booth and a rough wait (queue x average dwell), never who."""
    row = next((r for r in (snap.get("stats") or {}).get("booths", []) if r.get("id") == booth_id), {})
    queue = int(row.get("queue") or 0)
    dwell = row.get("avg_dwell_s")
    wait = max(1, round(queue * dwell / 60)) if queue and isinstance(dwell, (int, float)) and dwell > 0 else None
    return {"queue": queue, "wait_min": wait}


def _layout(snap: dict) -> dict:
    """Which layout the venue is now: its name and a counter that changes with every switch, so a phone or an
    exhibitor page redraws its map. A name and a number only: no positions, no tag ids."""
    return {"name": snap.get("layout"), "rev": snap.get("venue_rev", 0)}


OUTLINE_STEP_M = 0.25    # a phone's hotspot outlines sit on this raster (the one the density field uses)


def coarse_outline(outline) -> list[list[float]]:
    """R-1: DBSCAN's outline is the hull of the people in it, so its exact corners give their positions away. A phone
    gets the corners rounded to the raster, without repeats."""
    out: list[list[float]] = []
    for p in outline:
        q = [round(p[0] / OUTLINE_STEP_M) * OUTLINE_STEP_M, round(p[1] / OUTLINE_STEP_M) * OUTLINE_STEP_M]
        if not out or q != out[-1]:
            out.append(q)
    if len(out) > 1 and out[0] == out[-1]:
        out.pop()
    return out


def attendee_frame(snap: dict, tag: str | None, summary_url: str | None, visits: list[dict] | None = None) -> dict:
    me = None
    if tag is not None:
        for t in snap.get("tags", []):
            if t["tag"] == tag:
                me = {"tag": t["tag"], "kind": t["kind"], "x": t["x"], "y": t["y"], "age": t["age"],
                      "booth": t["booth"]}
                break
    room = snap.get("room") or {}
    ex = room.get("exit") or {}
    dist = None
    if me is not None and me["x"] is not None and ex:
        dist = round(math.hypot(me["x"] - ex["x"], me["y"] - ex["y"]), 1)
    air = room.get("air") or {}
    return {
        "role": "attendee",
        "layout": _layout(snap),
        "mode": snap.get("mode"),
        "noise": snap.get("noise"),
        "sources": {"actual": snap.get("sources", {}).get("actual"),
                    "simulated": snap.get("sources", {}).get("simulated")},
        "me": me,
        "events": [{"kind": e["kind"], "tag": e["tag"], "booth_id": e["booth_id"], "t": e["t"]}
                   for e in snap.get("events", []) if tag is not None and e.get("tag") == tag],
        "booths": [{"id": b["id"], "people": b["people"], "visits": b["visits"], "stars_avg": b["stars_avg"],
                    "stars_n": b["stars_n"], **_queue(snap, b["id"])} for b in snap.get("booths", [])],
        "feed": [{"type": f.get("type"), "id": f.get("id"), "booth_id": f.get("booth_id"), "stars": f.get("stars"),
                  "text": f.get("text"), "t": f.get("t"), "url": f.get("url"),
                  "mine": tag is not None and f.get("tag") == tag} for f in snap.get("feed", [])],
        "room": {"people": room.get("people"), "busyness": room.get("busyness"),
                 "density_per_m2": room.get("density_per_m2"),
                 "hotspots": [{"outline": coarse_outline(h["outline"]), "density": h["density"],
                               "booth_id": h["booth_id"]} for h in room.get("hotspots", [])],
                 "exit": {"x": ex.get("x"), "y": ex.get("y"), "distance_m": dist},
                 "air": {"air": air.get("air"), "co2_ppm": air.get("co2_ppm"), "temp_c": air.get("temp_c"),
                         "estimated": True, "assumptions": list(air.get("assumptions", []))}},
        "event": _event(snap),
        "clock": snap.get("clock"),
        "speed": _speed(snap),
        "summary": {"ready": summary_url is not None, "url": summary_url},
        # this visitor's own visits in the current event (R-1: nobody else's), so My visits survives a reload
        "visits": [{"booth_id": v["booth_id"], "start": v["start"], "end": v["end"]} for v in (visits or [])]
                  if tag is not None else [],
    }


def exhibitor_frame(snap: dict, booth_id: str, items: list[dict], report_url: str | None) -> dict:
    row = next((b for b in (snap.get("stats") or {}).get("booths", []) if b["id"] == booth_id), {})
    names = snap.get("booth_names") or {}
    mine = [i for i in items if i.get("booth_id") == booth_id]
    reviews = sorted((i for i in mine if i.get("type") == "review"), key=lambda i: i["t"], reverse=True)
    photos = sorted((i for i in mine if i.get("type") == "photo"), key=lambda i: i["t"], reverse=True)
    stars = [r["stars"] for r in reviews]
    ev = _event(snap)
    return {
        "role": "exhibitor",
        "layout": _layout(snap),
        "mode": snap.get("mode"),
        "noise": snap.get("noise"),
        "booth": {"id": booth_id, "name": names.get(booth_id, booth_id)},
        "event": {"id": ev["id"], "started": ev["started"], "ended": ev["ended"], "report": report_url},
        "clock": snap.get("clock"),
        "speed": _speed(snap),
        "now": {"visitors": row.get("now", 0), "queue": row.get("queue", 0)},
        "so_far": {"visits": row.get("visits", 0), "stoppers": row.get("stoppers", 0),
                   "passers": row.get("passers", 0), "conversion": row.get("conversion"),
                   "avg_dwell_s": row.get("avg_dwell_s"), "peak_t": row.get("peak_t")},
        "rating": {"avg": round(sum(stars) / len(stars), 2) if stars else None, "n": len(stars)},
        "reviews": [{"id": r["id"], "stars": r["stars"], "text": r["text"], "t": r["t"]} for r in reviews[:MAX_REVIEWS]],
        "photos": [{"id": p["id"], "url": f"/api/demo/photo/{p['id']}", "t": p["t"]} for p in photos[:MAX_PHOTOS]],
    }


def _nearest_exit(snap: dict, x, y) -> dict | None:
    """The exit nearest to a crowded zone, in a straight line."""
    exits = (snap.get("room") or {}).get("exits") or []
    if not exits or x is None or y is None:
        return None
    e = min(exits, key=lambda d: math.hypot(d["x"] - x, d["y"] - y))
    return {"wall": e["wall"], "distance_m": round(math.hypot(e["x"] - x, e["y"] - y), 1)}


def security_frame(snap: dict, log: list[dict] | None = None) -> dict:
    """The Security staff page: the crowded zones as totals (zone, people, density, how long, level, who is going), the
    room's head count and estimated air, and what has cleared. No person's position, no tag id and not even where in
    the zone a group stands: only the zone's own outline."""
    density = snap.get("density") or {}
    room = snap.get("room") or {}
    env = snap.get("env") or {}
    zones = [{
        **{k: z.get(k) for k in ("id", "where", "where_kind", "near", "groups", "people", "density", "since", "for_s",
                                 "level", "clearing")},
        "rect": [float(v) for v in z["rect"]],
        "staff": {"who": z["staff"]["who"], "state": z["staff"]["state"]} if z.get("staff") else None,
        "exit": _nearest_exit(snap, (z["rect"][0] + z["rect"][2]) / 2, (z["rect"][1] + z["rect"][3]) / 2),
    } for z in density.get("zones", [])]
    return {
        "role": "security",
        "mode": snap.get("mode"),
        "clock": snap.get("clock"),
        "speed": _speed(snap),
        "layout": _layout(snap),
        "act_after_s": ACT_AFTER_S,
        "threshold": density.get("threshold"),
        "zones": zones,
        "early": [{"where": e["where"], "for_s": e["for_s"]} for e in density.get("early", [])],   # getting crowded
        "room": {"people": room.get("people"), "busyness": room.get("busyness")},
        "air": {"co2_ppm": env.get("co2_ppm"), "alert": bool(env.get("alert")), "estimated": True},
        "log": [{k: e.get(k) for k in ("where", "started", "lasted_s", "level", "people", "density", "who", "answer_s")}
                for e in log or []],
    }
