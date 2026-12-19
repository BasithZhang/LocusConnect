"""Crowd density methods for the Live demo and the density comparison.

Each method turns the current positions into a density field (people per m2) and a list of hotspots:
`make_method(name, room).analyze(points, threshold) -> Result`. Pure Python; no numpy.

Points outside the room (or not finite) are dropped. Points inside a table or the stage are kept as people, but a
raster cell whose centre lies inside an obstacle holds 0 and never joins a hotspot region.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Protocol, Sequence

from backend.density_geom import (Buckets, Point, Room, buffered_hull, clip_halfplane, clip_rect, convex_hull, disc,
                                  free_area, point_in_convex)
from backend.heatmap import _dims, crowd_grid
from backend.model import people_needed

FIELD_CELL = 0.25
DEFAULT_THRESHOLD = 5.0     # people per m2, for every method: the midterm rule (docs/CELL_GRID_RULE.md)
DEFAULT_METHOD = "combined"   # the Live demo's method at start and after Reset: DBSCAN, plus the midterm's squares
THRESHOLD_RANGE = (1.0, 6.0)
REGION_MIN_PEOPLE = 2

DEMO_METHODS = ("grid", "dbscan", "kde", "voronoi", "knn")
BASELINES = ("lab_grid", "grid_1m")
ALL_METHODS = DEMO_METHODS + BASELINES
# The Live demo's method buttons, in this order. One Grid: at its defaults (1 m cells, 5 /m2) it is the midterm rule, so
# the two grid baselines are only for the offline comparison scripts.
# DBSCAN + Grid is live only: the 2 /m2 comparison was made before it.
LIVE_METHODS = ("combined",) + DEMO_METHODS

LABELS = {"combined": "DBSCAN + Grid", "grid": "Grid", "dbscan": "DBSCAN", "kde": "KDE", "voronoi": "Voronoi", "knn": "k-NN",
          "lab_grid": "Lab grid", "grid_1m": "Grid 1 m"}

GRID_CELLS = (0.5, 1.0, 1.5, 2.0)   # the Grid cell sizes the organizer can choose (Density tab); default 1 m
def grid_params(cell_m: float) -> dict:
    """The Grid's parameters for a cell size: a pair alone never alerts in a 1 m or larger cell (3 people at least;
    scripts/density_tune.py at 40 and 75 people, noise Off, time-F1 0.57 -> 0.72 and 0.90 -> 0.95 against the old
    0.5 m Grid); a 0.5 m cell (0.25 m2) rarely fits 3 people, so it keeps 2."""
    return {"cell_m": float(cell_m), "min_people": 2 if cell_m < 1.0 else 3}


GRID_MIN_FREE = 0.5                 # a cell mostly under a table counts at least this share of its area as floor

DEFAULTS = {   # tuned for 5 /m2 (classroom 40, 60 and 75 people, NYCU festival 300): picked on seeds 31, 32; tested on 41, 42
    "grid": {"cell_m": 1.0, "min_people": 3},
    "dbscan": {"eps_m": 0.55, "min_people": 5, "buffer_m": 0.15, "max_area_m2": 4.0, "split_factor": 0.8,
               "min_eps_m": 0.4},
    "combined": {"eps_m": 0.55, "min_people": 5, "buffer_m": 0.15, "max_area_m2": 4.0, "split_factor": 0.8,
                 "min_eps_m": 0.4},      # DBSCAN's; the squares have nothing to tune
    "kde": {"sigma_m": 0.2, "cut_sigmas": 2.5},
    "voronoi": {"max_radius_m": 2.0},
    "knn": {"k": 4},
    "lab_grid": {"cell_m": 1.0, "threshold": 5.0, "min_people": 5},
    "grid_1m": {"cell_m": 1.0, "min_people": 3},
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
    clusters: list[Hotspot] = field(default_factory=list, hash=False)   # DBSCAN: every cluster, crowded or not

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


FIELD_CELLS_MAX = 25000    # a big venue (the 180 m festival) gets a coarser raster, so a run stays ~10 ms


def field_cell(room: Room) -> float:
    """The raster cell of the smooth methods for this room: FIELD_CELL (0.25 m) in a classroom; 0.5 or 1 m when the
    room would need more than FIELD_CELLS_MAX cells (a 180 m x 124 m festival ground: 1 m)."""
    for c in (FIELD_CELL, 0.5, 1.0):
        if (room.width / c) * (room.depth / c) <= FIELD_CELLS_MAX:
            return c
    return 1.0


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
    """People per cell / the cell's free floor: the cell's area inside the room minus booth tables, the stage, closed
    areas, obstacles and (a polygon venue) the ground outside its outline, but at least GRID_MIN_FREE of the cell, so
    a person beside a table is not one person on a sliver. A hotspot is a cell at or above the threshold holding at
    least threshold x the whole cell's area people (the midterm rule) and at least min_people. `fixed_threshold` (the Lab grid) ignores the
    demo threshold."""

    def __init__(self, room: Room, cell_m: float, min_people: int, fixed_threshold: float | None = None,
                 name: str = "grid"):
        self.room, self.cell, self.min_people, self.fixed_threshold, self.name = (
            room, cell_m, min_people, fixed_threshold, name)
        self.rows, self.cols = _dims(room.width, room.depth, cell_m)
        self._free: dict[tuple[int, int], float] = {}

    def floor(self, iy: int, ix: int) -> float:
        """The free floor (m2) a cell's people are divided by (cached per cell)."""
        a = self._free.get((iy, ix))
        if a is None:
            c = self.cell
            x0, y0 = ix * c, iy * c
            a = free_area([(x0, y0), (x0 + c, y0), (x0 + c, y0 + c), (x0, y0 + c)], self.room)
            a = self._free[(iy, ix)] = max(a, GRID_MIN_FREE * c * c)
        return a

    def analyze(self, points: Sequence[Point], threshold: float) -> Result:
        pts = _inside(points, self.room)
        c, rows, cols = self.cell, self.rows, self.cols
        grid = [[0.0] * cols for _ in range(rows)]
        thr = self.fixed_threshold if self.fixed_threshold is not None else threshold
        cells: dict[tuple[int, int], list[Point]] = {}
        for x, y in pts:
            cells.setdefault((min(rows - 1, int(y // c)), min(cols - 1, int(x // c))), []).append((x, y))
        need = max(self.min_people, people_needed(thr, c * c))      # the midterm rule: 5 people per 1 m cell at 5 /m2
        hs = []
        for (iy, ix), members in cells.items():
            people = len(members)
            value = grid[iy][ix] = people / self.floor(iy, ix)
            if value >= thr - 1e-9 and people >= need:
                x0, y0 = ix * c, iy * c
                hs.append(Hotspot(sum(p[0] for p in members) / len(members), sum(p[1] for p in members) / len(members),
                                  people, value, ((x0, y0), (x0 + c, y0), (x0 + c, y0 + c), (x0, y0 + c))))
        return Result(self.name, c, grid, _sorted(hs))


# ---------------------------------------------------------------------------------------------------------------
# DBSCAN

class DbscanMethod:
    """DBSCAN (a core point has at least min_people within eps, itself included) on the positions. A cluster's
    density is its size over the free area (room, minus tables and the stage) of its hull grown by buffer_m, half a
    body: a tight group of 7 reads about 5 people/m2. People stand about 0.4 m apart in a crowd, so in a busy room
    DBSCAN chains whole aisles into one cluster; a cluster bigger than max_area_m2 is split by running DBSCAN again
    on its own people with a smaller eps (x split_factor, down to min_eps_m), which cuts it at its thinner links.
    Free raster cells inside a cluster's outline take its density."""

    name = "dbscan"

    def __init__(self, room: Room, eps_m: float = 0.65, min_people: int = 3, buffer_m: float = 0.25,
                 max_area_m2: float = 4.0, split_factor: float = 0.8, min_eps_m: float = 0.4):
        self.room, self.eps, self.min_people, self.buffer = room, eps_m, int(min_people), buffer_m
        self.max_area, self.split, self.min_eps = max_area_m2, split_factor, min_eps_m

    def clusters(self, pts: list[Point], eps: float | None = None) -> list[list[int]]:
        eps = self.eps if eps is None else eps
        b = Buckets(pts, eps)
        nbrs = [b.near(x, y, eps) for x, y in pts]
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

    def _outline(self, mp: list[Point]) -> tuple[list[Point], float]:
        room = self.room
        outline = clip_rect(buffered_hull(mp, self.buffer), 0.0, 0.0, room.width, room.depth)
        return outline, free_area(outline, room)

    def groups(self, pts: list[Point]) -> list[tuple[list[Point], list[Point], float]]:
        """(people, outline, free area) per cluster, oversized clusters split."""
        out = []
        todo = [([pts[i] for i in m], self.eps) for m in self.clusters(pts)]
        while todo:
            mp, eps = todo.pop()
            outline, area = self._outline(mp)
            smaller = eps * self.split
            if area > self.max_area and smaller >= self.min_eps - 1e-9:
                parts = self.clusters(mp, smaller)
                if len(parts) != 1 or len(parts[0]) != len(mp):
                    todo += [([mp[i] for i in part], smaller) for part in parts]
                    continue
                todo.append((mp, smaller))      # did not split: try a smaller eps still
                continue
            out.append((mp, outline, area))
        return out

    def analyze(self, points: Sequence[Point], threshold: float) -> Result:
        room = self.room
        pts = _inside(points, room)
        r = raster(room, field_cell(room))
        flat = [0.0] * (r.rows * r.cols)
        hs, every = [], []
        for mp, outline, area in self.groups(pts):
            if len(outline) < 3:
                continue
            density = len(mp) / max(0.05, area)
            h = Hotspot(sum(p[0] for p in mp) / len(mp), sum(p[1] for p in mp) / len(mp), len(mp), density,
                        tuple(outline))
            every.append(h)
            xs, ys = [p[0] for p in outline], [p[1] for p in outline]
            ix0, ix1 = max(0, int(min(xs) // r.cell)), min(r.cols - 1, int(max(xs) // r.cell))
            iy0, iy1 = max(0, int(min(ys) // r.cell)), min(r.rows - 1, int(max(ys) // r.cell))
            for iy in range(iy0, iy1 + 1):
                for ix in range(ix0, ix1 + 1):
                    i = iy * r.cols + ix
                    if r.free[i] and flat[i] < density and point_in_convex(outline, *r.centres[i]):
                        flat[i] = density
            if density >= threshold:
                hs.append(h)
        return Result(self.name, r.cell, _to_rows(flat, r), _sorted(hs), _sorted(every))


# ---------------------------------------------------------------------------------------------------------------
# DBSCAN + the midterm's squares

class CombinedMethod:
    """Crowded where DBSCAN finds a dense group, or where a 1 m floor square holds the people the midterm rule asks
    for (5 at 5 /m2). The squares use the Research lab's edges: someone exactly on the far wall is in no square. A
    square whose crowd DBSCAN already reports adds nothing."""

    name = "combined"
    SQUARE_M = 1.0
    SAME_M = 0.75      # a square's crowd this close to a DBSCAN hotspot is the same crowd

    def __init__(self, room: Room, **dbscan):
        self.room, self.dbscan = room, DbscanMethod(room, **dbscan)
        self.squares = GridMethod(room, self.SQUARE_M, DEFAULTS["grid"]["min_people"])

    def analyze(self, points: Sequence[Point], threshold: float) -> Result:
        room, c = self.room, self.SQUARE_M
        base = self.dbscan.analyze(points, threshold)
        inner = [p for p in points if p[0] < room.width and p[1] < room.depth]
        grid, extra = base.grid, []
        for q in self.squares.analyze(inner, threshold).hotspots:
            x0, y0 = q.outline[0]
            if any((x0 <= h.x <= x0 + c and y0 <= h.y <= y0 + c) or math.hypot(h.x - q.x, h.y - q.y) <= self.SAME_M
                   for h in base.hotspots):
                continue
            extra.append(q)
            r = raster(room, base.cell)          # the map colours the square too
            for i, (x, y) in enumerate(r.centres):
                if x0 <= x < x0 + c and y0 <= y < y0 + c and r.free[i]:
                    iy, ix = divmod(i, r.cols)
                    grid[iy][ix] = max(grid[iy][ix], q.density)
        return Result(self.name, base.cell, grid, _sorted(base.hotspots + extra), base.clusters)


# ---------------------------------------------------------------------------------------------------------------
# KDE, Voronoi and k-NN on the FIELD_CELL raster

KDE_REACH_M = 2.0      # how far KDE looks for free floor for a person whose own spot has none


class KdeMethod:
    """A Gaussian per person (sigma), cut at cut_sigmas * sigma and over free cells only, normalised so each person
    adds exactly 1 person to the field's integral."""

    name = "kde"

    def __init__(self, room: Room, sigma_m: float = 0.7, cut_sigmas: float = 3.0):
        self.room, self.sigma, self.cut = room, sigma_m, cut_sigmas * sigma_m

    def analyze(self, points: Sequence[Point], threshold: float) -> Result:
        room = self.room
        pts = _inside(points, room)
        r = raster(room, field_cell(room))
        cols, rows, cell, free = r.cols, r.rows, r.cell, r.free
        flat = [0.0] * (rows * cols)
        inv = 1.0 / (2 * self.sigma ** 2)
        per = 1.0 / (cell * cell)
        exp = math.exp
        todo = [(px, py, self.cut) for px, py in pts]
        for px, py, cut in todo:
            cut2 = cut * cut
            ix0, ix1 = max(0, int((px - cut) // cell)), min(cols - 1, int((px + cut) // cell))
            iy0, iy1 = max(0, int((py - cut) // cell)), min(rows - 1, int((py + cut) // cell))
            dxs = [((ix + 0.5) * cell - px) ** 2 for ix in range(ix0, ix1 + 1)]
            wx = [exp(-d * inv) for d in dxs]
            cells, weights, total = [], [], 0.0
            for iy in range(iy0, iy1 + 1):
                dy2 = ((iy + 0.5) * cell - py) ** 2
                if dy2 > cut2:
                    continue
                wy = exp(-dy2 * inv)
                base = iy * cols + ix0
                for k, dx2 in enumerate(dxs):
                    if dx2 + dy2 <= cut2 and free[base + k]:
                        w = wx[k] * wy
                        cells.append(base + k)
                        weights.append(w)
                        total += w
            if total <= 0:          # no free floor in reach (a reading inside a table): look further out, never lose them
                if cut < KDE_REACH_M:
                    todo.append((px, py, min(KDE_REACH_M, cut * 1.5)))
                continue
            scale = per / total
            for i, w in zip(cells, weights):
                flat[i] += w * scale
        grid = _to_rows(flat, r)
        return Result(self.name, cell, grid, regions(self.name, grid, cell, threshold, pts, room))


class VoronoiMethod:
    """Each person's Voronoi cell, clipped to the room and to a max_radius disc, minus tables; density = 1 / area.
    Coincident people (closer than 1e-6 m) share one cell. A free raster cell takes the density of the nearest
    person within max_radius."""

    name = "voronoi"

    def __init__(self, room: Room, max_radius_m: float = 2.0):
        self.room, self.radius = room, max_radius_m

    def person_densities(self, points: Sequence[Point]) -> list[float]:
        return self._cells(points)[0]

    def _cells(self, points: Sequence[Point]) -> tuple[list[float], list[list[Point]]]:
        room, R = self.room, self.radius
        pts = [(float(x), float(y)) for x, y in points]
        out, polys = [], []
        n = len(pts)
        reach_all = (2 * R + 1e-9) ** 2
        for i, (px, py) in enumerate(pts):
            poly = clip_rect(disc(px, py, R, 32), 0.0, 0.0, room.width, room.depth)
            reach2 = max((vx - px) ** 2 + (vy - py) ** 2 for vx, vy in poly) if poly else 0.0
            same = 1
            # the neighbours within 2R (= Buckets.near(p, 2R)), nearest first
            nbrs = []
            for j in range(n):
                if j != i:
                    qx, qy = pts[j]
                    d2 = (qx - px) ** 2 + (qy - py) ** 2
                    if d2 <= reach_all:
                        nbrs.append((d2, j))
            nbrs.sort()
            for d2, j in nbrs:
                if d2 < 1e-12:
                    same += 1
                    continue
                if d2 > 4 * reach2:
                    break
                qx, qy = pts[j]
                # keep the side nearer to p: (q - p) . x <= (|q|^2 - |p|^2) / 2
                clipped = clip_halfplane(poly, qx - px, qy - py, (qx * qx + qy * qy - px * px - py * py) / 2)
                if len(clipped) != len(poly) or clipped != poly:
                    poly = clipped
                    if not poly:
                        break
                    reach2 = max((vx - px) ** 2 + (vy - py) ** 2 for vx, vy in poly)
            out.append(same / max(0.01, free_area(poly, room)))
            polys.append(poly)
        return out, polys

    def analyze(self, points: Sequence[Point], threshold: float) -> Result:
        room = self.room
        pts = _inside(points, room)
        r = raster(room, field_cell(room))
        flat = [0.0] * (r.rows * r.cols)
        if pts:
            # Each free cell takes the density of its nearest person within the radius. The cells nearest to a
            # person are exactly those inside its Voronoi cell, so each person fills the free cells whose centres
            # lie inside its polygon, row by row (a convex polygon cuts each row in one interval). Ruling: the cell
            # is cut to the inscribed 32-gon, so a centre in the 1 cm sliver between it and the 2 m circle stays 0.
            dens, polys = self._cells(pts)
            cell, cols, rows, free = r.cell, r.cols, r.rows, r.free
            for k, poly in enumerate(polys):
                if len(poly) < 3:
                    continue
                ys = [v[1] for v in poly]
                iy0 = max(0, math.ceil(min(ys) / cell - 0.5))
                iy1 = min(rows - 1, math.floor(max(ys) / cell - 0.5))
                edges = list(zip(poly, poly[1:] + poly[:1]))
                val = dens[k]
                for iy in range(iy0, iy1 + 1):
                    cy = (iy + 0.5) * cell
                    xl, xr = math.inf, -math.inf
                    for (x0, y0), (x1, y1) in edges:
                        if (y0 <= cy <= y1) or (y1 <= cy <= y0):
                            if y0 == y1:
                                xa, xb = min(x0, x1), max(x0, x1)
                            else:
                                xa = xb = x0 + (cy - y0) * (x1 - x0) / (y1 - y0)
                            xl, xr = min(xl, xa), max(xr, xb)
                    if xl > xr:
                        continue
                    ix0 = max(0, math.ceil(xl / cell - 0.5))
                    ix1 = min(cols - 1, math.floor(xr / cell - 0.5))
                    base = iy * cols
                    for i in range(base + ix0, base + ix1 + 1):
                        if free[i]:
                            flat[i] = val
        grid = _to_rows(flat, r)
        return Result(self.name, r.cell, grid, regions(self.name, grid, r.cell, threshold, pts, room))


class KnnMethod:
    """k / (pi r^2) at each free cell centre, r the distance to the k-th nearest person (floored at 0.1 m);
    0 when fewer than k people lie within 3 m."""

    name = "knn"

    def __init__(self, room: Room, k: int = 4):
        self.room, self.k = room, int(k)

    def analyze(self, points: Sequence[Point], threshold: float) -> Result:
        room, k = self.room, self.k
        pts = _inside(points, room)
        r = raster(room, field_cell(room))
        flat = [0.0] * (r.rows * r.cols)
        if len(pts) >= k:
            # Buckets.nearest(c, k, 3.0) per cell, done per 1 m block of cells: the candidates are the people in the
            # blocks within n of it; any other person is at least n m from every cell centre of the block, so a
            # k-th distance within n m is exact. Cells not settled at n try n + 1, up to 3 m.
            b = Buckets(pts, 1.0)
            per = round(1.0 / r.cell)
            cols, rows, free, centres = r.cols, r.rows, r.free, r.centres
            # only blocks within 3 blocks of someone can hold a k-th distance within 3 m (a big, mostly empty venue)
            near = {(bx + dx, by + dy) for bx, by in b.cells for dx in range(-3, 4) for dy in range(-3, 4)}
            # people in the 7 x 7 blocks around each block (a row sum, then a column sum): a block with fewer than k
            # stays 0 at every n, so it is skipped (most of a big venue with a spread-out crowd)
            count = {c: len(v) for c, v in b.cells.items()}
            row7 = {(bx, by): sum(count.get((bx + d, by), 0) for d in range(-3, 4)) for bx, by in near}
            nb_x, nb_y = math.ceil(cols / per), math.ceil(rows / per)
            for bx, by in near:
                if not (0 <= bx < nb_x and 0 <= by < nb_y):
                    continue
                if sum(row7.get((bx, by + d), 0) for d in range(-3, 4)) < k:
                    continue
                pending = [iy * cols + ix for iy in range(by * per, min(rows, (by + 1) * per))
                           for ix in range(bx * per, min(cols, (bx + 1) * per)) if free[iy * cols + ix]]
                n = 1
                while pending and n <= 3:
                    cand = [pts[j] for dy in range(-n, n + 1) for dx in range(-n, n + 1)
                            for j in b.cells.get((bx + dx, by + dy), ())]
                    bound2 = float(n * n)
                    left = []
                    if len(cand) >= k:
                        for i in pending:
                            cx, cy = centres[i]
                            d2 = sorted([(x - cx) * (x - cx) + (y - cy) * (y - cy) for x, y in cand])[k - 1]
                            if d2 <= bound2 + 1e-9:
                                flat[i] = k / (math.pi * max(0.01, d2))
                            else:
                                left.append(i)
                    else:
                        left = pending
                    pending, n = left, n + 1
        grid = _to_rows(flat, r)
        return Result(self.name, r.cell, grid, regions(self.name, grid, r.cell, threshold, pts, room))


# ---------------------------------------------------------------------------------------------------------------

def build_method(name: str, room: Room, params: dict) -> Method:
    """A method with these parameters (the keys of its DEFAULTS entry)."""
    d = params
    if name in ("grid", "grid_1m"):
        return GridMethod(room, d["cell_m"], int(d["min_people"]), name=name)
    if name == "lab_grid":
        return GridMethod(room, d["cell_m"], people_needed(d["threshold"], d["cell_m"] ** 2),
                          fixed_threshold=d["threshold"], name="lab_grid")
    if name == "dbscan":
        return DbscanMethod(room, **d)
    if name == "combined":
        return CombinedMethod(room, **d)
    if name == "kde":
        return KdeMethod(room, **d)
    if name == "voronoi":
        return VoronoiMethod(room, **d)
    if name == "knn":
        return KnnMethod(room, **d)
    raise ValueError(f"unknown density method {name!r}")


def make_method(name: str, room: Room) -> Method:
    if name not in DEFAULTS:
        raise ValueError(f"unknown density method {name!r}")
    return build_method(name, room, DEFAULTS[name])
