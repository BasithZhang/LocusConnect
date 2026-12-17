"""Aligning a UWB kit's own frame with the room (the alignment tool on the Live demo, organizer only).

A LEAPS / Qorvo kit reports x, y in its own frame: the origin is wherever the installer put it, the axes may point
any way and y may run up where the room's runs down. The room's frame is metres from the top-left corner, x right,
y down (backend/demo_venue.py). An Alignment (scale, flips, rotation, then shift) maps one onto the other; it is
saved per layout in room.json "alignment" under the key "uwb" and applied on the way in (backend/attendee.py
ingest) to every source whose name starts with "leaps" or "uwb" (APPLIED_PREFIXES). Test tags, the live simulator
and scripts send room coordinates already and are never moved. No saved alignment: the identity (nothing moves).

Presets put the kit's origin on the room centre or on one of the four anchors (installed in the corners). Auto-fit
tries every preset with the four 90-degree turns, with and without a y flip (that also covers an x flip), and shifts of
up to SHIFT_M around each, and keeps the one that puts the most points where a person can be (inside the room, not in
a table or the stage). Scale stays 1 unless no fit gets FIT_OK of the points in; then a few scales are tried too.
"""
from __future__ import annotations

import math

from backend.demo_venue import Alignment, DemoVenue

KEY = "uwb"
APPLIED_PREFIXES = ("leaps", "uwb")
SHIFT_M = 1.5
SHIFT_STEP = 0.25
SCALES = (0.85, 0.9, 0.95, 1.05, 1.1, 1.15)
FIT_OK = 0.9
SCALE_GAIN = 0.03            # a scale other than 1 must put this much more of the points in
MAX_POINTS = 5000
CELL = 0.05                  # the points are counted on a grid this fine
TIE = 0.01


def applies_to(source: str) -> bool:
    return source.startswith(APPLIED_PREFIXES)


def presets(venue: DemoVenue) -> list[dict]:
    out = [{"id": "centre", "label": "Room centre", "x": venue.width / 2, "y": venue.depth / 2}]
    for i, a in enumerate(venue.anchors[:4], start=1):
        out.append({"id": f"anchor{i}", "label": f"Anchor {i}", "x": float(a[0]), "y": float(a[1])})
    return out


def preset_alignment(venue: DemoVenue, preset: str, rotation_deg: float = 0.0, flip_y: bool = False,
                     shift=(0.0, 0.0), scale: float = 1.0) -> Alignment:
    p = next((p for p in presets(venue) if p["id"] == preset), None)
    if p is None:
        raise ValueError(f"Unknown preset {preset!r}.")
    return Alignment(dx=p["x"] + shift[0], dy=p["y"] + shift[1], rotation_deg=rotation_deg, flip_y=flip_y,
                     scale=scale)


def to_dict(a: Alignment, preset: str | None = None) -> dict:
    d = {"dx": round(a.dx, 4), "dy": round(a.dy, 4), "rotation_deg": round(a.rotation_deg, 3),
         "flip_x": a.flip_x, "flip_y": a.flip_y, "scale": round(a.scale, 4)}
    if preset:
        d["preset"] = preset
    return d


def from_dict(d: dict) -> Alignment:
    return Alignment.from_dict(d)


def inverse(a: Alignment, x: float, y: float) -> tuple[float, float]:
    """The kit point that `a` maps onto the room point (x, y)."""
    x, y = x - a.dx, y - a.dy
    r = math.radians(-a.rotation_deg)
    c, s = math.cos(r), math.sin(r)
    x, y = x * c - y * s, x * s + y * c
    if a.flip_y:
        y = -y
    if a.flip_x:
        x = -x
    return x / a.scale, y / a.scale


class _Counter:
    """Counts points in axis-aligned rectangles in O(1): a 2D prefix sum over a CELL grid (pure Python: the fog node
    never imports numpy)."""

    def __init__(self, pts):
        self.x0 = min(p[0] for p in pts) - CELL
        self.y0 = min(p[1] for p in pts) - CELL
        self.nx = int((max(p[0] for p in pts) - self.x0) / CELL) + 2
        self.ny = int((max(p[1] for p in pts) - self.y0) / CELL) + 2
        g = [[0] * (self.nx + 1) for _ in range(self.ny + 1)]
        for x, y in pts:
            g[int((y - self.y0) / CELL) + 1][int((x - self.x0) / CELL) + 1] += 1
        for j in range(1, self.ny + 1):
            row, up = g[j], g[j - 1]
            acc = 0
            for i in range(1, self.nx + 1):
                acc += row[i]
                row[i] = acc + up[i]
        self.s = g

    def _ix(self, v, o, n):
        return max(0, min(n, int(round((v - o) / CELL))))

    def count(self, x0, x1, y0, y1) -> int:
        i0, i1 = self._ix(x0, self.x0, self.nx), self._ix(x1, self.x0, self.nx)
        j0, j1 = self._ix(y0, self.y0, self.ny), self._ix(y1, self.y0, self.ny)
        if i1 <= i0 or j1 <= j0:
            return 0
        s = self.s
        return s[j1][i1] - s[j0][i1] - s[j1][i0] + s[j0][i0]


def _inside(c: _Counter, n: int, tx: float, ty: float, venue: DemoVenue) -> float:
    """Share of the points, moved by (tx, ty), inside the room and outside every obstacle (obstacles do not overlap)."""
    k = c.count(-tx, venue.width - tx, -ty, venue.depth - ty)
    for r in venue.obstacles:
        k -= c.count(r.x0 - tx, r.x1 - tx, r.y0 - ty, r.y1 - ty)
    return max(0, k) / n


def auto_fit(points, venue: DemoVenue) -> dict:
    """{"best": candidate, "candidates": [up to 8, best first], "ambiguous": bool}. A candidate is
    {"preset", "rotation_deg", "flip_y", "shift": [sx, sy], "scale", "inside", "alignment": to_dict(...)}."""
    pts = [(float(x), float(y)) for x, y in points if math.isfinite(x) and math.isfinite(y)]
    if len(pts) < 3:
        raise ValueError("Auto-fit needs a recording with at least 3 points.")
    step = max(1, len(pts) // MAX_POINTS)
    p = pts[::step]
    k = int(round(SHIFT_M / SHIFT_STEP))
    grid = sorted(((i * SHIFT_STEP, j * SHIFT_STEP) for i in range(-k, k + 1) for j in range(-k, k + 1)),
                  key=lambda g: math.hypot(*g))          # the smallest shift first: it wins a tie

    def search(scale: float) -> list[dict]:
        found = []
        for rot in (0, 90, 180, 270):
            for flip in (False, True):
                a = Alignment(rotation_deg=rot, flip_y=flip, scale=scale)
                c = _Counter([a.apply(x, y) for x, y in p])
                for pr in presets(venue):
                    top, sx, sy = -1.0, 0.0, 0.0
                    for gx, gy in grid:
                        v = _inside(c, len(p), pr["x"] + gx, pr["y"] + gy, venue)
                        if v > top + 1e-9:
                            top, sx, sy = v, gx, gy
                    al = preset_alignment(venue, pr["id"], rot, flip, (sx, sy), scale)
                    found.append({"preset": pr["id"], "rotation_deg": rot, "flip_y": flip, "shift": [sx, sy],
                                  "scale": scale, "inside": round(float(top), 4),
                                  "alignment": to_dict(al, pr["id"])})
        return found

    cands = search(1.0)
    best1 = max(c["inside"] for c in cands)
    if best1 < FIT_OK:
        more = [c for sc in SCALES for c in search(sc)]
        if more and max(c["inside"] for c in more) >= best1 + SCALE_GAIN:
            cands += more
    order = {pr["id"]: i for i, pr in enumerate(presets(venue))}
    cands.sort(key=lambda c: (-c["inside"], abs(c["scale"] - 1.0), math.hypot(*c["shift"]), order[c["preset"]],
                              c["rotation_deg"], c["flip_y"]))
    best = cands[0]
    rivals = [c for c in cands[1:] if c["inside"] >= best["inside"] - TIE
              and (c["rotation_deg"], c["flip_y"]) != (best["rotation_deg"], best["flip_y"])]
    return {"best": best, "candidates": cands[:8], "ambiguous": bool(rivals), "points": len(pts)}
