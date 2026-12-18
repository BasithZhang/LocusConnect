"""Regenerate venues/nycu_festival/ (room.json + booths.json) from the user's venue-sim midterm layout.

    python scripts/make_nycu_festival.py [--venue-sim PATH] [--out venues/nycu_festival]

Reads (never writes) venue-sim: layouts/nycu-daxue-rd__midterm_uwb.json (lon/lat: main stage, 24 stalls,
2 entrances, 3 exits, 56 UWB anchors), venues/nycu-daxue-rd/meta.json (UTM zone and local origin), area.geojson
(the festival's walkable outline) and buildings.geojson (OpenStreetMap building outlines, drawn for context only).
The venue-sim folder is ../Simulation/venue-sim beside this repo, or LOCUSCONNECT_VENUE_SIM.

The Live demo works in metres with the origin at the top-left, x right, y down, and axis-aligned rectangles for
tables and presence strips. So: lon/lat -> UTM (pure Python, no pyproj) -> venue-sim's local metres -> turned by
ROTATE_DEG so the stall rows run along the axes -> y flipped -> shifted so the outline starts at MARGIN_M. The outline
is then snapped to horizontal and vertical edges (each vertex moves less than 1 m), so the walkable polygon's
complement is exactly a few rectangles (backend/demo_venue.py).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROTATE_DEG = 1.6            # the stall rows lean -1.5 deg in venue-sim's local frame (UTM grid north)
MARGIN_M = 0.0
SNAP_M = 0.1
BOOTH_REACH_M = 1.5         # venue-sim: visitors stand within this of a stall's open side
LAYOUT = "layouts/nycu-daxue-rd__midterm_uwb.json"
VENUE = "venues/nycu-daxue-rd"
NAME = "NYCU Daxue Rd festival (midterm)"
ATTRIBUTION = "Building outlines © OpenStreetMap contributors"

# The festival's stalls, made up (venue-sim gives only ids, popularity and dwell). In venue-sim order.
STALLS = [
    ("Bubble Tea Bar", "drinks", "Drinks"), ("Night Market Skewers", "food", "Food"),
    ("Robotics Club", "club", "Club"), ("Scallion Pancakes", "food", "Food"),
    ("Photo Booth", "fun", "Games & fun"), ("Esports Corner", "fun", "Games & fun"),
    ("Fried Chicken", "food", "Food"), ("Calligraphy Club", "club", "Club"),
    ("Ring Toss", "fun", "Games & fun"), ("Used Books", "shop", "Shop"),
    ("Taiwanese Shaved Ice", "food", "Food"), ("Guitar Club", "club", "Club"),
    ("Coffee Cart", "drinks", "Drinks"), ("Handmade Crafts", "shop", "Shop"),
    ("Dumplings", "food", "Food"), ("Board Games", "fun", "Games & fun"),
    ("Volunteer Society", "club", "Club"), ("Popcorn", "food", "Food"),
    ("Plant Swap", "shop", "Shop"), ("Lemon Juice", "drinks", "Drinks"),
    ("Dance Club", "club", "Club"), ("Balloon Darts", "fun", "Games & fun"),
    ("Pineapple Cakes", "food", "Food"), ("Fruit Tea", "drinks", "Drinks"),
]


AUDIENCE_DEPTH_M = 10.0     # the stage audience strip in front of the stage (venue-sim's front strip is 4 m deep)
AUDIENCE_SIDE_M = 4.0       # ... and this much wider than the stage on each side
# Stage shows (made up): 16 minutes in 20-minute slots; the Simulation plays the day 4x faster (backend/talks.py),
# so a show is 4 simulated minutes, like venue-sim's show from 120 s to 420 s.
SHOWS = [
    ("10:00", "10:16", "NYCU Dance Club", "Opening dance", "Welcome to the campus festival!", "歡迎來到校園園遊會！", "Selamat datang di festival kampus!"),
    ("10:20", "10:36", "Guitar Club", "Acoustic set", "We will play three songs for you.", "我們為大家演奏三首歌。", "Kami akan memainkan tiga lagu."),
    ("10:40", "10:56", "Student Band", "Rock hour", "Make some noise, Daxue Road!", "大學路，大聲一點！", "Ayo bersorak, Daxue Road!"),
    ("11:00", "11:16", "Magic Society", "Close-up magic", "Watch the card closely.", "請仔細看這張牌。", "Perhatikan kartu ini baik-baik."),
    ("11:20", "11:36", "A cappella Club", "Voices only", "No instruments, only voices.", "沒有樂器，只有人聲。", "Tanpa alat musik, hanya suara."),
    ("11:40", "11:56", "Festival team", "Lucky draw", "Check your ticket number!", "請確認你的抽獎號碼！", "Periksa nomor tiketmu!"),
]


def show_schedule():
    out = []
    for start, end, who, title, en, zh, id_ in SHOWS:
        out.append({"start": start, "end": end, "speaker": who, "startup": who, "title": title,
                    "captions": {"en": [en, "Thank you for watching!"], "zh": [zh, "謝謝觀看！"],
                                 "id": [id_, "Terima kasih sudah menonton!"]}})
    return out


# --------------------------------------------------------------------------- lon/lat -> UTM (Krueger series)
def utm(lon: float, lat: float, zone: int) -> tuple[float, float]:
    """WGS84 lon/lat -> UTM easting/northing (northern hemisphere), accurate to well under a millimetre here."""
    a, f, k0 = 6378137.0, 1 / 298.257223563, 0.9996
    n = f / (2 - f)
    A = a / (1 + n) * (1 + n * n / 4 + n ** 4 / 64)
    al = [n / 2 - 2 * n * n / 3 + 5 * n ** 3 / 16, 13 * n * n / 48 - 3 * n ** 3 / 5, 61 * n ** 3 / 240]
    phi, lam = math.radians(lat), math.radians(lon - (zone * 6 - 183))
    e = 2 * math.sqrt(n) / (1 + n)
    t = math.sinh(math.atanh(math.sin(phi)) - e * math.atanh(e * math.sin(phi)))
    xi, eta = math.atan2(t, math.cos(lam)), math.atanh(math.sin(lam) / math.sqrt(1 + t * t))
    E = eta + sum(al[j] * math.cos(2 * (j + 1) * xi) * math.sinh(2 * (j + 1) * eta) for j in range(3))
    N = xi + sum(al[j] * math.sin(2 * (j + 1) * xi) * math.cosh(2 * (j + 1) * eta) for j in range(3))
    return 500000.0 + k0 * A * E, k0 * A * N


class Frame:
    """venue-sim local metres (x east, y north, origin at the venue centre) <-> the Live demo frame."""

    def __init__(self, meta: dict):
        crs = meta["crs"]
        assert crs.startswith("EPSG:326"), "a northern UTM zone is expected"
        self.zone = int(crs[-2:])
        self.ox, self.oy = meta["local_origin_projected"]
        r = math.radians(ROTATE_DEG)
        self.c, self.s = math.cos(r), math.sin(r)
        self.dx = self.dy = 0.0

    def local(self, lon: float, lat: float) -> tuple[float, float]:
        e, n = utm(lon, lat, self.zone)
        return e - self.ox, n - self.oy

    def turn(self, x: float, y: float) -> tuple[float, float]:
        """Local metres -> turned and y-flipped (before the shift)."""
        return x * self.c - y * self.s, -(x * self.s + y * self.c)

    def demo(self, lon: float, lat: float) -> tuple[float, float]:
        x, y = self.turn(*self.local(lon, lat))
        return x + self.dx, y + self.dy


def snap_rectilinear(pts: list[tuple[float, float]]) -> list[list[float]]:
    """Make every edge horizontal or vertical: each edge keeps the orientation it is closest to, and the shared
    coordinate is the mean of its two ends (rounded to SNAP_M)."""
    ring = pts[:-1] if pts[0] == pts[-1] else pts
    n = len(ring)
    horiz = [abs(ring[(i + 1) % n][1] - ring[i][1]) <= abs(ring[(i + 1) % n][0] - ring[i][0]) for i in range(n)]
    coord = []
    for i in range(n):
        p, q = ring[i], ring[(i + 1) % n]
        v = (p[1] + q[1]) / 2 if horiz[i] else (p[0] + q[0]) / 2
        coord.append(round(v / SNAP_M) * SNAP_M)
    out = []
    for i in range(n):
        prev, cur = (i - 1) % n, i       # vertex i joins edge prev and edge cur
        if horiz[prev] == horiz[cur]:
            continue                     # a straight run: drop the middle vertex
        x = coord[prev] if not horiz[prev] else coord[cur]
        y = coord[prev] if horiz[prev] else coord[cur]
        out.append([round(x, 2), round(y, 2)])
    return out


def rect_corners(e: dict, fr: Frame):
    """Corners (local metres) of a venue-sim rect element [lon, lat, w, h, angle]."""
    lon, lat, w, h, *rot = e["rect"]
    cx, cy = fr.local(lon, lat)
    a = math.radians(rot[0] if rot else 0.0)
    ca, sa = math.cos(a), math.sin(a)
    out = []
    for px, py in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)):
        out.append((cx + px * ca - py * sa, cy + px * sa + py * ca))
    return out, (cx, cy), a


def bbox(pts):
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return [min(xs), min(ys), max(xs), max(ys)]


def r1(v):
    return round(v * 10) / 10


class Ground:
    """The NYCU Daxue Rd ground (venue-sim area.geojson) in the Live demo frame: the outline snapped to horizontal and
    vertical edges and shifted so it starts at MARGIN_M; `fr` maps lon/lat (and venue-sim local metres) into it."""

    def __init__(self, vs: Path):
        self.meta = json.loads((vs / VENUE / "meta.json").read_text(encoding="utf-8"))
        area = json.loads((vs / VENUE / "area.geojson").read_text(encoding="utf-8"))
        self.buildings_geo = json.loads((vs / VENUE / "buildings.geojson").read_text(encoding="utf-8"))
        fr = self.fr = Frame(self.meta)
        ring = [fr.turn(*fr.local(*p)) for p in area["features"][0]["geometry"]["coordinates"][0]]
        outer = snap_rectilinear(ring)
        x0, y0, _, _ = bbox(outer)
        fr.dx, fr.dy = MARGIN_M - x0, MARGIN_M - y0
        self.outer = [[round(x + fr.dx, 2), round(y + fr.dy, 2)] for x, y in outer]
        self.W = r1(max(p[0] for p in self.outer) + MARGIN_M)
        self.D = r1(max(p[1] for p in self.outer) + MARGIN_M)
        self.shift = max(min(math.hypot(q[0] - fr.dx - p[0], q[1] - fr.dy - p[1]) for p in ring) for q in self.outer)

    def demo_pts(self, local_pts):
        fr = self.fr
        return [(lambda q: (q[0] + fr.dx, q[1] + fr.dy))(fr.turn(*p)) for p in local_pts]

    def buildings(self):
        blds = []
        for f in self.buildings_geo["features"]:
            g = f["geometry"]
            polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
            for poly in polys:
                pts = [self.fr.demo(*p) for p in poly[0]]
                blds.append([[round(x, 1), round(y, 1)] for x, y in pts[:-1]])
        return blds

    def anchors(self, els):
        out = []
        for e in els:
            if e["type"] == "anchor":
                (x, y), = self.demo_pts([self.fr.local(*e["point"])]) if "point" in e else \
                    self.demo_pts([rect_corners(e, self.fr)[1]])
                out.append([r1(x), r1(y), float(e.get("height", 6.0))])
        return out


def make_doors(els, g: Ground) -> list[dict]:
    fr, outer, W, D, demo_pts = g.fr, g.outer, g.W, g.D, g.demo_pts
    # doors: a venue-sim entrance / exit is a strip across the outline; the door is its long side on the nearest
    # outline edge, which (snapped) is horizontal or vertical
    edges = [(outer[i], outer[(i + 1) % len(outer)]) for i in range(len(outer))]
    doors = []
    for e in [e for e in els if e["type"] in ("entrance", "exit")]:
        corners = demo_pts(rect_corners(e, fr)[0])
        cx, cy = sum(p[0] for p in corners) / 4, sum(p[1] for p in corners) / 4
        long_side = max(e["rect"][2], e["rect"][3])
        xs_, ys_ = [p[0] for p in corners], [p[1] for p in corners]
        along_x = max(xs_) - min(xs_) >= max(ys_) - min(ys_)     # the door's long side runs along x

        def dist(edge):
            (px, py), (qx, qy) = edge
            if py == qy:
                return abs(cy - py) + max(0.0, min(px, qx) - cx, cx - max(px, qx))
            return abs(cx - px) + max(0.0, min(py, qy) - cy, cy - max(py, qy))
        (px, py), (qx, qy) = min([ed for ed in edges if (ed[0][1] == ed[1][1]) == along_x], key=dist)
        if py == qy:                    # a horizontal edge: the floor is below (top wall) or above (bottom wall)
            inside = _inside(outer, cx, py + 0.5)
            wall, at, mid = ("top" if inside else "bottom"), py, cx
        else:
            inside = _inside(outer, px + 0.5, cy)
            wall, at, mid = ("left" if inside else "right"), px, cy
        lo_e, hi_e = (min(px, qx), max(px, qx)) if py == qy else (min(py, qy), max(py, qy))
        a0 = min(max(mid - long_side / 2, lo_e), hi_e - long_side)   # kept on its edge
        span = [r1(a0), r1(a0 + long_side)]
        door = {"wall": wall, "span": span, "role": "entrance" if e["type"] == "entrance" else "exit"}
        edge_at = {"top": 0.0, "left": 0.0, "bottom": float(D), "right": float(W)}[wall]
        if abs(at - edge_at) > 1e-6:
            door["at"] = r1(at)
        doors.append(door)
    return doors


def front_strip(e: dict, table: list, g: Ground) -> list:
    """The presence strip in front of a venue-sim booth: BOOTH_REACH_M deep on its open "front", the -y side before
    the element's own rotation, as an axis-aligned rectangle beside the (demo-frame) table."""
    _, (lcx, lcy), ang = rect_corners(e, g.fr)
    h = e["rect"][3]
    fx, fy = 0.0, -(h / 2 + BOOTH_REACH_M / 2)
    ca, sa = math.cos(ang), math.sin(ang)
    (fcx, fcy), = g.demo_pts([(lcx + fx * ca - fy * sa, lcy + fx * sa + fy * ca)])
    tcx, tcy = (table[0] + table[2]) / 2, (table[1] + table[3]) / 2
    if abs(fcx - tcx) > abs(fcy - tcy):       # the strip is left or right of the table
        return [table[2], table[1], r1(table[2] + BOOTH_REACH_M), table[3]] if fcx > tcx else \
            [r1(table[0] - BOOTH_REACH_M), table[1], table[0], table[3]]
    return [table[0], table[3], table[2], r1(table[3] + BOOTH_REACH_M)] if fcy > tcy else \
        [table[0], r1(table[1] - BOOTH_REACH_M), table[2], table[1]]


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--venue-sim", default=os.environ.get("LOCUSCONNECT_VENUE_SIM")
                    or str(ROOT.parent / "Simulation" / "venue-sim"))
    ap.add_argument("--out", default=str(ROOT / "venues" / "nycu_festival"))
    a = ap.parse_args(argv)
    vs = Path(a.venue_sim)
    layout = json.loads((vs / LAYOUT).read_text(encoding="utf-8"))
    g = Ground(vs)
    fr, outer, W, D, meta, shift = g.fr, g.outer, g.W, g.D, g.meta, g.shift
    demo_pts = g.demo_pts

    els = layout["elements"]
    stage_e = next(e for e in els if e["type"] == "stage")
    stage = [r1(v) for v in bbox(demo_pts(rect_corners(stage_e, fr)[0]))]
    doors = make_doors(els, g)

    booths = {}
    for i, e in enumerate([e for e in els if e["type"] == "booth"]):
        table = [r1(v) for v in bbox(demo_pts(rect_corners(e, fr)[0]))]
        area = front_strip(e, table, g)
        name, cat, label = STALLS[i]
        bid = f"stall_{i + 1:02d}"
        lo, hi = e.get("dwell_s", [20, 60])
        booths[bid] = {
            "name": name, "category": cat, "category_label": label,
            "description": f"Festival stall {i + 1} on the Daxue Rd stall row (made up for the demo; venue-sim "
                           f"{e['id']}, popularity {e.get('popularity', 1)}, visits of {lo}-{hi} s).",
            "demos": [], "offer": "", "table": table, "area": area,
            "popularity": float(e.get("popularity", 1)),
            "team": "Students of the campus festival (made up).",
            "highlights": [f"{label} stall", f"Visitors usually stay {lo}-{hi} s"], "tags": [cat, "festival"],
        }

    tidy_stalls(booths, outer, W, D)

    # the main stage is the "booth" with the shows (room.json pitch_booth): its table is the stage, its presence strip
    # the audience in front of it (the stage's front faces the stall row's end, -y in this frame)
    sx0, sy0, sx1, sy1 = stage
    booths = {"main_stage": {
        "name": "Main stage", "category": "stage", "category_label": "Stage shows",
        "description": "The festival's main stage: a show every 20 minutes (made up for the demo).",
        "demos": [], "offer": "", "table": stage,
        "area": [r1(sx0 - AUDIENCE_SIDE_M), r1(sy0 - AUDIENCE_DEPTH_M), r1(sx1 + AUDIENCE_SIDE_M), sy0],
        "popularity": 3.0, "team": "Student clubs (made up).",
        "highlights": ["A show every 20 minutes", "Dance, music, magic and a lucky draw"], "tags": ["stage", "shows"],
        "schedule": show_schedule()}, **booths}

    anchors = g.anchors(els)
    blds = g.buildings()

    room = {
        "name": NAME,
        "width": float(W), "depth": float(D), "height": 20.0,
        "outdoor": True,
        "doors": doors,
        "pitch_booth": "main_stage",
        "walkable": {"outer": outer, "holes": []},
        "buildings": blds,
        "attribution": ATTRIBUTION,
        "areas": _areas(outer, stage),
        "anchors": anchors,
        "presence": {"enter_s": 4, "leave_s": 3, "leave_margin_m": 0.5},
        # measured with the server: the simulator keeps 20 Hz up to ~150 people (Crowded at 200), ~5 Hz at 225, ~2.5 at 300
        "crowd": {"default_max": 200, "max_cap": 300},
        "edit": "booths",
        "alignment": {},
        "source": {"venue_sim_layout": LAYOUT, "scenario": "scenarios/nycu__midterm_event.json",
                   "crs": meta["crs"], "local_origin_projected": meta["local_origin_projected"],
                   "rotate_deg": ROTATE_DEG, "shift_m": [round(fr.dx, 3), round(fr.dy, 3)],
                   "note": "venue-sim local metres -> turned by rotate_deg, y flipped, shifted; outline snapped to "
                           "horizontal and vertical edges. Regenerate with scripts/make_nycu_festival.py."},
    }
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "room.json").write_text(json.dumps(room, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "booths.json").write_text(json.dumps(
        {"note": "NYCU Daxue Rd campus festival stalls (made-up names) from venue-sim's midterm layout; table and "
                 "area are [x0,y0,x1,y1] in metres. " + ATTRIBUTION + " (room.json buildings).",
         "booths": booths}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{out}: {W} m x {D} m, {len(booths)} stalls, {len(doors)} doors, {len(anchors)} anchors, "
          f"{len(blds)} buildings, outline {len(outer)} corners (moved up to {shift:.2f} m by the snapping)")


AISLE_M, CLOSED_GAP_M = 0.9, 0.4


def _facing_gap(a, b):
    """(gap, axis, a is before b) when rects a and b face each other across a gap along x or y, else None."""
    if min(a[3], b[3]) - max(a[1], b[1]) > 1e-6:           # overlapping rows: a gap along x
        if a[2] <= b[0] + 1e-6:
            return b[0] - a[2], 0, True
        if b[2] <= a[0] + 1e-6:
            return a[0] - b[2], 0, False
    if min(a[2], b[2]) - max(a[0], b[0]) > 1e-6:
        if a[3] <= b[1] + 1e-6:
            return b[1] - a[3], 1, True
        if b[3] <= a[1] + 1e-6:
            return a[1] - b[3], 1, False
    return None


def tidy_stalls(booths: dict, outer, W: float, D: float) -> None:
    """venue-sim leaves 0.5-0.8 m between a stall and the ground's edge, and between neighbouring stalls: too narrow
    to be an aisle, wide enough to be planned as one (the planner warns). Push a stall flush against the edge, and
    widen neighbours until 0.4 m is left (a gap nobody walks through). Visitor strips move with their table."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from backend.demo_venue import complement_rects
    edge = [(r.x0, r.y0, r.x1, r.y1) for r in complement_rects(outer, [], W, D)]
    edge += [(-1.0, -1.0, W + 1, 0.0), (-1.0, D, W + 1, D + 1), (-1.0, -1.0, 0.0, D + 1), (W, -1.0, W + 1, D + 1)]
    for b in booths.values():
        t, ar = b["table"], b["area"]
        for o in edge:
            f = _facing_gap(t, o)
            if f is None or not 1e-6 < f[0] < AISLE_M:
                continue
            gap, axis, before = f
            d = gap if before else -gap
            for r in (t, ar):
                r[axis] = r1(r[axis] + d)
                r[axis + 2] = r1(r[axis + 2] + d)
    ids = list(booths)
    for i, p in enumerate(ids):
        for q in ids[i + 1:]:
            a, c = booths[p]["table"], booths[q]["table"]
            f = _facing_gap(a, c)
            if f is None or not CLOSED_GAP_M + 1e-6 < f[0] < AISLE_M:
                continue
            gap, axis, before = f
            grow = (gap - CLOSED_GAP_M) / 2
            lo, hi = (a, c) if before else (c, a)
            lo[axis + 2] = r1(lo[axis + 2] + grow)
            hi[axis] = r1(hi[axis] - grow)
    for b in booths.values():                # the strip spans its table's (possibly wider) side
        t, ar = b["table"], b["area"]
        if ar[1] >= t[3] - 1e-6 or ar[3] <= t[1] + 1e-6:
            ar[0], ar[2] = t[0], t[2]
        else:
            ar[1], ar[3] = t[1], t[3]


def _inside(poly, x, y) -> bool:
    c = False
    n = len(poly)
    for i in range(n):
        (x1, y1), (x2, y2) = poly[i], poly[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            c = not c
    return c


def _areas(outer, stage):
    """Named parts of the outline for the organizer's alerts ("Crowded near the Stage plaza")."""
    xs = sorted({p[0] for p in outer})
    ys = sorted({p[1] for p in outer})
    sx0, sy0, sx1, sy1 = stage
    return [
        {"name": "Stage plaza", "rect": [r1(sx0 - 12), r1(sy0 - 12), r1(sx1 + 12), r1(sy1 + 12)]},
        {"name": "West walkway", "rect": [xs[0], ys[-3] if len(ys) > 2 else ys[0], r1(sx0 - 12), ys[-1]]},
        {"name": "North plaza", "rect": [xs[-3] if len(xs) > 2 else xs[0], ys[0], xs[-1], r1(ys[0] + 25)]},
    ]


if __name__ == "__main__":
    main()
