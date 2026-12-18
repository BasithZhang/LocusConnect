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


EDGE_M = 0.8      # a person this close to a wall, the stage or the door is "at the edge"
SITUATIONS = {"talk": "Startup Alley talk crowd", "booth": "groups at booths", "queue": "queues",
              "aisle": "people in the aisles", "edge": "near walls, the stage or the door"}


def situation(a, venue, stage) -> tuple[str, bool]:
    """(what the person is doing, near an edge) from the simulator's own state: listening to a Startup Alley talk,
    standing at a booth, queueing for one, or moving / standing about in the aisles."""
    from backend.crowd_rules import PITCH_BOOTH
    from backend.demo_venue import door_distance
    if a.booth == PITCH_BOOTH and a.phase in ("stay", "gather", "wait"):
        what = "talk"
    elif a.phase == "wait":
        what = "queue"
    elif a.phase == "stay" and a.booth:
        what = "booth"
    else:
        what = "aisle"
    x, y = a.x, a.y
    edge = (min(x, y, venue.width - x, venue.depth - y) < EDGE_M or door_distance(venue, x, y) < EDGE_M
            or any(r.distance_outside(x, y) < EDGE_M for r in stage))
    return what, edge


def record(people: int, seed: int, minutes: float, rate_hz: int = 10, labels: bool = False,
           venue_name: str = "classroom_9x7", frame_s: float = FRAME_S, progress=None) -> dict:
    """One headless run on the venue `venue_name`; a frame every `frame_s` (the hub's density rate: FRAME_S in a
    classroom, attendee.DENSITY_EVERY_BIG_S on a big venue). `progress(step, steps)`, if given, is called every
    simulated minute."""
    from backend.demo_venue import load_venue
    from backend.live_crowd import LiveCrowd
    from backend.uwb_model import LeapsUwbModel
    from backend.uwb_tracker import DisplayTracker
    from live_sim import TAG_Z, bodies_between_all

    venue = load_venue(venue_name)
    tables = {(b.table.x0, b.table.y0, b.table.x1, b.table.y1) for b in venue.booths}
    stage = [o for o in venue.obstacles if (o.x0, o.y0, o.x1, o.y1) not in tables]
    crowd = LiveCrowd(venue, people=people, seed=seed, tag_prefix="S")
    uwb = LeapsUwbModel(venue.anchors, seed=seed + 1)
    uwb.set_rate(rate_hz)
    tracker = DisplayTracker(venue.width, venue.depth, venue.obstacles)
    latest: dict[str, tuple] = {}            # tag -> (x, y, arrival, t_measured)
    flight, frames = [], []
    per = int(round(frame_s / STEP_S))
    steps = int(round(minutes * 60 / STEP_S))
    minute = int(round(60 / STEP_S))
    for k in range(1, steps + 1):
        t = round(k * STEP_S, 6)
        if progress is not None and k % minute == 0:
            progress(k, steps)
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
        frame = {"t": t, "truth": pts, "off": pts, "on_raw": [(x, y) for _, x, y in raw], "on": est}
        if labels:
            frame["labels"] = [situation(a, venue, stage) for a in crowd.agents()]
        frames.append(frame)
    return {"people": people, "seed": seed, "minutes": minutes, "frame_s": frame_s, "venue": venue_name,
            "frames": frames}


def references(run: dict, threshold: float) -> list[list[tuple[float, float]]]:
    ref = reference_tracker()
    out = []
    for f in run["frames"]:
        ref.update(f["t"], reference_hotspots(f["truth"], threshold))
        out.append([x.hotspot.outline for x in ref.alerting() if x.last_seen == f["t"]])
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
    sw = sub.add_parser("sweep")
    sw.add_argument("--cache", type=Path, required=True)
    sw.add_argument("--seeds", default="1,2,3")
    sw.add_argument("--methods", default=",".join(SWEEPS))
    sw.add_argument("--jobs", type=int, default=4)
    sw.add_argument("--threshold", type=float, default=2.0)
    sw.add_argument("--out", type=Path, default=None)
    sw.add_argument("--grid", default=None, help='JSON {method: [params, ...]} instead of SWEEPS')
    a = ap.parse_args(argv)
    if a.cmd == "sweep":
        if a.grid:
            SWEEPS.update(json.loads(a.grid))
        rows = sweep(a.cache, a.methods.split(","), {int(x) for x in a.seeds.split(",")}, a.jobs, a.threshold)
        for m in a.methods.split(","):
            mine = sorted((r for r in rows if r["method"] == m), key=lambda r: -(r["score"] or 0))
            for r in mine:
                cells = " ".join(f"{k} {_f(v)}" for k, v in sorted(r["mean"].items()))
                print(f"{m:8s} {_f(r['score'])}  {json.dumps(r['params'])}  {cells}", flush=True)
        if a.out:
            a.out.write_text(json.dumps(rows, indent=1), encoding="utf-8")
        return 0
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


SWEEPS = {   # tried on the tuning runs; each is a list of parameter sets (merged over DEFAULTS)
    "grid": [{"cell_m": c, "min_people": n} for c in (0.5, 0.75) for n in (2, 3)],
    "grid_1m": [{"min_people": n} for n in (2, 3, 4, 5)],
    "dbscan": ([{"eps_m": e, "min_people": n, "buffer_m": 0.25, "max_area_m2": 4.0}
                for e in (0.5, 0.6, 0.65, 0.75, 0.9) for n in (3, 4, 5)]
               + [{"buffer_m": b, "max_area_m2": a} for b in (0.2, 0.35) for a in (3.0, 4.0, 6.0, 1e9)]),
    "kde": [{"sigma_m": s} for s in (0.35, 0.45, 0.55, 0.65, 0.7, 0.8, 1.0)],
    "voronoi": [{"max_radius_m": r} for r in (1.0, 1.5, 2.0, 3.0)],
    "knn": [{"k": k} for k in (3, 4, 5, 6, 8, 10)],
}
_CACHE: dict = {}


def _job(args):
    path, name, params, threshold, cond = args
    if path not in _CACHE:
        run = pickle.loads(Path(path).read_bytes())
        _CACHE.clear()
        _CACHE[path] = (run, references(run, threshold))
    run, refs = _CACHE[path]
    meth = build_method(name, _room(), {**DEFAULTS[name], **params})
    return score(run, refs, meth, threshold, cond)


def sweep(cache: Path, methods, seeds, jobs: int, threshold: float, conds=("off", "on"), base=None) -> list[dict]:
    """Every parameter set of SWEEPS for these methods on the cached runs of these seeds; one row per set."""
    from concurrent.futures import ProcessPoolExecutor
    paths = [p for p in sorted(cache.glob("run_*.pkl")) if int(p.stem.split("_")[2]) in seeds]
    tasks, keys = [], []
    for p in paths:                       # grouped by run, so a worker keeps one run's frames in memory
        size = int(p.stem.split("_")[1])
        for m in methods:
            for i, params in enumerate([{}] + SWEEPS[m]):
                params = {**(base or {}).get(m, {}), **params} if i else dict((base or {}).get(m, {}))
                for c in conds:
                    tasks.append((str(p), m, params, threshold, c))
                    keys.append((m, json.dumps(params, sort_keys=True), size, c))
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        results = list(pool.map(_job, tasks, chunksize=1))
    rows: dict = {}
    for (m, ps, size, c), r in zip(keys, results):
        row = rows.setdefault((m, ps), {"method": m, "params": json.loads(ps), "f1": {}})
        row["f1"].setdefault(f"{c}@{size}", []).append(r["time_f1"])
    out = []
    for row in rows.values():
        row["mean"] = {k: _mean(v) for k, v in row["f1"].items()}
        vals = [v for v in row["mean"].values() if v is not None]
        row["score"] = statistics.fmean(vals) if vals else None
        out.append(row)
    return out


def _room() -> Room:
    from backend.demo_venue import load_venue
    return Room.from_venue(load_venue())


if __name__ == "__main__":
    sys.exit(main())
