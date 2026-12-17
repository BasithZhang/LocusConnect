"""Layout planner for the Live demo ("Edit layout", lively-crowd design §4): checks and named layouts.

A layout is a folder venues/<name>/ with room.json and booths.json, the same schema demo_venue.load_venue reads.
The planner edits only geometry: the door (along the door wall y = 0), the stage, and each booth's table, visitor area
and name. Room size, anchors, presence rules and booth content (team, highlights, Startup Alley schedule) come from
the layout it started from (`base`); a booth new to that layout gets plain defaults.

`check(plan)` is the single source of truth, used both live (while dragging) and on save:
  errors   - refused: a rectangle outside the room or too small, two booths (table or visitor area) or a booth and
             the stage overlapping, a door off the wall, or a table/stage within DOOR_CLEAR_M of the door;
  warnings - an aisle narrower than AISLE_MIN_M between tables, the stage and walls (a red band each, `narrow`; a gap
             narrower than a body, or closed at one end like a pocket behind a table, is no walkway), and
             a booth whose visitor area cannot be reached from the door (`unreachable`, BFS over a 0.1 m grid).
"""
from __future__ import annotations

import json
import math
import os
import re
from collections import deque
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path

from backend.demo_venue import VENUES_DIR, room_stage

NAME_RE = re.compile(r"^[a-z0-9_-]{1,40}$")
BOOTH_ID_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
READ_ONLY = frozenset({"classroom_9x7"})
DEFAULT_LAYOUT = "classroom_9x7"
MAX_BOOTHS = 16
MAX_LAYOUTS = 40
MAX_NAME = 60
AISLE_MIN_M = 0.9          # an aisle narrower than this is warned
BODY_M = 0.45              # a gap narrower than a body is closed (nobody walks there), not an aisle
DOOR_CLEAR_M = 1.0         # nothing solid this close in front of the door
DOOR_WIDTH = (0.8, 3.0)
TABLE_MIN, AREA_MIN = 0.3, 0.4
GRID_M = 0.1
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
class Plan:
    width: float
    depth: float
    door: tuple[float, float]
    stage: tuple[float, float, float, float] | None
    booths: tuple[PlanBooth, ...]

    @staticmethod
    def from_payload(p: dict, width: float, depth: float) -> "Plan":
        """Shape-check a browser payload ({door, stage, booths: [{id, name, table, area}]}; the old key "desk" is read as "stage"); ValueError if malformed."""
        if not isinstance(p, dict):
            raise ValueError("layout must be an object")
        door = p.get("door")
        if not isinstance(door, (list, tuple)) or len(door) != 2:
            raise ValueError("door must be [x0, x1]")
        raw_stage = p["stage"] if p.get("stage") is not None else p.get("desk")      # "desk": layouts from before the rename
        stage = None if raw_stage is None else _rect(raw_stage, "stage")
        raw = p.get("booths")
        if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_BOOTHS:
            raise ValueError(f"a layout has 1 to {MAX_BOOTHS} booths")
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
        return Plan(float(width), float(depth), (_num(door[0], "door"), _num(door[1], "door")), stage, tuple(booths))


def plan_of(venue) -> Plan:
    """The running layout (a DemoVenue) as a Plan, so its aisles can be checked like an edited one (Stop & analyse)."""
    rect = lambda r: (r.x0, r.y0, r.x1, r.y1)  # noqa: E731
    tables = {rect(b.table) for b in venue.booths}
    stage = next((rect(o) for o in venue.obstacles if rect(o) not in tables), None)
    return Plan(float(venue.width), float(venue.depth), (float(venue.door[0]), float(venue.door[1])), stage,
                tuple(PlanBooth(b.id, b.name, rect(b.table), rect(b.area)) for b in venue.booths))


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


def _label(plan: Plan, i: int) -> str:
    return "the stage" if i < 0 else plan.booths[i].name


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
    if plan.stage is not None:
        r = plan.stage
        if r[2] - r[0] < TABLE_MIN - EPS or r[3] - r[1] < TABLE_MIN - EPS or not _inside_room(r, w, d):
            errors.append("The stage must stay inside the room and be at least 0.3 m on each side.")
    d0, d1 = plan.door
    if not (0 <= d0 < d1 <= w) or not DOOR_WIDTH[0] - EPS <= d1 - d0 <= DOOR_WIDTH[1] + EPS:
        errors.append(f"The door must lie on the door wall (0 to {w:g} m) and be {DOOR_WIDTH[0]:g} to "
                      f"{DOOR_WIDTH[1]:g} m wide.")

    # solid things: (index or -1 for the stage, rect); index None for walls
    solids = [(i, b.table) for i, b in enumerate(plan.booths)]
    if plan.stage is not None:
        solids.append((-1, plan.stage))
    # overlaps: tables and the stage with each other and with every other booth's visitor area; areas with each other
    things = solids + [(i, b.area) for i, b in enumerate(plan.booths)]
    said = set()
    for x in range(len(things)):
        for y in range(x + 1, len(things)):
            (i, a), (j, b) = things[x], things[y]
            if i == j:
                continue                                    # a booth's own table and area may overlap (the island)
            if _overlap(a, b):
                key = tuple(sorted((i, j)))
                if key not in said:
                    said.add(key)
                    errors.append(f"{_label(plan, i)} and {_label(plan, j)} overlap. Move one of them apart.")
    if not errors:
        door_zone = (d0, 0.0, d1, DOOR_CLEAR_M)
        for i, r in solids:
            if _overlap(r, door_zone):
                errors.append(f"The door is blocked by {_label(plan, i)}: keep {DOOR_CLEAR_M:g} m in front of the "
                              f"door clear.")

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
        unreachable = _unreachable(plan, [r for _, r in solids])
        for bid in unreachable:
            name = next(b.name for b in plan.booths if b.id == bid)
            warnings.append(f"Visitors cannot reach {name} from the door. Open a way of at least {BODY_M:g} m.")
    return {"ok": not errors, "errors": errors, "warnings": warnings, "narrow": narrow, "unreachable": unreachable}


def _unreachable(plan: Plan, solids) -> list[str]:
    """Booths with no grid cell, reachable from the door by a body (half of BODY_M clear of walls and tables), in
    their visitor area."""
    w, d, half = plan.width, plan.depth, BODY_M / 2
    nx, ny = int(round(w / GRID_M)), int(round(d / GRID_M))

    def free(ix, iy):
        x, y = (ix + 0.5) * GRID_M, (iy + 0.5) * GRID_M
        if x < half - EPS or y < half - EPS or x > w - half + EPS or y > d - half + EPS:
            return False
        for r in solids:
            dx = max(r[0] - x, 0.0, x - r[2])
            dy = max(r[1] - y, 0.0, y - r[3])
            if dx * dx + dy * dy < half * half - EPS:
                return False
        return True

    grid = [[free(ix, iy) for iy in range(ny)] for ix in range(nx)]
    d0, d1 = plan.door
    start = [(ix, iy) for ix in range(nx) for iy in range(min(ny, int(DOOR_CLEAR_M / GRID_M)))
             if d0 <= (ix + 0.5) * GRID_M <= d1 and grid[ix][iy]]
    seen = set(start)
    q = deque(start)
    while q:
        ix, iy = q.popleft()
        for jx, jy in ((ix + 1, iy), (ix - 1, iy), (ix, iy + 1), (ix, iy - 1)):
            if 0 <= jx < nx and 0 <= jy < ny and grid[jx][jy] and (jx, jy) not in seen:
                seen.add((jx, jy))
                q.append((jx, jy))
    out = []
    for b in plan.booths:
        a, t = b.area, b.table
        ok = False
        for ix, iy in seen:
            x, y = (ix + 0.5) * GRID_M, (iy + 0.5) * GRID_M
            if a[0] <= x <= a[2] and a[1] <= y <= a[3] and not (t[0] < x < t[2] and t[1] < y < t[3]):
                ok = True
                break
        if not ok:
            out.append(b.id)
    return out


# ------------------------------------------------------------------ named layouts

def new_booth_content(name: str) -> dict:
    return {"name": name, "category": "other", "category_label": "Other",
            "description": "A booth added in the layout planner. Edit booths.json to describe it.",
            "demos": [], "offer": "", "team": "", "highlights": [], "tags": []}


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
                "width": float(room["width"]), "depth": float(room["depth"]), "door": list(room["door"]),
                "stage": list(room_stage(room)) if room_stage(room) else None,
                "anchors": room.get("anchors", []),
                "booths": [{"id": k, "name": b["name"], "table": list(b["table"]), "area": list(b["area"])}
                           for k, b in booths.get("booths", {}).items()]}

    def plan(self, payload: dict) -> tuple[Plan, dict, dict]:
        base = self.valid_name(payload.get("base") if isinstance(payload, dict) else None)
        room, booths = self.raw(base)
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
        room = deepcopy(room)
        room["door"] = list(plan.door)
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
        folder = (self.root / name).resolve()
        if folder.parent != self.root.resolve():
            raise ValueError("Bad layout name.")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "room.json").write_text(json.dumps(room, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        (folder / "booths.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        return res
