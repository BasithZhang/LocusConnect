"""Regenerate venues/nycu_grid/ (room.json + booths.json): the NYCU Daxue Rd expo with booths in rows, columns and
blocks, from the user's venue-sim midterm layout.

    python scripts/make_nycu_grid.py [--venue-sim PATH] [--out venues/nycu_grid]

Reads (never writes) venue-sim: layouts/nycu-daxue-rd__midterm_nycu_uwb.json (lon/lat: main stage, 79 booths of
6.1 x 6.1 m -- 48 "island" and 31 "endcap" -- 14 walkways, 5 entrances, 5 exits, 55 UWB anchors; its scenario is
scenarios/studio_nycu-daxue-rd__midterm_nycu_uwb.json) and the same ground as the festival (venues/nycu-daxue-rd:
meta.json, area.geojson, buildings.geojson). The frame, outline, doors, anchors and buildings come from
scripts/make_nycu_festival.py, so both NYCU layouts share one ground.

Walkable area: the layout has "walkways_only": false, so in venue-sim people walk on the whole ground
(area.geojson) minus the booths; its walkways are 5 m wide drawing guides that all lie on that ground. The same here:
the festival's snapped outline minus the booth tables (the tables are solid, backend/demo_venue.py).

Zones: the booths stand in blocks between the walkways -- back-to-back pairs of rows, or a single row. Booths whose
tables touch, or that stand in the same row less than BLOCK_GAP_M apart, form a block. The blocks are lettered
east first, north to south (A-G), then the two west rows (H, I). Each booth keeps venue-sim's number and is named
"<block><number> · <name>" (venue-sim booth_41 in Block C is "C41 · ..."), so booth lists, alerts and reports carry
the zone, and the numbers match venue-sim's maps, without a new field the phone and exhibitor pages would need to
learn. Each block is also a named area of room.json "areas" (the block and half the aisle around it, "zone": true),
so an alert between booths reads "Crowded near Block F · Food court" and the organizer's map labels the block. The doors keep venue-sim's order, so "Entrance 3" is its
In 3 and "Exit 4" its Out 4. The stage's audience area is the ground within AUDIENCE_M of the stage, like
venue-sim's (a rectangle here).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_nycu_festival import (ATTRIBUTION, ROOT, ROTATE_DEG, Ground, bbox, front_strip,  # noqa: E402
                                make_doors, r1, rect_corners, show_schedule, tidy_stalls)

LAYOUT = "layouts/nycu-daxue-rd__midterm_nycu_uwb.json"
SCENARIO = "scenarios/studio_nycu-daxue-rd__midterm_nycu_uwb.json"
NAME = "NYCU Daxue Rd expo (midterm, booth rows)"
BLOCK_GAP_M = 6.0           # booths in one row closer than this are one block
AISLE_HALF_M = 2.5          # a block's named area reaches this far into the walkways around it (half a 5 m walkway)
WEST_X = 100.0              # blocks west of this are the west rows
AUDIENCE_M = 10.0           # venue-sim's stage audience: the ground within 10 m of the stage

# The blocks' themes (made up; venue-sim gives only ids, popularity and dwell): (theme, category, label, names).
# Names go to a block's booths in venue-sim order.
BLOCKS = {
    "A": ("Welcome", "info", "Welcome & sponsors",
          ["Information Desk", "Lost & Found", "Sponsor Lounge", "Campus Tours"]),
    "B": ("Startups", "startup", "Startups",
          ["EdgeSense AI", "GreenGrid Energy", "MedTrack Wearables", "Drone Delivery Lab", "SmartFarm IoT",
           "ChipForge"]),
    "C": ("Research labs", "lab", "Research labs",
          ["Fog Computing Lab", "Robotics Lab", "Quantum Optics Lab", "Biomedical Imaging Lab", "6G Networks Lab",
           "Semiconductor Lab", "HCI Lab", "Smart Mobility Lab"]),
    "D": ("Departments", "dept", "Departments",
          ["Computer Science", "Electrical Engineering", "Electronics", "Photonics", "Applied Mathematics",
           "Materials Science", "Mechanical Engineering", "Civil Engineering", "Biological Science",
           "Management Science", "Communication & Culture", "Foreign Languages"]),
    "E": ("Clubs", "club", "Clubs",
          ["Robotics Club", "Calligraphy Club", "Guitar Club", "Dance Club", "Photography Club", "Chess Club",
           "Volunteer Society", "Hiking Club", "Astronomy Club", "Debate Club", "Film Society", "Magic Society"]),
    "F": ("Food court", "food", "Food",
          ["Night Market Skewers", "Scallion Pancakes", "Fried Chicken", "Dumplings", "Popcorn", "Beef Noodles",
           "Gua Bao", "Oyster Omelette", "Rice Balls", "Braised Pork Rice", "Hot Pot Cups", "Grilled Squid",
           "Sweet Potato Balls", "Stinky Tofu", "Pineapple Cakes"]),
    "G": ("Drinks & desserts", "drinks", "Drinks & desserts",
          ["Bubble Tea Bar", "Coffee Cart", "Lemon Juice", "Fruit Tea", "Shaved Ice", "Soy Milk", "Mango Smoothies"]),
    "H": ("Games & fun", "fun", "Games & fun",
          ["Photo Booth", "Esports Corner", "Ring Toss", "Board Games", "Balloon Darts", "VR Arcade", "Claw Machine"]),
    "I": ("Crafts & shop", "shop", "Crafts & shop",
          ["Used Books", "Handmade Crafts", "Plant Swap", "NYCU Souvenirs", "Stickers & Prints", "Thrift Corner",
           "Leather Workshop", "Pottery Corner"]),
}


def _touch(a, b, gap=0.3) -> bool:
    return a[0] <= b[2] + gap and b[0] <= a[2] + gap and a[1] <= b[3] + gap and b[1] <= a[3] + gap


def _same_row(a, b) -> bool:
    return min(a[3], b[3]) - max(a[1], b[1]) > 3.0 and max(a[0] - b[2], b[0] - a[2]) < BLOCK_GAP_M


def _bb(tables, idx):
    return bbox([(tables[i][0], tables[i][1]) for i in idx] + [(tables[i][2], tables[i][3]) for i in idx])


def find_blocks(tables: list[list[float]]) -> list[list[int]]:
    """Indices of the booths of each block (touching tables, or the same row less than BLOCK_GAP_M apart), in
    letter order: east blocks north to south, then west blocks north to south."""
    parent = list(range(len(tables)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i, a in enumerate(tables):
        for j in range(i + 1, len(tables)):
            if _touch(a, tables[j]) or _same_row(a, tables[j]):
                parent[root(i)] = root(j)
    groups: dict[int, list[int]] = {}
    for i in range(len(tables)):
        groups.setdefault(root(i), []).append(i)

    def key(idx):
        bb = _bb(tables, idx)
        return ((bb[0] + bb[2]) / 2 < WEST_X, bb[1])
    return sorted(groups.values(), key=key)


def _clusters(values: list[float], tol: float = 1.0) -> dict[float, float]:
    """Each value -> the mean of its cluster (sorted values less than tol apart)."""
    out, run = {}, []
    for v in sorted(values) + [float("inf")]:
        if run and v - run[-1] > tol:
            m = r1(sum(run) / len(run))
            out.update({u: m for u in run})
            run = []
        run.append(v)
    return out


def snap_block(tables: list[list[float]], idx: list[int]) -> None:
    """Line a block's tables up: one x per column and one y per row (the source's differ by 0-0.1 m after the turn),
    sizes kept, so neighbours touch exactly instead of overlapping or leaving slivers."""
    xs = _clusters([tables[i][0] for i in idx])
    ys = _clusters([tables[i][1] for i in idx])
    for i in idx:
        t = tables[i]
        w, h = r1(t[2] - t[0]), r1(t[3] - t[1])
        x0, y0 = xs[t[0]], ys[t[1]]
        tables[i] = [x0, y0, r1(x0 + w), r1(y0 + h)]
    for i in idx:                        # neighbours in a row or column share the edge exactly
        for j in idx:
            a, b = tables[i], tables[j]
            if i != j and abs(b[0] - a[2]) < 0.35 and min(a[3], b[3]) > max(a[1], b[1]):
                b[0] = a[2]
            if i != j and abs(b[1] - a[3]) < 0.35 and min(a[2], b[2]) > max(a[0], b[0]):
                b[1] = a[3]


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--venue-sim", default=os.environ.get("LOCUSCONNECT_VENUE_SIM")
                    or str(ROOT.parent / "Simulation" / "venue-sim"))
    ap.add_argument("--out", default=str(ROOT / "venues" / "nycu_grid"))
    a = ap.parse_args(argv)
    vs = Path(a.venue_sim)
    layout = json.loads((vs / LAYOUT).read_text(encoding="utf-8"))
    g = Ground(vs)
    fr, outer, W, D = g.fr, g.outer, g.W, g.D
    els = layout["elements"]

    stage_e = next(e for e in els if e["type"] == "stage")
    stage = [r1(v) for v in bbox(g.demo_pts(rect_corners(stage_e, fr)[0]))]
    doors = make_doors(els, g)

    src = [e for e in els if e["type"] == "booth"]
    tables = [[r1(v) for v in bbox(g.demo_pts(rect_corners(e, fr)[0]))] for e in src]
    blocks = find_blocks(tables)
    if len(blocks) != len(BLOCKS):
        raise SystemExit(f"expected {len(BLOCKS)} blocks, found {len(blocks)}")
    for idx in blocks:
        snap_block(tables, idx)

    letter_of = {}
    areas = []
    for letter, idx in zip(BLOCKS, blocks):
        theme = BLOCKS[letter][0]
        if len(BLOCKS[letter][3]) != len(idx):
            raise SystemExit(f"block {letter}: {len(idx)} booths, {len(BLOCKS[letter][3])} names")
        for k, i in enumerate(sorted(idx)):
            letter_of[i] = (letter, k)
        bb = _bb(tables, idx)
        areas.append({"name": f"Block {letter} · {theme}", "zone": True,
                      "rect": [r1(max(0.0, bb[0] - AISLE_HALF_M)), r1(max(0.0, bb[1] - AISLE_HALF_M)),
                               r1(min(W, bb[2] + AISLE_HALF_M)), r1(min(D, bb[3] + AISLE_HALF_M))]})

    booths = {}
    for i, e in enumerate(src):
        letter, k = letter_of[i]
        theme, cat, label, names = BLOCKS[letter]
        num = int(e["id"].split("_")[-1])
        table = list(tables[i])
        lo, hi = e.get("dwell_s", [20, 60])
        kind = e.get("kind", "island")
        open_sides = ", ".join(e.get("open", ["front"]))
        booths[f"booth_{num:02d}"] = {
            "name": f"{letter}{num} · {names[k]}", "category": cat, "category_label": label,
            "description": f"Booth {num} in Block {letter} ({theme.lower()}) of the NYCU Daxue Rd expo (made up for "
                           f"the demo; venue-sim {e['id']}, an {kind} booth open at the {open_sides}, popularity "
                           f"{e.get('popularity', 1)}, visits of {lo}-{hi} s).",
            "demos": [], "offer": "", "table": table, "area": front_strip(e, table, g),
            "popularity": float(e.get("popularity", 1)),
            "team": f"Block {letter}: {theme} (made up).",
            "highlights": [f"Block {letter} · {theme}", f"Visitors usually stay {lo}-{hi} s"],
            "tags": [cat, f"block-{letter.lower()}", "expo"],
        }
    booths = dict(sorted(booths.items(), key=lambda kv: (kv[1]["name"][0], int(kv[0].split("_")[1]))))

    tidy_stalls(booths, outer, W, D)

    sx0, sy0, sx1, sy1 = stage
    booths = {"main_stage": {
        "name": "Main stage", "category": "stage", "category_label": "Stage shows",
        "description": "The expo's main stage: a show every 20 minutes (made up for the demo).",
        "demos": [], "offer": "", "table": stage,
        "area": [r1(max(0.0, sx0 - AUDIENCE_M)), r1(max(0.0, sy0 - AUDIENCE_M)), r1(min(W, sx1 + AUDIENCE_M)),
                 r1(min(D, sy1 + AUDIENCE_M))],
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
        "areas": areas,
        "anchors": anchors,
        "presence": {"enter_s": 4, "leave_s": 3, "leave_margin_m": 0.5},
        "crowd": {"default_max": 200, "max_cap": 300},
        "edit": "booths",
        "alignment": {},
        "source": {"venue_sim_layout": LAYOUT, "scenario": SCENARIO,
                   "crs": g.meta["crs"], "local_origin_projected": g.meta["local_origin_projected"],
                   "rotate_deg": ROTATE_DEG, "shift_m": [round(fr.dx, 3), round(fr.dy, 3)],
                   "note": "venue-sim local metres -> turned by rotate_deg, y flipped, shifted; outline (the festival's "
                           "ground, area.geojson) snapped to horizontal and vertical edges; booth tables lined up per "
                           "block. Regenerate with scripts/make_nycu_grid.py."},
    }
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "room.json").write_text(json.dumps(room, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "booths.json").write_text(json.dumps(
        {"note": "NYCU Daxue Rd expo booths (made-up names) in blocks A-I, from venue-sim's midterm NYCU layout; "
                 "booth numbers are venue-sim's; table and area are [x0,y0,x1,y1] in metres. " + ATTRIBUTION +
                 " (room.json buildings).",
         "booths": booths}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{out}: {W} m x {D} m, {len(booths) - 1} booths in {len(blocks)} blocks + main stage, {len(doors)} doors, "
          f"{len(anchors)} anchors, {len(blds)} buildings")


if __name__ == "__main__":
    main()
