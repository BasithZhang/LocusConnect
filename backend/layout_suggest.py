"""Suggested layouts (design 2026-12-18, Part 2): candidate layouts built from the Stop & analyse findings.

Pure geometry: no JuPedSim here. The fog node builds the candidates (`candidates`), runs the few best through short
headless trials in a child process (scripts/layout_suggest.py, backend/layout_suggest_run.py) and ranks them on the
trial metrics (`score`, `rank`).

Candidate moves, each driven by a finding of the analysis:

  exit         the jammed door becomes the entrance and a new exit goes on the far side (one-way flow); a jammed
               entrance gets a second entrance, a jammed exit a second exit (at most 4 doors);
  door_move    move the jammed door (or the busiest entrance) to the wall spot with the least booth crowd beside it;
  door_widen   widen the jammed door to 1.6 or 2.2 m;
  booth_away   swap the busiest booth next to the way in (or the stage) with a quiet booth of the same size;
  booth_apart  swap one of the two booths whose crowds blocked each other with a same-size booth further away;
  aisle        shift a booth beside the worst aisle bottleneck so the aisles on its two sides are even;
  queue_line   a cordon along the side of the busiest booth's visitor area that faces the way in;
  close        close off a dead-end pocket (open on one side only) where people got stuck.

Then a small local search: each door move is combined with each booth move. Every candidate passes
layout_planner.check (no errors, no more warnings than the layout had), booths keep their size and the room its size.
A cheap static score (crowd beside the ways in, counterflow, door width, narrow aisles, the blocking pair's distance)
picks MAX_TRIED of them, diverse: the best combination, the best door move, the best booth move, the best other move.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

from backend.layout_planner import (MAX_BOOTHS, DOOR_CLEAR_M, DOOR_WIDTH, MAX_BARRIERS, MAX_CLOSED, MAX_DOORS, Plan, PlanDoor,
                                    _overlap, check, door_zone, wall_length)

MAX_TRIED = 4           # candidates simulated
MAX_SHOWN = 3           # suggestions shown
WALL_STEP = 0.25        # door positions tried along a wall (m)
CORNER_M = 0.4          # a new or moved door keeps this far from a corner
NEAR_M = 2.5            # a booth's crowd within this of a door is in the way
WIDE_DOORS = (1.6, 2.2)
SHIFT_MAX = 0.6         # an aisle move shifts a booth at most this far
QUEUE_AISLE_M = 1.2     # a cordon goes only where the aisle beyond it stays this wide
BEAT = 0.97             # a suggestion scores at least 3 % better than the layout as it is
EPS = 1e-6
# trial metrics in the score: weight and a floor (added to both sides, so a zero never divides)
WEIGHTS = {"short": (0.2, 1.0), "door_jam_s": (0.2, 10.0), "bottleneck_s": (0.15, 10.0), "stuck": (0.15, 5.0),
           "door_queue_avg": (0.15, 0.5), "above2_s": (0.15, 10.0)}
METRIC_KEYS = ("bottleneck_s", "bottlenecks", "door_jam_s", "door_queue_avg", "door_queue_max", "stuck", "near_stuck",
               "crowded_s", "above2_s", "max_density")
DOOR_GROUP = ("exit", "door_move", "door_widen")
BOOTH_GROUP = ("booth_away", "booth_apart", "aisle", "queue_line", "close")


# ------------------------------------------------------------------ geometry

def r3(v: float) -> float:
    return round(v + 0.0, 3)


def door_mid(d: PlanDoor, w: float, h: float) -> tuple[float, float]:
    m = (d.a + d.b) / 2
    return {"top": (m, 0.0), "bottom": (m, h), "left": (0.0, m), "right": (w, m)}[d.wall]


def rect_dist(r, p) -> float:
    dx = max(r[0] - p[0], 0.0, p[0] - r[2])
    dy = max(r[1] - p[1], 0.0, p[1] - r[3])
    return math.hypot(dx, dy)


def rect_gap(a, b) -> float:
    dx = max(a[0] - b[2], 0.0, b[0] - a[2])
    dy = max(a[1] - b[3], 0.0, b[1] - a[3])
    return math.hypot(dx, dy)


def center(r) -> tuple[float, float]:
    return ((r[0] + r[2]) / 2, (r[1] + r[3]) / 2)


def near(dist: float, reach: float = NEAR_M) -> float:
    return max(0.0, 1.0 - dist / reach)


def shift(r, dx: float, dy: float):
    return (r3(r[0] + dx), r3(r[1] + dy), r3(r[2] + dx), r3(r[3] + dy))


def size(r) -> tuple[float, float]:
    return tuple(sorted((round(r[2] - r[0], 3), round(r[3] - r[1], 3))))


def door_text(d: PlanDoor) -> str:
    return f"the {d.wall} wall at {d.a:.1f}–{d.b:.1f} m"


# ------------------------------------------------------------------ what the analysis found

class Context:
    """The findings of an analysis, read against a plan: booth load (share of the standing time), the jammed door,
    the blocking pair, the worst aisle bottleneck, the stuck spots."""

    def __init__(self, plan: Plan, analysis: dict, base_warnings: int | None = None):
        self.plan = plan
        an = analysis or {}
        self.load = self._load(plan, an.get("dwell") or {})
        doors = an.get("doors") or []
        self.jam_door: int | None = None
        if len(doors) == len(plan.doors):
            worst = max(doors, key=lambda d: d.get("jam_s", 0.0), default=None)
            if worst is not None and worst.get("jam_s", 0.0) > 0:
                self.jam_door = int(worst["door"])
        ids = {b.id for b in plan.booths}
        self.pair = next(((p["a"], p["b"], p.get("share", 0.0)) for p in an.get("blocking") or []
                          if p.get("a") in ids and p.get("b") in ids), None)
        self.aisle = next((b for b in an.get("bottlenecks") or [] if b.get("kind", "aisle") == "aisle"), None)
        self.stuck = [s for s in (an.get("stuck") or {}).get("spots") or [] if s.get("stuck", 0) > 0]
        self.base_warnings = len(check(plan)["warnings"]) if base_warnings is None else base_warnings

    @staticmethod
    def _load(plan: Plan, dwell: dict) -> dict[str, float]:
        grid, c = dwell.get("grid") or [], float(dwell.get("cell") or 0.5)
        load = {b.id: 0.0 for b in plan.booths}
        for iy, row in enumerate(grid):
            for ix, v in enumerate(row):
                if v <= 0:
                    continue
                x, y = (ix + 0.5) * c, (iy + 0.5) * c
                for b in plan.booths:
                    a = b.area
                    if a[0] - c / 2 <= x <= a[2] + c / 2 and a[1] - c / 2 <= y <= a[3] + c / 2:
                        load[b.id] += v
                        break
        tot = sum(load.values())
        return {k: v / tot for k, v in load.items()} if tot > 0 else load

    def ok(self, plan: Plan) -> bool:
        res = check(plan)
        return not res["errors"] and len(res["warnings"]) <= self.base_warnings

    def entrances(self, plan: Plan) -> list[tuple[float, float]]:
        return [door_mid(d, plan.width, plan.depth) for d in plan.doors if d.role != "exit"]

    def exits(self, plan: Plan) -> list[tuple[float, float]]:
        return [door_mid(d, plan.width, plan.depth) for d in plan.doors if d.role != "entrance"]

    def exposure(self, plan: Plan, pt, reach: float = NEAR_M) -> float:
        """How much booth crowd stands beside the point (load-weighted)."""
        return sum(self.load.get(b.id, 0.0) * near(rect_dist(b.area, pt), reach) for b in plan.booths)

    def busiest_at(self, plan: Plan, pt) -> str | None:
        best = max(plan.booths, key=lambda b: self.load.get(b.id, 0.0) * near(rect_dist(b.area, pt)), default=None)
        if best is None or self.load.get(best.id, 0.0) * near(rect_dist(best.area, pt)) <= 0:
            return None
        return best.name

    def target_door(self, plan: Plan) -> int:
        if self.jam_door is not None and self.jam_door < len(plan.doors):
            return self.jam_door
        ents = [i for i, d in enumerate(plan.doors) if d.role != "exit"]
        return ents[0] if ents else 0


def static_score(plan: Plan, ctx: Context) -> float:
    """Lower is better: booth crowd beside the ways in (and out), counterflow at a both-ways door, door widths, narrow
    aisles, the blocking pair standing close."""
    ent, ext = ctx.entrances(plan), ctx.exits(plan)
    s = 0.0
    for b in plan.booths:
        ld = ctx.load.get(b.id, 0.0)
        if ent:
            s += 2.0 * ld * near(min(rect_dist(b.area, p) for p in ent), 3.0)
        if ext:
            s += 1.0 * ld * near(min(rect_dist(b.area, p) for p in ext), 2.0)
    if plan.stage is not None:
        s += 0.5 * sum(ctx.load.get(b.id, 0.0) * near(rect_gap(b.area, plan.stage), 1.5) for b in plan.booths)
    if any(d.role == "both" for d in plan.doors):
        s += 0.6
    elif ent and ext:
        s -= 0.3 * min(1.0, min(math.dist(p, q) for p in ent for q in ext) / 6.0)
    w_in = sum(d.b - d.a for d in plan.doors if d.role != "exit")
    w_out = sum(d.b - d.a for d in plan.doors if d.role != "entrance")
    s -= 0.25 * min(1.0, max(0.0, w_in - 1.0)) + 0.15 * min(1.0, max(0.0, w_out - 1.0))
    s += 0.3 * len(check(plan)["narrow"])
    if ctx.pair is not None:
        a = next(b for b in plan.booths if b.id == ctx.pair[0])
        b = next(b for b in plan.booths if b.id == ctx.pair[1])
        s += 0.5 * near(rect_gap(a.area, b.area), 3.0)
    return round(s, 4)


# ------------------------------------------------------------------ generators: plan -> [(plan, moves, label)]

def _with_door(plan: Plan, i: int, d: PlanDoor) -> Plan:
    doors = list(plan.doors)
    doors[i] = d
    return replace(plan, doors=tuple(doors))


def _door_spots(plan: Plan, width: float, skip: int | None = None):
    """Every door position of `width` on every wall, WALL_STEP apart (skip: a door index to leave out of the way)."""
    for wall in ("top", "bottom", "left", "right"):
        length = wall_length(wall, plan.width, plan.depth)
        a = CORNER_M
        while a + width <= length - CORNER_M + EPS:
            yield wall, r3(a), r3(a + width)
            a += WALL_STEP


def _distinct_walls(scored, most: int = 2):
    out, walls = [], set()
    for item in scored:
        if item[1][0] in walls:
            continue
        walls.add(item[1][0])
        out.append(item)
        if len(out) == most:
            break
    return out


def gen_exit(plan: Plan, ctx: Context):
    """One-way flow: the jammed both-ways door becomes the entrance and an exit is added far from it; a jammed entrance
    or exit gets a second door of its kind."""
    if len(plan.doors) >= MAX_DOORS:
        return []
    j = ctx.target_door(plan)
    d = plan.doors[j]
    if ctx.jam_door is None and any(x.role == "exit" for x in plan.doors) and any(x.role == "entrance" for x in plan.doors):
        return []
    role = {"both": "exit", "entrance": "entrance", "exit": "exit"}[d.role]
    first = _with_door(plan, j, replace(d, role="entrance")) if d.role == "both" else plan
    w = max(DOOR_WIDTH[0], round(d.b - d.a, 3))
    src = door_mid(d, plan.width, plan.depth)
    diag = math.hypot(plan.width, plan.depth)
    scored = []
    for wall, a, b in _door_spots(plan, w):
        nd = PlanDoor(wall, a, b, role)
        p = replace(first, doors=first.doors + (nd,))
        mid = door_mid(nd, plan.width, plan.depth)
        far = math.dist(mid, src) / diag
        if far < 0.25:
            continue
        cost = -min(far, 0.6) + 0.8 * ctx.exposure(plan, mid) + 0.3 * (plan.stage is not None and near(rect_dist(plan.stage, mid), 1.5))
        scored.append((cost, (wall, a, b), p, nd))
    scored.sort(key=lambda t: t[0])
    out = []
    for _, _, p, nd in _distinct_walls([t for t in scored if ctx.ok(t[2])]):
        if role == "exit" and d.role == "both":
            moves = [f"Make {'the door' if len(plan.doors) == 1 else f'door {j + 1}'} ({door_text(d)}) the entrance only, "
                     f"and add an exit on {door_text(nd)}: people coming in and going out no longer meet in one doorway."]
            label = "Separate exit"
        elif role == "exit":
            moves = [f"Add a second exit on {door_text(nd)}: the jammed exit ({door_text(d)}) gets help."]
            label = "Second exit"
        else:
            moves = [f"Add a second entrance on {door_text(nd)}: arrivals split between two doors instead of queuing "
                     f"at {door_text(d)}."]
            label = "Second entrance"
        out.append((p, moves, label))
    return out


def gen_door_move(plan: Plan, ctx: Context):
    """Move the jammed door (or the busiest entrance) to the wall spot with the least booth crowd beside it."""
    j = ctx.target_door(plan)
    d = plan.doors[j]
    w = d.b - d.a
    old = door_mid(d, plan.width, plan.depth)
    others = [door_mid(x, plan.width, plan.depth) for i, x in enumerate(plan.doors) if i != j]
    here = ctx.exposure(plan, old)
    scored = []
    for wall, a, b in _door_spots(plan, w):
        nd = PlanDoor(wall, a, b, d.role)
        mid = door_mid(nd, plan.width, plan.depth)
        if math.dist(mid, old) < 1.5:
            continue
        cost = ctx.exposure(plan, mid) + 0.4 * (plan.stage is not None and near(rect_dist(plan.stage, mid), 1.5))
        if others and d.role != "both":       # an entrance stays away from the exits (and the other way round)
            cost -= 0.2 * min(1.0, min(math.dist(mid, o) for o in others) / 6.0)
        if cost >= here - 0.02:
            continue
        scored.append((cost, (wall, a, b), _with_door(plan, j, nd), nd))
    scored.sort(key=lambda t: t[0])
    out = []
    crowd = ctx.busiest_at(plan, old)
    for _, _, p, nd in _distinct_walls([t for t in scored if ctx.ok(t[2])]):
        why = f", away from {crowd}'s crowd" if crowd else ""
        name = "the door" if len(plan.doors) == 1 else f"door {j + 1}"
        out.append((p, [f"Move {name} from {door_text(d)} to {door_text(nd)}{why}."], "Door moved"))
    return out


def gen_door_widen(plan: Plan, ctx: Context):
    """Widen the jammed door (or the busiest entrance)."""
    j = ctx.target_door(plan)
    d = plan.doors[j]
    length = wall_length(d.wall, plan.width, plan.depth)
    out = []
    for w in WIDE_DOORS:
        if w <= d.b - d.a + 0.1 or w > DOOR_WIDTH[1]:
            continue
        c = (d.a + d.b) / 2
        for a in (c - w / 2, d.a, d.b - w):
            a = min(max(0.0, a), length - w)
            nd = replace(d, a=r3(a), b=r3(a + w))
            p = _with_door(plan, j, nd)
            if ctx.ok(p):
                name = "the door" if len(plan.doors) == 1 else f"door {j + 1}"
                out.append((p, [f"Widen {name} on the {d.wall} wall from {d.b - d.a:.1f} m to {w:.1f} m "
                                f"({nd.a:.1f}–{nd.b:.1f} m): two people pass side by side."], "Wider door"))
                break
    return out


def _swap(plan: Plan, a: str, b: str) -> Plan:
    ba = next(x for x in plan.booths if x.id == a)
    bb = next(x for x in plan.booths if x.id == b)
    booths = tuple(replace(x, table=bb.table, area=bb.area) if x.id == a else
                   replace(x, table=ba.table, area=ba.area) if x.id == b else x for x in plan.booths)
    return replace(plan, booths=booths)


def _same_size(x, y) -> bool:
    return size(x.table) == size(y.table) and size(x.area) == size(y.area)


def _entry_cost(plan: Plan, ctx: Context) -> float:
    ent = ctx.entrances(plan)
    cost = 0.0
    for b in plan.booths:
        ld = ctx.load.get(b.id, 0.0)
        if ent:
            cost += ld * near(min(rect_dist(b.area, p) for p in ent), 3.0)
        if plan.stage is not None:
            cost += 0.5 * ld * near(rect_gap(b.area, plan.stage), 1.5)
    ext = [door_mid(d, plan.width, plan.depth) for d in plan.doors if d.role == "exit"]
    if ext:                                  # an exit-only door: the way out should stay clear too
        cost += 0.5 * sum(ctx.load.get(b.id, 0.0) * near(min(rect_dist(b.area, p) for p in ext), 2.0)
                          for b in plan.booths)
    return cost


def gen_booth_away(plan: Plan, ctx: Context):
    """Swap the busiest booth beside the way in (or the stage) with a quieter booth of the same size."""
    ent = ctx.entrances(plan)
    if not ent:
        return []

    def priority(b):
        d = min(rect_dist(b.area, p) for p in ent)
        st = near(rect_gap(b.area, plan.stage), 1.5) * 0.5 if plan.stage is not None else 0.0
        return (ctx.load.get(b.id, 0.0) + 0.01) * (near(d, 3.0) + st)

    here = _entry_cost(plan, ctx)
    for target in sorted(plan.booths, key=priority, reverse=True)[:3]:    # the busiest one that can move
        if priority(target) <= 0:
            break
        scored = []
        for other in plan.booths:
            if other.id == target.id or not _same_size(target, other):
                continue
            p = _swap(plan, target.id, other.id)
            cost = _entry_cost(p, ctx)
            if cost < here - 1e-3 and ctx.ok(p):
                scored.append((cost, other, p))
        if not scored:
            continue
        scored.sort(key=lambda t: t[0])
        out = []
        for _, other, p in scored[:2]:
            where = "the door" if len(plan.doors) == 1 else "the entrance"
            out.append((p, [f"Swap {target.name} with {other.name}: {target.name}, busy beside {where}, moves to "
                            f"{other.name}'s place and the quieter {other.name} takes its spot."],
                        f"{target.name} moved away"))
        return out
    return []


def gen_booth_apart(plan: Plan, ctx: Context):
    """The two booths whose crowds blocked each other: swap one with a same-size booth further away."""
    if ctx.pair is None:
        return []
    a_id, b_id, _ = ctx.pair
    byid = {b.id: b for b in plan.booths}
    gap0 = rect_gap(byid[a_id].area, byid[b_id].area)
    here = _entry_cost(plan, ctx)
    scored = []
    for mover, stay in ((b_id, a_id), (a_id, b_id)):
        for other in plan.booths:
            if other.id in (a_id, b_id) or not _same_size(byid[mover], other):
                continue
            p = _swap(plan, mover, other.id)
            nb = {b.id: b for b in p.booths}
            gap = rect_gap(nb[a_id].area, nb[b_id].area)
            if gap < gap0 + 1.0:
                continue
            cost = -min(gap, 4.0) + 2.0 * max(0.0, _entry_cost(p, ctx) - here)
            if ctx.ok(p):
                scored.append((cost, mover, stay, other, p, gap))
    scored.sort(key=lambda t: t[0])
    out = []
    for _, mover, stay, other, p, gap in scored[:2]:
        m, s, o = byid[mover].name, byid[stay].name, other.name
        out.append((p, [f"Move {s} and {m} apart: swap {m} with {o}, so their crowds stand {gap:.1f} m apart "
                        f"instead of {gap0:.1f} m."], f"{m} and {s} apart"))
    return out


def _footprint(b):
    t, a = b.table, b.area
    return (min(t[0], a[0]), min(t[1], a[1]), max(t[2], a[2]), max(t[3], a[3]))


def _free_run(plan: Plan, fp, axis: int, sign: int, skip: str) -> float:
    """Free distance from footprint fp in direction (axis, sign) to the nearest wall, table, visitor area or solid
    across its span."""
    lo, hi = (fp[1], fp[3]) if axis == 0 else (fp[0], fp[2])
    edge = fp[2] if (axis == 0 and sign > 0) else fp[0] if axis == 0 else fp[3] if sign > 0 else fp[1]
    wall = (plan.width if sign > 0 else 0.0) if axis == 0 else (plan.depth if sign > 0 else 0.0)
    best = abs(wall - edge)
    rects = [r for b in plan.booths if b.id != skip for r in (b.table, b.area)]
    rects += ([plan.stage] if plan.stage is not None else []) + list(plan.closed) + list(plan.obstacles)
    for r in rects:
        c0, c1 = (r[1], r[3]) if axis == 0 else (r[0], r[2])
        if c1 <= lo + EPS or c0 >= hi - EPS:
            continue
        face = (r[0] if sign > 0 else r[2]) if axis == 0 else (r[1] if sign > 0 else r[3])
        d = (face - edge) * sign
        if d >= -EPS:
            best = min(best, max(0.0, d))
    return best


def gen_aisle(plan: Plan, ctx: Context):
    """The worst aisle bottleneck: shift a booth beside it away, so the aisles on its two sides are even."""
    bn = ctx.aisle
    if bn is None:
        return []
    names = {b.name: b for b in plan.booths}
    at = tuple(bn["at"])
    out = []
    for side in bn.get("sides") or []:
        b = names.get(side)
        if b is None:
            continue
        fp = _footprint(b)
        cx, cy = center(fp)
        dx, dy = cx - at[0], cy - at[1]
        axis = 0 if abs(dx) >= abs(dy) else 1
        sign = 1 if (dx if axis == 0 else dy) >= 0 else -1
        far = _free_run(plan, fp, axis, sign, b.id)
        nearer = _free_run(plan, fp, axis, -sign, b.id)
        s = min(SHIFT_MAX, math.floor(max(0.0, (far - nearer) / 2) * 10 + 1e-6) / 10)
        while s >= 0.1 - EPS:
            mx, my = (sign * s, 0.0) if axis == 0 else (0.0, sign * s)
            p = replace(plan, booths=tuple(replace(x, table=shift(x.table, mx, my), area=shift(x.area, mx, my))
                                           if x.id == b.id else x for x in plan.booths))
            if ctx.ok(p):
                way = {(0, 1): "right", (0, -1): "left", (1, 1): "towards the back", (1, -1): "towards the front"}
                out.append((p, [f"Widen the {bn.get('near', 'busy aisle')}: move {b.name} {s:.1f} m "
                                f"{way[(axis, sign)]}."], f"{b.name} shifted"))
                break
            s = round(s - 0.1, 1)
    return out


def gen_queue_line(plan: Plan, ctx: Context):
    """A cordon along the side of the busiest booth's visitor area that faces the way in."""
    if len(plan.barriers) >= MAX_BARRIERS:
        return []
    ent = ctx.entrances(plan)
    if not ent:
        return []
    order = sorted(plan.booths, key=lambda b: (ctx.load.get(b.id, 0.0) + 0.01)
                   * near(min(rect_dist(b.area, p) for p in ent), 4.0), reverse=True)
    words = {"front": "front", "back": "back", "left": "left side", "right": "right side"}
    for target in order[:3]:
        a, t = target.area, target.table
        sides = {"front": ((a[0], a[1] - 0.1), (a[2], a[1] - 0.1)), "back": ((a[0], a[3] + 0.1), (a[2], a[3] + 0.1)),
                 "left": ((a[0] - 0.1, a[1]), (a[0] - 0.1, a[3])), "right": ((a[2] + 0.1, a[1]), (a[2] + 0.1, a[3]))}
        touch = {"front": abs(t[3] - a[1]) < 0.05, "back": abs(t[1] - a[3]) < 0.05,
                 "left": abs(t[2] - a[0]) < 0.05, "right": abs(t[0] - a[2]) < 0.05}
        outward = {"front": (1, -1), "back": (1, 1), "left": (0, -1), "right": (0, 1)}
        scored = []
        for k, (p0, p1) in sides.items():
            if touch[k] or _free_run(plan, a, *outward[k], target.id) < QUEUE_AISLE_M:
                continue                     # a cordon in a narrow aisle would only narrow it more
            mid = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)
            scored.append((min(math.dist(mid, e) for e in ent), k, (p0, p1)))
        scored.sort()
        for _, k, (p0, p1) in scored[:2]:
            pts = ((r3(p0[0]), r3(p0[1])), (r3(p1[0]), r3(p1[1])))
            p = replace(plan, barriers=plan.barriers + (pts,))
            if ctx.ok(p):
                return [(p, [f"Put a cordon along the {words[k]} of {target.name}'s visitor area: its queue stays "
                             f"out of the way in."], f"Cordon at {target.name}")]
    return []


def _dead_end_sides(plan: Plan, r) -> int:
    """How many sides of r are closed by a wall or a solid (90 % of the side, probed 0.05 m outside)."""
    solids = [b.table for b in plan.booths] + ([plan.stage] if plan.stage is not None else [])
    solids += list(plan.closed) + list(plan.obstacles)

    def blocked(x, y):
        if not (0 < x < plan.width and 0 < y < plan.depth):
            return True
        return any(s[0] < x < s[2] and s[1] < y < s[3] for s in solids)

    n = 0
    p = 0.05
    for side in range(4):
        pts = []
        k = 0.05
        if side < 2:
            y = r[1] - p if side == 0 else r[3] + p
            while r[0] + k < r[2]:
                pts.append((r[0] + k, y)); k += 0.1
        else:
            x = r[0] - p if side == 2 else r[2] + p
            while r[1] + k < r[3]:
                pts.append((x, r[1] + k)); k += 0.1
        if pts and sum(blocked(*q) for q in pts) >= 0.9 * len(pts):
            n += 1
    return n


def gen_close(plan: Plan, ctx: Context):
    """Close off a dead-end pocket (open on one side only) near where people got stuck."""
    if not ctx.stuck or len(plan.closed) >= MAX_CLOSED:
        return []
    rects = [b.table for b in plan.booths] + [b.area for b in plan.booths]
    rects += ([plan.stage] if plan.stage is not None else []) + list(plan.closed) + list(plan.obstacles)
    zones = [door_zone(d, plan.width, plan.depth, DOOR_CLEAR_M + 0.1) for d in plan.doors]
    xs = sorted({0.0, plan.width} | {r3(v) for r in rects for v in (r[0], r[2]) if 0 < v < plan.width})
    ys = sorted({0.0, plan.depth} | {r3(v) for r in rects for v in (r[1], r[3]) if 0 < v < plan.depth})
    scored = []
    for i, x0 in enumerate(xs):
        for x1 in xs[i + 1:]:
            if x1 - x0 > 2.5:
                break
            if x1 - x0 < 0.3:
                continue
            for k, y0 in enumerate(ys):
                for y1 in ys[k + 1:]:
                    if y1 - y0 > 2.5:
                        break
                    if y1 - y0 < 0.3:
                        continue
                    r = (x0, y0, x1, y1)
                    if not (x0 == 0 or y0 == 0 or x1 == plan.width or y1 == plan.depth):
                        continue
                    if any(_overlap(r, o) for o in rects) or any(_overlap(r, z) for z in zones):
                        continue
                    hits = sum(s["stuck"] for s in ctx.stuck if rect_dist(r, s["at"]) <= 0.6)
                    if hits <= 0 or _dead_end_sides(plan, r) < 3:
                        continue
                    scored.append((-hits, -(x1 - x0) * (y1 - y0), r))
    scored.sort()
    for _, _, r in scored[:5]:
        p = replace(plan, closed=plan.closed + (r,))
        if ctx.ok(p):
            return [(p, [f"Close off the dead end at {r[0]:.1f}–{r[2]:.1f} m × {r[1]:.1f}–{r[3]:.1f} m: people "
                         f"walked in there and got stuck."], "Dead end closed")]
    return []


GENERATORS = {"exit": gen_exit, "door_move": gen_door_move, "door_widen": gen_door_widen,
              "booth_away": gen_booth_away, "booth_apart": gen_booth_apart, "aisle": gen_aisle,
              "queue_line": gen_queue_line, "close": gen_close}


# ------------------------------------------------------------------ candidates

@dataclass
class Candidate:
    kinds: tuple[str, ...]
    title: str
    moves: list[str]
    plan: Plan
    payload: dict
    marks: dict
    static: float
    key: str = ""
    extra: dict = field(default_factory=dict)

    def to_json(self) -> dict:
        return {"key": self.key, "kinds": list(self.kinds), "title": self.title, "moves": list(self.moves),
                "layout": self.payload, "marks": self.marks}


def payload_of(plan: Plan, base: str) -> dict:
    """The plan as Edit layout sends it (layouts API)."""
    return {"base": base, "doors": [d.to_json() for d in plan.doors],
            "stage": list(plan.stage) if plan.stage is not None else None,
            "booths": [{"id": b.id, "name": b.name, "table": list(b.table), "area": list(b.area)} for b in plan.booths],
            "barriers": [{"points": [list(q) for q in pts]} for pts in plan.barriers],
            "closed": [list(r) for r in plan.closed], "obstacles": [list(r) for r in plan.obstacles]}


def marks_of(old: Plan, new: Plan) -> dict:
    """What a suggestion changes, for the mini map: booths moved (from -> to, table centres), doors added, moved or
    with a new role, and new barriers, closed areas and obstacles (indices in the new plan)."""
    w, h = new.width, new.depth
    moved = []
    before = {b.id: b for b in old.booths}
    for b in new.booths:
        o = before.get(b.id)
        if o is not None and o.table != b.table:
            moved.append({"id": b.id, "name": b.name, "from": [round(v, 2) for v in center(o.table)],
                          "to": [round(v, 2) for v in center(b.table)]})
    geo = lambda d: (d.wall, d.a, d.b)  # noqa: E731
    left = [i for i, d in enumerate(old.doors) if geo(d) not in {geo(x) for x in new.doors}]
    new_doors, moved_doors, role_changed = [], [], []
    for i, d in enumerate(new.doors):
        same = next((o for o in old.doors if geo(o) == geo(d)), None)
        if same is not None:
            if same.role != d.role:
                role_changed.append(i)
        elif left:                                   # a door whose place or width changed
            o = old.doors[left.pop(0)]
            moved_doors.append({"door": i, "from": [round(v, 2) for v in door_mid(o, w, h)],
                                "to": [round(v, 2) for v in door_mid(d, w, h)]})
        else:
            new_doors.append(i)
    return {"moved": moved, "new_doors": new_doors, "moved_doors": moved_doors, "role_changed": role_changed,
            "new_barriers": [i for i, b in enumerate(new.barriers) if b not in old.barriers],
            "new_closed": [i for i, r in enumerate(new.closed) if r not in old.closed],
            "new_obstacles": [i for i, r in enumerate(new.obstacles) if r not in old.obstacles]}


def candidates(plan: Plan, analysis: dict, base: str, most: int = MAX_TRIED) -> list[Candidate]:
    """Up to `most` candidate layouts for `plan`, diverse, each valid, best first by the static score."""
    ctx = Context(plan, analysis)
    singles: dict[str, list] = {}
    for kind, gen in GENERATORS.items():
        if plan.fixed_doors and kind in DOOR_GROUP:
            singles[kind] = []                  # a polygon venue keeps its own gates (saving puts them back)
            continue
        singles[kind] = [(kind,) + t for t in gen(plan, ctx)]
    pool: list[tuple[tuple[str, ...], Plan, list[str], str]] = []
    for kind, items in singles.items():
        for _, p, moves, label in items:
            pool.append(((kind,), p, moves, label))
    # local search: each door move with each booth move, applied on top of it
    for dk in DOOR_GROUP:
        for _, dp, dmoves, dlabel in singles[dk][:1]:
            sub = Context(dp, analysis, base_warnings=ctx.base_warnings)
            if dk == "exit":                    # the new entrance can move or widen too
                sub.jam_door = next((i for i, d in enumerate(dp.doors) if d.role == "entrance"), None)
            for bk in BOOTH_GROUP + (("door_move", "door_widen") if dk == "exit" else ()):
                for p, moves, label in GENERATORS[bk](dp, sub)[:1]:
                    if ctx.ok(p):
                        pool.append(((dk, bk), p, dmoves + moves, f"{dlabel} + {label}"))
    seen, scored = set(), []
    for kinds, p, moves, label in pool:
        canon = Plan.from_payload(payload_of(p, base), plan.width, plan.depth,
                                  max(MAX_BOOTHS, len(plan.booths) + 8), max(MAX_DOORS, len(plan.doors)))
        if plan.fixed_doors:                    # a polygon venue: keep its outline and gates, as Edit layout does
            canon = replace(canon, outside=plan.outside, fixed_doors=True)
        if canon == plan or canon in seen:
            continue
        seen.add(canon)
        scored.append(Candidate(kinds, label, moves, canon, payload_of(canon, base), marks_of(plan, canon),
                                static_score(canon, ctx)))
    scored.sort(key=lambda c: c.static)
    picks: list[Candidate] = []

    def take(pred):
        c = next((c for c in scored if pred(c) and c not in picks), None)
        if c is not None and len(picks) < most:
            picks.append(c)

    take(lambda c: len(c.kinds) > 1)                                       # the best combination
    take(lambda c: len(c.kinds) == 1 and c.kinds[0] in DOOR_GROUP)         # the best door move
    take(lambda c: len(c.kinds) == 1 and c.kinds[0] in ("booth_away", "booth_apart"))   # the best booth move
    take(lambda c: len(c.kinds) == 1 and c.kinds[0] not in {k for x in picks for k in x.kinds})
    for c in scored:
        if len(picks) >= most:
            break
        if c not in picks:
            picks.append(c)
    for i, c in enumerate(picks):
        c.key = f"c{i + 1}"
    return picks


# ------------------------------------------------------------------ scoring of the trials

def mean_runs(runs: list[dict]) -> dict:
    """The mean of a layout's trial runs (one per seed): held, short (below the target), metrics, wall time."""
    n = len(runs)
    out = {"held": round(sum(r["held"]["mean"] for r in runs) / n, 1),
           "short": round(sum(r["short_mean"] for r in runs) / n, 1),
           "target": runs[0]["held"].get("target") if isinstance(runs[0].get("held"), dict) else None,
           "metrics": {}, "wall_s": round(sum(r.get("wall_s", 0.0) for r in runs), 1), "seeds": n}
    for k in METRIC_KEYS:
        vals = [r["metrics"][k] for r in runs if r["metrics"].get(k) is not None]
        out["metrics"][k] = round(sum(vals) / len(vals), 2) if vals else None
    return out


def _metric(r: dict, k: str) -> float:
    v = r.get("short") if k == "short" else r["metrics"].get(k)
    return max(0.0, float(v or 0.0))


def score(result: dict, baseline: dict) -> float:
    """Weighted ratio of a layout's trial metrics to the baseline's (1.0: as good as the layout now; lower: better)."""
    return round(sum(w * (_metric(result, k) + f) / (_metric(baseline, k) + f) for k, (w, f) in WEIGHTS.items())
                 / sum(w for w, _ in WEIGHTS.values()), 4)


def rank(results: list[dict], baseline: dict, most: int = MAX_SHOWN) -> list[dict]:
    """[{key, result}] -> the best `most` that beat the baseline (score < BEAT), best first, each with its score."""
    out = [dict(r, score=score(r["result"], baseline)) for r in results]
    out = [r for r in out if r["score"] < BEAT]
    out.sort(key=lambda r: r["score"])
    return out[:most]
