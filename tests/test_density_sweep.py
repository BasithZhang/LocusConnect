import importlib.util
import random
from pathlib import Path

import pytest

from backend.demo_venue import load_venue
from backend.density import DEFAULTS, _inside, build_method
from backend.density_geom import Room

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def sw():
    spec = importlib.util.spec_from_file_location("density_sweep", ROOT / "scripts" / "density_sweep.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _crowd(room: Room, n: int, seed: int, groups) -> list:
    rng, pts = random.Random(seed), []
    while len(pts) < n:
        p = (rng.uniform(0, room.width), rng.uniform(0, room.depth))
        if room.free(*p):
            pts.append(p)
    for cx, cy, k in groups:
        for _ in range(k):
            pts.append((cx + rng.uniform(-0.5, 0.5), cy + rng.uniform(-0.5, 0.5)))
    return pts


@pytest.mark.parametrize("layout,groups", [("classroom_9x7", [(6.6, 1.8, 8), (2.2, 5.0, 6), (4.5, 3.5, 4)]),
                                           ("nycu_festival", [(90.0, 60.0, 9), (40.0, 30.0, 6)])])
def test_hotspots_at_equals_analyze(sw, layout, groups):
    """Hotspots for each threshold, taken from one analysis at the lowest threshold, are the ones analyze() gives at
    that threshold, for every setting of every method."""
    room = Room.from_venue(load_venue(layout))
    n = 40 if layout == "classroom_9x7" else 60
    pts = _crowd(room, n, 3, groups)
    inside = _inside(pts, room)
    for m, sets in sw.settings().items():
        for params in sets[:: max(1, len(sets) // 4)]:
            meth = build_method(m, room, params)
            pairs = sw.threshold_pairs(m)
            base = min(p[0] for p in pairs)
            res = meth.analyze(pts, base)
            for thr in sorted({p[0] for p in pairs}):
                want = meth.analyze(pts, thr).hotspots
                got = sw.hotspots_at(meth, res, thr, inside, room)
                assert [(h.x, h.y, h.people, h.density) for h in got] == \
                       [(h.x, h.y, h.people, h.density) for h in want], (m, params, thr)


def test_settings_cover_the_asked_grid(sw):
    s = sw.settings()
    assert sorted({p["cell_m"] for p in s["grid"]}) == [0.5, 1.0, 1.5, 2.0]
    assert sorted(p["min_people"] for p in s["grid"] if p["cell_m"] == 1.0) == [2, 3, 4]
    assert len(s["dbscan"]) == 7 * 4 + 1           # + the live default
    assert sorted({p["eps_m"] for p in s["dbscan"]}) == [0.4, 0.5, 0.55, 0.6, 0.7, 0.8, 0.9, 1.0]
    for m in s:                                    # every live default is one of the settings
        assert DEFAULTS[m] in s[m]
    assert [p["k"] for p in s["knn"]] == [3, 4, 5, 6, 7, 8, 10]
    assert all(p["threshold"] == 5.0 for p in s["lab_grid"])
    for m, sets in s.items():                 # every setting has every parameter the method takes
        for p in sets:
            assert set(p) == set(DEFAULTS[m])
    assert sw.threshold_pairs("lab_grid") == [(5.0, 5.0), (5.0, 2.0)]
    assert sw.threshold_pairs("knn") == [(t, t) for t in sw.THRESHOLDS]
    for v, c in sw.VENUES.items():            # pick and test seeds split the venue's seeds
        assert not set(c["pick"]) & set(c["test"])
        assert set(c["pick"]) | set(c["test"]) == set(c["seeds"])


def _run(frames_truth, frame_s=0.2):
    frames = [{"t": round((i + 1) * frame_s, 6), "truth": pts, "on": pts, "off": pts}
              for i, pts in enumerate(frames_truth)]
    return {"frames": frames, "frame_s": frame_s}


def test_score_setting_on_a_steady_group(sw):
    """A group of 8 standing still for 20 s: the reference finds it at 2 /m2 after its 2 s on-timer (90 % of the
    frames) and k-NN alerts on it once, with no false or missed alert."""
    room = Room.from_venue(load_venue("classroom_9x7"))
    rng = random.Random(1)
    group = [(4.5 + rng.uniform(-0.4, 0.4), 3.5 + rng.uniform(-0.4, 0.4)) for _ in range(8)]
    run = _run([group] * 100)
    refs = {t: sw._Refs(run["frames"], t) for t in sw.THRESHOLDS}
    assert refs[2.0].crowded_share == pytest.approx(0.9)
    out = sw.score_setting(run, room, "knn", DEFAULTS["knn"], refs)
    row = out["on"]["2/2"]
    assert row["time_f1"] > 0.9
    assert row["reference_episodes"] == 1 and row["alerts"] == 1
    assert row["missed_per_h"] == 0 and row["false_alerts_per_h"] == 0
    assert out["on"]["2/2"] == out["off"]["2/2"]
    assert set(out["on"]) == {"1.5/1.5", "2/2", "3/3", "4/4"}


def test_aggregate_and_pick_use_the_seed_split(sw):
    """The best setting is chosen on the pick seeds only; the test seeds are reported apart."""
    def part(seed, size, f1_a, f1_b):
        rows = []
        for params, f1 in (({**DEFAULTS["knn"], "k": 4}, f1_a), ({**DEFAULTS["knn"], "k": 7}, f1_b)):
            sc = {c: {f"{t:g}/{t:g}": {"time_f1": f1} for t in sw.THRESHOLDS} for c in ("on", "off")}
            rows.append({"params": params, "scores": sc})
        return {"venue": "classroom", "size": size, "seed": seed, "method": "knn", "rows": rows, "wall_s": 1}

    pick, test = sw.VENUES["classroom"]["pick"], sw.VENUES["classroom"]["test"]
    parts = [part(s, 40, 0.9, 0.5) for s in pick] + [part(s, 40, 0.1, 0.8) for s in test]
    rows = sw.aggregate(parts)
    best = sw.pick_best(rows)["classroom"]["knn"]
    assert best["params"]["k"] == 4                # best on the pick seeds...
    assert best["pick_time_f1_on"] == pytest.approx(0.9)
    assert best["test_time_f1_on"] == pytest.approx(0.1)   # ...reported on the test seeds
    r = next(r for r in rows if r["params"]["k"] == 4 and r["threshold"] == 2.0)
    assert r["all"]["n"] == len(pick) + len(test)
    assert r["all"]["drop_off_to_on"]["mean"] == pytest.approx(0.0)


def test_cost_flags(sw):
    t = {"festival|400|voronoi {}": {"median_ms": 600.0, "p95_ms": 700.0, "people": 390},
         "classroom|75|knn {}": {"median_ms": 5.0, "p95_ms": 9.0, "people": 80},
         "classroom|75|kde {}": {"median_ms": 150.0, "p95_ms": 250.0, "people": 80}}
    flags = sw.cost_flags(t)
    assert {(f["venue"], f["setting"]) for f in flags} == {("festival", "voronoi {}"), ("classroom", "kde {}")}


@pytest.mark.parametrize("layout,n", [("classroom_9x7", 80), ("nycu_festival", 400), ("nycu_grid", 300)])
def test_bodies_between_fast_matches_live_sim(sw, layout, n):
    """The pruned count is the live simulator's count for every tag, including people near an anchor, people at
    the same spot and a dense group on one line of sight."""
    pytest.importorskip("numpy")
    import live_sim
    venue = load_venue(layout)
    room = Room.from_venue(venue)
    groups = [(venue.anchors[0][0] + 0.2, venue.anchors[0][1] + 0.2, 6), (room.width / 2, room.depth / 2, 25)]
    pts = _crowd(room, n, 5, groups)
    pts += [pts[0], pts[1]]                                   # coincident people
    for which in (list(range(len(pts))), list(range(0, len(pts), 3)), []):
        assert sw.bodies_between_fast(pts, which, venue.anchors) == \
            live_sim.bodies_between_full(pts, which, venue.anchors)
