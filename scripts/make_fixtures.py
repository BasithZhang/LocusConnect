"""Write the 20-case controlled catalog for the 1 m x 1 m cell rule.

    python scripts/make_fixtures.py

Outputs evaluation/fixtures.json (clean positions of every sampled frame, 9 frames at 2 Hz per case) and
evaluation/PLANNED_TEST_CATALOG.csv. The rule under test: a cell (floor(x), floor(y)) of the 12 m x 6 m lab alerts
when it holds at least 5 people (5 persons/m2). Reference counts are computed here with plain floor() arithmetic,
independently of backend/model.py; backend/fixtures.py then checks them against the production fog.
"""
import csv
import json
from math import floor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
THRESHOLD = 5
FRAMES = 9                      # frames 0-8, 0.5 s apart; the case is classified at frame 8
IDS = [f"tag_{n:02d}" for n in range(1, 6)]
PACK = ((-0.2, -0.2), (-0.2, 0.2), (0.2, -0.2), (0.2, 0.2), (0.0, 0.0))   # five people around a cell centre


def still(x, y):
    return [(0, x, y)]


def walk(x0, y0, x1, y1, start=0, end=8):
    return [(0, x0, y0), (start, x0, y0), (end, x1, y1)]


def packed(cx, cy, k):
    return cx + PACK[k][0], cy + PACK[k][1]


def at(keys, frame):
    """Linear interpolation between (frame, x, y) keyframes; holds the last position."""
    keys = sorted(keys)
    if frame >= keys[-1][0]:
        return keys[-1][1], keys[-1][2]
    for (f0, x0, y0), (f1, x1, y1) in zip(keys, keys[1:]):
        if f0 <= frame <= f1:
            w = 0 if f1 == f0 else (frame - f0) / (f1 - f0)
            return x0 + w * (x1 - x0), y0 + w * (y1 - y0)
    return keys[0][1], keys[0][2]


def gather(cx, cy, starts, arrive, depart=0):
    """Five people walk from `starts` into the cell centred on (cx, cy), arriving at frame `arrive`."""
    return [walk(sx, sy, *packed(cx, cy, k), depart, arrive) for k, (sx, sy) in enumerate(starts)]


def group_of_four(cx, cy):
    return [still(*packed(cx, cy, k)) for k in range(4)]


CASES = [
    # id, description, variant, tag keyframes
    ("N01", "Dispersed baseline", "none",
     [still(1.5, 1.5), still(4.5, 4.5), still(6.5, 1.5), still(9.5, 3.5), still(10.5, 0.5)]),
    ("N02", "Dispersed people walking slowly", "dynamic",
     [walk(1.5, 1.5, 2.3, 1.5), walk(4.5, 4.5, 4.5, 3.7), walk(6.5, 1.5, 7.3, 2.1), walk(9.5, 3.5, 8.7, 3.5),
      walk(10.5, 0.5, 10.5, 1.3)]),
    ("N03", "Four people share one cell", "none",
     group_of_four(5.5, 3.5) + [still(9.5, 1.5)]),
    ("N04", "Boundary x=6 belongs to the next cell", "boundary",
     group_of_four(5.5, 2.5) + [still(6.0, 2.5)]),
    ("N05", "Boundary y=3 belongs to the next row", "boundary",
     group_of_four(8.5, 2.5) + [still(8.5, 3.0)]),
    ("N06", "Right edge x=12 is outside", "boundary",
     group_of_four(11.5, 2.5) + [still(12.0, 2.5)]),
    ("N07", "Bottom edge y=6 is outside", "boundary",
     group_of_four(4.5, 5.5) + [still(4.5, 6.0)]),
    ("N08", "Group of four walks together", "dynamic",
     [walk(*packed(2.5, 2.5, k), *packed(5.5, 2.5, k)) for k in range(4)] + [walk(9.5, 4.5, 9.5, 1.5)]),
    ("N09", "Position noise with normal clean reference", "noise",
     group_of_four(5.5, 3.5) + [still(8.5, 3.5)]),
    ("N10", "Delayed updates with normal clean reference", "delay",
     [walk(*packed(6.5, 1.5, k), *packed(6.5, 4.5, k)) for k in range(4)] + [walk(1.5, 4.5, 3.5, 4.5)]),
    ("C01", "Convergence into one cell", "dynamic",
     gather(3.5, 2.5, [(1.5, 1.5), (1.5, 3.5), (5.5, 1.5), (5.5, 3.5), (3.5, 4.5)], arrive=6)),
    ("C02", "A fifth person joins a group of four", "dynamic",
     group_of_four(6.5, 3.5) + [walk(9.5, 3.5, 6.5, 3.5, 0, 6)]),
    ("C03", "Five people step into one cell", "dynamic",
     gather(8.5, 1.5, [(7.6, 0.6), (7.6, 2.4), (9.4, 0.6), (9.4, 2.4), (8.5, 2.6)], arrive=3)),
    ("C04", "Queue into the east-wall cell", "dynamic",
     gather(11.5, 2.5, [(8.5, 2.3), (9.0, 2.7), (9.5, 2.3), (10.0, 2.7), (10.5, 2.5)], arrive=7)),
    ("C05", "Five people gather in a corner cell", "dynamic",
     gather(0.5, 0.5, [(2.5, 0.5), (0.5, 2.5), (2.5, 2.5), (1.5, 2.5), (2.5, 1.5)], arrive=6)),
    ("C06", "Two pairs and one person meet", "dynamic",
     gather(8.5, 4.5, [(6.5, 4.3), (6.5, 4.7), (10.5, 4.3), (10.5, 4.7), (8.5, 2.0)], arrive=6)),
    ("C07", "Boundary x=6 completes the cell", "boundary/dynamic",
     [still(6.2, 2.2), still(6.2, 2.8), still(6.8, 2.2), still(6.8, 2.8), walk(4.5, 2.5, 6.0, 2.5, 0, 6)]),
    ("C08", "Boundary y=3 completes the cell", "boundary/dynamic",
     [still(2.2, 3.2), still(2.2, 3.8), still(2.8, 3.2), still(2.8, 3.8), walk(2.5, 1.5, 2.5, 3.0, 0, 6)]),
    ("C09", "Position noise with congested clean reference", "noise",
     gather(5.5, 2.5, [(4.5, 1.0), (4.5, 4.0), (6.5, 1.0), (6.5, 4.0), (5.5, 4.4)], arrive=4)),
    ("C10", "Delayed updates into a congested cell", "delay/dynamic",
     gather(10.5, 4.5, [(9.0, 3.5), (9.0, 5.5), (12.0 - 0.3, 3.2), (11.7, 5.6), (10.5, 2.5)], arrive=5)),
]


def fullest(cells):
    if not cells:
        return None, 0
    key = min(cells, key=lambda c: (-cells[c], int(c.split(",")[1]), int(c.split(",")[0])))
    return key, cells[key]


def reference(points):
    cells, outside = {}, 0
    for p in points:
        if 0 <= p["x"] < 12 and 0 <= p["y"] < 6:
            k = f"{floor(p['x'])},{floor(p['y'])}"
            cells[k] = cells.get(k, 0) + 1
        else:
            outside += 1
    return dict(sorted(cells.items(), key=lambda kv: (int(kv[0].split(",")[1]), int(kv[0].split(",")[0])))), outside


def main():
    cases, rows = [], []
    for case_id, text, variant, tags in CASES:
        noisy, delayed = case_id in ("N09", "C09"), case_id in ("N10", "C10")
        frames, crossings, before = [], [], set()
        for f in range(FRAMES):
            pts = [{"id": i, "x": round(at(k, f)[0], 6), "y": round(at(k, f)[1], 6)} for i, k in zip(IDS, tags)]
            cells, outside = reference(pts)
            over = {c for c, n in cells.items() if n >= THRESHOLD}
            for c in sorted(over - before):
                if f:
                    crossings.append({"cell": c, "frame_id": f, "window_end_frame_id": min(f + 2, FRAMES - 1)})
            before = over
            frames.append({"frame_id": f, "elapsed": f * 0.5, "ground_truth": pts,
                           "reference_cells": cells, "reference_outside": outside})
        final_cell, final_n = fullest(frames[-1]["reference_cells"])
        klass = "Congested" if final_n >= THRESHOLD else "Normal"
        assert klass[0] == case_id[0], (case_id, final_n)
        cases.append({"case_id": case_id, "description": text, "threshold": THRESHOLD, "reference_class": klass,
                      "observation_frame_id": FRAMES - 1,
                      "noise": {"distribution": "gaussian" if noisy else "none", "std_m": 0.05 if noisy else 0,
                                "seed": 9100 + int(case_id[1:]) + (0 if case_id[0] == "N" else 50)},
                      "delay": {"distribution": "uniform" if delayed else "none", "min_s": 0.10 if delayed else 0,
                                "max_s": 0.35 if delayed else 0,
                                "seed": 9200 + int(case_id[1:]) + (0 if case_id[0] == "N" else 50)},
                      "frames": frames, "crossings": crossings})
        rows.append({"case_id": case_id, "planned_condition": text, "clean_fullest_cell": final_cell,
                     "clean_fullest_count": final_n, "clean_outside": frames[-1]["reference_outside"],
                     "threshold_people_per_cell": THRESHOLD, "comparison": "count >= threshold; 1 m x 1 m cells",
                     "planned_reference_class": klass, "variant": variant, "execution_status": "Not run yet",
                     "observed_class": "", "observed_fullest_cell": "", "observed_fullest_count": "",
                     "count_error": "", "alert_response_seconds": "", "result": ""})
    (ROOT / "evaluation" / "fixtures.json").write_text(
        json.dumps({"schema_version": 2, "sample_interval_s": 0.5, "cell_m": 1, "cases": cases}, indent=1) + "\n",
        encoding="utf-8")
    with (ROOT / "evaluation" / "PLANNED_TEST_CATALOG.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    for r, c in zip(rows, cases):
        print(f"{r['case_id']} {r['planned_condition']:46s} fullest {r['clean_fullest_cell']} = "
              f"{r['clean_fullest_count']}  outside {r['clean_outside']}  crossings {[x['cell'] + '@' + str(x['frame_id']) for x in c['crossings']]}")


if __name__ == "__main__":
    main()
