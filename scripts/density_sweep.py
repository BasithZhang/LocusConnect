"""Per-method parameter sweep of the crowd density methods, in the classroom and on the NYCU festival ground.

    PY=.venv/Scripts/python.exe
    $PY scripts/density_sweep.py record                 # record the crowds (resumes: existing runs are kept)
    $PY scripts/density_sweep.py score                  # score every setting on every run (resumes per run x method)
    $PY scripts/density_sweep.py time                   # ms per analysis, single process, per crowd size
    $PY scripts/density_sweep.py report                 # evaluation/density_sweep.json and evaluation/sweep_charts/
    $PY scripts/density_sweep.py all                    # the four in turn

Record once, score offline. `record` runs the Live demo's crowd headless (density_tune.record: LiveCrowd, the
LEAPS-fitted UWB model at 10 Hz, the fog node's display tracker) and keeps, at the hub's density rate (5 Hz in the
classroom, 2 Hz on a big venue), the true positions, the exact positions (noise Off) and the tracker's estimates
(noise On). The crowd cap of the Live demo (300) is lifted for these headless runs only.

`score` replays each run through every parameter setting of each method (SETTINGS) and the alert tracker, crossed
with the alert thresholds (THRESHOLDS); the reference is density_compare's (people within 1 m of each true position,
self included, / pi m2; a group at or above the same threshold for 2 s). The field, clusters or cell counts do not
depend on the threshold, so each frame is analysed once per setting and the hotspots for each threshold are taken
from that one analysis (hotspots_at; equal to analyze(points, threshold), see tests/test_density_sweep.py). Lab grid
has a fixed 5 /m2 rule: it is scored against a 5 /m2 reference and, for comparison, against the 2 /m2 one.

`report` averages over seeds (all seeds, the pick seeds and the test seeds separately), picks each method's best
setting on the pick seeds and reports it on the test seeds.

Outputs of record and score go to recordings/density_sweep/ (git-ignored); resume by running the same command again.
"""
from __future__ import annotations

import argparse
import datetime
import json
import math
import os
import pickle
import statistics
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from backend.crowd_metrics import percentile  # noqa: E402
from backend.density import (DEFAULTS, GRID_CELLS, LABELS, DbscanMethod, GridMethod, _inside,  # noqa: E402
                             build_method, grid_params, regions)
from backend.density_alerts import MATCH_M, AlertTracker  # noqa: E402
from backend.density_geom import Room, buffered_hull, distance_to_shape, free_area  # noqa: E402
from backend.density_score import (TimeScore, match, mean_sd, reference_density, reference_hotspots,  # noqa: E402
                                   reference_tracker, score_run)
from backend.model import people_needed  # noqa: E402

THRESHOLDS = (1.5, 2.0, 3.0, 4.0)
LAB_LEVEL = 5.0
METHODS = ("grid", "lab_grid", "dbscan", "kde", "voronoi", "knn")
CONDITIONS = ("on", "off")
WORKDIR = ROOT / "recordings" / "density_sweep"
OUT = ROOT / "evaluation" / "density_sweep.json"
CHARTS = ROOT / "evaluation" / "sweep_charts"
MAX_JOBS = 4
COST_LIMIT_MS = {"classroom": 200.0, "festival": 500.0}    # one analysis per frame at 5 Hz / 2 Hz

# The two venues. Seeds 11-15 were the held-out seeds of density_compare (the tuning used 1-3); each venue's seeds
# are split into seeds used to pick the best setting and seeds used only to report it.
VENUES = {
    "classroom": {"layout": "classroom_9x7", "sizes": (20, 40, 60, 75), "seeds": (11, 12, 13, 14, 15),
                  "pick": (11, 12), "test": (13, 14, 15), "minutes": 10.0, "frame_s": 0.2},
    # 4 seeds x 5 min (not 5 x 10): a 400-person festival run records at about 1/2 to 1/3 of real time on this
    # laptop and scores ~10x slower than a classroom run, so the whole job stays within a few hours
    "festival": {"layout": "nycu_festival", "sizes": (100, 200, 300, 400), "seeds": (11, 12, 13, 14),
                 "pick": (11, 12), "test": (13, 14), "minutes": 5.0, "frame_s": 0.5},
}

SCORES = ("time_precision", "time_recall", "time_f1", "precision", "recall", "f1", "false_alerts_per_h",
          "missed_per_h", "delay_median_s", "delay_p90_s", "clear_delay_median_s", "location_error_m", "area_ratio",
          "density_mae", "density_bias", "flaps_per_h", "reference_crowded_share")


def settings() -> dict[str, list[dict]]:
    """Each method's parameter settings (full parameter dicts, merged over DEFAULTS)."""
    grid = [grid_params(c) for c in GRID_CELLS] + [{"cell_m": 1.0, "min_people": n} for n in (2, 4)]
    lab = [{**DEFAULTS["lab_grid"], "cell_m": c, "min_people": people_needed(LAB_LEVEL, c * c)} for c in GRID_CELLS]
    dbscan = [{**DEFAULTS["dbscan"], "eps_m": round(0.4 + 0.1 * i, 1), "min_people": n}
              for i in range(7) for n in (3, 4, 5, 6)] + [dict(DEFAULTS["dbscan"])]   # + the live default (eps 0.65)
    kde = [{**DEFAULTS["kde"], "sigma_m": s} for s in (0.35, 0.45, 0.55, 0.65, 0.8, 1.0)]
    voronoi = [{**DEFAULTS["voronoi"], "max_radius_m": r} for r in (1.0, 1.5, 2.0, 3.0)]
    knn = [{**DEFAULTS["knn"], "k": k} for k in (3, 4, 5, 6, 7, 8, 10)]
    return {"grid": grid, "lab_grid": lab, "dbscan": dbscan, "kde": kde, "voronoi": voronoi, "knn": knn}


MAIN_PARAM = {"grid": "cell_m", "lab_grid": "cell_m", "dbscan": "eps_m", "kde": "sigma_m", "voronoi": "max_radius_m",
              "knn": "k"}


def setting_key(method: str, params: dict) -> str:
    return method + " " + json.dumps(params, sort_keys=True)


def threshold_pairs(method: str) -> list[tuple[float, float]]:
    """(the method's alert threshold, the reference's threshold) pairs scored for a method."""
    if method == "lab_grid":
        return [(LAB_LEVEL, LAB_LEVEL), (LAB_LEVEL, 2.0)]
    return [(t, t) for t in THRESHOLDS]


# ---------------------------------------------------------------- hotspots for several thresholds from one analysis

def hotspots_at(meth, res, threshold: float, inside, room: Room):
    """The hotspots `meth.analyze(points, threshold)` would return, from `res = meth.analyze(points, t0)` with any
    t0 <= threshold (Grid and DBSCAN: t0 <= threshold; the field methods: any t0). `inside` = the points inside the
    room (density._inside)."""
    if isinstance(meth, GridMethod):
        if meth.fixed_threshold is not None:
            return res.hotspots
        return [h for h in res.hotspots if h.density >= threshold - 1e-9]
    if isinstance(meth, DbscanMethod):
        return [h for h in res.clusters if h.density >= threshold]
    return regions(meth.name, res.grid, res.cell, threshold, inside, room)


# ---------------------------------------------------------------- recording

def bodies_between_fast(pts, which, anchors) -> list[int]:
    """live_sim.bodies_between_all, the same counts, with the pairs pruned first: for one anchor a, a body o can be
    within BODY_M of the segment from tag t to a only if |o - a| <= |t - a| + BODY_M and the angle between o and t
    seen from a is at most asin(BODY_M / |o - a|) (any angle when |o - a| <= BODY_M). The festival's 56 anchors and
    400 people make the full (tags x people x anchors) product the main cost of a run; the pairs left are tested
    with the very same arithmetic, so the counts (and the noise drawn from them) are the live simulator's."""
    import numpy as np
    from live_sim import BODY_M
    if not which:
        return []
    P = np.asarray(pts, dtype=float)
    W = np.asarray(which, dtype=np.int64)
    T = P[W]
    m, n = len(W), len(P)
    b2 = BODY_M * BODY_M
    total = np.zeros(m, dtype=np.int64)
    for ax, ay, *_ in anchors:
        d = np.array([ax, ay], dtype=float) - T                     # tag -> anchor
        L2 = d[:, 0] * d[:, 0] + d[:, 1] * d[:, 1]
        ro = np.hypot(P[:, 0] - ax, P[:, 1] - ay)
        rt = np.hypot(T[:, 0] - ax, T[:, 1] - ay)
        tho = np.arctan2(P[:, 1] - ay, P[:, 0] - ax)
        tht = np.arctan2(T[:, 1] - ay, T[:, 0] - ax)
        with np.errstate(invalid="ignore", divide="ignore"):
            win = np.where(ro <= BODY_M * 1.001 + 1e-9, 4.0, np.arcsin(np.minimum(1.0, BODY_M / ro)) * 1.001 + 1e-7)
        order = np.argsort(tht, kind="stable")
        ext = np.concatenate([tht[order] - 2 * np.pi, tht[order], tht[order] + 2 * np.pi])
        ext_idx = np.concatenate([order, order, order])
        lo = np.searchsorted(ext, tho - win, side="left")
        hi = np.searchsorted(ext, tho + win, side="right")
        hi = np.minimum(hi, lo + m)                               # a full turn at most: each tag once
        cnt = hi - lo
        if cnt.sum() == 0:
            continue
        oi = np.repeat(np.arange(n), cnt)
        offs = np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt)
        ti = ext_idx[np.repeat(lo, cnt) + offs]
        keep = (ro[oi] <= rt[ti] + BODY_M * 1.001 + 1e-9) & (oi != W[ti])
        oi, ti = oi[keep], ti[keep]
        if not len(oi):
            continue
        rel = P[oi] - T[ti]
        dd, l2 = d[ti], L2[ti]
        with np.errstate(divide="ignore", invalid="ignore"):
            u = np.where(l2 == 0, 0.0, (rel * dd).sum(1) / l2)
        u = np.clip(u, 0.0, 1.0)
        e = rel - u[:, None] * dd
        near = (e * e).sum(1) < b2
        total += np.bincount(ti[near], minlength=m)
    return total.tolist()


def run_path(venue: str, size: int, seed: int) -> Path:
    return WORKDIR / "runs" / f"{venue}_{size}_{seed}.pkl"


def record_one(venue: str, size: int, seed: int, minutes: float) -> dict:
    import backend.live_crowd as lc
    import live_sim
    from density_tune import record
    lc.PEOPLE_MAX = max(lc.PEOPLE_MAX, size)   # headless only: the Live demo keeps its 300 cap
    live_sim.bodies_between_all = bodies_between_fast   # the same counts, faster (record imports it per call)
    cfg = VENUES[venue]
    t0 = time.perf_counter()
    run = record(size, seed, minutes, venue_name=cfg["layout"], frame_s=cfg["frame_s"])
    for f in run["frames"]:
        f.pop("on_raw", None)
    run["wall_s"] = round(time.perf_counter() - t0, 1)
    p = run_path(venue, size, seed)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_bytes(pickle.dumps(run))
    tmp.replace(p)
    n = statistics.fmean(len(f["truth"]) for f in run["frames"][len(run["frames"]) // 2:])
    return {"venue": venue, "size": size, "seed": seed, "wall_s": run["wall_s"], "frames": len(run["frames"]),
            "in_second_half": round(n, 1)}


def cmd_record(venues, jobs: int) -> None:
    todo = [(v, s, seed, VENUES[v]["minutes"]) for v in venues for s in sorted(VENUES[v]["sizes"], reverse=True)
            for seed in VENUES[v]["seeds"] if not run_path(v, s, seed).exists()]
    # the slowest (biggest festival) runs first, so the pool ends evenly
    todo.sort(key=lambda j: -(j[1] ** 1.5 * j[3] * (3 if j[0] == "festival" else 1)))
    print(f"{len(todo)} runs to record", flush=True)
    t0 = time.perf_counter()
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        futs = {pool.submit(record_one, *j): j for j in todo}
        for f in as_completed(futs):
            print(json.dumps(f.result()), f"({time.perf_counter() - t0:.0f} s)", flush=True)


# ---------------------------------------------------------------- scoring one run

class _Refs:
    """The reference at one threshold over a run: the hotspots active per frame and the episodes."""

    def __init__(self, frames, threshold: float):
        tr = reference_tracker()
        self.active = []
        t = 0.0
        for f in frames:
            t = f["t"]
            tr.update(t, reference_hotspots(f["truth"], threshold))
            self.active.append([x.hotspot for x in tr.alerting() if x.last_seen == t])
        tr.finish(t)
        self.episodes = tr.episodes
        self.outlines = [[h.outline for h in a] for a in self.active]
        self.density = [reference_density(f["truth"]) for f in frames]     # per true position, per frame
        self.crowded_share = sum(bool(a) for a in self.active) / len(frames) if frames else None
        self._area: dict[int, float] = {}

    def area(self, h, room: Room) -> float:
        a = self._area.get(id(h))
        if a is None:
            a = self._area[id(h)] = free_area(buffered_hull(list(h.outline), 0.25, 8), room)
        return a


def _nan_none(v):
    return None if v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))) else v


def score_setting(run: dict, room: Room, method: str, params: dict, refs: dict[float, _Refs]) -> dict:
    """{cond: {"<method thr>/<reference thr>": scores}} for one setting on one run."""
    frames = run["frames"]
    minutes = len(frames) * run["frame_s"] / 60.0
    hours = minutes / 60.0
    meth = build_method(method, room, params)
    pairs = threshold_pairs(method)
    mthrs = sorted({p[0] for p in pairs})
    base = mthrs[0]
    field = not isinstance(meth, (GridMethod, DbscanMethod))
    lim = MATCH_M + 1e-9
    out = {}
    for c in CONDITIONS:
        trackers = {m: AlertTracker() for m in mthrs}
        changes = {m: 0 for m in mthrs}
        timed = {p: TimeScore() for p in pairs}
        loc = {p: [] for p in pairs}
        area = {p: [] for p in pairs}
        err = [0.0, 0.0, 0]
        t = 0.0
        for fi, f in enumerate(frames):
            t = f["t"]
            pts = f[c]
            res = meth.analyze(pts, base)
            inside = _inside(pts, room) if field else None
            truth = f["truth"]
            for (x, y), d in zip(truth, next(iter(refs.values())).density[fi]):
                v = res.density_at(x, y) - d
                err[0] += abs(v)
                err[1] += v
            err[2] += len(truth)
            for m in mthrs:
                hs = res.hotspots if m == base else hotspots_at(meth, res, m, inside, room)
                changes[m] += len(trackers[m].update(t, hs))
                alerting = [tr.hotspot for tr in trackers[m].alerting()]
                centres = [(h.x, h.y) for h in alerting]
                for p in pairs:
                    if p[0] != m:
                        continue
                    ref = refs[p[1]]
                    active, ref_now = ref.active[fi], ref.outlines[fi]
                    timed[p].add(centres, ref_now)
                    if not active:
                        continue
                    for h in alerting:
                        dist, k = min((distance_to_shape(h.x, h.y, r.outline), k) for k, r in enumerate(active))
                        if dist <= lim:
                            near = active[k]
                            loc[p].append(math.hypot(h.x - near.x, h.y - near.y))
                            ra = ref.area(near, room)
                            if ra > 0:
                                area[p].append(free_area(list(h.outline), room) / ra)
        out[c] = {}
        for m in mthrs:
            trackers[m].finish(t)
        for p in pairs:
            eps, refeps = trackers[p[0]].episodes, refs[p[1]].episodes
            s = score_run(eps, refeps, minutes, changes[p[0]])
            mt = match(eps, refeps)
            delays = [max(0.0, min(eps[ai].start for ai in hits) - refeps[ri].onset) for ri, hits in mt.items()]
            clears = [max(eps[ai].end for ai in hits) - refeps[ri].end for ri, hits in mt.items()]
            ts = timed[p].scores()
            matched = {ai for hits in mt.values() for ai in hits}
            row = {k: s[k] for k in ("precision", "recall", "f1")}
            row.update({k: ts[k] for k in ("time_precision", "time_recall", "time_f1")})
            row["false_alerts_per_h"] = (len(eps) - len(matched)) / hours if hours else None
            row["missed_per_h"] = (len(refeps) - len(mt)) / hours if hours else None
            row["delay_median_s"] = _nan_none(percentile(delays, 50))
            row["delay_p90_s"] = _nan_none(percentile(delays, 90))
            row["clear_delay_median_s"] = _nan_none(percentile(clears, 50))
            row["location_error_m"] = _nan_none(percentile(loc[p], 50))
            row["area_ratio"] = _nan_none(percentile(area[p], 50))
            row["density_mae"] = err[0] / err[2] if err[2] else None
            row["density_bias"] = err[1] / err[2] if err[2] else None
            row["flaps_per_h"] = changes[p[0]] / hours if hours else None
            row["reference_crowded_share"] = refs[p[1]].crowded_share
            row["alerts"] = len(eps)
            row["reference_episodes"] = len(refeps)
            out[c][f"{p[0]:g}/{p[1]:g}"] = row
    return out


def part_path(venue: str, size: int, seed: int, method: str) -> Path:
    return WORKDIR / "parts" / f"{venue}_{size}_{seed}_{method}.json"


def score_job(venue: str, size: int, seed: int, method: str) -> dict:
    from backend.demo_venue import load_venue
    t0 = time.perf_counter()
    run = pickle.loads(run_path(venue, size, seed).read_bytes())
    room = Room.from_venue(load_venue(VENUES[venue]["layout"]))
    refs = {r: _Refs(run["frames"], r) for r in sorted({p[1] for p in threshold_pairs(method)})}
    rows = []
    for params in settings()[method]:
        rows.append({"params": params, "scores": score_setting(run, room, method, params, refs)})
    part = {"venue": venue, "size": size, "seed": seed, "method": method, "rows": rows,
            "wall_s": round(time.perf_counter() - t0, 1)}
    p = part_path(venue, size, seed, method)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(part), encoding="utf-8")
    tmp.replace(p)
    return {"venue": venue, "size": size, "seed": seed, "method": method, "wall_s": part["wall_s"]}


# rough relative cost per frame of a method's whole sweep, so the slow jobs start first
_WEIGHT = {"dbscan": 6, "knn": 5, "voronoi": 5, "kde": 4, "grid": 2, "lab_grid": 1}


def cmd_score(venues, methods, jobs: int) -> None:
    todo = [(v, s, seed, m) for v in venues for s in VENUES[v]["sizes"] for seed in VENUES[v]["seeds"]
            for m in methods if run_path(v, s, seed).exists() and not part_path(v, s, seed, m).exists()]
    todo.sort(key=lambda j: -(_WEIGHT[j[3]] * j[1] * (VENUES[j[0]]["minutes"] / VENUES[j[0]]["frame_s"])))
    print(f"{len(todo)} score jobs", flush=True)
    t0 = time.perf_counter()
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        futs = {pool.submit(score_job, *j): j for j in todo}
        for i, f in enumerate(as_completed(futs), 1):
            print(f"[{i}/{len(todo)}]", json.dumps(f.result()), f"({time.perf_counter() - t0:.0f} s)", flush=True)


# ---------------------------------------------------------------- compute time (single process)

def cmd_time(venues, methods, frames_per: int = 40) -> None:
    """ms per analysis (median, p95) per setting and crowd size, one process, on frames sampled from the second half
    of the first test seed's run (noise On)."""
    from backend.demo_venue import load_venue
    out_p = WORKDIR / "timing.json"
    out = json.loads(out_p.read_text(encoding="utf-8")) if out_p.exists() else {}
    for v in venues:
        cfg = VENUES[v]
        room = Room.from_venue(load_venue(cfg["layout"]))
        for size in cfg["sizes"]:
            p = run_path(v, size, cfg["test"][0])
            if not p.exists():
                continue
            fr = pickle.loads(p.read_bytes())["frames"]
            half = fr[len(fr) // 2:]
            sample = [half[int(i * len(half) / frames_per)]["on"] for i in range(frames_per)]
            for m in methods:
                for params in settings()[m]:
                    key = f"{v}|{size}|{setting_key(m, params)}"
                    if key in out:
                        continue
                    meth = build_method(m, room, params)
                    for pts in sample[:3]:
                        meth.analyze(pts, 2.0)
                    ms = []
                    for pts in sample:
                        t0 = time.perf_counter()
                        meth.analyze(pts, 2.0)
                        ms.append((time.perf_counter() - t0) * 1000.0)
                    out[key] = {"median_ms": round(percentile(ms, 50), 3), "p95_ms": round(percentile(ms, 95), 3),
                                "people": round(statistics.fmean(len(s) for s in sample), 1)}
                out_p.write_text(json.dumps(out, indent=0), encoding="utf-8")
                print(v, size, m, "timed", flush=True)


# ---------------------------------------------------------------- aggregation and the report data

def load_parts() -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted((WORKDIR / "parts").glob("*.json"))]


def aggregate(parts: list[dict]) -> list[dict]:
    """One row per (venue, method, setting, threshold pair, size) with mean/sd over the seeds of each seed set
    ("all", "pick", "test") of each score, per condition, and the drop in time-F1 from noise Off to On."""
    acc: dict = {}
    for part in parts:
        v = part["venue"]
        for r in part["rows"]:
            for c, by_pair in r["scores"].items():
                for pair, s in by_pair.items():
                    key = (v, part["method"], json.dumps(r["params"], sort_keys=True), pair, part["size"])
                    acc.setdefault(key, {}).setdefault(part["seed"], {})[c] = s
    rows = []
    for (v, m, ps, pair, size), by_seed in sorted(acc.items()):
        mthr, rthr = (float(x) for x in pair.split("/"))
        row = {"venue": v, "method": m, "params": json.loads(ps), "threshold": mthr, "reference_threshold": rthr,
               "size": size, "seeds": sorted(by_seed)}
        for name, seeds in (("all", VENUES[v]["seeds"]), ("pick", VENUES[v]["pick"]), ("test", VENUES[v]["test"])):
            got = [by_seed[s] for s in seeds if s in by_seed]
            if not got:
                continue
            block = {c: {k: mean_sd([g[c].get(k) for g in got if c in g]) for k in SCORES} for c in CONDITIONS}
            drops = [g["off"]["time_f1"] - g["on"]["time_f1"] for g in got
                     if g.get("off", {}).get("time_f1") is not None and g.get("on", {}).get("time_f1") is not None]
            block["drop_off_to_on"] = mean_sd(drops)
            block["n"] = len(got)
            row[name] = block
        rows.append(row)
    return rows


def _m(row, seedset, cond, key):
    b = (row.get(seedset) or {}).get(cond, {}).get(key) if cond != "drop" else (row.get(seedset) or {}).get(
        "drop_off_to_on")
    return None if not b else b.get("mean")


def selection_score(rows: list[dict], seedset: str, cond: str = "on") -> float | None:
    """Mean time-F1 (noise On) over the given rows (crowd sizes x thresholds); None counts as missing."""
    vals = [_m(r, seedset, cond, "time_f1") for r in rows]
    vals = [v for v in vals if v is not None]
    return statistics.fmean(vals) if vals else None


def pick_best(rows: list[dict]) -> dict:
    """Per venue and method: the setting with the highest mean time-F1, noise On, over the crowd sizes and the four
    thresholds, on the pick seeds; reported on the test seeds. Also the best setting per threshold. Lab grid is
    picked against its own 5 /m2 reference."""
    out = {}
    for v in VENUES:
        out[v] = {}
        for m in METHODS:
            mine = [r for r in rows if r["venue"] == v and r["method"] == m and r["threshold"] == r["reference_threshold"]]
            if not mine:
                continue
            by_setting: dict = {}
            for r in mine:
                by_setting.setdefault(json.dumps(r["params"], sort_keys=True), []).append(r)
            cand = []
            for ps, rs in by_setting.items():
                s = selection_score(rs, "pick")
                if s is not None:
                    cand.append((s, ps))
            if not cand:
                continue
            cand.sort(key=lambda c: -c[0])
            s_pick, ps = cand[0]
            rs = by_setting[ps]
            per_thr = {}
            for thr in sorted({r["threshold"] for r in mine}):
                bt = [(selection_score([r for r in rss if r["threshold"] == thr], "pick"), p)
                      for p, rss in by_setting.items()]
                bt = [b for b in bt if b[0] is not None]
                if bt:
                    b = max(bt, key=lambda x: x[0])
                    rr = [r for r in by_setting[b[1]] if r["threshold"] == thr]
                    per_thr[f"{thr:g}"] = {"params": json.loads(b[1]), "pick_time_f1_on": b[0],
                                           "test_time_f1_on": selection_score(rr, "test"),
                                           "test_time_f1_off": selection_score(rr, "test", "off")}
            out[v][m] = {"params": json.loads(ps), "pick_time_f1_on": s_pick,
                         "test_time_f1_on": selection_score(rs, "test"),
                         "test_time_f1_off": selection_score(rs, "test", "off"),
                         "default_params": DEFAULTS[m],
                         "default_test_time_f1_on": selection_score(
                             by_setting.get(json.dumps(DEFAULTS[m], sort_keys=True), []), "test"),
                         "runner_up": [{"params": json.loads(p), "pick_time_f1_on": s} for s, p in cand[1:4]],
                         "per_threshold": per_thr}
    return out


def ranking(best: dict, rows: list[dict]) -> dict:
    """Per venue: the methods at their best setting, by test-seed time-F1 with noise On (Lab grid apart: its rule is
    a fixed 5 /m2, so it is ranked against the others only at the 2 /m2 reference)."""
    out = {}
    for v, per in best.items():
        lst = []
        for m, b in per.items():
            f1 = b["test_time_f1_on"]
            if m == "lab_grid":
                rs = [r for r in rows if r["venue"] == v and r["method"] == m and r["params"] == b["params"]
                      and r["reference_threshold"] == 2.0]
                f1_2 = selection_score(rs, "test")
                lst.append({"method": m, "test_time_f1_on": None, "test_time_f1_on_vs_2": f1_2,
                            "test_time_f1_on_own_5": f1, "note": "fixed 5 /m2 rule; not ranked"})
                continue
            lst.append({"method": m, "params": b["params"], "test_time_f1_on": f1,
                        "test_time_f1_off": b["test_time_f1_off"]})
        lst.sort(key=lambda d: -(d["test_time_f1_on"] if d["test_time_f1_on"] is not None else -1))
        out[v] = lst
    return out


def cost_flags(timing: dict) -> list[dict]:
    flags = []
    for key, t in timing.items():
        v, size, sk = key.split("|", 2)
        if t["median_ms"] > COST_LIMIT_MS[v] or t["p95_ms"] > COST_LIMIT_MS[v]:
            flags.append({"venue": v, "size": int(size), "setting": sk, **t, "limit_ms": COST_LIMIT_MS[v]})
    return flags


def _rel(p: Path) -> str:
    try:
        return p.relative_to(ROOT).as_posix()
    except ValueError:
        return str(p)


def charts(rows: list[dict], timing: dict) -> list[str]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    CHARTS.mkdir(parents=True, exist_ok=True)
    # the validated default categorical slots, in order (dataviz palette): one per threshold, then per method
    colors = {1.5: "#257de0", 2.0: "#f47230", 3.0: "#00b894", 4.0: "#f2a600", 5.0: "#ee7fac"}
    mcolors = dict(zip(METHODS, ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17")))
    made = []
    for m in METHODS:
        key = MAIN_PARAM[m]
        fig, axes = plt.subplots(2, 2, figsize=(11, 7.5), sharey=True)
        for i, v in enumerate(VENUES):
            for j, c in enumerate(("on", "off")):
                ax = axes[i][j]
                mine = [r for r in rows if r["venue"] == v and r["method"] == m]
                thr_pairs = sorted({(r["threshold"], r["reference_threshold"]) for r in mine})
                for mt, rt in thr_pairs:
                    rs = [r for r in mine if r["threshold"] == mt and r["reference_threshold"] == rt]
                    xs = sorted({r["params"][key] for r in rs})
                    ys = []
                    for x in xs:
                        sub = [r for r in rs if r["params"][key] == x]
                        if m == "grid":     # the cell-size line uses grid_params' min_people
                            sub = [r for r in sub if r["params"]["min_people"] == grid_params(x)["min_people"]]
                        best = None
                        by = {}
                        for r in sub:
                            by.setdefault(json.dumps(r["params"], sort_keys=True), []).append(r)
                        for rr in by.values():
                            s = selection_score(rr, "all", c)
                            if s is not None and (best is None or s > best):
                                best = s
                        ys.append(best)
                    lab = f"alert {mt:g} /m²" if mt == rt else f"alert {mt:g}, reference {rt:g} /m²"
                    ax.plot(xs, [y if y is not None else float("nan") for y in ys], marker="o",
                            color=colors.get(rt if m == "lab_grid" else mt, "#666666"), label=lab, lw=2, ms=6)
                ax.set_title(f"{v.capitalize()}, UWB noise {c.capitalize()}", fontsize=10)
                ax.set_xlabel(key + (" (best min_people per eps)" if m == "dbscan" else ""))
                ax.grid(alpha=0.3)
                ax.set_ylim(0, 1)
                if j == 0:
                    ax.set_ylabel("time-F1, mean over crowd sizes")
                if i == 0 and j == 1:
                    ax.legend(fontsize=8, loc="lower right")
        fig.suptitle(f"{LABELS[m]}: time-F1 against {key} (all seeds)")
        fig.tight_layout()
        p = CHARTS / f"{m}.png"
        fig.savefig(p, dpi=110)
        plt.close(fig)
        made.append(_rel(p))
    if timing:
        fig, axes = plt.subplots(1, 2, figsize=(11, 4.5))
        for ax, v in zip(axes, VENUES):
            for mi, m in enumerate(METHODS):
                ds = DEFAULTS[m]
                keyd = setting_key(m, ds)
                pts = sorted((int(k.split("|")[1]), t) for k, t in timing.items()
                             if k.startswith(v + "|") and k.split("|", 2)[2] == keyd)
                if not pts:
                    worst = {}
                    for k, t in timing.items():
                        vv, s, sk = k.split("|", 2)
                        if vv == v and sk.startswith(m + " "):
                            worst[int(s)] = max(worst.get(int(s), 0), t["median_ms"])
                    pts = sorted((s, {"median_ms": w}) for s, w in worst.items())
                ax.plot([p[0] for p in pts], [p[1]["median_ms"] for p in pts], marker="o", label=LABELS[m],
                        color=mcolors[m], lw=2, ms=6)
            ax.axhline(COST_LIMIT_MS[v], color="#666666", ls="--", lw=1, label=f"limit {COST_LIMIT_MS[v]:g} ms")
            ax.set_yscale("log")
            ax.set_title(f"{v.capitalize()}: ms per analysis (median, default settings)", fontsize=10)
            ax.set_xlabel("people")
            ax.set_ylabel("ms")
            ax.grid(alpha=0.3, which="both")
            ax.legend(fontsize=8)
        fig.tight_layout()
        p = CHARTS / "compute_time.png"
        fig.savefig(p, dpi=110)
        plt.close(fig)
        made.append(_rel(p))
    return made


def _clean(o):
    if isinstance(o, float):
        return None if (math.isnan(o) or math.isinf(o)) else round(o, 4)
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    return o


def cmd_report(no_charts: bool = False) -> dict:
    parts = load_parts()
    rows = aggregate(parts)
    tp = WORKDIR / "timing.json"
    timing = json.loads(tp.read_text(encoding="utf-8")) if tp.exists() else {}
    best = pick_best(rows)
    runs_meta = {}
    for p in sorted((WORKDIR / "runs").glob("*.pkl")):
        run = pickle.loads(p.read_bytes())
        fr = run["frames"]
        runs_meta[p.stem] = {"wall_s": run.get("wall_s"), "frames": len(fr),
                             "in_second_half": round(statistics.fmean(len(f["truth"]) for f in fr[len(fr) // 2:]), 1),
                             "in_at_end": len(fr[-1]["truth"]) if fr else 0}
    report = {
        "schema_version": 1,
        "generated": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "config": {"venues": {v: {**c, "sizes": list(c["sizes"]), "seeds": list(c["seeds"]), "pick": list(c["pick"]),
                                  "test": list(c["test"])} for v, c in VENUES.items()},
                   "thresholds": list(THRESHOLDS), "lab_level": LAB_LEVEL, "settings": settings(),
                   "reference": "people within 1.0 m of each true position, self included, / pi m2; a group at or "
                                "above the threshold, linked within 1 m, for 2 s (backend/density_score.py)",
                   "selection": "highest mean time-F1 (noise On) over the crowd sizes and thresholds on the pick "
                                "seeds; reported on the test seeds",
                   "cost_limit_ms": COST_LIMIT_MS},
        "runs": runs_meta,
        "score_wall_s": round(sum(p["wall_s"] for p in parts), 1),
        "best": best,
        "ranking": ranking(best, rows),
        "timing": timing,
        "cost_flags": cost_flags(timing),
        "rows": rows,
    }
    report = _clean(report)
    if not no_charts:
        report["charts"] = charts(rows, timing)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:     # one row per line: diffable, not huge
        rest = {k: v for k, v in report.items() if k != "rows"}
        fh.write(json.dumps(rest, indent=1)[:-2] + ',\n "rows": [\n')
        fh.write(",\n".join(json.dumps(r, separators=(",", ":")) for r in report["rows"]))
        fh.write("\n ]\n}\n")
    return report



# ---------------------------------------------------------------- markdown tables for the written report

SHORT = {"cell_m": "cell", "min_people": "min", "eps_m": "eps", "sigma_m": "σ", "max_radius_m": "R", "k": "k"}
VARIED = {"grid": ("cell_m", "min_people"), "lab_grid": ("cell_m",), "dbscan": ("eps_m", "min_people"),
          "kde": ("sigma_m",), "voronoi": ("max_radius_m",), "knn": ("k",)}


def label(method: str, params: dict) -> str:
    return ", ".join(f"{SHORT[k]} {params[k]:g}" for k in VARIED[method])


def _f(v, nd=2):
    return "—" if v is None else f"{v:.{nd}f}"


def _avg(rows, seedset, cond, key):
    vals = [_m(r, seedset, cond, key) for r in rows]
    vals = [v for v in vals if v is not None]
    return statistics.fmean(vals) if vals else None


def _by_setting(rows, venue, method, matched=True):
    out: dict = {}
    for r in rows:
        if r["venue"] == venue and r["method"] == method and (r["threshold"] == r["reference_threshold"]) == matched:
            out.setdefault(json.dumps(r["params"], sort_keys=True), []).append(r)
    return out


DETAIL = (("time_precision", "Time P", 2), ("time_recall", "Time R", 2), ("f1", "Per-alert F1", 2),
          ("false_alerts_per_h", "False/h", 0), ("missed_per_h", "Missed/h", 0), ("delay_median_s", "Delay med s", 1),
          ("delay_p90_s", "Delay p90 s", 1), ("clear_delay_median_s", "Clear s", 1), ("location_error_m", "Loc err m", 2),
          ("area_ratio", "Area ratio", 2), ("density_mae", "MAE /m²", 2), ("density_bias", "Bias /m²", 2),
          ("flaps_per_h", "Flaps/h", 0))


def method_table(report: dict, venue: str, method: str, top: int = 6, seedset: str = "all") -> list[str]:
    """The best settings of a method on a venue: time-F1 per threshold and every score at 2 /m2 (Lab grid: 5 /m2),
    means over the crowd sizes and seeds (noise On; Off in brackets for time-F1)."""
    rows = report["rows"]
    timing = report.get("timing") or {}
    big = max(VENUES[venue]["sizes"])
    bys = _by_setting(rows, venue, method)
    ranked = sorted(bys.items(), key=lambda kv: -(_avg(kv[1], seedset, "on", "time_f1") or -1))
    thrs = sorted({r["threshold"] for r in rows if r["venue"] == venue and r["method"] == method
                   and r["threshold"] == r["reference_threshold"]})
    main_thr = 2.0 if 2.0 in thrs else thrs[0]
    head = ("| Setting | Time-F1 On (Off), mean | " + " | ".join(f"@{t:g} On" for t in thrs)
            + f" | " + " | ".join(d[1] + f" @{main_thr:g}" for d in DETAIL) + f" | Drop Off→On | ms @{big} med / p95 |")
    out = [head, "|" + "---|" * (head.count("|") - 1)]
    for ps, rs in ranked[:top]:
        params = json.loads(ps)
        cells = [label(method, params) + (" (default)" if params == DEFAULTS[method] else ""),
                 f"{_f(_avg(rs, seedset, 'on', 'time_f1'))} ({_f(_avg(rs, seedset, 'off', 'time_f1'))})"]
        for t in thrs:
            cells.append(_f(_avg([r for r in rs if r["threshold"] == t], seedset, "on", "time_f1")))
        at = [r for r in rs if r["threshold"] == main_thr]
        for key, _lab, nd in DETAIL:
            cells.append(_f(_avg(at, seedset, "on", key), nd))
        cells.append(_f(_avg(at, seedset, "drop", None)))
        tk = timing.get(f"{venue}|{big}|{setting_key(method, params)}")
        cells.append(f"{tk['median_ms']:.1f} / {tk['p95_ms']:.1f}" if tk else "—")
        out.append("| " + " | ".join(cells) + " |")
    return out


def best_tables(report: dict) -> list[str]:
    out = []
    for v in VENUES:
        cfg = VENUES[v]
        out += [f"#### {v.capitalize()} (pick seeds {', '.join(map(str, cfg['pick']))}; test seeds "
                f"{', '.join(map(str, cfg['test']))})", "",
                "| Method | Best setting (picked on pick seeds) | Time-F1 On, pick | Time-F1 On, test | Time-F1 Off, test "
                "| Default setting | Default time-F1 On, test | Best per threshold (1.5 / 2 / 3 / 4 /m²) |",
                "|---|---|---|---|---|---|---|---|"]
        for m, b in report["best"][v].items():
            pt = b.get("per_threshold") or {}
            per = " / ".join(label(m, pt[k]["params"]) for k in sorted(pt, key=float)) if m != "lab_grid" else "—"
            out.append(f"| {LABELS[m]} | {label(m, b['params'])} | {_f(b['pick_time_f1_on'])} | "
                       f"{_f(b['test_time_f1_on'])} | {_f(b['test_time_f1_off'])} | {label(m, b['default_params'])} | "
                       f"{_f(b['default_test_time_f1_on'])} | {per} |")
        out.append("")
    return out


def ranking_tables(report: dict) -> list[str]:
    out = []
    for v, lst in report["ranking"].items():
        out += [f"#### {v.capitalize()} (test seeds; mean over crowd sizes and the four thresholds)", "",
                "| Rank | Method | Setting | Time-F1 On | Time-F1 Off |", "|---|---|---|---|---|"]
        k = 0
        for d in lst:
            if d["method"] == "lab_grid":
                continue
            k += 1
            out.append(f"| {k} | {LABELS[d['method']]} | {label(d['method'], d['params'])} | "
                       f"{_f(d['test_time_f1_on'])} | {_f(d['test_time_f1_off'])} |")
        lab = next((d for d in lst if d["method"] == "lab_grid"), None)
        if lab:
            out.append(f"| — | Lab grid | {label('lab_grid', report['best'][v]['lab_grid']['params'])} | "
                       f"{_f(lab['test_time_f1_on_own_5'])} vs its own 5 /m² reference; "
                       f"{_f(lab['test_time_f1_on_vs_2'])} vs 2 /m² | not ranked |")
        out.append("")
    return out


def threshold_ranking(report: dict, venue: str) -> list[str]:
    """Per alert threshold: each method's best setting at that threshold (picked on the pick seeds), its test-seed
    time-F1 with noise On (mean over the crowd sizes), methods in order."""
    thrs = [f"{t:g}" for t in THRESHOLDS]
    out = ["| Threshold | " + " | ".join(f"#{i}" for i in range(1, 6)) + " |", "|---|" + "---|" * 5]
    for t in thrs:
        cand = []
        for m, b in report["best"][venue].items():
            pt = (b.get("per_threshold") or {}).get(t)
            if m == "lab_grid" or not pt or pt["test_time_f1_on"] is None:
                continue
            cand.append((pt["test_time_f1_on"], m, pt["params"]))
        cand.sort(key=lambda c: -c[0])
        out.append(f"| {t} /m² | " + " | ".join(f"{LABELS[m]} ({label(m, ps)}) {f1:.2f}" for f1, m, ps in cand) + " |")
    return out


def size_table(report: dict, venue: str) -> list[str]:
    """Time-F1 On / Off per crowd size at 2 /m2 for each method's best setting (test seeds)."""
    sizes = VENUES[venue]["sizes"]
    out = ["| Method (best setting) | " + " | ".join(f"{s} people" for s in sizes) + " |",
           "|---|" + "---|" * len(sizes)]
    for m, b in report["best"][venue].items():
        thr = LAB_LEVEL if m == "lab_grid" else 2.0
        cells = []
        for s in sizes:
            r = next((r for r in report["rows"] if r["venue"] == venue and r["method"] == m and r["size"] == s
                      and r["params"] == b["params"] and r["threshold"] == thr and r["reference_threshold"] == thr),
                     None)
            cells.append(f"{_f(_m(r, 'test', 'on', 'time_f1'))} / {_f(_m(r, 'test', 'off', 'time_f1'))}" if r else "—")
        out.append(f"| {LABELS[m]} ({label(m, b['params'])}) | " + " | ".join(cells) + " |")
    share = []
    for s in sizes:
        r = next((r for r in report["rows"] if r["venue"] == venue and r["size"] == s and r["threshold"] == 2.0
                  and r["reference_threshold"] == 2.0), None)
        v = _m(r, "test", "on", "reference_crowded_share") if r else None
        share.append("—" if v is None else f"{100 * v:.0f} %")
    out.append("| *Reference crowded time @2* | " + " | ".join(share) + " |")
    return out


def appendix(report: dict) -> list[str]:
    cols = (("time_f1", 2), ("time_precision", 2), ("time_recall", 2), ("f1", 2), ("false_alerts_per_h", 0),
            ("missed_per_h", 0), ("delay_median_s", 1), ("delay_p90_s", 1), ("clear_delay_median_s", 1),
            ("location_error_m", 2), ("area_ratio", 2), ("density_mae", 2), ("density_bias", 2), ("flaps_per_h", 0))
    out = []
    for v in VENUES:
        for m in METHODS:
            rs = [r for r in report["rows"] if r["venue"] == v and r["method"] == m]
            if not rs:
                continue
            out += [f"#### {v.capitalize()}: {LABELS[m]}", "",
                    "| Setting | Thr (ref) | People | Time-F1 On / Off | Time P | Time R | Per-alert F1 | False/h | "
                    "Missed/h | Delay med | Delay p90 | Clear | Loc err | Area | MAE | Bias | Flaps/h | Drop |",
                    "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
            rs.sort(key=lambda r: (json.dumps([r["params"][k] for k in VARIED[m]]), r["threshold"],
                                   r["reference_threshold"], r["size"]))
            for r in rs:
                thr = f"{r['threshold']:g}" + (f" ({r['reference_threshold']:g})"
                                               if r["threshold"] != r["reference_threshold"] else "")
                cells = [label(m, r["params"]), thr, str(r["size"]),
                         f"{_f(_m(r, 'all', 'on', 'time_f1'))} / {_f(_m(r, 'all', 'off', 'time_f1'))}"]
                cells += [_f(_m(r, "all", "on", k), nd) for k, nd in cols[1:]]
                cells.append(_f(_m(r, "all", "drop", None)))
                out.append("| " + " | ".join(cells) + " |")
            out.append("")
    return out


def timing_table(report: dict) -> list[str]:
    timing = report.get("timing") or {}
    out = []
    for v in VENUES:
        sizes = VENUES[v]["sizes"]
        out += [f"#### {v.capitalize()} (ms per analysis, median / p95; limit {COST_LIMIT_MS[v]:g} ms)", "",
                "| Method | Setting | " + " | ".join(f"{s} people" for s in sizes) + " |",
                "|---|---|" + "---|" * len(sizes)]
        for m in METHODS:
            for params in settings()[m]:
                cells = []
                for s in sizes:
                    t = timing.get(f"{v}|{s}|{setting_key(m, params)}")
                    flag = " ⚠" if t and max(t["median_ms"], t["p95_ms"]) > COST_LIMIT_MS[v] else ""
                    cells.append(f"{t['median_ms']:.1f} / {t['p95_ms']:.1f}{flag}" if t else "—")
                out.append(f"| {LABELS[m]} | {label(m, params)} | " + " | ".join(cells) + " |")
        out.append("")
    return out


def cmd_tables(path: Path) -> None:
    report = json.loads(OUT.read_text(encoding="utf-8"))
    lines = ["## Best settings", ""] + best_tables(report) + ["## Ranking", ""] + ranking_tables(report)
    for v in VENUES:
        lines += [f"## Ranking per threshold, {v}", ""] + threshold_ranking(report, v) + [""]
    for v in VENUES:
        lines += [f"## Per size, {v}", ""] + size_table(report, v) + [""]
    for m in METHODS:
        for v in VENUES:
            lines += [f"## {LABELS[m]}, {v}: best settings (all seeds)", ""] + method_table(report, v, m) + [""]
    lines += ["## Timing", ""] + timing_table(report)
    lines += ["## Appendix", ""] + appendix(report)
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=("record", "score", "time", "report", "tables", "all"))
    ap.add_argument("--tables-out", type=Path, default=WORKDIR / "tables.md")
    ap.add_argument("--venues", default=",".join(VENUES))
    ap.add_argument("--methods", default=",".join(METHODS))
    ap.add_argument("--jobs", type=int, default=MAX_JOBS)
    ap.add_argument("--no-charts", action="store_true")
    a = ap.parse_args(argv)
    jobs = max(1, min(MAX_JOBS, a.jobs))
    venues = [v for v in a.venues.split(",") if v]
    methods = [m for m in a.methods.split(",") if m]
    if a.cmd in ("record", "all"):
        cmd_record(venues, jobs)
    if a.cmd in ("score", "all"):
        cmd_score(venues, methods, jobs)
    if a.cmd in ("time", "all"):
        cmd_time(venues, methods)
    if a.cmd in ("report", "all"):
        cmd_report(a.no_charts)
    if a.cmd in ("tables", "all"):
        cmd_tables(a.tables_out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
