"""Tune the live density methods against the reference, the way the Live demo's fog node sees the crowd.

    .venv/Scripts/python.exe scripts/density_tune.py record --people 75 --seeds 1,2,3 --minutes 3 --cache DIR
    .venv/Scripts/python.exe scripts/density_tune.py score --cache DIR                       # every live method
    .venv/Scripts/python.exe scripts/density_tune.py score --cache DIR --method kde --set sigma_m=0.5

`record` runs the live simulator's crowd and UWB model without a server (scripts/live_sim.py: 20 Hz steps,
LeapsUwbModel at 10 Hz with noise On, exact positions with noise Off) and keeps, every FRAME_S (the hub's density
rate, 5 Hz), what the fog node analyses: the true positions, the exact positions (noise Off), and with noise On the
display tracker's estimates (backend/uwb_tracker.py; what density uses with noise On) and the raw fixes. One pickle
per (people, seed).

`score` replays the cached frames through a method and the alert tracker (backend/density_alerts.py) against the
reference (backend/density_score.py: people within 1 m of each true position; a reference hotspot lasting 2 s) and
prints time precision / recall / F1 per condition and seed. Replaying is cheap, so parameters can be swept.
"""
from __future__ import annotations

import argparse
import json
import pickle
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from backend.attendee import DENSITY_EVERY_S, FRESH_S  # noqa: E402
from backend.density import DEFAULTS, LIVE_METHODS, build_method  # noqa: E402
from backend.density_alerts import AlertTracker  # noqa: E402
from backend.density_geom import Room  # noqa: E402
from backend.density_score import TimeScore, reference_hotspots, reference_tracker  # noqa: E402

STEP_S = 0.05                 # the live simulator's step
FRAME_S = DENSITY_EVERY_S     # the hub's density rate


def record(people: int, seed: int, minutes: float, rate_hz: int = 10) -> dict:
    from backend.demo_venue import load_venue
    from backend.live_crowd import LiveCrowd
    from backend.uwb_model import LeapsUwbModel
    from backend.uwb_tracker import DisplayTracker
    from live_sim import TAG_Z, bodies_between_all

    venue = load_venue()
    crowd = LiveCrowd(venue, people=people, seed=seed, tag_prefix="S")
    uwb = LeapsUwbModel(venue.anchors, seed=seed + 1)
    uwb.set_rate(rate_hz)
    tracker = DisplayTracker(venue.width, venue.depth, venue.obstacles)
    latest: dict[str, tuple] = {}            # tag -> (x, y, arrival, t_measured)
    flight, frames = [], []
    per = int(round(FRAME_S / STEP_S))
    steps = int(round(minutes * 60 / STEP_S))
    for k in range(1, steps + 1):
        t = round(k * STEP_S, 6)
        exact = crowd.step(STEP_S)
        pts = [(x, y) for _, x, y in exact]
        due = [i for i, (tag, _x, _y) in enumerate(exact) if uwb.due(tag, t)]
        for i, n in zip(due, bodies_between_all(pts, due, venue.anchors)):
            tag, x, y = exact[i]
            r = uwb.measure(tag, x, y, t, n, z=TAG_Z)
            if r is not None:
                flight.append(r)
        arrived = sorted((r for r in flight if r.t_arrive <= t + 1e-9), key=lambda r: r.t_measured)
        flight = [r for r in flight if r.t_arrive > t + 1e-9]
        for r in arrived:
            prev = latest.get(r.tag)
            if prev is None or r.t_measured >= prev[3]:
                latest[r.tag] = (r.x, r.y, t, r.t_measured)
            tracker.add(r.tag, r.x, r.y, r.t_measured)
        if k % per:
            continue
        for tag in [g for g, v in latest.items() if t - v[2] > 60.0]:
            del latest[tag]
            tracker.forget(tag)
        raw = [(tag, v[0], v[1]) for tag, v in latest.items() if t - v[2] <= FRESH_S + 1e-9]
        est = []
        for tag, _x, _y in raw:
            e = tracker.estimate(tag, t)
            est.append((e[0], e[1]))
        frames.append({"t": t, "truth": pts, "off": pts, "on_raw": [(x, y) for _, x, y in raw], "on": est})
    return {"people": people, "seed": seed, "minutes": minutes, "frame_s": FRAME_S, "frames": frames}


def references(run: dict, threshold: float) -> list[list[tuple[float, float]]]:
    ref = reference_tracker()
    out = []
    for f in run["frames"]:
        ref.update(f["t"], reference_hotspots(f["truth"], threshold))
        out.append([(x.hotspot.x, x.hotspot.y) for x in ref.alerting() if x.last_seen == f["t"]])
    return out


BEFORE = {   # dc1e4cb, before this tuning: the defaults then, raw fixes with noise On, no grace for pending alerts
    "grid": {"cell_m": 0.5, "min_people": 2},
    "dbscan": {"eps_m": 1.0, "min_people": 3, "buffer_m": 0.5, "max_area_m2": 1e9},
    "kde": {"sigma_m": 0.7, "cut_sigmas": 3.0},
    "voronoi": {"max_radius_m": 2.0},
    "knn": {"k": 4},
    "lab_grid": {"cell_m": 1.0, "threshold": 5.0, "min_people": 5},
    "grid_1m": {"cell_m": 1.0, "min_people": 2},
}


def score(run: dict, refs, method, threshold: float, cond: str, legacy: bool = False) -> dict:
    tr = AlertTracker(gap_s=0.0, absorb=False) if legacy else AlertTracker()
    ts = TimeScore()
    for f, ref_now in zip(run["frames"], refs):
        res = method.analyze(f[cond], threshold)
        tr.update(f["t"], res.hotspots)
        ts.add([(x.hotspot.x, x.hotspot.y) for x in tr.alerting()], ref_now)
    s = ts.scores()
    return {k: s[k] for k in ("time_precision", "time_recall", "time_f1")}


def load(cache: Path, people: int | None = None, seeds=None) -> list[dict]:
    runs = []
    for p in sorted(cache.glob("run_*.pkl")):
        r = pickle.loads(p.read_bytes())
        if (people is None or r["people"] == people) and (seeds is None or r["seed"] in seeds):
            runs.append(r)
    return runs


def _mean(v):
    v = [x for x in v if x is not None]
    return statistics.fmean(v) if v else None


def _f(v):
    return "  -  " if v is None else f"{v:.2f}"


def evaluate(runs, name: str, params: dict, threshold: float, conds, refs_cache=None, legacy=False) -> dict:
    room = _room()
    meth = build_method(name, room, params)
    out = {c: [] for c in conds}
    for i, run in enumerate(runs):
        refs = refs_cache[i] if refs_cache else references(run, threshold)
        for c in conds:
            out[c].append(score(run, refs, meth, threshold, c, legacy))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    rec = sub.add_parser("record")
    rec.add_argument("--people", type=int, default=75)
    rec.add_argument("--seeds", default="1,2,3")
    rec.add_argument("--minutes", type=float, default=3.0)
    rec.add_argument("--cache", type=Path, required=True)
    sc = sub.add_parser("score")
    sc.add_argument("--cache", type=Path, required=True)
    sc.add_argument("--people", type=int, default=None)
    sc.add_argument("--seeds", default=None)
    sc.add_argument("--method", default=None)
    sc.add_argument("--set", action="append", default=[], help="param=value")
    sc.add_argument("--threshold", type=float, default=2.0)
    sc.add_argument("--conds", default="off,on")
    sc.add_argument("--before", action="store_true", help="the old defaults, old alert tracker, raw fixes (on_raw)")
    a = ap.parse_args(argv)
    if a.cmd == "record":
        a.cache.mkdir(parents=True, exist_ok=True)
        for seed in [int(s) for s in a.seeds.split(",")]:
            t0 = time.perf_counter()
            run = record(a.people, seed, a.minutes)
            (a.cache / f"run_{a.people}_{seed}.pkl").write_bytes(pickle.dumps(run))
            n = statistics.fmean(len(f["truth"]) for f in run["frames"][len(run["frames"]) // 2:])
            print(f"people {a.people} seed {seed}: {len(run['frames'])} frames, ~{n:.0f} in room (2nd half), "
                  f"{time.perf_counter() - t0:.0f} s", flush=True)
        return 0
    seeds = {int(s) for s in a.seeds.split(",")} if a.seeds else None
    runs = load(a.cache, a.people, seeds)
    conds = a.conds.split(",")
    over = {}
    for kv in a.set:
        k, v = kv.split("=", 1)
        over[k] = float(v)
    refs = [references(r, a.threshold) for r in runs]
    share = _mean([sum(bool(x) for x in rf) / len(rf) for rf in refs])
    print(f"{len(runs)} runs; reference crowded {100 * share:.0f} % of frames", flush=True)
    for m in ([a.method] if a.method else list(LIVE_METHODS)):
        base = {**DEFAULTS[m], **BEFORE[m]} if a.before else DEFAULTS[m]
        params = {**base, **(over if a.method else {})}
        res = evaluate(runs, m, params, a.threshold, conds, refs, legacy=a.before)
        line = f"{m:8s} {json.dumps(params)}"
        for c in conds:
            line += (f" | {c}: F1 {_f(_mean([r['time_f1'] for r in res[c]]))} "
                     f"(P {_f(_mean([r['time_precision'] for r in res[c]]))} "
                     f"R {_f(_mean([r['time_recall'] for r in res[c]]))}) ["
                     + " ".join(_f(r["time_f1"]) for r in res[c]) + "]")
        print(line, flush=True)
    return 0


def _room() -> Room:
    from backend.demo_venue import load_venue
    return Room.from_venue(load_venue())


if __name__ == "__main__":
    sys.exit(main())
