"""Geometry for the crowd density methods: the room, a bucket index for neighbours, hulls and clipping.

Pure Python (math and dataclasses only), so the fog node never needs numpy. Coordinates are metres, room origin
at the top-left corner, x right, y down. Polygons are lists of (x, y) vertices.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

Point = tuple[float, float]


@dataclass(frozen=True)
class Room:
    width: float
    depth: float
    obstacles: tuple[tuple[float, float, float, float], ...]   # (x0, y0, x1, y1): the stage and the booth tables

    @classmethod
    def from_venue(cls, venue) -> "Room":
        return cls(float(venue.width), float(venue.depth),
                   tuple((o.x0, o.y0, o.x1, o.y1) for o in venue.obstacles))

    def in_bounds(self, x: float, y: float) -> bool:
        return math.isfinite(x) and math.isfinite(y) and 0 <= x <= self.width and 0 <= y <= self.depth

    def free(self, x: float, y: float) -> bool:
        """In bounds and not strictly inside an obstacle."""
        if not self.in_bounds(x, y):
            return False
        return not any(x0 < x < x1 and y0 < y < y1 for x0, y0, x1, y1 in self.obstacles)


class Buckets:
    """A uniform hash grid over points for radius and k-nearest queries."""

    def __init__(self, points: Sequence[Point], size: float):
        self.points = list(points)
        self.size = size
        self.cells: dict[tuple[int, int], list[int]] = {}
        for i, (x, y) in enumerate(self.points):
            self.cells.setdefault((math.floor(x / size), math.floor(y / size)), []).append(i)

    def near(self, x: float, y: float, r: float) -> list[int]:
        """Indices of the points within distance r of (x, y), inclusive (+1e-9)."""
        s, pts, cells = self.size, self.points, self.cells
        rr = (r + 1e-9) ** 2
        out = []
        for ix in range(math.floor((x - r) / s), math.floor((x + r) / s) + 1):
            for iy in range(math.floor((y - r) / s), math.floor((y + r) / s) + 1):
                for i in cells.get((ix, iy), ()):
                    px, py = pts[i]
                    if (px - x) ** 2 + (py - y) ** 2 <= rr:
                        out.append(i)
        return out

    def nearest(self, x: float, y: float, k: float, r_max: float) -> list[tuple[float, int]]:
        """Up to k (distance, index) pairs within r_max (inclusive), nearest first, by an outward ring search."""
        s, pts, cells = self.size, self.points, self.cells
        cx, cy = math.floor(x / s), math.floor(y / s)
        lim = r_max + 1e-9
        found: list[tuple[float, int]] = []
        n = 0
        while True:
            if n == 0:
                ring = [(cx, cy)]
            else:
                ring = [(cx + dx, cy - n) for dx in range(-n, n + 1)] + [(cx + dx, cy + n) for dx in range(-n, n + 1)]
                ring += [(cx - n, cy + dy) for dy in range(-n + 1, n)] + [(cx + n, cy + dy) for dy in range(-n + 1, n)]
            for key in ring:
                for i in cells.get(key, ()):
                    px, py = pts[i]
                    d = math.hypot(px - x, py - y)
                    if d <= lim:
                        found.append((d, i))
            # every point in ring n + 1 or beyond lies at least n * s away
            if n * s > lim:
                break
            if len(found) >= k:
                found.sort()
                if found[k - 1][0] <= n * s:
                    break
            n += 1
        found.sort()
        return found[:k]


def convex_hull(points: Sequence[Point]) -> list[Point]:
    """Counter-clockwise hull without duplicate or collinear vertices (Andrew's monotone chain).
    0, 1 or 2 points come back as they are."""
    if len(points) < 3:
        return list(points)
    pts = sorted(set(points))
    if len(pts) < 3:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[Point] = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper: list[Point] = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def polygon_area(poly: Sequence[Point]) -> float:
    n = len(poly)
    if n < 3:
        return 0.0
    s = 0.0
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        s += x0 * y1 - x1 * y0
    return abs(s) / 2.0


def clip_halfplane(poly: Sequence[Point], a: float, b: float, c: float) -> list[Point]:
    """Keep the part of the polygon where a*x + b*y <= c (Sutherland-Hodgman)."""
    out: list[Point] = []
    n = len(poly)
    if n == 0:
        return out
    vals = [a * x + b * y - c for x, y in poly]
    if max(vals) <= 0:
        return list(poly)
    prev = poly[-1]
    pv = vals[-1]
    for cur, cv in zip(poly, vals):
        if cv <= 0:
            if pv > 0:
                t = pv / (pv - cv)
                out.append((prev[0] + t * (cur[0] - prev[0]), prev[1] + t * (cur[1] - prev[1])))
            out.append(cur)
        elif pv <= 0:
            t = pv / (pv - cv)
            out.append((prev[0] + t * (cur[0] - prev[0]), prev[1] + t * (cur[1] - prev[1])))
        prev, pv = cur, cv
    return out


def clip_rect(poly: Sequence[Point], x0: float, y0: float, x1: float, y1: float) -> list[Point]:
    p = clip_halfplane(poly, -1, 0, -x0)
    p = clip_halfplane(p, 1, 0, x1)
    p = clip_halfplane(p, 0, -1, -y0)
    return clip_halfplane(p, 0, 1, y1)


def disc(cx: float, cy: float, r: float, n: int = 32) -> list[Point]:
    """An inscribed regular n-gon, counter-clockwise, with a vertex at angle 0."""
    return [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n)]


def buffered_hull(points: Sequence[Point], r: float, n: int = 16) -> list[Point]:
    """Hull of the points grown by r: the hull of every point offset by every vertex of an n-gon of radius r."""
    ring = disc(0.0, 0.0, r, n)
    return convex_hull([(x + dx, y + dy) for x, y in points for dx, dy in ring])


def point_in_convex(poly: Sequence[Point], x: float, y: float) -> bool:
    """Inside or on the edge of a counter-clockwise convex polygon."""
    n = len(poly)
    if n < 3:
        return False
    for i in range(n):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % n]
        if (bx - ax) * (y - ay) - (by - ay) * (x - ax) < -1e-12:
            return False
    return True


def _bbox(poly):
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


def free_area(poly: Sequence[Point], room: Room) -> float:
    """Area of the polygon inside the room minus its overlap with each obstacle."""
    if len(poly) < 3:
        return 0.0
    inside = clip_rect(poly, 0.0, 0.0, room.width, room.depth)
    area = polygon_area(inside)
    if area <= 0:
        return 0.0
    bx0, by0, bx1, by1 = _bbox(inside)
    for x0, y0, x1, y1 in room.obstacles:
        if x1 <= bx0 or x0 >= bx1 or y1 <= by0 or y0 >= by1:
            continue
        area -= polygon_area(clip_rect(inside, x0, y0, x1, y1))
    return max(0.0, area)


def _seg_dist(px: float, py: float, a: Point, b: Point) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    u = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - a[0]) * dx + (py - a[1]) * dy) / L2))
    return math.hypot(px - (a[0] + u * dx), py - (a[1] + u * dy))


def distance_to_shape(px: float, py: float, shape) -> float:
    """Distance from (px, py) to a point (x, y) or to a convex polygon given as its vertices (0 inside; one or two
    vertices: a point or a segment)."""
    if not shape:
        return math.inf
    if not isinstance(shape[0], (tuple, list)):
        return math.hypot(px - shape[0], py - shape[1])
    pts = list(shape)
    if len(pts) == 1:
        return math.hypot(px - pts[0][0], py - pts[0][1])
    if len(pts) >= 3 and point_in_convex(pts, px, py):
        return 0.0
    return min(_seg_dist(px, py, pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts)))
