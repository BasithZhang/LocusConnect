"""Loader for the attendee-demo classroom venue (venues/<name>/room.json + booths.json).

Room coordinates are metres, origin at the top-left corner (the door wall), x right, y down.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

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


@dataclass(frozen=True)
class Alignment:
    dx: float = 0.0
    dy: float = 0.0
    rotation_deg: float = 0.0
    flip_y: bool = False
    scale: float = 1.0

    def apply(self, x: float, y: float) -> tuple[float, float]:
        """Scale, flip y, rotate about the origin, then translate."""
        x, y = x * self.scale, y * self.scale
        if self.flip_y:
            y = -y
        r = math.radians(self.rotation_deg)
        c, s = math.cos(r), math.sin(r)
        return (x * c - y * s + self.dx, x * s + y * c + self.dy)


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


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def load_venue(name: str = "classroom_9x7") -> DemoVenue:
    folder = VENUES_DIR / name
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
        )
        for bid, b in _read(folder / "booths.json")["booths"].items()
    ]
    obstacles = [Rect(*room["desk"])] if "desk" in room else []
    obstacles += [b.table for b in booths]
    return DemoVenue(
        name=room["name"],
        width=float(room["width"]),
        depth=float(room["depth"]),
        door=(float(room["door"][0]), float(room["door"][1])),
        obstacles=obstacles,
        booths=booths,
        anchors=[tuple(float(v) for v in a) for a in room["anchors"]],
        alignment={k: Alignment(**v) for k, v in room.get("alignment", {}).items()},
        presence=PresenceRules(**room.get("presence", {})),
    )
