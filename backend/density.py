"""Crowd density methods for the Live demo and the density comparison.

Each method turns the current positions into a density field (people per m2) and a list of hotspots:
`make_method(name, room).analyze(points, threshold) -> Result`. Pure Python; no numpy.

Points outside the room (or not finite) are dropped. Points inside a table or the desk are kept as people, but a
raster cell whose centre lies inside an obstacle holds 0 and never joins a hotspot region.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Protocol, Sequence

from backend.density_geom import (Buckets, Point, Room, buffered_hull, clip_rect, convex_hull, free_area,
                                  point_in_convex)
from backend.heatmap import _dims, crowd_grid
from backend.model import people_needed

FIELD_CELL = 0.25
DEFAULT_THRESHOLD = 2.0
THRESHOLD_RANGE = (1.0, 6.0)
REGION_MIN_PEOPLE = 2

DEMO_METHODS = ("grid", "dbscan", "kde", "voronoi", "knn")
BASELINES = ("lab_grid", "grid_1m")
ALL_METHODS = DEMO_METHODS + BASELINES

LABELS = {"grid": "Grid", "dbscan": "DBSCAN", "kde": "KDE", "voronoi": "Voronoi", "knn": "k-NN",
          "lab_grid": "Lab grid", "grid_1m": "Grid 1 m"}

DEFAULTS = {
    "grid": {"cell_m": 0.5, "min_people": 2},
    "dbscan": {"eps_m": 1.0, "min_people": 3, "buffer_m": 0.5},
    "kde": {"sigma_m": 0.7, "cut_sigmas": 3.0},
    "voronoi": {"max_radius_m": 2.0},
    "knn": {"k": 4},
    "lab_grid": {"cell_m": 1.0, "threshold": 5.0, "min_people": 5},
    "grid_1m": {"cell_m": 1.0, "min_people": 2},
}


@dataclass(frozen=True)
class Hotspot:
    x: float
    y: float
    people: int
    density: float
    outline: tuple[Point, ...]


@dataclass(frozen=True)
class Result:
    method: str
    cell: float
    grid: list[list[float]] = field(hash=False)   # grid[iy][ix], people per m2
    hotspots: list[Hotspot] = field(hash=False)   # highest density first

    def density_at(self, x: float, y: float) -> float:
        """The value of the raster cell holding (x, y); 0 outside the room."""
        if not (math.isfinite(x) and math.isfinite(y)) or x < 0 or y < 0:
            return 0.0
        rows = len(self.grid)
        cols = len(self.grid[0]) if rows else 0
        iy, ix = int(y // self.cell), int(x // self.cell)
        # the far walls belong to the last row and column, as in crowd_grid
        if iy == rows and y <= rows * self.cell + 1e-9:
            iy = rows - 1
        if ix == cols and x <= cols * self.cell + 1e-9:
            ix = cols - 1
        if not (0 <= iy < rows and 0 <= ix < cols):
            return 0.0
        return self.grid[iy][ix]


class Method(Protocol):
    name: str

    def analyze(self, points: Sequence[Point], threshold: float) -> Result: ...


# ---------------------------------------------------------------------------------------------------------------
# The shared raster

@dataclass(frozen=True)
class Raster:
    rows: int
    cols: int
    cell: float
    free: tuple[bool, ...]          # flat, index iy * cols + ix: is the cell centre free floor?
    centres: tuple[Point, ...]      # flat cell centres


@lru_cache(maxsize=8)
def raster(room: Room, cell: float = FIELD_CELL) -> Raster:
    rows, cols = _dims(room.width, room.depth, cell)
    centres = tuple(((ix + 0.5) * cell, (iy + 0.5) * cell) for iy in range(rows) for ix in range(cols))
    return Raster(rows, cols, cell, tuple(room.free(x, y) for x, y in centres), centres)


def _inside(points: Sequence[Point], room: Room) -> list[Point]:
    out = []
    for p in points:
        x, y = float(p[0]), float(p[1])
        if room.in_bounds(x, y):
            out.append((x, y))
    return out


def _cell_of(x: float, y: float, r: Raster) -> int:
    return min(r.rows - 1, int(y // r.cell)) * r.cols + min(r.cols - 1, int(x // r.cell))


def _to_rows(flat: list[float], r: Raster) -> list[list[float]]:
    c = r.cols
    return [flat[i * c:(i + 1) * c] for i in range(r.rows)]


def _sorted(hs: list[Hotspot]) -> list[Hotspot]:
    return sorted(hs, key=lambda h: (-h.density, h.y, h.x))


def regions(name: str, grid: list[list[float]], cell: float, threshold: float, points: Sequence[Point],
            room: Room) -> list[Hotspot]:
    """Hotspots as 8-connected groups of free cells at or above the threshold holding at least
    REGION_MIN_PEOPLE points. Density = the mean field over the region; outline = hull of its cell corners."""
    r = raster(room, cell)
    rows, cols = r.rows, r.cols
    flat = [v for row in grid for v in row]
    on = [flat[i] >= threshold and r.free[i] for i in range(rows * cols)]
    owners: dict[int, list[Point]] = {}
    for p in points:
        owners.setdefault(_cell_of(p[0], p[1], r), []).append(p)
    seen = [False] * (rows * cols)
    out = []
    for start in range(rows * cols):
        if not on[start] or seen[start]:
            continue
        seen[start] = True
        stack, members = [start], []
        while stack:
            i = stack.pop()
            members.append(i)
            iy, ix = divmod(i, cols)
            for dy in (-1, 0, 1):
                ny = iy + dy
                if ny < 0 or ny >= rows:
                    continue
                for dx in (-1, 0, 1):
                    nx = ix + dx
                    if nx < 0 or nx >= cols:
                        continue
                    j = ny * cols + nx
                    if on[j] and not seen[j]:
                        seen[j] = True
                        stack.append(j)
        inside = [p for i in members for p in owners.get(i, ())]
        if len(inside) < REGION_MIN_PEOPLE:
            continue
        corners = []
        for i in members:
            iy, ix = divmod(i, cols)
            x0, y0 = ix * cell, iy * cell
            corners += [(x0, y0), (x0 + cell, y0), (x0 + cell, y0 + cell), (x0, y0 + cell)]
        out.append(Hotspot(sum(p[0] for p in inside) / len(inside), sum(p[1] for p in inside) / len(inside),
                           len(inside), sum(flat[i] for i in members) / len(members), tuple(convex_hull(corners))))
    return _sorted(out)


# ---------------------------------------------------------------------------------------------------------------
# Grid and its two baselines

class _Fix:
    __slots__ = ("x", "y")

    def __init__(self, x, y):
        self.x, self.y = x, y


class GridMethod:
    """crowd_grid unchanged: people per cell / cell area. A hotspot is a cell at or above the threshold holding at
    least min_people. `fixed_threshold` (the Lab grid) ignores the demo threshold."""

    def __init__(self, room: Room, cell_m: float, min_people: int, fixed_threshold: float | None = None,
                 name: str = "grid"):
        self.room, self.cell, self.min_people, self.fixed_threshold, self.name = (
            room, cell_m, min_people, fixed_threshold, name)

    def analyze(self, points: Sequence[Point], threshold: float) -> Result:
        pts = _inside(points, self.room)
        c, room = self.cell, self.room
        grid = crowd_grid([_Fix(x, y) for x, y in pts], room.width, room.depth, c)
        rows, cols = len(grid), len(grid[0])
        thr = self.fixed_threshold if self.fixed_threshold is not None else threshold
        cells: dict[tuple[int, int], list[Point]] = {}
        for x, y in pts:
            cells.setdefault((min(rows - 1, int(y // c)), min(cols - 1, int(x // c))), []).append((x, y))
        hs = []
        for (iy, ix), members in cells.items():
            value = grid[iy][ix]
            people = round(value * c * c)
            if value >= thr and people >= self.min_people:
                x0, y0 = ix * c, iy * c
                hs.append(Hotspot(sum(p[0] for p in members) / len(members), sum(p[1] for p in members) / len(members),
                                  people, value, ((x0, y0), (x0 + c, y0), (x0 + c, y0 + c), (x0, y0 + c))))
        return Result(self.name, c, grid, _sorted(hs))


# ---------------------------------------------------------------------------------------------------------------
# DBSCAN

class DbscanMethod:
    """Standard DBSCAN (a core point has at least min_people within eps, itself included). A cluster's density is
    its size over the free area of its hull buffered by buffer_m; free raster cells inside the outline take it."""

    name = "dbscan"

    def __init__(self, room: Room, eps_m: float = 1.0, min_people: int = 3, buffer_m: float = 0.5):
        self.room, self.eps, self.min_people, self.buffer = room, eps_m, min_people, buffer_m

    def clusters(self, pts: list[Point]) -> list[list[int]]:
        b = Buckets(pts, self.eps)
        nbrs = [b.near(x, y, self.eps) for x, y in pts]
        label = [-1] * len(pts)
        out = []
        for i in range(len(pts)):
            if label[i] != -1 or len(nbrs[i]) < self.min_people:
                continue
            cid = len(out)
            members = [i]
            label[i] = cid
            queue = list(nbrs[i])
            while queue:
                j = queue.pop()
                if label[j] != -1:
                    continue
                label[j] = cid
                members.append(j)
                if len(nbrs[j]) >= self.min_people:
                    queue.extend(q for q in nbrs[j] if label[q] == -1)
            out.append(members)
        return out

    def analyze(self, points: Sequence[Point], threshold: float) -> Result:
        room = self.room
        pts = _inside(points, room)
        r = raster(room)
        flat = [0.0] * (r.rows * r.cols)
        hs = []
        for members in self.clusters(pts):
            mp = [pts[i] for i in members]
            outline = clip_rect(buffered_hull(mp, self.buffer), 0.0, 0.0, room.width, room.depth)
            density = len(mp) / max(0.05, free_area(outline, room))
            xs, ys = [p[0] for p in outline], [p[1] for p in outline]
            ix0, ix1 = max(0, int(min(xs) // r.cell)), min(r.cols - 1, int(max(xs) // r.cell))
            iy0, iy1 = max(0, int(min(ys) // r.cell)), min(r.rows - 1, int(max(ys) // r.cell))
            for iy in range(iy0, iy1 + 1):
                for ix in range(ix0, ix1 + 1):
                    i = iy * r.cols + ix
                    if r.free[i] and flat[i] < density and point_in_convex(outline, *r.centres[i]):
                        flat[i] = density
            if density >= threshold:
                hs.append(Hotspot(sum(p[0] for p in mp) / len(mp), sum(p[1] for p in mp) / len(mp), len(mp),
                                  density, tuple(outline)))
        return Result(self.name, r.cell, _to_rows(flat, r), _sorted(hs))


# ---------------------------------------------------------------------------------------------------------------

def make_method(name: str, room: Room) -> Method:
    if name == "grid":
        d = DEFAULTS["grid"]
        return GridMethod(room, d["cell_m"], d["min_people"], name="grid")
    if name == "grid_1m":
        d = DEFAULTS["grid_1m"]
        return GridMethod(room, d["cell_m"], d["min_people"], name="grid_1m")
    if name == "lab_grid":
        d = DEFAULTS["lab_grid"]
        return GridMethod(room, d["cell_m"], people_needed(d["threshold"], d["cell_m"] ** 2),
                          fixed_threshold=d["threshold"], name="lab_grid")
    if name == "dbscan":
        d = DEFAULTS["dbscan"]
        return DbscanMethod(room, d["eps_m"], d["min_people"], d["buffer_m"])
    raise ValueError(f"unknown density method {name!r}")
