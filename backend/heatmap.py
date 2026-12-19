"""Per-tag dwell heatmap, thinned path trail, and crowd density for the Live demo.

Grids are row-major: grid[iy][ix], iy = floor(y / cell), ix = floor(x / cell). Points outside the
room are ignored. Dwell samples and path points older than `keep_s` (measured against the clock
passed to `prune`, or the newest time seen) are dropped.
"""
from __future__ import annotations

import math
from collections import deque

PATH_STEP_S = 0.5
DWELL_MERGE_S = 0.5   # dwell samples in one cell within this are kept as one entry


def _dims(width: float, depth: float, cell: float) -> tuple[int, int]:
    return math.ceil(depth / cell - 1e-9), math.ceil(width / cell - 1e-9)  # rows, cols


def _index(x: float, y: float, width: float, depth: float, cell: float, rows: int, cols: int):
    if not (math.isfinite(x) and math.isfinite(y)) or not (0 <= x <= width and 0 <= y <= depth):
        return None
    return min(rows - 1, int(y // cell)), min(cols - 1, int(x // cell))


class TrailMap:
    def __init__(self, width: float, depth: float, cell: float = 0.25, keep_s: float = 1800):
        self.width, self.depth, self.cell, self.keep_s = width, depth, cell, keep_s
        self.rows, self.cols = _dims(width, depth, cell)
        self._dwell: dict[str, deque] = {}   # tag -> (t, iy, ix, dt), oldest first
        self._path: dict[str, deque] = {}    # tag -> (t, x, y), thinned
        self._clock = 0.0
        self.cleared = 0                     # counts clear(), so a reader knows its copy is stale
        self._total = [[0.0] * self.cols for _ in range(self.rows)]   # everyone's dwell, updated sample by sample

    def add(self, tag: str, x: float, y: float, dt: float, t: float | None = None) -> None:
        """Add `dt` seconds of dwell at (x, y). `t` stamps it (default: an internal clock advanced by dt)."""
        idx = _index(x, y, self.width, self.depth, self.cell, self.rows, self.cols)
        if t is None:
            t = self._clock + dt
        self._clock = max(self._clock, t)
        if idx is None:
            return
        self._total[idx[0]][idx[1]] += dt
        dq = self._dwell.setdefault(tag, deque())
        last = dq[-1] if dq else None
        if last is not None and last[1] == idx[0] and last[2] == idx[1] and t - last[0] < DWELL_MERGE_S:
            dq[-1] = (last[0], last[1], last[2], last[3] + dt)   # same cell within DWELL_MERGE_S: one entry, so
        else:                                                    # memory does not grow with the frame rate
            dq.append((t, idx[0], idx[1], dt))
        path = self._path.setdefault(tag, deque())
        if not path or t - path[-1][0] >= PATH_STEP_S - 1e-9:
            path.append((t, x, y))
        self.prune(self._clock, tag)

    def prune(self, now: float | None = None, tag: str | None = None) -> None:
        """Drop everything older than now - keep_s (all tags, or just `tag`)."""
        now = self._clock if now is None else now
        cut = now - self.keep_s
        for store in (self._dwell, self._path):
            for k in ([tag] if tag is not None else list(store)):
                dq = store.get(k)
                if dq is None:
                    continue
                while dq and dq[0][0] < cut:
                    old = dq.popleft()
                    if store is self._dwell:
                        row = self._total[old[1]]
                        row[old[2]] = max(0.0, row[old[2]] - old[3])
                if not dq:
                    del store[k]

    def grid(self, tag: str) -> list[list[float]]:
        g = [[0.0] * self.cols for _ in range(self.rows)]
        for _, iy, ix, dt in self._dwell.get(tag, ()):
            g[iy][ix] += dt
        return g

    def grid_all(self) -> list[list[float]]:
        """Person-seconds per cell of everybody seen in the last keep_s, people who left included."""
        return [list(row) for row in self._total]

    def path(self, tag: str) -> list[list[float]]:
        return [[x, y, t] for t, x, y in self._path.get(tag, ())]

    def trails(self) -> dict[str, list[tuple[float, float, float]]]:
        return {tag: list(p) for tag, p in self._path.items() if p}

    def clear(self) -> None:
        self._dwell.clear()
        self._path.clear()
        self.cleared += 1
        self._total = [[0.0] * self.cols for _ in range(self.rows)]
        self._clock = 0.0


def trail_lines(points, since: float, step: float, gap_s: float = 3.0, jump_m: float = 2.0) -> list[list[float]]:
    """A trail [(x, y, t)] (oldest first) as lines to draw: flat [x0, y0, x1, y1, ...] lists, points nearer than `step`
    to the last kept one left out, a new line after a gap in time or a jump."""
    out: list[list[float]] = []
    line: list[float] = []
    prev = None
    for x, y, t in points:
        if t < since:
            continue
        if prev is None or t - prev[2] > gap_s or math.hypot(x - prev[0], y - prev[1]) > jump_m:
            line = [round(x, 2), round(y, 2)]
            out.append(line)
        elif math.hypot(x - line[-2], y - line[-1]) >= step:
            line += [round(x, 2), round(y, 2)]
        prev = (x, y, t)
    return [ln for ln in out if len(ln) > 2]


HEAT_CELLS_MAX = 12000


def map_cell(width: float, depth: float, least: float = 0.5) -> float:
    """A heat grid cell for a room: `least` (0.5 m, or 0.25 m for a trail) in a classroom; 1 or 2 m for a big venue,
    so a grid stays under HEAT_CELLS_MAX cells (a 180 m festival ground: 2 m)."""
    for c in (least, 0.5, 1.0, 2.0):
        if c >= least and (width / c) * (depth / c) <= HEAT_CELLS_MAX:
            return c
    return 4.0


def crowd_grid(fixes, width: float, depth: float, cell: float = 0.5) -> list[list[float]]:
    """Persons per m2 per cell from objects with .x/.y (a list, or a dict of them)."""
    rows, cols = _dims(width, depth, cell)
    g = [[0.0] * cols for _ in range(rows)]
    items = fixes.values() if isinstance(fixes, dict) else fixes
    for f in items:
        idx = _index(f.x, f.y, width, depth, cell, rows, cols)
        if idx is not None:
            g[idx[0]][idx[1]] += 1.0 / (cell * cell)
    return g
