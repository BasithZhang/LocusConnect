"""A small synthetic Venue replay run (the files venue-sim/export_venue.py writes), for tests that need no data/.

The site: a 40 m x 20 m square with a 20 m x 16 m building in the middle, so two 2 m lanes (south and north) join
a west square and an east square. A stage audience area fills the east end. Over 60 s at 0.5 s per frame:

* 20 people creep east through the south lane at 0.2 m/s, packed (the bottleneck);
* 3 people stand still in the north lane for the whole run (stuck in a walkway);
* 5 people stand in the stage audience (standing there is expected: not stuck);
* 6 people walk freely up and down the west square at 1.2 m/s;
* 2 people stand at a stall's front in the west square (visiting it: not stuck).
"""
from __future__ import annotations

import json
import struct
from array import array
from pathlib import Path

DT = 0.5
DURATION = 60.0
RUN_ID = "synthetic_lanes"


def ring(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]


def _tracks():
    """[(persona, fn(t) -> (x, y))] for every person."""
    out = []
    for i in range(20):                                      # packed (about 40 cm apart), slow, in the 2 m south lane
        x0, y = 12.0 + (i // 2) * 0.4, 0.6 + (i % 2) * 0.8
        out.append(("focused", lambda t, x0=x0, y=y: (x0 + 0.2 * t, y)))
    for i in range(3):                                       # still in the north lane
        out.append(("stroller", lambda t, i=i: (20.0 + 0.4 * i, 19.0)))
    for i in range(5):                                       # stage audience, standing
        out.append(("fan", lambda t, i=i: (36.0 + 0.5 * i, 10.0)))
    for i in range(2):                                       # at the Tea Stall's front
        out.append(("enthusiast", lambda t, i=i: (2.5 + i, 17.4)))
    for i in range(6):                                       # free walkers, back and forth across the west square
        x = 1.5 + 1.4 * i
        out.append(("typical", lambda t, x=x, i=i: (x, 2.0 + abs(((1.2 * t + 3 * i) % 32.0) - 16.0))))
    return out


def make_run(root: Path, run_id: str = RUN_ID, personas: bool = False) -> Path:
    """Write the run into root/run_id and return that folder."""
    d = Path(root) / run_id
    d.mkdir(parents=True, exist_ok=True)
    tracks = _tracks()
    zones = [
        {"id": "W", "name": "West square", "area_m2": 200.0, "rings": [{"outer": ring(0, 0, 10, 20), "holes": []}], "local": ""},
        {"id": "S", "name": "South lane", "area_m2": 40.0, "rings": [{"outer": ring(10, 0, 30, 2), "holes": []}], "local": ""},
        {"id": "N", "name": "North lane", "area_m2": 40.0, "rings": [{"outer": ring(10, 18, 30, 20), "holes": []}], "local": ""},
        {"id": "E", "name": "East square", "area_m2": 200.0, "rings": [{"outer": ring(30, 0, 40, 20), "holes": []}], "local": ""},
    ]
    building = ring(10, 2, 30, 18)
    mp = {
        "bounds": [0.0, 0.0, 40.0, 20.0],
        "walkable": [{"outer": ring(0, 0, 40, 20), "holes": [building]}],
        "buildings": [{"outer": building, "holes": []}],
        "zones": zones,
        "layout": [{"id": "stage_1", "type": "stage", "part": "footprint", "name": "Main stage",
                    "rings": [{"outer": ring(39, 6, 40, 14), "holes": []}]},
                   {"id": "stage_1", "type": "stage", "part": "audience", "name": "stage_1",
                    "rings": [{"outer": ring(34, 4, 39, 16), "holes": []}]},
                   {"id": "booth_1", "type": "booth", "part": "footprint", "name": "booth_1",
                    "rings": [{"outer": ring(2, 18.5, 4, 20), "holes": []}]}],
        "anchors": [], "coverage": {"cell_m": 2.0, "xs": [], "ys": []}, "basemaps": [], "basemap": None,
        "landmarks": [],
    }
    n_times = int(round(DURATION / DT)) + 1
    meta = {"schema_version": 1, "run": run_id, "title": "Synthetic lanes", "location": "Test site",
            "behaviour": "Two lanes and a stage", "venue": "Test site", "description": "Synthetic replay for tests.",
            "people": len(tracks), "tags": len(tracks), "duration_s": DURATION, "sample_interval_s": DT,
            "times": n_times, "readings": 0, "zones": len(zones), "tag_ids": [f"T{k + 1:04d}" for k in range(len(tracks))],
            "anchors": 0, "default_threshold": 1.5, "min_alert_area_m2": 25.0, "source": "tests/venue_fixture.py"}
    if personas:
        meta["personas"] = [p for p, _ in tracks]
        meta["persona_labels"] = {"typical": "Typical visitor", "focused": "Focused buyer", "stroller": "Stroller",
                                  "fan": "Stage fan", "enthusiast": "Enthusiast"}
    truth, zone_counts, readings = bytearray(), array("H"), []
    for i in range(n_times):
        t = i * DT
        truth += struct.pack("<I", len(tracks))
        counts = [0] * len(zones)
        for k, (_, fn) in enumerate(tracks):
            x, y = fn(t)
            truth += struct.pack("<Iff", k, x, y)
            readings.append((t + 0.05, t, k, x, y))
            for z, zz in enumerate(zones):
                (x0, y0), (x1, y1) = zz["rings"][0]["outer"][0], zz["rings"][0]["outer"][2]
                if x0 <= x < x1 and y0 <= y < y1:
                    counts[z] += 1
                    break
        zone_counts.extend(counts)
    readings.sort()
    meta["readings"] = len(readings)
    (d / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    (d / "map.json").write_text(json.dumps(mp), encoding="utf-8")
    (d / "truth.bin").write_bytes(bytes(truth))
    (d / "truth_zones.bin").write_bytes(zone_counts.tobytes())
    (d / "readings.bin").write_bytes(b"".join(struct.pack("<ffIff", *r) for r in readings))
    (d / "coverage.bin").write_bytes(b"")
    (d / "booths.json").write_text(json.dumps({"booths": {"booth_1": {"name": "Tea Stall"}}}), encoding="utf-8")
    return d


def use_runs(monkeypatch, root: Path) -> None:
    """Point backend.venue at root (its run folders) and forget runs loaded before."""
    from backend import venue as venue_mod
    monkeypatch.setattr(venue_mod, "VENUE_DIR", Path(root))
    venue_mod._CACHE.clear()
    try:
        from backend import venue_analysis
        venue_analysis.clear_cache()
    except ImportError:
        pass

