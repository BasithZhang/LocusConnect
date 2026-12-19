"""Compare the crowd density methods on the same simulated runs, against one shared reference.

    .venv/Scripts/python.exe scripts/density_compare.py                  # 3 sizes x 5 seeds x 10 min, writes the
                                                                         # JSON and the README block
    .venv/Scripts/python.exe scripts/density_compare.py --quick          # 1 seed x 2 min, JSON to stdout
    .venv/Scripts/python.exe scripts/density_compare.py --quick --out evaluation/density_methods.json

Each (crowd size, seed) is one headless run of the Live demo's natural crowd (backend/live_crowd.py) measured by
two UWB models: noise On (the error model, seed + 1) and noise Off (exact positions). Every FRAME_S (0.2 s, the UWB
send grid) the readings that have arrived are delivered, and each of the seven methods (five demo methods, two grid
baselines) analyses the fresh fixes (at most FRESH_S old) of each condition. The shared reference is computed on the
true positions: per person, the people within 1.0 m (self included) / pi m2; a reference hotspot is a group of
people at or above the threshold, linked within 1.0 m, lasting 2 s. Scores per method and condition:
time-based precision, recall and F1 (the primary score: precision = share of alert time within 1.5 m of reference
crowding in the same frame, recall = share of reference-crowded time with an alert within 1.5 m), per-alert
precision, recall and F1 (secondary: an alert counts as correct if it touches reference crowding at one frame),
false alarms/min, alert delay (median, p95), density MAE at the true positions, flicker, and the cost (ms per frame,
median and p95). Every score is reported as mean +/- sd over seeds, per crowd size; robustness is time-F1 On /
time-F1 Off. Lab grid alerts at a fixed 5 people/m2, so it is also scored against a 5 people/m2 reference. The share
of frames in which the reference finds crowding is reported per crowd size.

At 5 people/m2, the Live demo's level, run
    .venv/Scripts/python.exe scripts/density_compare.py --threshold 5 --out evaluation/density_methods_5.json --no-readme
The reference is then 5 people in a 1 m2 circle, DBSCAN + Grid takes part; Grid is the lab's rule at that level.

Run time: about 30-60 minutes at the defaults on 4+ cores (one process per (size, seed) job), about 2 minutes with
--quick. Needs the simulator environment (jupedsim).
"""
from __future__ import annotations

import argparse
import datetime
import json
import math
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from backend.attendee import FRESH_S  # noqa: E402
from backend.crowd_metrics import percentile  # noqa: E402
from backend.demo_venue import load_venue  # noqa: E402
from backend.density import (ALL_METHODS, DEFAULT_METHOD, DEFAULT_THRESHOLD, DEFAULTS, LABELS,  # noqa: E402
                             LIVE_METHODS, make_method)
from backend.density_alerts import MATCH_M, AlertTracker  # noqa: E402
from backend.density_geom import Point, Room, buffered_hull, distance_to_shape, free_area, polygon_area  # noqa: E402
from backend.density_score import (LIVE_REF_RADIUS_M, REF_RADIUS_M, TimeScore, match, mean_sd, reference_density, reference_groups,  # noqa: E402
                                   reference_hotspots, reference_tracker, robustness, score_run)
from backend.live_crowd import DEFAULT_MODEL  # noqa: E402
from density_tune import SITUATIONS  # noqa: E402

SIZES = (20, 40, 60, 75)
SEEDS = 5
MINUTES = 10.0
QUICK_SEEDS = 1
QUICK_MINUTES = 2.0
FIRST_SEED = 11          # the assessment's seeds start here; the tuning used seeds 1-3
COST_SIZES = (20, 40, 75, 150)
FRAME_S = 0.2            # the hub's density rate (backend/attendee.DENSITY_EVERY_S, 5 Hz)
CONDITIONS = ("on", "off")
MARK_START = "<!-- density-methods:start -->"
MARK_END = "<!-- density-methods:end -->"
SCORES = ("time_precision", "time_recall", "time_f1", "precision", "recall", "f1", "false_alarms_per_min",
          "false_alerts_per_h", "missed_per_h", "delay_median_s", "delay_p90_s", "delay_p95_s", "clear_delay_median_s",
          "location_error_m", "area_ratio", "density_mae", "density_bias", "flicker_per_min", "flaps_per_h",
          "cost_median_ms", "cost_p95_ms")
REFERENCE = "people within 1.0 m, self included, / π m²"
REFERENCE_5 = "5 or more people in a 1 m² circle around a person"
LIVE_LEVEL = 5.0                      # from this alert level on: the Live demo's reference and methods
MIN_CROWDED = 0.02                    # a size with less crowding than this says nothing about a method
EVERY = ("combined",) + ALL_METHODS   # the order the methods are reported in
OWN_REF = {"lab_grid": 5.0}           # baselines with a fixed rule, also scored against a reference at that level
INFLATED = 1.25                       # time-F1 On above this many times Off: flagged as noise-inflated
LOSS = 0.8                            # robustness below this: "loses more than 20 %"...
LOSS_MIN_OFF = 0.1                    # ...but only when time-F1 Off is at least this
OWN_KEYS = ("time_precision", "time_recall", "time_f1", "precision", "recall", "f1", "false_alarms_per_min")


def methods_at(threshold: float) -> tuple[str, ...]:
    """At the Live demo's level: its own methods (there Grid is the lab's rule). Below it: the first comparison's."""
    return LIVE_METHODS if threshold >= LIVE_LEVEL else ALL_METHODS


def ref_radius(threshold: float) -> float:
    return LIVE_REF_RADIUS_M if threshold >= LIVE_LEVEL else REF_RADIUS_M


def fixed_rule(m: str, threshold: float) -> bool:
    """A baseline whose own fixed level is not the level of the comparison."""
    return m in OWN_REF and OWN_REF[m] != threshold


def fresh_fixes(latest: dict[str, tuple[float, float, float, float]], now: float) -> list[Point]:
    """`latest`: tag -> (x, y, t_measured, arrival). The points that arrived at most FRESH_S ago."""
    return [(x, y) for x, y, _t, arrival in latest.values() if now - arrival <= FRESH_S + 1e-9]


def _nan_none(v):
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else v


def run_one(size: int, seed: int, minutes: float, threshold: float = 2.0, save: str | None = None,
            source: str | None = None) -> dict:
    """One crowd run of the live pipeline (density_tune.record: LiveCrowd, LEAPS UWB model at 10 Hz, the fog node's
    tracker), measured with UWB noise On (the tracker's estimates) and Off (exact positions), every FRAME_S (the
    hub's 5 Hz density rate); {"on": {method: scores}, "off": {...}, ...}."""
    from density_tune import record
    if source and (Path(source) / f"run_{size}_{seed}.pkl").exists():   # replay a run recorded with --save-runs
        import pickle
        return assess(pickle.loads((Path(source) / f"run_{size}_{seed}.pkl").read_bytes()), threshold)
    run = record(size, seed, minutes, labels=True)
    if save:      # keep the recorded frames, so density_tune.py can replay them (e.g. --before)
        import pickle
        Path(save).mkdir(parents=True, exist_ok=True)
        (Path(save) / f"run_{size}_{seed}.pkl").write_bytes(pickle.dumps(run))
    return assess(run, threshold)


def _majority(items):
    best, n = None, -1
    for v in set(items):
        c = items.count(v)
        if c > n or (c == n and str(v) < str(best)):
            best, n = v, c
    return best


def _hull_area(outline) -> float:
    return polygon_area(list(outline))


def assess(run: dict, threshold: float = 2.0, methods=None) -> dict:
    methods, radius = methods or methods_at(threshold), ref_radius(threshold)
    venue = load_venue()
    room = Room.from_venue(venue)
    frames = run["frames"]
    minutes = len(frames) * FRAME_S / 60.0
    hours = minutes / 60.0
    meths = {m: make_method(m, room) for m in methods}
    trackers = {c: {m: AlertTracker() for m in methods} for c in CONDITIONS}
    changes = {c: {m: 0 for m in methods} for c in CONDITIONS}
    err = {c: {m: [0.0, 0.0, 0] for m in methods} for c in CONDITIONS}    # abs sum, signed sum, n
    cost = {c: {m: [] for m in methods} for c in CONDITIONS}
    timed = {c: {m: TimeScore() for m in methods} for c in CONDITIONS}
    loc = {c: {m: [] for m in methods} for c in CONDITIONS}
    area = {c: {m: [] for m in methods} for c in CONDITIONS}
    sit_rec = {c: {m: {} for m in methods} for c in CONDITIONS}          # situation -> [hits, frames]
    sit_prec = {c: {m: {} for m in methods} for c in CONDITIONS}
    ref_tracker = reference_tracker()
    own_ref = {m: reference_tracker() for m in OWN_REF if m in methods and fixed_rule(m, threshold)}
    own_timed = {c: {m: TimeScore() for m in own_ref} for c in CONDITIONS}
    crowded = {"main": 0, **{m: 0 for m in own_ref}}
    lim = MATCH_M + 1e-9
    t = 0.0
    for f in frames:
        t = f["t"]
        truth = f["truth"]
        labels = f.get("labels") or [("aisle", False)] * len(truth)
        ref = reference_density(truth, radius)
        groups = reference_groups(truth, threshold, radius)
        members = {id(h): idx for h, idx in groups}
        ref_tracker.update(t, [h for h, _ in groups])
        active = [tr.hotspot for tr in ref_tracker.alerting() if tr.last_seen == t]
        ref_now = [h.outline for h in active]
        crowded["main"] += bool(ref_now)
        ref_sit = []
        for h in active:
            idx = members.get(id(h), [])
            what = _majority([labels[i][0] for i in idx]) if idx else "aisle"
            edge = sum(labels[i][1] for i in idx) * 2 > len(idx) if idx else False
            ref_sit.append((what, edge))
        own_now = {}
        for m, tr in own_ref.items():
            tr.update(t, reference_hotspots(truth, OWN_REF[m]))
            own_now[m] = [x.hotspot.outline for x in tr.alerting() if x.last_seen == t]
            crowded[m] += bool(own_now[m])
        for c in CONDITIONS:
            pts = f[c]
            for m, meth in meths.items():
                t0 = time.perf_counter()
                res = meth.analyze(pts, threshold)
                cost[c][m].append((time.perf_counter() - t0) * 1000.0)
                changes[c][m] += len(trackers[c][m].update(t, res.hotspots))
                alerting = [tr.hotspot for tr in trackers[c][m].alerting()]
                centres = [(h.x, h.y) for h in alerting]
                timed[c][m].add(centres, ref_now)
                if m in own_now:
                    own_timed[c][m].add(centres, own_now[m])
                e = err[c][m]
                for (x, y), d in zip(truth, ref):
                    v = res.density_at(x, y) - d
                    e[0] += abs(v)
                    e[1] += v
                e[2] += len(truth)
                for h in alerting:
                    if active:
                        dist, k = min((distance_to_shape(h.x, h.y, r.outline), k) for k, r in enumerate(active))
                        near = active[k]
                        if dist <= lim:     # matched: how far its centre is from the crowd's centre
                            loc[c][m].append(math.hypot(h.x - near.x, h.y - near.y))
                            ra = free_area(buffered_hull(list(near.outline), 0.25, 8), room)
                            if ra > 0:
                                area[c][m].append(free_area(list(h.outline), room) / ra)
                    near_people = [labels[i][0] for i, (x, y) in enumerate(truth)
                                   if math.hypot(x - h.x, y - h.y) <= MATCH_M]
                    key = _majority(near_people) if near_people else "empty"
                    hit = any(distance_to_shape(h.x, h.y, r) <= lim for r in ref_now)
                    row = sit_prec[c][m].setdefault(key, [0, 0])
                    row[0] += hit
                    row[1] += 1
                for (what, edge), r in zip(ref_sit, ref_now):
                    hit = any(distance_to_shape(ax, ay, r) <= lim for ax, ay in centres)
                    for key in ([what] + (["edge"] if edge else [])):
                        row = sit_rec[c][m].setdefault(key, [0, 0])
                        row[0] += hit
                        row[1] += 1
    ref_tracker.finish(t)
    refs = ref_tracker.episodes
    for tr in own_ref.values():
        tr.finish(t)
    out = {}
    for c in CONDITIONS:
        out[c] = {}
        for m in methods:
            trackers[c][m].finish(t)
            eps = trackers[c][m].episodes
            s = score_run(eps, refs, minutes, changes[c][m])
            mt = match(eps, refs)
            delays = [max(0.0, min(eps[ai].start for ai in hits) - refs[ri].onset) for ri, hits in mt.items()]
            clears = [max(eps[ai].end for ai in hits) - refs[ri].end for ri, hits in mt.items()]
            ts = timed[c][m].scores()
            s.update({k: ts[k] for k in ("time_precision", "time_recall", "time_f1")})
            matched = {ai for hits in mt.values() for ai in hits}
            s["false_alerts_per_h"] = (len(eps) - len(matched)) / hours if hours else None
            s["missed_per_h"] = (len(refs) - len(mt)) / hours if hours else None
            s["delay_p90_s"] = _nan_none(percentile(delays, 90))
            s["clear_delay_median_s"] = _nan_none(percentile(clears, 50))
            s["location_error_m"] = _nan_none(percentile(loc[c][m], 50))
            s["area_ratio"] = _nan_none(percentile(area[c][m], 50))
            n = err[c][m][2]
            s["density_mae"] = err[c][m][0] / n if n else None
            s["density_bias"] = err[c][m][1] / n if n else None
            s["flaps_per_h"] = changes[c][m] / hours if hours else None
            s["cost_median_ms"] = _nan_none(percentile(cost[c][m], 50))
            s["cost_p95_ms"] = _nan_none(percentile(cost[c][m], 95))
            out[c][m] = s
            out.setdefault("situations", {}).setdefault(c, {})[m] = {
                "recall": {k: v for k, v in sit_rec[c][m].items()},
                "precision": {k: v for k, v in sit_prec[c][m].items()}}
    out["reference_episodes"] = len(refs)
    out["reference_crowded_share"] = crowded["main"] / len(frames) if frames else None
    out["own_reference"] = {}
    for m, tr in own_ref.items():
        o = {"threshold": OWN_REF[m], "reference_crowded_share": crowded[m] / len(frames) if frames else None}
        for c in CONDITIONS:
            s = score_run(trackers[c][m].episodes, tr.episodes, minutes, changes[c][m])
            ts = own_timed[c][m].scores()
            s.update({k: ts[k] for k in ("time_precision", "time_recall", "time_f1")})
            o[c] = {k: s[k] for k in OWN_KEYS}
        out["own_reference"][m] = o
    return out


def pool_situations(per_seed: list[dict]) -> dict:
    """{cond: {method: {"recall": {situation: share}, "precision": {...}, "frames": {"recall": {...}, ...}}}}:
    hits over frames, pooled over the seeds."""
    out = {}
    for c in CONDITIONS:
        out[c] = {}
        for m in per_seed[0][c]:
            row = {"recall": {}, "precision": {}, "frames": {"recall": {}, "precision": {}}}
            for kind in ("recall", "precision"):
                tot: dict = {}
                for run in per_seed:
                    for k, (h, n) in ((run.get("situations") or {}).get(c, {}).get(m, {}).get(kind, {})).items():
                        t = tot.setdefault(k, [0, 0])
                        t[0] += h
                        t[1] += n
                for k, (h, n) in tot.items():
                    row[kind][k] = h / n if n else None
                    row["frames"][kind][k] = n
            out[c][m] = row
    return out


def _crowd(n: int, seed: int = 7) -> list[Point]:
    """Half the people spread over the free floor, plus two packed groups of a quarter each (test_density_budget)."""
    import random
    rng, rm, pts = random.Random(seed), Room.from_venue(load_venue()), []
    while len(pts) < n - 2 * (n // 4):
        p = (rng.uniform(0, rm.width), rng.uniform(0, rm.depth))
        if rm.free(*p):
            pts.append(p)
    for c in ((6.6, 1.8), (2.2, 5.0)):
        k = 0
        while k < n // 4:
            p = (c[0] + rng.uniform(-0.45, 0.45), c[1] + rng.uniform(-0.45, 0.45))
            if rm.free(*p):
                pts.append(p)
                k += 1
    return pts


def compute_cost(sizes=COST_SIZES, repeats: int = 40, methods=ALL_METHODS, threshold: float = 2.0) -> dict:
    """ms per analysis (median, p95) per method and crowd size, single-threaded on this machine, and the share of one
    CPU core at the hub's 5 Hz density rate."""
    room = Room.from_venue(load_venue())
    out = {}
    for m in methods:
        meth = make_method(m, room)
        out[m] = {}
        for n in sizes:
            pts = _crowd(n)
            for _ in range(3):
                meth.analyze(pts, threshold)
            ms = []
            for _ in range(repeats):
                t0 = time.perf_counter()
                meth.analyze(pts, threshold)
                ms.append((time.perf_counter() - t0) * 1000.0)
            med = percentile(ms, 50)
            out[m][str(n)] = {"median_ms": round(med, 2), "p95_ms": round(percentile(ms, 95), 2),
                              "core_pct_at_5hz": round(med * 5 / 10, 1)}
    return out


def aggregate(per_seed: list[dict]) -> dict:
    """{method: {"on": {score: mean_sd}, "off": {...}, "robustness": mean_sd, "robustness_per_alert": mean_sd}} over
    the seeds of one size; robustness is time-F1 On / Off. A method with its own reference also gets
    "own_reference": {"threshold", "reference_crowded_share", "on", "off"}."""
    out = {}
    for m in per_seed[0]["on"]:
        out[m] = {c: {k: mean_sd([run[c][m].get(k) for run in per_seed]) for k in SCORES} for c in CONDITIONS}
        out[m]["robustness"] = mean_sd([robustness(run["on"][m].get("time_f1"), run["off"][m].get("time_f1"))
                                        for run in per_seed])
        out[m]["robustness_per_alert"] = mean_sd([robustness(run["on"][m].get("f1"), run["off"][m].get("f1"))
                                                  for run in per_seed])
        owns = [run["own_reference"][m] for run in per_seed if m in (run.get("own_reference") or {})]
        if owns:
            out[m]["own_reference"] = {
                "threshold": owns[0]["threshold"],
                "reference_crowded_share": mean_sd([o["reference_crowded_share"] for o in owns]),
                **{c: {k: mean_sd([o[c].get(k) for o in owns]) for k in OWN_KEYS} for c in CONDITIONS}}
    return out


# ---------------------------------------------------------------- verdicts and the README block

def _largest(report: dict) -> str:
    return str(max(report["config"]["sizes"]))


def _mean(report: dict, m: str, cond: str, key: str, size: str | None = None):
    r = report["results"].get(m, {}).get(size or _largest(report))
    if not r:
        return None
    v = r["robustness"] if cond == "robustness" else r[cond][key]
    return v.get("mean") if v else None


def _fmt(v, nd=2) -> str:
    return "—" if v is None else f"{v:.{nd}f}"


def _ms(d: dict | None, nd=2) -> str:
    if not d or d.get("mean") is None:
        return "—"
    return f"{d['mean']:.{nd}f} ± {(d.get('sd') or 0.0):.{nd}f}"


def _comparable(report: dict) -> list[str]:
    """The methods ranked at the run's threshold: every method except the fixed-rule baselines."""
    return [m for m in EVERY if m in report["results"] and not fixed_rule(m, report["config"]["threshold"])]


def best(report: dict) -> dict:
    """Highest mean time-F1 with UWB noise On at the largest size; ties go to the lower median cost. Fixed-rule
    baselines (Lab grid) are not ranked: their rule ignores the threshold."""
    size = _largest(report)
    cands = [(m, _mean(report, m, "on", "time_f1"), _mean(report, m, "on", "cost_median_ms"))
             for m in _comparable(report)]
    cands = [c for c in cands if c[1] is not None]
    if not cands:
        return {"method": None, "reason": f"no reference crowding at {size} people on these simulated runs"}
    m, f1, ms = sorted(cands, key=lambda c: (-c[1], c[2] if c[2] is not None else math.inf))[0]
    off = _mean(report, m, "off", "time_f1")
    return {"method": m, "reason": f"highest mean time-F1 with UWB noise On at {size} people ({f1:.2f}; "
                                   f"{_fmt(off)} with noise Off), {_fmt(ms)} ms per frame"}


def counted_sizes(report: dict) -> list[int]:
    """The sizes the averages use: at the Live demo's level, those with crowding at least 2 % of the time."""
    cfg, share = report["config"], report.get("reference_crowded_share") or {}
    if cfg["threshold"] < LIVE_LEVEL:
        return list(cfg["sizes"])
    return [s for s in cfg["sizes"] if ((share.get(str(s)) or {}).get("mean") or 0) >= MIN_CROWDED]


def _avg_over_sizes(report: dict, m: str, cond: str, key: str):
    vals = [_mean(report, m, cond, key, s) for s in map(str, counted_sizes(report))]
    vals = [v for v in vals if v is not None]
    return sum(vals) / len(vals) if vals else None


def recommendation(report: dict) -> list[dict]:
    """The best method overall and per need, worded for these simulated runs. Every figure is the mean over the crowd
    sizes (noise On unless said); a method is a candidate for a need only when its time-F1 is within 10 % of the best."""
    sizes = ", ".join(map(str, counted_sizes(report)))
    cands = _comparable(report)
    avg = lambda m, key, cond="on": _avg_over_sizes(report, m, cond, key)  # noqa: E731
    f1 = {m: avg(m, "time_f1") for m in cands}
    f1 = {m: v for m, v in f1.items() if v is not None}
    if not f1:
        return []
    top = max(f1.values())
    good = [m for m in f1 if f1[m] >= 0.9 * top - 1e-12]
    best_m = max(f1, key=f1.get)
    out = [{"need": "Best overall" + (" (Live demo default)" if best_m == DEFAULT_METHOD or report["config"]["threshold"] < LIVE_LEVEL else ""), "method": best_m,
            "why": f"highest time-F1 with UWB noise On, mean over {sizes} people: {f1[best_m]:.2f} "
                   f"({_fmt(avg(best_m, 'time_f1', 'off'))} with noise Off)"
                   + "".join(f"; {LABELS[m]} is level with it ({f1[m]:.2f})" for m in cands
                             if m != best_m and report["config"]["threshold"] >= LIVE_LEVEL and f1.get(m, 0) >= top - 0.01)}]

    def pick(need, vals, fmt):
        vals = {m: v for m, v in vals.items() if v is not None}
        if vals:
            m = min(vals, key=vals.get)
            out.append({"need": need, "method": m, "why": fmt(m) + f"; time-F1 {f1[m]:.2f}"})
    pick("Fastest alerts", {m: avg(m, "delay_median_s") for m in good},
         lambda m: f"{avg(m, 'delay_median_s'):.1f} s median from crowding to alert")
    pick("Fewest false alerts", {m: avg(m, "false_alerts_per_h") for m in good},
         lambda m: f"{avg(m, 'false_alerts_per_h'):.0f} false alerts an hour")
    pick("Outlines closest to the real crowd's size",
         {m: abs(math.log(avg(m, "area_ratio"))) if (avg(m, "area_ratio") or 0) > 0 else None for m in good},
         lambda m: f"alert area / reference area {avg(m, 'area_ratio'):.2f}")
    cost = report.get("compute") or {}
    pick("Cheapest to compute", {m: (cost.get(m, {}).get("75") or {}).get("median_ms") for m in good},
         lambda m: f"{cost[m]['75']['median_ms']:.1f} ms per analysis at 75 people")
    rob = {}
    for m in good:
        on, off = avg(m, "time_f1"), avg(m, "time_f1", "off")
        if on is not None and off is not None and off >= 0.5:
            rob[m] = abs(on - off)
    pick("Least changed by UWB noise", rob,
         lambda m: f"time-F1 {avg(m, 'time_f1'):.2f} On vs {avg(m, 'time_f1', 'off'):.2f} Off")
    return out


def _noise_flags(on, off) -> str:
    if on is None or off is None:
        return ""
    if on > INFLATED * off + 1e-12:
        return ("; scores higher with UWB noise On than Off, so part of its On score comes from alerts the noise "
                "made")
    if off >= LOSS_MIN_OFF - 1e-12 and on < LOSS * off - 1e-12:
        return "; loses more than 20 % of its time-F1 to UWB noise"
    return ""


def _own(report: dict, m: str, cond: str, key: str, size: str | None = None):
    r = report["results"].get(m, {}).get(size or _largest(report)) or {}
    v = (r.get("own_reference") or {}).get(cond, {}).get(key)
    return v.get("mean") if v else None


def _qualifier(method: str, report: dict) -> str:
    if fixed_rule(method, report["config"]["threshold"]):
        thr, level = report["config"]["threshold"], OWN_REF[method]
        on, off = _own(report, method, "on", "time_f1"), _own(report, method, "off", "time_f1")
        q = f"not comparable at threshold {thr:g} (its rule is a fixed {level:g} people/m²); "
        if on is None and off is None:
            return q + (f"the true positions never reach {level:g} people/m² on these simulated runs, so there is "
                        f"nothing to score it against at its own level either")
        return (q + f"against a {level:g} people/m² reference on these simulated runs its time-F1 is {_fmt(on)} On, "
                    f"{_fmt(off)} Off" + _noise_flags(on, off))
    on, off = _mean(report, method, "on", "time_f1"), _mean(report, method, "off", "time_f1")
    b = best(report)
    top = _mean(report, b["method"], "on", "time_f1") if b["method"] else None
    if on is None:
        q = "no reference crowding to score on these simulated runs"
    elif method == b["method"]:
        q = "best on these simulated runs"
    elif top is not None and top - on <= 0.05 + 1e-12:
        q = "about as good as the best on these simulated runs"
    else:
        q = "behind the best on these simulated runs"
    return q + _noise_flags(on, off)


def verdict(method: str, report: dict) -> str:
    size = _largest(report)
    on, off = _mean(report, method, "on", "time_f1"), _mean(report, method, "off", "time_f1")
    a_on, a_off = _mean(report, method, "on", "f1"), _mean(report, method, "off", "f1")
    fa, ms = _mean(report, method, "on", "false_alarms_per_min"), _mean(report, method, "on", "cost_median_ms")
    return (f"{LABELS[method]}: time-F1 {_fmt(on)} with UWB noise On, {_fmt(off)} Off (per-alert F1 {_fmt(a_on)} / "
            f"{_fmt(a_off)}); {_fmt(fa)} false alarms/min (On); {_fmt(ms)} ms per frame at {size} people; "
            f"{_qualifier(method, report)}")


def _pct(d) -> str:
    v = d.get("mean") if isinstance(d, dict) else d
    return "—" if v is None else f"{100 * v:.0f} %"


def notes(report: dict) -> list[str]:
    """Plain-language notes that go with the numbers (README block and the Density methods page)."""
    cfg = report["config"]
    thr, size = cfg["threshold"], _largest(report)
    sizes = [str(s) for s in cfg["sizes"]]
    share = report.get("reference_crowded_share") or {}
    out = [
        "Time-F1 is the main score. Time precision is the share of alert time whose alert centre is within 1.5 m of "
        "real crowding (the outline of the crowded people); time recall is the share of crowded time that has an "
        "alert within 1.5 m. Per-alert F1 (shown second) counts an alert as right if its centre comes within 1.5 m "
        "of a crowded spot's centre even once.",
        f"How often the reference finds crowding ({thr:g} people/m² or more for 2 s): "
        + ", ".join(f"{_pct(share.get(s))} of the time at {s} people" for s in sizes)
        + ". When crowding is almost always somewhere (the 9 x 7 m room holds about 65-75 people), an alert anywhere "
          "in the crowd is right, so the bigger crowds separate the methods less: look at the smaller sizes, the "
          "area ratio and the false alerts too.",
        "The runs follow the Live demo's own pipeline: the live crowd, the LEAPS-fitted UWB model at 10 Hz, and with "
        "noise On the fog node's tracker (outliers gated, Kalman-smoothed) before the density method, which runs 5 "
        "times a second like the hub; noise Off uses the exact positions.",
    ]
    if thr >= LIVE_LEVEL:
        return out + _notes_live(report)
    if "grid" in report["results"]:
        f_on, f_off = _mean(report, "grid", "on", "time_f1"), _mean(report, "grid", "off", "time_f1")
        out.append(
            f"Grid counts people in 0.5 m squares and needs at least 2 in one square, so it really alerts at about "
            f"8 people/m², whatever the Alert at level says: small squares that flicker on and off as people move. "
            f"Time-F1 {_fmt(f_on)} with noise On, {_fmt(f_off)} Off at {size} people.")
    if "dbscan" in report["results"]:
        d = ((report.get("methods") or {}).get("dbscan") or {}).get("params") or DEFAULTS["dbscan"]
        out.append(
            f"DBSCAN groups people with at least {d['min_people']} within {d['eps_m']:g} m; a group's density is its "
            f"people over its outline grown by {d['buffer_m']:g} m (half a body). A group larger than "
            f"{d['max_area_m2']:g} m² is split at its thinner links (a smaller distance), so a busy room no longer "
            f"chains into one sprawling, low-density group.")
    for m, level in OWN_REF.items():
        r = report["results"].get(m, {}).get(size) or {}
        own = r.get("own_reference") or {}
        if not own:
            continue
        own_share = ", ".join(
            f"{_pct(((report['results'][m].get(s) or {}).get('own_reference') or {}).get('reference_crowded_share'))}"
            f" of the time at {s} people" for s in sizes)
        on, off = _own(report, m, "on", "time_f1"), _own(report, m, "off", "time_f1")
        head = (f"{LABELS[m]} alerts at a fixed {level:g} people/m² in 1 m squares, whatever the Alert at level says, "
                f"so its score at {thr:g} people/m² is not comparable. It is also scored against its own {level:g} "
                f"people/m² reference, which finds crowding {own_share}.")
        if on is None and off is None:
            out.append(head + f" The simulated crowd never gets that dense, so there is nothing to score: its 0 says "
                              f"nothing about the rule.")
        else:
            out.append(head + f" Against it, its time-F1 is {_fmt(on)} with UWB noise On and {_fmt(off)} Off at "
                              f"{size} people.")
    return out


def _notes_live(report: dict) -> list[str]:
    """The notes of a comparison at the Live demo's level."""
    size, used = _largest(report), counted_sizes(report)
    avg = lambda m: _fmt(_avg_over_sizes(report, m, "on", "time_f1"))  # noqa: E731
    d = DEFAULTS["combined"]
    out = [f"The level is strict: 5 people in 1 m² is crowded and 4 is not, so a few centimetres of UWB noise can decide. At "
           f"{size} people there is nearly always a crowded spot somewhere. In a small crowd there is almost none, so a few wrong "
           f"alerts already make most of the alert time false. The averages under Recommendation use {', '.join(map(str, used))} "
           f"people: sizes with crowding less than 2 % of the time say nothing about a method.",
           f"DBSCAN + Grid reports a group DBSCAN finds (at least {d['min_people']} people linked within {d['eps_m']:g} m) and also "
           f"any 1 m floor square with 5 people. Mean time-F1 over those sizes, noise On: {avg('combined')}, against "
           f"{avg('dbscan')} for DBSCAN alone: too close to call one better.",
           f"Grid (1 m squares) is the midterm rule, the one the Research lab uses: 5 people in one fixed 1 m square. Its alerts are "
           f"right more often than DBSCAN's at 60 and 75 people, but it misses groups that stand across a line between squares (time "
           f"recall {_fmt(_mean(report, 'grid', 'on', 'time_recall'))} at {size} people).",
           "Alerts wait 1 s and clear after 3 s, as in the Live demo. The reference needs 2 s of crowding."]
    return out


def _params(m: str, report: dict | None = None) -> str:
    """The parameters a report was measured with (its "methods" entry), else today's DEFAULTS."""
    params = ((report or {}).get("methods") or {}).get(m, {}).get("params") or DEFAULTS[m]
    return ", ".join(f"{k} {v:g}" if isinstance(v, (int, float)) else f"{k} {v}" for k, v in params.items())


def readme_block(report: dict) -> str:
    cfg = report["config"]
    size = _largest(report)
    sizes = [str(s) for s in cfg["sizes"]]
    share = report.get("reference_crowded_share") or {}
    lines = [
        f"Runs: crowd sizes {', '.join(sizes)}; {cfg['seeds']} seed(s) each; {cfg['minutes']:g} min of event time "
        f"each; alert threshold {cfg['threshold']:g} people/m²; reference = {REFERENCE} on the true positions (a "
        f"reference hotspot is a group at or above the threshold for 2 s); noise On and Off share each crowd run. "
        f"Values are mean ± sd over seeds.",
        "",
        "Main score, time-F1 (UWB noise On / Off), by crowd size:",
        "",
        "| Method | " + " | ".join(f"{s} people" for s in sizes) + " |",
        "|---|" + "---|" * len(sizes),
    ]
    for m in EVERY:
        if m not in report["results"]:
            continue
        cells = []
        for s in sizes:
            r = report["results"][m].get(s)
            if not r:
                cells.append("—")
                continue
            if fixed_rule(m, cfg["threshold"]):
                cells.append(f"not comparable (vs {OWN_REF[m]:g}/m²: {_fmt(_own(report, m, 'on', 'time_f1', s))} / "
                             f"{_fmt(_own(report, m, 'off', 'time_f1', s))})")
            else:
                cells.append(f"{_fmt(r['on']['time_f1'].get('mean'))} / {_fmt(r['off']['time_f1'].get('mean'))}")
        lines.append(f"| {LABELS[m]} | " + " | ".join(cells) + " |")
    lines.append("| *Reference crowded time* | " + " | ".join(_pct(share.get(s)) for s in sizes) + " |")
    lines += [
        "",
        f"Every score at {size} people:",
        "",
        "| Method | Defaults | Time-F1 (On / Off) | Time precision (On / Off) | Time recall (On / Off) "
        "| Per-alert F1 (On / Off) | False alarms/min (On / Off) | Delay median / p95 s (On / Off) "
        "| Density MAE /m² (On / Off) | Flicker/min (On / Off) | Robustness (time-F1 On ÷ Off) "
        "| ms/frame median / p95 (On / Off) | Verdict |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for m in EVERY:
        r = report["results"].get(m, {}).get(size)
        if not r:
            continue
        on, off = r["on"], r["off"]
        pair = lambda k: f"{_ms(on[k])} / {_ms(off[k])}"  # noqa: E731
        delay = (f"{_ms(on['delay_median_s'], 1)}, {_ms(on['delay_p95_s'], 1)} / "
                 f"{_ms(off['delay_median_s'], 1)}, {_ms(off['delay_p95_s'], 1)}")
        cost = (f"{_ms(on['cost_median_ms'], 1)}, {_ms(on['cost_p95_ms'], 1)} / "
                f"{_ms(off['cost_median_ms'], 1)}, {_ms(off['cost_p95_ms'], 1)}")
        lines.append(f"| {LABELS[m]} | {_params(m, report)} | {pair('time_f1')} | {pair('time_precision')} "
                     f"| {pair('time_recall')} | {pair('f1')} | {pair('false_alarms_per_min')} | {delay} "
                     f"| {pair('density_mae')} | {pair('flicker_per_min')} | {_ms(r['robustness'])} | {cost} "
                     f"| {_qualifier(m, report)} |")
    b = report.get("best") or best(report)
    lines += ["", f"Highest time-F1 at the largest crowd size (the overall pick is under Recommendation): {LABELS.get(b['method'], 'none')} ({b['reason']})."]
    lines += ["", "Notes:", ""] + [f"- {n}" for n in (report.get("notes") or notes(report))]
    lines += ["", "In the Live demo, pick the density **Method** and the **Alert at** level (people/m²) beside the "
                  "Crowd heatmap (Density tab); a crowded spot alerts after 1 s and clears after 3 s below. **Reset** puts "
                  f"them back to {LABELS[DEFAULT_METHOD]} / {DEFAULT_THRESHOLD:g} (the comparison above was run at {report['config']['threshold']:g} people/m²). In "
                  "the Simulation the Density tab "
                  "also shows how well the method agrees with the reference, live."]
    lines += ["", "Other crowd sizes, a chart and every score: Research lab → Density methods."]
    regen = ".venv/Scripts/python.exe scripts/density_compare.py"
    if cfg.get("quick"):
        regen += " --quick"
    elif (cfg["sizes"], cfg["seeds"], cfg["minutes"]) != (list(SIZES), SEEDS, MINUTES):
        regen += (f" --sizes {','.join(str(s) for s in cfg['sizes'])} --seeds {cfg['seeds']} "
                  f"--minutes {cfg['minutes']:g}")
    lines += ["", f"Regenerate: `{regen}`"]
    return "\n".join(lines)


def write_block(path: Path, block: str) -> None:
    path = Path(path)
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    i, j = text.find(MARK_START), text.find(MARK_END)
    if i >= 0 and j > i:
        text = text[:i + len(MARK_START)] + "\n" + block + "\n" + text[j:]
    else:
        text += "\n## Crowd density methods\n\n" + MARK_START + "\n" + block + "\n" + MARK_END + "\n"
    path.write_text(text, encoding="utf-8")


# ---------------------------------------------------------------- command line

def parse_args(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--sizes", default=",".join(str(s) for s in SIZES))
    ap.add_argument("--seeds", type=int, default=SEEDS)
    ap.add_argument("--minutes", type=float, default=MINUTES)
    ap.add_argument("--threshold", type=float, default=2.0)
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--readme", type=Path, default=None)
    ap.add_argument("--no-readme", action="store_true")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--first-seed", type=int, default=FIRST_SEED)
    ap.add_argument("--save-runs", default=None, help="keep each run's recorded frames here (pickles)")
    ap.add_argument("--from-runs", default=None, help="replay the runs saved with --save-runs instead of recording")
    ap.add_argument("--study", type=Path, default=None,
                    help="a JSON with the larger layouts and the durations, copied into the report")
    ap.add_argument("--tuning", type=Path, default=ROOT / "evaluation" / "density_tuning.json")
    a = ap.parse_args(argv)
    if a.threshold >= LIVE_LEVEL and a.tuning.name == "density_tuning.json":
        a.tuning = None                    # those settings were tuned for 2 people/m2
    a.sizes = [int(s) for s in str(a.sizes).split(",") if s.strip()]
    if a.quick:
        a.seeds, a.minutes = QUICK_SEEDS, QUICK_MINUTES
    else:
        if a.out is None:
            a.out = ROOT / "evaluation" / "density_methods.json"
        if a.readme is None and not a.no_readme:
            a.readme = ROOT / "README.md"
    if a.no_readme:
        a.readme = None
    return a


def _clean(o):
    if isinstance(o, float) and (math.isnan(o) or math.isinf(o)):
        return None
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    return o


def main(argv=None) -> int:
    a = parse_args(sys.argv[1:] if argv is None else argv)
    # held-out seeds: the tuning (scripts/density_tune.py) used seeds 1-3
    jobs = [(size, seed) for size in sorted(a.sizes, reverse=True)
            for seed in range(a.first_seed, a.first_seed + a.seeds)]
    started = time.perf_counter()
    if a.jobs == 1:
        runs = [run_one(size, seed, a.minutes, a.threshold, a.save_runs, a.from_runs) for size, seed in jobs]
    else:
        with ProcessPoolExecutor(max_workers=a.jobs) as pool:
            futures = [pool.submit(run_one, size, seed, a.minutes, a.threshold, a.save_runs, a.from_runs)
                       for size, seed in jobs]
            runs = []
            for (size, seed), f in zip(jobs, futures):
                runs.append(f.result())
                print(f"size {size} seed {seed} done ({time.perf_counter() - started:.0f} s)", file=sys.stderr,
                      flush=True)
    by_size: dict[int, list[dict]] = {}
    for (size, _seed), run in zip(jobs, runs):
        by_size.setdefault(size, []).append(run)
    methods = methods_at(a.threshold)
    results = {m: {} for m in methods}
    ref_counts, crowded_share, situations = {}, {}, {}
    for size, per_seed in by_size.items():
        agg = aggregate(per_seed)
        for m in methods:
            results[m][str(size)] = agg[m]
        ref_counts[str(size)] = [run.get("reference_episodes") for run in per_seed]
        crowded_share[str(size)] = mean_sd([run.get("reference_crowded_share") for run in per_seed])
        situations[str(size)] = pool_situations(per_seed)
    print("timing the methods ...", file=sys.stderr, flush=True)
    compute = compute_cost(methods=methods, threshold=a.threshold)
    report = {
        "schema_version": 2,
        "generated": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "config": {"sizes": a.sizes, "seeds": a.seeds, "minutes": a.minutes, "frame_s": FRAME_S, "fresh_s": FRESH_S,
                   "threshold": a.threshold, "reference": REFERENCE_5 if a.threshold >= LIVE_LEVEL else REFERENCE, "crowd_model": DEFAULT_MODEL, "quick": a.quick,
                   "jobs": a.jobs, "wall_s": round(time.perf_counter() - started, 1)},
        "methods": {m: {"label": LABELS[m], "params": DEFAULTS[m], "demo": m in LIVE_METHODS} for m in methods},
        "results": results,
        "reference_episodes": ref_counts,
        "reference_crowded_share": crowded_share,
        "situations": situations,
        "situation_labels": SITUATIONS,
        "compute": compute,
    }
    if a.tuning and Path(a.tuning).exists():
        report["tuning"] = json.loads(Path(a.tuning).read_text(encoding="utf-8"))
    if a.study:
        report.update(json.loads(Path(a.study).read_text(encoding="utf-8")))
    report = _clean(report)
    report["best"] = best(report)
    report["recommendation"] = recommendation(report)
    report["verdicts"] = {m: verdict(m, report) for m in methods}
    report["notes"] = notes(report)
    text = json.dumps(report, indent=2)
    if a.out is None:
        sys.stdout.write(text + "\n")
    else:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(text + "\n", encoding="utf-8")
    if a.readme is not None:
        write_block(Path(a.readme), readme_block(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
