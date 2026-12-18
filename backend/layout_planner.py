"""Layout planner for the Live demo ("Edit layout", lively-crowd design §4): checks and named layouts.

A layout is a folder venues/<name>/ with room.json and booths.json, the same schema demo_venue.load_venue reads.
The planner edits only geometry: the doors (1-4, each a span on a wall with a role: both, entrance or exit), the stage,
barriers (cordon lines), closed areas, obstacles, and each booth's table, visitor area and name. Room size, anchors, presence rules and booth content (team, highlights, Startup Alley schedule) come from
the layout it started from (`base`); a booth new to that layout gets plain defaults.

`check(plan)` is the single source of truth, used both live (while dragging) and on save:
  errors   - refused: a rectangle outside the room or too small, two booths (table or visitor area) or a booth and
             the stage overlapping, a closed area or obstacle on a booth or the stage, a barrier through a booth, a
             door off its wall or overlapping another, no entrance or no exit, anything solid (or a barrier) within
             DOOR_CLEAR_M in front of a door, an entrance with no way to an exit, or a booth sealed off by
             barriers / closed areas / obstacles;
  warnings - an aisle narrower than AISLE_MIN_M between tables, the stage and walls (a red band each, `narrow`; a gap
             narrower than a body, or closed at one end like a pocket behind a table, is no walkway), and
             a booth whose visitor area cannot be reached from an entrance or from an exit (`unreachable`, BFS over
             a 0.1 m grid).
"""
from __future__ import annotations

import json
import math
import os
import re
from collections import deque
from copy import deepcopy
from dataclasses import dataclass, replace
from pathlib import Path

from backend.demo_venue import BARRIER_M, DOOR_ROLES, VENUES_DIR, WALLS, complement_rects, room_doors, room_stage

NAME_RE = re.compile(r"^[a-z0-9_-]{1,40}$")
BOOTH_ID_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
READ_ONLY = frozenset({"classroom_9x7", "nycu_festival", "nycu_grid"})
DEFAULT_LAYOUT = "classroom_9x7"
MAX_BOOTHS = 16
MAX_LAYOUTS = 40
MAX_NAME = 60
AISLE_MIN_M = 0.9          # an aisle narrower than this is warned
BODY_M = 0.45              # a gap narrower than a body is closed (nobody walks there), not an aisle
DOOR_CLEAR_M = 1.0         # nothing solid this close in front of the door
DOOR_WIDTH = (0.9, 3.0)
MAX_DOORS = 4
MAX_BARRIERS = 8
MAX_BARRIER_POINTS = 8
MAX_CLOSED = 6
MAX_OBSTACLES = 12
OBSTACLE_MIN = 0.2
TABLE_MIN, AREA_MIN = 0.3, 0.4
GRID_M = 0.1
BIG_GRID_M = 0.3          # the reachability grid on a big venue (a 180 m ground: 0.1 m would be 2 million cells)
BIG_AREA_M2 = 2000
EPS = 1e-6


class ReadOnly(Exception):
    pass


def layouts_dir() -> Path:
    """Where saved layouts go: LOCUSCONNECT_LAYOUTS_DIR, else venues/ (next to the read-only classroom)."""
    return Path(os.environ.get("LOCUSCONNECT_LAYOUTS_DIR") or VENUES_DIR)


def _num(v, what: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError(f"{what} must be a finite number")
    if abs(v) > 1000:
        raise ValueError(f"{what} is out of range")
    return round(float(v), 3)


def _rect(v, what: str) -> tuple[float, float, float, float]:
    if not isinstance(v, (list, tuple)) or len(v) != 4:
        raise ValueError(f"{what} must be [x0, y0, x1, y1]")
    return tuple(_num(x, what) for x in v)  # type: ignore[return-value]


def _text(v, what: str) -> str:
    if not isinstance(v, str) or not v.strip() or len(v) > MAX_NAME:
        raise ValueError(f"{what} must be 1 to {MAX_NAME} characters")
    return v.strip()


@dataclass(frozen=True)
class PlanBooth:
    id: str
    name: str
    table: tuple[float, float, float, float]
    area: tuple[float, float, float, float]


@dataclass(frozen=True)
class PlanDoor:
    wall: str
    a: float
    b: float
    role: str = "both"
    at: float | None = None        # a door on an inner edge of a polygon venue: where its wall line runs

    def to_json(self) -> dict:
        out = {"wall": self.wall, "span": [self.a, self.b], "role": self.role}
        if self.at is not None:
            out["at"] = self.at
        return out


def _door(v, what: str) -> PlanDoor:
    if not isinstance(v, dict):
        raise ValueError(f"{what} must be an object {{wall, span, role}}")
    wall, role = v.get("wall", "top"), v.get("role", "both")
    if wall not in WALLS:
        raise ValueError(f"{what}: wall must be one of {', '.join(WALLS)}")
    if role not in DOOR_ROLES:
        raise ValueError(f"{what}: role must be one of {', '.join(DOOR_ROLES)}")
    span = v.get("span")
    if not isinstance(span, (list, tuple)) or len(span) != 2:
        raise ValueError(f"{what}: span must be [a, b]")
    a, b = _num(span[0], what), _num(span[1], what)
    at = v.get("at")
    return PlanDoor(wall, min(a, b), max(a, b), role, None if at is None else _num(at, what))


def _points(v, what: str) -> tuple[tuple[float, float], ...]:
    pts = v.get("points") if isinstance(v, dict) else v
    if not isinstance(pts, (list, tuple)) or not 2 <= len(pts) <= MAX_BARRIER_POINTS:
        raise ValueError(f"{what} must have 2 to {MAX_BARRIER_POINTS} points")
    out = []
    for q in pts:
        if not isinstance(q, (list, tuple)) or len(q) != 2:
            raise ValueError(f"{what}: each point must be [x, y]")
        out.append((_num(q[0], what), _num(q[1], what)))
    return tuple(out)


def _list(p: dict, key: str, most: int, what: str) -> list:
    raw = p.get(key)
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > most:
        raise ValueError(f"a layout has at most {most} {what}")
    return raw


@dataclass(frozen=True)
class Plan:
    width: float
    depth: float
    doors: tuple[PlanDoor, ...]
    stage: tuple[float, float, float, float] | None
    booths: tuple[PlanBooth, ...]
    barriers: tuple[tuple[tuple[float, float], ...], ...] = ()
    closed: tuple[tuple[float, float, float, float], ...] = ()
    obstacles: tuple[tuple[float, float, float, float], ...] = ()
    # a polygon venue (room.json "walkable"): the box outside the outline, as rectangles; its gates are fixed
    outside: tuple[tuple[float, float, float, float], ...] = ()
    fixed_doors: bool = False

    @property
    def door(self) -> tuple[float, float]:
        """Legacy: the first door's span."""
        return (self.doors[0].a, self.doors[0].b)

    @staticmethod
    def from_payload(p: dict, width: float, depth: float, max_booths: int = MAX_BOOTHS,
                     max_doors: int = MAX_DOORS) -> "Plan":
        """Shape-check a browser payload ({doors | door, stage, booths: [{id, name, table, area}], barriers, closed,
        obstacles}; the old key "door" [x0, x1] is one top-wall door with role "both", the old key "desk" is read
        as "stage"); ValueError if malformed."""
        if not isinstance(p, dict):
            raise ValueError("layout must be an object")
        if p.get("doors") is not None:
            raw_doors = p["doors"]
            if not isinstance(raw_doors, list) or not 1 <= len(raw_doors) <= max_doors:
                raise ValueError(f"a layout has 1 to {max_doors} doors")
            doors = tuple(_door(d, f"door {i + 1}") for i, d in enumerate(raw_doors))
        else:
            door = p.get("door")
            if not isinstance(door, (list, tuple)) or len(door) != 2:
                raise ValueError("door must be [x0, x1]")
            doors = (PlanDoor("top", _num(door[0], "door"), _num(door[1], "door"), "both"),)
        raw_stage = p["stage"] if p.get("stage") is not None else p.get("desk")      # "desk": layouts from before the rename
        stage = None if raw_stage is None else _rect(raw_stage, "stage")
        raw = p.get("booths")
        if not isinstance(raw, list) or not 1 <= len(raw) <= max_booths:
            raise ValueError(f"a layout has 1 to {max_booths} booths")
        booths, seen = [], set()
        for b in raw:
            if not isinstance(b, dict):
                raise ValueError("each booth must be an object")
            bid = b.get("id")
            if not isinstance(bid, str) or not BOOTH_ID_RE.match(bid):
                raise ValueError("booth id must be 1-32 characters of a-z, 0-9, _ and -")
            if bid in seen:
                raise ValueError(f"booth id {bid} is used twice")
            seen.add(bid)
            booths.append(PlanBooth(bid, _text(b.get("name"), "booth name"), _rect(b.get("table"), "table"),
                                    _rect(b.get("area"), "visitor area")))
        barriers = tuple(_points(v, f"barrier {i + 1}")
                         for i, v in enumerate(_list(p, "barriers", MAX_BARRIERS, "barriers")))
        closed = tuple(_rect(v, "closed area") for v in _list(p, "closed", MAX_CLOSED, "closed areas"))
        obstacles = tuple(_rect(v, "obstacle") for v in _list(p, "obstacles", MAX_OBSTACLES, "obstacles"))
        return Plan(float(width), float(depth), doors, stage, tuple(booths), barriers, closed, obstacles)


def plan_of(venue) -> Plan:
    """The running layout (a DemoVenue) as a Plan, so its aisles can be checked like an edited one (Stop & analyse)."""
    rect = lambda r: (r.x0, r.y0, r.x1, r.y1)  # noqa: E731
    stage = getattr(venue, "stage", None)
    if stage is not None:
        stage = rect(stage)
    else:
        tables = {rect(b.table) for b in venue.booths}
        others = {rect(r) for r in list(getattr(venue, "closed", ())) + list(getattr(venue, "blocks", ()))
                  + list(getattr(venue, "outside", ()))}          # a polygon venue's off-ground box is no stage
        stage = next((rect(o) for o in venue.obstacles if rect(o) not in tables and rect(o) not in others), None)
    plan = Plan(float(venue.width), float(venue.depth),
                tuple(PlanDoor(d.wall, float(d.a), float(d.b), d.role, getattr(d, "at", None)) for d in venue.doors),
                stage,
                tuple(PlanBooth(b.id, b.name, rect(b.table), rect(b.area)) for b in venue.booths),
                tuple(tuple(pt) for pt in getattr(venue, "barriers", ())),
                tuple(rect(r) for r in getattr(venue, "closed", ())),
                tuple(rect(r) for r in getattr(venue, "blocks", ())))
    if getattr(venue, "walkable", None) is not None:
        # a polygon venue: the box outside its outline, and its gates fixed (as Edit layout reads it, LayoutStore.plan)
        plan = replace(plan, outside=tuple(rect(r) for r in getattr(venue, "outside", ())), fixed_doors=True)
    return plan


# ------------------------------------------------------------------ geometry

def _overlap(a, b) -> bool:
    """Positive-area intersection (touching edges is fine)."""
    return a[0] < b[2] - EPS and b[0] < a[2] - EPS and a[1] < b[3] - EPS and b[1] < a[3] - EPS


def _inside_room(r, w, d) -> bool:
    return r[0] >= -EPS and r[1] >= -EPS and r[2] <= w + EPS and r[3] <= d + EPS


def _gap_band(a, b):
    """(gap, band rect, axis the band runs along) when a and b face each other across a gap, else None."""
    ox0, ox1 = max(a[0], b[0]), min(a[2], b[2])
    oy0, oy1 = max(a[1], b[1]), min(a[3], b[3])
    if ox1 - ox0 > EPS:                       # side by side vertically
        lo, hi = (a, b) if a[3] <= b[1] + EPS else (b, a)
        g = hi[1] - lo[3]
        if g > EPS:
            return g, (ox0, lo[3], ox1, hi[1]), "x"
    if oy1 - oy0 > EPS:
        lo, hi = (a, b) if a[2] <= b[0] + EPS else (b, a)
        g = hi[0] - lo[2]
        if g > EPS:
            return g, (lo[2], oy0, hi[0], oy1), "y"
    return None


def _niche(band, axis, rects) -> bool:
    """True when the gap is closed at either end (by a wall, a table or the stage), so it is no walkway."""
    x0, y0, x1, y1 = band
    p = 0.05
    ends = ([(x0 - p, y0, x0, y1), (x1, y0, x1 + p, y1)] if axis == "x"
            else [(x0, y0 - p, x1, y0), (x0, y1, x1, y1 + p)])
    return any(any(_overlap(e, r) for _, r in rects) for e in ends)


def _label(plan: Plan, i) -> str:
    """A solid's name: booth index -> its name; "stage", "closed:k", "obstacle:k" (k from 0)."""
    if isinstance(i, int) and i >= 0:
        return plan.booths[i].name
    if i in (-1, "stage"):
        return "the stage"
    if str(i).startswith("outside:"):
        return "the edge of the festival ground"
    kind, k = str(i).split(":")
    return f"closed area {int(k) + 1}" if kind == "closed" else f"obstacle {int(k) + 1}"


def door_name(plan: Plan, i: int) -> str:
    return "The door" if len(plan.doors) == 1 else f"Door {i + 1}"


def wall_length(wall: str, w: float, d: float) -> float:
    return w if wall in ("top", "bottom") else d


def door_zone(door: PlanDoor, w: float, d: float, depth: float = DOOR_CLEAR_M) -> tuple[float, float, float, float]:
    """The rectangle in front of a door, `depth` metres into the room."""
    a, b = door.a, door.b
    if door.at is not None:          # a gate on an inner edge: the room lies on the same side as for that wall
        c = door.at
        return {"top": (a, c, b, c + depth), "bottom": (a, c - depth, b, c),
                "left": (c, a, c + depth, b), "right": (c - depth, a, c, b)}[door.wall]
    return {"top": (a, 0.0, b, depth), "bottom": (a, d - depth, b, d),
            "left": (0.0, a, depth, b), "right": (w - depth, a, w, b)}[door.wall]


def _segments(points):
    return list(zip(points, points[1:]))


def _seg_hits_rect(p, q, r, pad: float = 0.0) -> bool:
    """True when segment p-q passes through the inside of rect r grown by pad (Liang-Barsky)."""
    x0, y0, x1, y1 = r[0] - pad + EPS, r[1] - pad + EPS, r[2] + pad - EPS, r[3] + pad - EPS
    if x0 >= x1 or y0 >= y1:
        return False
    dx, dy = q[0] - p[0], q[1] - p[1]
    t0, t1 = 0.0, 1.0
    for pp, qq in ((-dx, p[0] - x0), (dx, x1 - p[0]), (-dy, p[1] - y0), (dy, y1 - p[1])):
        if abs(pp) < 1e-12:
            if qq < 0:
                return False
            continue
        t = qq / pp
        if pp < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 > t1:
            return False
    return True


def _seg_dist2(x, y, p, q) -> float:
    dx, dy = q[0] - p[0], q[1] - p[1]
    L2 = dx * dx + dy * dy
    u = 0.0 if L2 == 0 else max(0.0, min(1.0, ((x - p[0]) * dx + (y - p[1]) * dy) / L2))
    ex, ey = x - (p[0] + u * dx), y - (p[1] + u * dy)
    return ex * ex + ey * ey


def solids_of(plan: Plan) -> list[tuple]:
    """(label key, rect) of everything solid: tables, the stage, closed areas, obstacles."""
    out = [(i, b.table) for i, b in enumerate(plan.booths)]
    if plan.stage is not None:
        out.append(("stage", plan.stage))
    out += [(f"closed:{k}", r) for k, r in enumerate(plan.closed)]
    out += [(f"obstacle:{k}", r) for k, r in enumerate(plan.obstacles)]
    out += [(f"outside:{k}", r) for k, r in enumerate(plan.outside)]
    return out


def check(plan: Plan) -> dict:
    w, d = plan.width, plan.depth
    errors: list[str] = []
    warnings: list[str] = []
    for b in plan.booths:
        for r, what, least in ((b.table, "table", TABLE_MIN), (b.area, "visitor area", AREA_MIN)):
            if r[2] - r[0] < least - EPS or r[3] - r[1] < least - EPS:
                errors.append(f"{b.name}: the {what} must be at least {least:g} m on each side.")
            elif not _inside_room(r, w, d):
                errors.append(f"{b.name}: the {what} must stay inside the room.")
            elif any(_overlap(r, o) for o in plan.outside):
                errors.append(f"{b.name}: the {what} must stay on the festival ground (the white area).")
    if plan.stage is not None:
        r = plan.stage
        if r[2] - r[0] < TABLE_MIN - EPS or r[3] - r[1] < TABLE_MIN - EPS or not _inside_room(r, w, d):
            errors.append("The stage must stay inside the room and be at least 0.3 m on each side.")
    for k, r in enumerate(plan.closed):
        if r[2] - r[0] < TABLE_MIN - EPS or r[3] - r[1] < TABLE_MIN - EPS or not _inside_room(r, w, d):
            errors.append(f"Closed area {k + 1} must stay inside the room and be at least {TABLE_MIN:g} m on each side.")
    for k, r in enumerate(plan.obstacles):
        if r[2] - r[0] < OBSTACLE_MIN - EPS or r[3] - r[1] < OBSTACLE_MIN - EPS or not _inside_room(r, w, d):
            errors.append(f"Obstacle {k + 1} must stay inside the room and be at least {OBSTACLE_MIN:g} m on each side.")
    for k, pts in enumerate(plan.barriers):
        if any(not (-EPS <= x <= w + EPS and -EPS <= y <= d + EPS) for x, y in pts):
            errors.append(f"Barrier {k + 1} must stay inside the room.")
        elif sum(math.dist(a, b) for a, b in _segments(pts)) < 0.3 - EPS:
            errors.append(f"Barrier {k + 1} must be at least 0.3 m long.")

    # doors
    for i, dr in enumerate(plan.doors):
        L = wall_length(dr.wall, w, d)
        if plan.fixed_doors:
            continue                    # the venue's own gates (6 m wide, on inner edges): not edited, not checked
        if not (-EPS <= dr.a < dr.b <= L + EPS) or not DOOR_WIDTH[0] - EPS <= dr.b - dr.a <= DOOR_WIDTH[1] + EPS:
            errors.append(f"{door_name(plan, i)} must lie on the {dr.wall} wall (0 to {L:g} m) and be "
                          f"{DOOR_WIDTH[0]:g} to {DOOR_WIDTH[1]:g} m wide.")
    for i, a in enumerate(plan.doors):
        for j in range(i + 1, len(plan.doors)):
            b = plan.doors[j]
            if a.wall == b.wall and a.a < b.b - EPS and b.a < a.b - EPS:
                errors.append(f"{door_name(plan, i)} and {door_name(plan, j)} overlap on the {a.wall} wall.")
    if not any(dr.role != "exit" for dr in plan.doors):
        errors.append("At least one door must let people in (role both or entrance).")
    if not any(dr.role != "entrance" for dr in plan.doors):
        errors.append("At least one door must let people out (role both or exit).")

    solids = solids_of(plan)
    # overlaps: every solid with each other and with every other booth's visitor area; areas with each other
    things = solids + [(i, b.area) for i, b in enumerate(plan.booths)]
    said = set()
    for x in range(len(things)):
        for y in range(x + 1, len(things)):
            (i, a), (j, b) = things[x], things[y]
            if i == j:
                continue                                    # a booth's own table and area may overlap (the island)
            if str(i).startswith("outside:") or str(j).startswith("outside:"):
                if isinstance(i, int) or isinstance(j, int):
                    continue                                # a booth off the ground: said once above
                if str(i).startswith("outside:") and str(j).startswith("outside:"):
                    continue
            if _overlap(a, b):
                key = tuple(sorted((str(i), str(j))))
                if key not in said:
                    said.add(key)
                    first, second = _label(plan, i), _label(plan, j)
                    errors.append(f"{first[0].upper() + first[1:]} and {second} overlap. Move one of them apart.")
    for k, pts in enumerate(plan.barriers):
        hit = None
        for p0, p1 in _segments(pts):
            for i, r in [(i, b.table) for i, b in enumerate(plan.booths)] + [(i, b.area) for i, b in enumerate(plan.booths)] \
                    + ([("stage", plan.stage)] if plan.stage is not None else []):
                if _seg_hits_rect(p0, p1, r):
                    hit = i
                    break
            if hit is not None:
                break
        if hit is not None:
            errors.append(f"Barrier {k + 1} runs through {_label(plan, hit)}. Move it into an aisle.")
    if not errors:
        for n, dr in enumerate(plan.doors):
            zone = door_zone(dr, w, d)
            for i, r in solids:
                if _overlap(r, zone):
                    errors.append(f"{door_name(plan, n)} is blocked by {_label(plan, i)}: keep {DOOR_CLEAR_M:g} m in "
                                  f"front of the door clear.")
            for k, pts in enumerate(plan.barriers):
                if any(_seg_hits_rect(p0, p1, zone) for p0, p1 in _segments(pts)):
                    errors.append(f"{door_name(plan, n)} is blocked by barrier {k + 1}: keep {DOOR_CLEAR_M:g} m in "
                                  f"front of the door clear.")

    narrow: list[list[float]] = []
    unreachable: list[str] = []
    if not errors:
        walls = [(None, (-1.0, -1.0, w + 1, 0.0)), (None, (-1.0, d, w + 1, d + 1)),
                 (None, (-1.0, -1.0, 0.0, d + 1)), (None, (w, -1.0, w + 1, d + 1))]
        rects = solids + walls
        for x in range(len(rects)):
            for y in range(x + 1, len(rects)):
                (i, a), (j, b) = rects[x], rects[y]
                if i is None and j is None:
                    continue
                gb = _gap_band(a, b)
                if gb is None or not BODY_M - EPS <= gb[0] < AISLE_MIN_M - EPS:
                    continue
                band = gb[1]
                if any(_overlap(band, r) for k, (_, r) in enumerate(rects) if k not in (x, y)):
                    continue                                # something else stands in that gap
                if _niche(band, gb[2], rects):
                    continue                                # closed at one end: a dead-end pocket, nobody walks through
                narrow.append([round(v, 3) for v in band])
                names = " and ".join(_label(plan, k) if k is not None else "the wall" for k in (i, j))
                warnings.append(f"Narrow aisle ({gb[0]:.1f} m) between {names}: at least {AISLE_MIN_M:g} m is "
                                f"recommended.")
        reach = reachability(plan)
        for n in reach["blocked_doors"]:
            errors.append(f"{door_name(plan, n)} is blocked: nobody can get through it into the room.")
        for n in reach["no_exit"]:
            errors.append(f"People coming in at {door_name(plan, n)} cannot reach any exit. Open a way of at least "
                          f"{BODY_M:g} m.")
        for bid in reach["sealed"]:
            name = next(b.name for b in plan.booths if b.id == bid)
            errors.append(f"{name} is sealed off by a barrier, closed area or obstacle. Open a way of at least "
                          f"{BODY_M:g} m.")
        one = len(plan.doors) == 1
        for bid in reach["no_entrance"]:
            name = next(b.name for b in plan.booths if b.id == bid)
            warnings.append(f"Visitors cannot reach {name} from the {'door' if one else 'entrances'}. Open a way of "
                            f"at least {BODY_M:g} m.")
        for bid in reach["no_exit_booth"]:
            if bid in reach["no_entrance"]:
                continue
            name = next(b.name for b in plan.booths if b.id == bid)
            warnings.append(f"Visitors at {name} cannot reach an exit. Open a way of at least {BODY_M:g} m.")
        unreachable = [b.id for b in plan.booths if b.id in set(reach["no_entrance"]) | set(reach["no_exit_booth"])
                       | set(reach["sealed"])]
    return {"ok": not errors, "errors": errors, "warnings": warnings, "narrow": narrow, "unreachable": unreachable}


def grid_m(plan: Plan) -> float:
    """The reachability grid: GRID_M (0.1 m) in a room, BIG_GRID_M on a big venue."""
    return GRID_M if plan.width * plan.depth <= BIG_AREA_M2 else BIG_GRID_M


def _components(plan: Plan, solids, barriers) -> tuple[list[list[int]], int, int]:
    """Connected walkable cells of a 0.1 m grid for a body (half of BODY_M clear of walls, solids and barriers):
    comp[ix][iy] = component id, -1 where blocked."""
    w, d, half = plan.width, plan.depth, BODY_M / 2
    G = grid_m(plan)
    nx, ny = int(round(w / G)), int(round(d / G))
    hb = (half + BARRIER_M / 2) ** 2
    segs = [s for pts in barriers for s in _segments(pts)]
    grid = [[False] * ny for _ in range(nx)]
    for ix in range(nx):
        x = (ix + 0.5) * G
        if x < half - EPS or x > w - half + EPS:
            continue
        near = [r for r in solids if r[0] - half < x < r[2] + half]
        nsegs = [s for s in segs if min(s[0][0], s[1][0]) - half - BARRIER_M < x < max(s[0][0], s[1][0]) + half + BARRIER_M]
        col = grid[ix]
        for iy in range(ny):
            y = (iy + 0.5) * G
            if y < half - EPS or y > d - half + EPS:
                continue
            ok = True
            for r in near:
                dx = max(r[0] - x, 0.0, x - r[2])
                dy = max(r[1] - y, 0.0, y - r[3])
                if dx * dx + dy * dy < half * half - EPS:
                    ok = False
                    break
            if ok and nsegs and any(_seg_dist2(x, y, p0, p1) < hb for p0, p1 in nsegs):
                ok = False
            col[iy] = ok
    comp = [[-1] * ny for _ in range(nx)]
    n = 0
    for sx in range(nx):
        for sy in range(ny):
            if not grid[sx][sy] or comp[sx][sy] >= 0:
                continue
            comp[sx][sy] = n
            q = deque([(sx, sy)])
            while q:
                ix, iy = q.popleft()
                for jx, jy in ((ix + 1, iy), (ix - 1, iy), (ix, iy + 1), (ix, iy - 1)):
                    if 0 <= jx < nx and 0 <= jy < ny and grid[jx][jy] and comp[jx][jy] < 0:
                        comp[jx][jy] = n
                        q.append((jx, jy))
            n += 1
    return comp, nx, ny


def _door_comps(plan: Plan, comp, nx, ny) -> list[set[int]]:
    G = grid_m(plan)
    out = []
    for dr in plan.doors:
        z = door_zone(dr, plan.width, plan.depth)
        ids = set()
        for ix in range(max(0, int(z[0] / G) - 1), min(nx, int(z[2] / G) + 1)):
            for iy in range(max(0, int(z[1] / G) - 1), min(ny, int(z[3] / G) + 1)):
                x, y = (ix + 0.5) * G, (iy + 0.5) * G
                if z[0] <= x <= z[2] and z[1] <= y <= z[3] and comp[ix][iy] >= 0:
                    ids.add(comp[ix][iy])
        out.append(ids)
    return out


def _booth_comps(plan: Plan, comp, nx, ny) -> dict[str, set[int]]:
    G = grid_m(plan)
    out = {}
    for b in plan.booths:
        a, t = b.area, b.table
        ids = set()
        for ix in range(max(0, int(a[0] / G) - 1), min(nx, int(a[2] / G) + 1)):
            for iy in range(max(0, int(a[1] / G) - 1), min(ny, int(a[3] / G) + 1)):
                x, y = (ix + 0.5) * G, (iy + 0.5) * G
                if (a[0] <= x <= a[2] and a[1] <= y <= a[3] and not (t[0] < x < t[2] and t[1] < y < t[3])
                        and comp[ix][iy] >= 0):
                    ids.add(comp[ix][iy])
        out[b.id] = ids
    return out


def reachability(plan: Plan) -> dict:
    """Who can get where for a body (BODY_M): doors with no free floor in front (`blocked_doors`), entrances with no
    way to any exit (`no_exit`, door indices), booths not reached from any entrance (`no_entrance`) or not reaching
    any exit (`no_exit_booth`), and booths cut off only because of barriers / closed areas / obstacles (`sealed`:
    they would be reachable with the tables and the stage alone)."""
    solids = [r for _, r in solids_of(plan)]
    comp, nx, ny = _components(plan, solids, plan.barriers)
    doors = _door_comps(plan, comp, nx, ny)
    booths = _booth_comps(plan, comp, nx, ny)
    ent = set().union(*[c for c, dr in zip(doors, plan.doors) if dr.role != "exit"])
    ext = set().union(*[c for c, dr in zip(doors, plan.doors) if dr.role != "entrance"])
    blocked = [i for i, c in enumerate(doors) if not c]
    no_exit = [i for i, (c, dr) in enumerate(zip(doors, plan.doors)) if c and dr.role != "exit" and not (c & ext)]
    no_ent = [bid for bid, c in booths.items() if not (c & ent)]
    no_ext = [bid for bid, c in booths.items() if not (c & ext)]
    sealed: list[str] = []
    if (no_ent or no_ext) and (plan.barriers or plan.closed or plan.obstacles):
        base = [b.table for b in plan.booths] + ([plan.stage] if plan.stage is not None else []) + list(plan.outside)
        comp0, _, _ = _components(plan, base, ())
        d0 = _door_comps(plan, comp0, nx, ny)
        b0 = _booth_comps(plan, comp0, nx, ny)
        ent0 = set().union(*[c for c, dr in zip(d0, plan.doors) if dr.role != "exit"])
        ext0 = set().union(*[c for c, dr in zip(d0, plan.doors) if dr.role != "entrance"])
        sealed = [bid for bid in booths if (bid in no_ent and b0[bid] & ent0) or (bid in no_ext and b0[bid] & ext0)]
        no_ent = [b for b in no_ent if b not in sealed]
        no_ext = [b for b in no_ext if b not in sealed]
    return {"blocked_doors": blocked, "no_exit": no_exit, "no_entrance": no_ent, "no_exit_booth": no_ext,
            "sealed": sealed}


# ------------------------------------------------------------------ named layouts

def new_booth_content(name: str) -> dict:
    return {"name": name, "category": "other", "category_label": "Other",
            "description": "A booth added in the layout planner. Edit booths.json to describe it.",
            "demos": [], "offer": "", "team": "", "highlights": [], "tags": []}


def _outside(room: dict) -> list[tuple[float, float, float, float]]:
    w = room.get("walkable")
    if not w:
        return []
    return [(r.x0, r.y0, r.x1, r.y1) for r in complement_rects(w["outer"], w.get("holes") or [], float(room["width"]),
                                                                  float(room["depth"]))]


def _polygon_json(room: dict) -> dict:
    """What the planner draws for a polygon venue: the outline, the box outside it, buildings and the credit."""
    out = {"edit": "booths" if room.get("walkable") else str(room.get("edit", "full"))}
    if room.get("walkable"):
        out.update(walkable=room["walkable"], outside=[list(r) for r in _outside(room)],
                   buildings=room.get("buildings") or [], attribution=str(room.get("attribution") or ""))
    return out


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class LayoutStore:
    """Named layouts: the read-only built-ins in venues/ plus saved ones in `root` (writable)."""

    def __init__(self, root: Path | None = None, builtin: Path = VENUES_DIR):
        self.root = Path(root) if root is not None else layouts_dir()
        self.builtin = Path(builtin)

    @staticmethod
    def valid_name(name) -> str:
        if not isinstance(name, str) or not NAME_RE.match(name):
            raise ValueError("A layout name is 1-40 characters of a-z, 0-9, _ and -.")
        return name

    def folder(self, name: str) -> Path:
        """The layout's folder (saved first, else built-in). Never outside the two layout folders."""
        name = self.valid_name(name)
        for base in (self.root, self.builtin):
            f = (base / name).resolve()
            if f.parent != base.resolve():
                raise ValueError("Bad layout name.")
            if (f / "room.json").is_file() and (f / "booths.json").is_file():
                return f
        return (self.root / name).resolve()

    def exists(self, name: str) -> bool:
        f = self.folder(name)
        return (f / "room.json").is_file() and (f / "booths.json").is_file()

    def names(self) -> list[str]:
        out = set()
        for base in (self.builtin, self.root):
            if base.is_dir():
                out.update(p.name for p in base.iterdir() if NAME_RE.match(p.name) and (p / "room.json").is_file()
                           and (p / "booths.json").is_file())
        return sorted(out, key=lambda n: (n not in READ_ONLY, n))

    def list(self) -> list[dict]:
        out = []
        for n in self.names():
            try:
                room = _read_json(self.folder(n) / "room.json")
                count = len(_read_json(self.folder(n) / "booths.json").get("booths", {}))
            except (OSError, ValueError):
                continue
            out.append({"name": n, "title": str(room.get("name") or n), "readonly": n in READ_ONLY, "booths": count})
        return out

    def raw(self, name: str) -> tuple[dict, dict]:
        if not self.exists(name):
            raise FileNotFoundError(name)
        f = self.folder(name)
        return _read_json(f / "room.json"), _read_json(f / "booths.json")

    def read(self, name: str) -> dict:
        """The layout as the planner edits it."""
        room, booths = self.raw(name)
        return {"name": name, "title": str(room.get("name") or name), "readonly": name in READ_ONLY,
                "width": float(room["width"]), "depth": float(room["depth"]),
                "door": list(room_doors(room)[0]["span"]), "doors": room_doors(room),
                "stage": list(room_stage(room)) if room_stage(room) else None,
                "barriers": [{"points": [list(q) for q in b["points"]]} for b in room.get("barriers") or []],
                "closed": [list(r) for r in room.get("closed") or []],
                "obstacles": [list(r) for r in room.get("obstacles") or []],
                "anchors": room.get("anchors", []),
                **_polygon_json(room),
                "booths": [{"id": k, "name": b["name"], "table": list(b["table"]), "area": list(b["area"])}
                           for k, b in booths.get("booths", {}).items()]}

    def plan(self, payload: dict) -> tuple[Plan, dict, dict]:
        base = self.valid_name(payload.get("base") if isinstance(payload, dict) else None)
        room, booths = self.raw(base)
        if room.get("edit") == "booths" or room.get("walkable"):
            # a polygon venue: the outline and the gates come from the layout it started from; only booths, the
            # stage, barriers, closed areas and obstacles are edited (more booths allowed: it is a big ground)
            payload = dict(payload, doors=room_doors(room))
            plan = Plan.from_payload(payload, room["width"], room["depth"],
                                     max(MAX_BOOTHS, len(booths.get("booths", {})) + 8),
                                     max(MAX_DOORS, len(payload["doors"])))
            return replace(plan, outside=tuple(_outside(room)), fixed_doors=True), room, booths
        return Plan.from_payload(payload, room["width"], room["depth"]), room, booths

    def check(self, payload: dict) -> dict:
        return check(self.plan(payload)[0])

    def save_alignment(self, name: str, alignment: dict | None) -> None:
        """Write the UWB alignment (backend/alignment.py) into the layout's room.json "alignment" (key "uwb"); None
        removes it (the identity). Only that key changes. Allowed on the read-only original too: the alignment is
        where the kit was installed, not the plan of the room."""
        from backend.alignment import KEY, from_dict, to_dict
        if not self.exists(name):
            raise FileNotFoundError(name)
        path = self.folder(name) / "room.json"
        room = _read_json(path)
        al = dict(room.get("alignment") or {})
        if alignment is None:
            al.pop(KEY, None)
        else:
            al[KEY] = to_dict(from_dict(alignment), alignment.get("preset") if isinstance(alignment.get("preset"), str)
                              and NAME_RE.match(alignment["preset"]) else None)
        room["alignment"] = al
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(room, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(path)

    def save(self, name: str, payload: dict, title: str | None = None) -> dict:
        """Write venues/<name>/ when the plan has no errors; returns the check (with errors nothing is written)."""
        name = self.valid_name(name)
        if name in READ_ONLY:
            raise ReadOnly(f"{name} is the original layout and stays read-only. Save under another name.")
        plan, room, booths = self.plan(payload)
        res = check(plan)
        if res["errors"]:
            return res
        if name not in self.names() and len(self.names()) >= MAX_LAYOUTS:
            raise ValueError(f"At most {MAX_LAYOUTS} layouts can be saved. Delete one in venues/ first.")
        folder = (self.root / name).resolve()
        if folder.parent != self.root.resolve():
            raise ValueError("Bad layout name.")
        self._write(folder, plan, room, booths, title)
        return res

    def write_to(self, folder: Path, payload: dict, title: str | None = None) -> dict:
        """Write the layout into any folder (a scratch copy for a headless trial: not a named layout) when the plan
        has no errors; returns the check."""
        plan, room, booths = self.plan(payload)
        res = check(plan)
        if not res["errors"]:
            self._write(Path(folder), plan, room, booths, title)
        return res

    def _write(self, folder: Path, plan: Plan, room: dict, booths: dict, title: str | None) -> None:
        room = deepcopy(room)
        room["doors"] = [dr.to_json() for dr in plan.doors]
        top = next((dr for dr in plan.doors if dr.wall == "top"), None)
        if top is not None:
            room["door"] = [top.a, top.b]          # the legacy key, for older readers (one door on the top wall)
        else:
            room.pop("door", None)
        for key, items in (("barriers", [{"points": [list(q) for q in pts]} for pts in plan.barriers]),
                           ("closed", [list(r) for r in plan.closed]), ("obstacles", [list(r) for r in plan.obstacles])):
            if items:
                room[key] = items
            else:
                room.pop(key, None)
        room.pop("desk", None)                       # layouts saved before the rename: written as "stage" now
        if plan.stage is not None:
            room["stage"] = list(plan.stage)
        else:
            room.pop("stage", None)
        if title is not None:
            room["name"] = _text(title, "layout title")
        old = booths.get("booths", {})
        out = {}
        for b in plan.booths:
            content = deepcopy(old.get(b.id)) or new_booth_content(b.name)
            content.update(name=b.name, table=list(b.table), area=list(b.area))
            out[b.id] = content
        doc = {k: v for k, v in booths.items() if k != "booths"}
        doc["booths"] = out
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "room.json").write_text(json.dumps(room, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        (folder / "booths.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
