"""Loader for the Live demo classroom venue (venues/<name>/room.json + booths.json).

Room coordinates are metres, origin at the top-left corner, x right, y down.

Layout elements besides the booths and the stage (room.json; the user's venue Studio names them the same way):
  "doors":    [{"wall": "top" | "bottom" | "left" | "right", "span": [a, b], "role": "both" | "entrance" | "exit"}]
              (a, b along the wall: x on the top and bottom walls, y on the left and right). The old single
              "door": [x0, x1] reads as one door on the top wall with role "both".
  "barriers": [{"points": [[x, y], ...]}]  a cordon line (polyline) nobody crosses
  "closed":   [[x0, y0, x1, y1], ...]     a cordoned-off area nobody enters
  "obstacles":[[x0, y0, x1, y1], ...]     a pillar, table or equipment
Closed areas and obstacles are solid like the tables and the stage (DemoVenue.obstacles holds them all); barriers are
lines, made walls BARRIER_M thick where the crowd walks.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

from backend.talks import parse_schedule

ROOT = Path(__file__).resolve().parent.parent
VENUES_DIR = ROOT / "venues"


@dataclass(frozen=True)
class Rect:
    x0: float
    y0: float
    x1: float
    y1: float

    def contains(self, x: float, y: float) -> bool:
        return self.x0 <= x <= self.x1 and self.y0 <= y <= self.y1

    def distance_outside(self, x: float, y: float) -> float:
        """Distance from the point to the rectangle; 0 when inside."""
        dx = max(self.x0 - x, 0.0, x - self.x1)
        dy = max(self.y0 - y, 0.0, y - self.y1)
        return math.hypot(dx, dy)


class RectIndex:
    """Which of many rectangles can lie within `reach` of a point: a bucket grid of `cell` m, each rectangle listed in
    every bucket its rectangle grown by `reach` touches. near(x, y) gives keys in the order they were given, a superset
    of those within reach: a key not listed is more than `reach` from the point. With 80 booths, presence and booth
    stats check the few booths near a person instead of all of them, every frame."""

    def __init__(self, items, reach: float = 0.0, cell: float = 4.0):
        self.cell = float(cell)
        self._cells: dict[tuple[int, int], list] = {}
        for key, r in items:
            for cx in range(math.floor((r.x0 - reach) / cell), math.floor((r.x1 + reach) / cell) + 1):
                for cy in range(math.floor((r.y0 - reach) / cell), math.floor((r.y1 + reach) / cell) + 1):
                    self._cells.setdefault((cx, cy), []).append(key)

    def near(self, x: float, y: float):
        return self._cells.get((math.floor(x / self.cell), math.floor(y / self.cell)), ())


ALIGN_LIMIT_M = 100.0
SCALE_RANGE = (0.5, 2.0)


@dataclass(frozen=True)
class Alignment:
    """Maps a UWB kit's own frame onto the room (room.json "alignment", backend/alignment.py)."""
    dx: float = 0.0
    dy: float = 0.0
    rotation_deg: float = 0.0
    flip_y: bool = False
    scale: float = 1.0
    flip_x: bool = False

    def apply(self, x: float, y: float) -> tuple[float, float]:
        """Scale, flip x and/or y, rotate about the origin, then translate."""
        x, y = x * self.scale, y * self.scale
        if self.flip_x:
            x = -x
        if self.flip_y:
            y = -y
        r = math.radians(self.rotation_deg)
        c, s = math.cos(r), math.sin(r)
        return (x * c - y * s + self.dx, x * s + y * c + self.dy)

    @classmethod
    def from_dict(cls, d: dict) -> "Alignment":
        """Checked: numbers finite and in range, flips true/false; "preset" (the tool's note) is ignored."""
        if not isinstance(d, dict):
            raise ValueError("An alignment is an object.")
        unknown = set(d) - {"dx", "dy", "rotation_deg", "flip_x", "flip_y", "scale", "preset"}
        if unknown:
            raise ValueError(f"Unknown alignment field {sorted(unknown)[0]}.")
        out = {}
        for k, lim in (("dx", ALIGN_LIMIT_M), ("dy", ALIGN_LIMIT_M), ("rotation_deg", 360.0)):
            if k in d:
                v = d[k]
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or abs(v) > lim:
                    raise ValueError(f"Alignment {k} must be a number within +-{lim:g}.")
                out[k] = float(v)
        if "scale" in d:
            v = d["scale"]
            if (isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
                    or not SCALE_RANGE[0] <= v <= SCALE_RANGE[1]):
                raise ValueError(f"Alignment scale must be from {SCALE_RANGE[0]:g} to {SCALE_RANGE[1]:g}.")
            out["scale"] = float(v)
        for k in ("flip_x", "flip_y"):
            if k in d:
                if type(d[k]) is not bool:
                    raise ValueError(f"Alignment {k} must be true or false.")
                out[k] = d[k]
        return cls(**out)


@dataclass(frozen=True)
class PresenceRules:
    enter_s: float = 4.0
    leave_s: float = 3.0
    leave_margin_m: float = 0.5


@dataclass(frozen=True)
class Booth:
    id: str
    name: str
    category: str
    category_label: str
    description: str
    demos: list[str]
    offer: str
    table: Rect
    area: Rect  # presence strip; for the island it is the outer rect (exclude table.contains)
    popularity: float = 1.0  # relative draw for the live simulator's crowd (booths.json "popularity", optional)
    capacity: int | None = None  # max people at the booth at once (booths.json "capacity", optional)
    team: str = ""  # who runs the booth (booths.json "team", optional)
    highlights: tuple[str, ...] = ()  # 2-4 short selling points (booths.json "highlights", optional)
    tags: tuple[str, ...] = ()  # topic tags (booths.json "tags", optional)
    schedule: tuple = ()  # talks of the day, backend.talks.Talk (booths.json "schedule", Startup Alley)


WALLS = ("top", "bottom", "left", "right")
DOOR_ROLES = ("both", "entrance", "exit")
BARRIER_M = 0.1          # a barrier (cordon) is a wall this thick for the crowd


@dataclass(frozen=True)
class Door:
    """A door: the span [a, b] along one wall (x on top / bottom, y on left / right) and its role."""
    wall: str
    a: float
    b: float
    role: str = "both"
    room_w: float = 9.0
    room_d: float = 7.0
    at: float | None = None    # the wall line (y on top / bottom, x on left / right); None: the room's own edge.
                               # A polygon venue's door on an inner edge of its outline (room.json door "at").

    @property
    def line(self) -> float:
        """Where the door's wall runs: y of a top / bottom wall, x of a left / right wall."""
        if self.at is not None:
            return self.at
        return {"top": 0.0, "bottom": self.room_d, "left": 0.0, "right": self.room_w}[self.wall]

    @property
    def width(self) -> float:
        return self.b - self.a

    @property
    def entrance(self) -> bool:
        return self.role != "exit"

    @property
    def exit(self) -> bool:
        return self.role != "entrance"

    @property
    def normal(self) -> tuple[float, float]:
        """Unit vector from the wall into the room."""
        return {"top": (0.0, 1.0), "bottom": (0.0, -1.0), "left": (1.0, 0.0), "right": (-1.0, 0.0)}[self.wall]

    def point(self, s: float, depth: float = 0.0) -> tuple[float, float]:
        """The point at wall coordinate s (a..b along the door), `depth` metres into the room."""
        c = self.line
        if self.wall == "top":
            return (s, c + depth)
        if self.wall == "bottom":
            return (s, c - depth)
        if self.wall == "left":
            return (c + depth, s)
        return (c - depth, s)

    def local(self, x: float, y: float) -> tuple[float, float]:
        """(wall coordinate, depth into the room) of a room point: the inverse of point()."""
        c = self.line
        if self.wall == "top":
            return (x, y - c)
        if self.wall == "bottom":
            return (x, c - y)
        if self.wall == "left":
            return (y, x - c)
        return (y, c - x)

    @property
    def segment(self) -> tuple[float, float, float, float]:
        (x0, y0), (x1, y1) = self.point(self.a), self.point(self.b)
        return (x0, y0, x1, y1)

    @property
    def mid(self) -> tuple[float, float]:
        return self.point((self.a + self.b) / 2)

    def distance(self, x: float, y: float) -> float:
        """Distance from (x, y) to the door's opening on the wall."""
        s, dep = self.local(x, y)
        ds = max(self.a - s, 0.0, s - self.b)
        return math.hypot(ds, dep)

    def to_json(self) -> dict:
        out = {"wall": self.wall, "span": [self.a, self.b], "role": self.role}
        if self.at is not None:
            out["at"] = self.at
        return out


def door_label(venue, i: int) -> str:
    """'Door 1' ... in the order of room.json; the only door is just 'the door'."""
    return "Door" if len(venue.doors) == 1 else f"Door {i + 1}"


@dataclass(frozen=True)
class DemoVenue:
    name: str
    width: float
    depth: float
    door: tuple[float, float]        # legacy: the first door's span (the only door of the original classroom)
    obstacles: list[Rect]            # everything solid: the stage, the booth tables, closed areas and obstacles
    booths: list[Booth]
    anchors: list[tuple[float, float, float]]
    alignment: dict[str, Alignment] = field(default_factory=dict)
    presence: PresenceRules = field(default_factory=PresenceRules)
    height: float = 3.0  # room height in metres (room.json "height", optional): the estimated air's volume
    doors: tuple[Door, ...] = ()                                  # every door; () -> one top-wall door from `door`
    barriers: tuple[tuple[tuple[float, float], ...], ...] = ()    # cordon lines (polylines)
    closed: tuple[Rect, ...] = ()                                 # cordoned-off areas
    blocks: tuple[Rect, ...] = ()                                 # obstacle elements (pillars, equipment)
    stage: Rect | None = None
    stage_name: str = ""                                          # room.json "stage_name" (optional)
    areas: tuple[tuple[str, Rect], ...] = ()                      # named walkable areas (room.json "areas", optional)
    zones: tuple[tuple[str, Rect], ...] = ()                      # the areas marked "zone": true (blocks of booths),
                                                                  # labelled on the organizer's map
    # A polygon venue (room.json "walkable"): the outline and holes, and the parts of the width x depth box that are
    # not walkable as rectangles (`outside`, also in `obstacles`, so every rectangle-based part excludes them).
    walkable: tuple | None = None                                 # (outer ring, (hole rings...)) or None: the box
    outside: tuple[Rect, ...] = ()
    buildings: tuple = ()                                         # outlines drawn for context (room.json "buildings")
    attribution: str = ""                                         # e.g. "Building outlines (c) OpenStreetMap ..."
    outdoor: bool = False
    crowd: dict = field(default_factory=dict)                     # {"default_max", "max_cap"} for Max people
    edit: str = "full"                                            # Edit layout: "full" or "booths" (outline fixed)
    pitch_booth: str = "startup"                                  # the booth with the talks / stage shows

    def __post_init__(self):
        if not self.doors:
            object.__setattr__(self, "doors", (Door("top", float(self.door[0]), float(self.door[1]), "both",
                                                    float(self.width), float(self.depth)),))

    @property
    def entrances(self) -> list[Door]:
        return [d for d in self.doors if d.entrance]

    @property
    def exits(self) -> list[Door]:
        return [d for d in self.doors if d.exit]


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _capacity(bid: str, raw) -> int | None:
    if raw is None:
        return None
    ok = isinstance(raw, int) and not isinstance(raw, bool)
    if isinstance(raw, float) and raw.is_integer():
        raw, ok = int(raw), True
    if not ok or raw < 1:
        raise ValueError(f"booth {bid}: capacity must be a whole number >= 1")
    return raw


CAPACITY_M2 = 0.4  # default: one person per 0.4 m2 of presence strip (standing close, ~40 cm apart)


def strip_area(b: Booth) -> float:
    """Area rectangle minus the table when the table sits inside it (the island)."""
    a, t = b.area, b.table
    area = (a.x1 - a.x0) * (a.y1 - a.y0)
    if a.x0 <= t.x0 and t.x1 <= a.x1 and a.y0 <= t.y0 and t.y1 <= a.y1:
        area -= (t.x1 - t.x0) * (t.y1 - t.y0)
    return area


def booth_capacity(b: Booth) -> int:
    return b.capacity if b.capacity is not None else max(1, round(strip_area(b) / CAPACITY_M2))


_HEIGHT_ERROR = "room height must be a number of metres above 0 and at most 20"


def _height(raw) -> float:
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw) or not 0 < raw <= 20:
        raise ValueError(_HEIGHT_ERROR)
    return float(raw)


def door_width(venue: DemoVenue) -> float:
    """Metres of door people can leave by (every exit's width added up)."""
    return sum(d.width for d in venue.exits) or sum(d.width for d in venue.doors)


def door_distance(venue: DemoVenue, x: float, y: float) -> float:
    """Distance from (x, y) to the nearest door opening (any door, any role)."""
    return min(d.distance(x, y) for d in venue.doors)


def nearest_door(venue: DemoVenue, x: float, y: float, role: str | None = None) -> int:
    """Index of the nearest door (straight line); role "entrance" / "exit" keeps only doors usable that way."""
    idx = [i for i, d in enumerate(venue.doors) if role is None or (d.entrance if role == "entrance" else d.exit)]
    idx = idx or list(range(len(venue.doors)))
    return min(idx, key=lambda i: venue.doors[i].distance(x, y))


def room_doors(room: dict) -> list[dict]:
    """The doors of a room.json / layout dict: "doors", else the legacy single "door" [x0, x1] on the top wall with
    role "both". Raw dicts {wall, span, role}; not checked."""
    doors = room.get("doors")
    if doors:
        return [{"wall": d.get("wall", "top"), "span": list(d["span"]), "role": d.get("role", "both"),
                 **({"at": d["at"]} if d.get("at") is not None else {})} for d in doors]
    if room.get("door") is not None:
        return [{"wall": "top", "span": list(room["door"]), "role": "both"}]
    return []


def _door_of(raw: dict, w: float, d: float) -> Door:
    wall, role = raw.get("wall", "top"), raw.get("role", "both")
    if wall not in WALLS:
        raise ValueError(f"door wall must be one of {', '.join(WALLS)}")
    if role not in DOOR_ROLES:
        raise ValueError(f"door role must be one of {', '.join(DOOR_ROLES)}")
    a, b = (float(v) for v in raw["span"])
    at = raw.get("at")
    return Door(wall, min(a, b), max(a, b), role, w, d, None if at is None else float(at))


def nearest_booth(venue: DemoVenue, x: float, y: float) -> str:
    """The booth whose presence strip is nearest to (x, y); ties go to the first booth."""
    return min(venue.booths, key=lambda b: b.area.distance_outside(x, y)).id


def door_name(venue: DemoVenue, i: int) -> str:
    """A door as the organizer reads it: 'Entrance 2', 'Exit 1', or 'Door' / 'Door 2' for an in-and-out door."""
    d = venue.doors[i]
    if d.role == "both":
        return door_label(venue, i)
    same = [j for j, o in enumerate(venue.doors) if o.role == d.role]
    word = "Entrance" if d.role == "entrance" else "Exit"
    return word if len(same) == 1 else f"{word} {same.index(i) + 1}"


def place_name(venue: DemoVenue, x: float, y: float) -> tuple[str, str]:
    """(name, kind) of the place nearest to (x, y) for an alert: the booth whose presence strip holds the point, else
    the nearest booth strip, door, stage or named area (kind "booth" / "door" / "stage" / "area")."""
    best = (math.inf, "", "")
    for b in venue.booths:
        d = b.area.distance_outside(x, y)
        if d == 0.0:
            return b.name, "booth"
        best = min(best, (d, b.name, "booth"), key=lambda c: c[0])
    for i, door in enumerate(venue.doors):
        best = min(best, (door.distance(x, y), door_name(venue, i), "door"), key=lambda c: c[0])
    if venue.stage is not None:
        best = min(best, (venue.stage.distance_outside(x, y), venue.stage_name or "Stage", "stage"),
                   key=lambda c: c[0])
    for name, r in venue.areas:
        best = min(best, (r.distance_outside(x, y), name, "area"), key=lambda c: c[0])
    return best[1], best[2]


DOOR_ZONE_M = 1.5        # how far a door's zone reaches from it (m)


@dataclass(frozen=True)
class CrowdZone:
    """A part of the floor that staff can be sent to: one crowding entry each (backend/staff.py)."""
    name: str
    kind: str                                   # "block" / "booth" / "door" / "stage" / "area"
    rect: tuple[float, float, float, float]     # what the staff map shades

    def distance(self, x: float, y: float) -> float:
        return Rect(*self.rect).distance_outside(x, y)


def crowd_zones(venue: DemoVenue) -> tuple[CrowdZone, ...]:
    """The layout's zones. Named blocks of booths (room.json "zone": true) where it has them, with any booth outside
    every block; else each booth's visitor area. Then the stage, the doors and the other named areas."""
    box = lambda r: (r.x0, r.y0, r.x1, r.y1)  # noqa: E731
    blocks = [r for _, r in venue.zones]
    out = [CrowdZone(n, "block", box(r)) for n, r in venue.zones]
    for b in venue.booths:
        cx, cy = (b.table.x0 + b.table.x1) / 2, (b.table.y0 + b.table.y1) / 2
        if not any(r.contains(cx, cy) for r in blocks):
            out.append(CrowdZone(b.name, "booth", box(b.area)))
    if venue.stage is not None:
        out.append(CrowdZone(venue.stage_name or "Stage", "stage", box(venue.stage)))
    for i, d in enumerate(venue.doors):
        x0, y0, x1, y1 = d.segment
        out.append(CrowdZone(door_name(venue, i), "door", (
            max(0.0, min(x0, x1) - DOOR_ZONE_M), max(0.0, min(y0, y1) - DOOR_ZONE_M),
            min(venue.width, max(x0, x1) + DOOR_ZONE_M), min(venue.depth, max(y0, y1) + DOOR_ZONE_M))))
    named = {n for n, _ in venue.zones}
    out += [CrowdZone(n, "area", box(r)) for n, r in venue.areas if n not in named]
    return tuple(out)


def room_stage(room: dict):
    """The stage rectangle of a room.json / layout dict: the "stage" key, or the legacy "desk" key of layouts saved
    before the rename; None when the room has none."""
    return room.get("stage") or room.get("desk") or None


def load_venue(name: str = "classroom_9x7", folder: Path | None = None) -> DemoVenue:
    """venues/<name>/, or an explicit layout folder (a layout saved by the planner, backend/layout_planner.py)."""
    folder = Path(folder) if folder is not None else VENUES_DIR / name
    room = _read(folder / "room.json")
    booths = [
        Booth(
            id=bid,
            name=b["name"],
            category=b["category"],
            category_label=b["category_label"],
            description=b["description"],
            demos=list(b.get("demos", [])),
            offer=b.get("offer", ""),
            table=Rect(*b["table"]),
            area=Rect(*b["area"]),
            popularity=float(b.get("popularity", 1.0)),
            capacity=_capacity(bid, b.get("capacity")),
            team=str(b.get("team", "")),
            highlights=tuple(str(h) for h in b.get("highlights", [])),
            tags=tuple(str(t) for t in b.get("tags", [])),
            schedule=parse_schedule(bid, b.get("schedule")),
        )
        for bid, b in _read(folder / "booths.json")["booths"].items()
    ]
    stage = room_stage(room)
    w, d = float(room["width"]), float(room["depth"])
    doors = tuple(_door_of(x, w, d) for x in room_doors(room))
    if not doors:
        raise ValueError("a room needs at least one door")
    closed = tuple(Rect(*(float(v) for v in r)) for r in room.get("closed") or [])
    blocks = tuple(Rect(*(float(v) for v in r)) for r in room.get("obstacles") or [])
    barriers = tuple(tuple((float(p[0]), float(p[1])) for p in b["points"]) for b in room.get("barriers") or [])
    obstacles = [Rect(*stage)] if stage else []
    obstacles += [b.table for b in booths]
    obstacles += list(closed) + list(blocks)
    walk = room.get("walkable")
    walkable, outside = None, ()
    if walk:
        outer = tuple((float(p[0]), float(p[1])) for p in walk["outer"])
        holes = tuple(tuple((float(p[0]), float(p[1])) for p in h) for h in walk.get("holes") or [])
        walkable = (outer, holes)
        outside = tuple(complement_rects(outer, holes, w, d))
        obstacles += list(outside)
    return DemoVenue(
        name=room["name"],
        width=w,
        depth=d,
        door=(doors[0].a, doors[0].b),
        obstacles=obstacles,
        doors=doors, barriers=barriers, closed=closed, blocks=blocks,
        stage=Rect(*stage) if stage else None,
        booths=booths,
        anchors=[tuple(float(v) for v in a) for a in room["anchors"]],
        alignment={k: Alignment.from_dict(v) for k, v in (room.get("alignment") or {}).items()},
        presence=PresenceRules(**room.get("presence", {})),
        height=_height(room.get("height", 3.0)),
        stage_name=str(room.get("stage_name", "")),
        areas=tuple((str(a["name"]), Rect(*(float(v) for v in a["rect"]))) for a in room.get("areas") or []),
        zones=tuple((str(a["name"]), Rect(*(float(v) for v in a["rect"]))) for a in room.get("areas") or []
                    if a.get("zone") is True),
        walkable=walkable, outside=outside,
        buildings=tuple(tuple((float(p[0]), float(p[1])) for p in b) for b in room.get("buildings") or []),
        attribution=str(room.get("attribution", "")),
        outdoor=bool(room.get("outdoor", False)),
        crowd=dict(room.get("crowd") or {}),
        edit=str(room.get("edit", "full")),
        pitch_booth=str(room.get("pitch_booth", "startup")),
    )


def _ring_crossings(ring, x: float) -> list[float]:
    """y of every crossing of the vertical line at x with the ring's edges."""
    out = []
    n = len(ring)
    for i in range(n):
        (x1, y1), (x2, y2) = ring[i], ring[(i + 1) % n]
        if (x1 > x) != (x2 > x):
            out.append(y1 + (y2 - y1) * (x - x1) / (x2 - x1))
    return out


def complement_rects(outer, holes, width: float, depth: float) -> list[Rect]:
    """The parts of the [0, width] x [0, depth] box outside the walkable polygon (outer minus holes), as rectangles:
    vertical slabs between the corners' x, each split where the outline crosses its middle; neighbouring slabs with
    the same gaps are merged. Exact for an outline with horizontal and vertical edges only (what the venue tools
    write); a slanted edge is approximated per slab. Pure Python."""
    xs = sorted({0.0, float(width)} | {min(max(p[0], 0.0), width) for r in (outer, *holes) for p in r})
    slabs = []
    for x0, x1 in zip(xs, xs[1:]):
        if x1 - x0 < 1e-9:
            continue
        xm = (x0 + x1) / 2
        ys = sorted(_ring_crossings(outer, xm) + [y for h in holes for y in _ring_crossings(h, xm)])
        inside = [(ys[i], ys[i + 1]) for i in range(0, len(ys) - 1, 2)]   # even-odd: walkable spans
        gaps, y = [], 0.0
        for a, b in inside:
            a, b = max(0.0, a), min(depth, b)
            if a > y + 1e-9:
                gaps.append((y, a))
            y = max(y, b)
        if y < depth - 1e-9:
            gaps.append((y, depth))
        slabs.append([x0, x1, tuple((round(a, 6), round(b, 6)) for a, b in gaps)])
    merged = []
    for sl in slabs:
        if merged and merged[-1][2] == sl[2] and abs(merged[-1][1] - sl[0]) < 1e-9:
            merged[-1][1] = sl[1]
        else:
            merged.append(sl)
    return [Rect(x0, a, x1, b) for x0, x1, gaps in merged for a, b in gaps]


def in_walkable(venue: DemoVenue, x: float, y: float) -> bool:
    """Inside the room box and, for a polygon venue, inside its walkable outline (not in a hole)."""
    if not (0.0 <= x <= venue.width and 0.0 <= y <= venue.depth):
        return False
    return not any(r.x0 < x < r.x1 and r.y0 < y < r.y1 for r in venue.outside)


def venue_snapshot(v: DemoVenue) -> dict:
    """The geometry a report map draws, as plain JSON (stored in an event's report so it keeps its own map)."""
    rect = lambda r: [r.x0, r.y0, r.x1, r.y1]  # noqa: E731
    return {
        "name": v.name, "width": v.width, "depth": v.depth,
        "doors": [dict(d.to_json(), room_w=d.room_w, room_d=d.room_d) for d in v.doors],
        "obstacles": [rect(r) for r in v.obstacles],
        "booths": [{"id": b.id, "name": b.name, "table": rect(b.table), "area": rect(b.area)} for b in v.booths],
        "barriers": [[list(p) for p in b] for b in v.barriers],
        "closed": [rect(r) for r in v.closed],
        "buildings": [[list(p) for p in b] for b in v.buildings],
        "attribution": v.attribution,
    }


def venue_from_snapshot(d: dict) -> DemoVenue:
    """A venue good for drawing (floor map, doors, barriers) from venue_snapshot(); ValueError if it is damaged."""
    try:
        w, dp = float(d["width"]), float(d["depth"])
        doors = tuple(Door(x["wall"], float(x["span"][0]), float(x["span"][1]), x.get("role", "both"),
                           float(x.get("room_w", w)), float(x.get("room_d", dp)),
                           None if x.get("at") is None else float(x["at"])) for x in d["doors"])
        booths = [Booth(id=b["id"], name=b["name"], category="", category_label="", description="", demos=[], offer="",
                        table=Rect(*b["table"]), area=Rect(*b["area"])) for b in d["booths"]]
        if not doors:
            raise ValueError("no doors")
        return DemoVenue(
            name=str(d.get("name", "")), width=w, depth=dp, door=(doors[0].a, doors[0].b),
            obstacles=[Rect(*r) for r in d["obstacles"]], booths=booths, anchors=[], doors=doors,
            barriers=tuple(tuple((float(p[0]), float(p[1])) for p in b) for b in d.get("barriers", [])),
            closed=tuple(Rect(*r) for r in d.get("closed", [])),
            buildings=tuple(tuple((float(p[0]), float(p[1])) for p in b) for b in d.get("buildings", [])),
            attribution=str(d.get("attribution", "")))
    except (KeyError, TypeError, IndexError) as error:
        raise ValueError(f"bad venue snapshot: {error}") from error
