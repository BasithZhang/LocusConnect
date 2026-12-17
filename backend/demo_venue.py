"""Loader for the attendee-demo classroom venue (venues/<name>/room.json + booths.json).

Room coordinates are metres, origin at the top-left corner (the door wall), x right, y down.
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


@dataclass(frozen=True)
class DemoVenue:
    name: str
    width: float
    depth: float
    door: tuple[float, float]
    obstacles: list[Rect]
    booths: list[Booth]
    anchors: list[tuple[float, float, float]]
    alignment: dict[str, Alignment] = field(default_factory=dict)
    presence: PresenceRules = field(default_factory=PresenceRules)
    height: float = 3.0  # room height in metres (room.json "height", optional): the estimated air's volume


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
    return venue.door[1] - venue.door[0]


def door_distance(venue: DemoVenue, x: float, y: float) -> float:
    """Distance from (x, y) to the door segment on the wall y = 0."""
    return Rect(venue.door[0], 0.0, venue.door[1], 0.0).distance_outside(x, y)


def nearest_booth(venue: DemoVenue, x: float, y: float) -> str:
    """The booth whose presence strip is nearest to (x, y); ties go to the first booth."""
    return min(venue.booths, key=lambda b: b.area.distance_outside(x, y)).id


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
    obstacles = [Rect(*stage)] if stage else []
    obstacles += [b.table for b in booths]
    return DemoVenue(
        name=room["name"],
        width=float(room["width"]),
        depth=float(room["depth"]),
        door=(float(room["door"][0]), float(room["door"][1])),
        obstacles=obstacles,
        booths=booths,
        anchors=[tuple(float(v) for v in a) for a in room["anchors"]],
        alignment={k: Alignment.from_dict(v) for k, v in (room.get("alignment") or {}).items()},
        presence=PresenceRules(**room.get("presence", {})),
        height=_height(room.get("height", 3.0)),
    )
