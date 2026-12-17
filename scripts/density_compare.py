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
people at or above the threshold, linked within 1.0 m, lasting 2 s. Scores per method and condition: precision,
recall, F1, false alarms/min, alert delay (median, p95), density MAE at the true positions, flicker, and the cost
(ms per frame, median and p95). Every score is reported as mean +/- sd over seeds, per crowd size; robustness is
F1 On / F1 Off.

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
from backend.density import ALL_METHODS, DEFAULTS, DEMO_METHODS, LABELS, make_method  # noqa: E402
from backend.density_alerts import AlertTracker  # noqa: E402
from backend.density_geom import Point, Room  # noqa: E402
from backend.density_score import mean_sd, reference_density, reference_hotspots, robustness, score_run  # noqa: E402
from backend.live_crowd import DEFAULT_MODEL, LiveCrowd  # noqa: E402
from backend.uwb_model import UwbModel  # noqa: E402
from live_sim import SEND_DT, bodies_between  # noqa: E402

SIZES = (20, 40, 60)
SEEDS = 5
MINUTES = 10.0
QUICK_SEEDS = 1
QUICK_MINUTES = 2.0
FRAME_S = SEND_DT
CONDITIONS = ("on", "off")
MARK_START = "<!-- density-methods:start -->"
MARK_END = "<!-- density-methods:end -->"
SCORES = ("precision", "recall", "f1", "false_alarms_per_min", "delay_median_s", "delay_p95_s", "density_mae",
          "flicker_per_min", "cost_median_ms", "cost_p95_ms")
REFERENCE = "people within 1.0 m, self included, / π m²"


def fresh_fixes(latest: dict[str, tuple[float, float, float, float]], now: float) -> list[Point]:
    """`latest`: tag -> (x, y, t_measured, arrival). The points that arrived at most FRESH_S ago."""
    return [(x, y) for x, y, _t, arrival in latest.values() if now - arrival <= FRESH_S + 1e-9]


def _nan_none(v):
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else v


def run_one(size: int, seed: int, minutes: float, threshold: float = 2.0) -> dict:
    """One crowd run measured with UWB noise On and Off; {"on": {method: scores}, "off": {...}}."""
    venue = load_venue()
    room = Room.from_venue(venue)
    crowd = LiveCrowd(venue, people=size, seed=seed, tag_prefix="S", model=DEFAULT_MODEL)
    uwb = {"on": UwbModel(venue.anchors, seed=seed + 1), "off": UwbModel(venue.anchors, seed=seed + 1)}
    uwb["off"].exact = True
    methods = {m: make_method(m, room) for m in ALL_METHODS}
    in_flight = {c: [] for c in CONDITIONS}
    latest = {c: {} for c in CONDITIONS}
    trackers = {c: {m: AlertTracker() for m in ALL_METHODS} for c in CONDITIONS}
    changes = {c: {m: 0 for m in ALL_METHODS} for c in CONDITIONS}
    err = {c: {m: [0.0, 0] for m in ALL_METHODS} for c in CONDITIONS}
    cost = {c: {m: [] for m in ALL_METHODS} for c in CONDITIONS}
    ref_tracker = AlertTracker(on_s=2.0, off_s=0.0)
    frames = int(round(minutes * 60.0 / FRAME_S))
    t = 0.0
    for k in range(1, frames + 1):
        t = round(k * FRAME_S, 6)
        exact = crowd.step(FRAME_S)
        truth = [(x, y) for _, x, y in exact]
        blocked = [bodies_between(x, y, truth[:i] + truth[i + 1:], venue.anchors) for i, (x, y) in enumerate(truth)]
        for c in CONDITIONS:
            for (tag, x, y), b in zip(exact, blocked):
                r = uwb[c].measure(tag, x, y, t, b)
                if r is not None:
                    in_flight[c].append(r)
            arrived = [r for r in in_flight[c] if r.t_arrive <= t + 1e-9]
            in_flight[c] = [r for r in in_flight[c] if r.t_arrive > t + 1e-9]
            for r in sorted(arrived, key=lambda r: r.t_measured):
                prev = latest[c].get(r.tag)
                if prev is None or r.t_measured >= prev[2]:
                    latest[c][r.tag] = (r.x, r.y, r.t_measured, t)   # arrival = the frame it was delivered
        ref = reference_density(truth)
        for c in CONDITIONS:
            pts = fresh_fixes(latest[c], t)
            for m, meth in methods.items():
                t0 = time.perf_counter()
                res = meth.analyze(pts, threshold)
                cost[c][m].append((time.perf_counter() - t0) * 1000.0)
                changes[c][m] += len(trackers[c][m].update(t, res.hotspots))
                e = err[c][m]
                for (x, y), d in zip(truth, ref):
                    e[0] += abs(res.density_at(x, y) - d)
                e[1] += len(truth)
        ref_tracker.update(t, reference_hotspots(truth, threshold))
    ref_tracker.finish(t)
    refs = ref_tracker.episodes
    out = {}
    for c in CONDITIONS:
        out[c] = {}
        for m in ALL_METHODS:
            trackers[c][m].finish(t)
            s = score_run(trackers[c][m].episodes, refs, minutes, changes[c][m])
            s["density_mae"] = err[c][m][0] / err[c][m][1] if err[c][m][1] else None
            s["cost_median_ms"] = _nan_none(percentile(cost[c][m], 50))
            s["cost_p95_ms"] = _nan_none(percentile(cost[c][m], 95))
            out[c][m] = s
    out["reference_episodes"] = len(refs)
    return out


def aggregate(per_seed: list[dict]) -> dict:
    """{method: {"on": {score: mean_sd}, "off": {...}, "robustness": mean_sd}} over the seeds of one size."""
    out = {}
    for m in per_seed[0]["on"]:
        out[m] = {c: {k: mean_sd([run[c][m].get(k) for run in per_seed]) for k in SCORES} for c in CONDITIONS}
        out[m]["robustness"] = mean_sd([robustness(run["on"][m].get("f1"), run["off"][m].get("f1"))
                                        for run in per_seed])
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


def best(report: dict) -> dict:
    """Highest mean F1 with UWB noise On at the largest size; ties go to the lower median cost."""
    size = _largest(report)
    cands = [(m, _mean(report, m, "on", "f1"), _mean(report, m, "on", "cost_median_ms")) for m in ALL_METHODS
             if m in report["results"]]
    cands = [c for c in cands if c[1] is not None]
    if not cands:
        return {"method": None, "reason": f"no reference crowding at {size} people on these simulated runs"}
    m, f1, ms = sorted(cands, key=lambda c: (-c[1], c[2] if c[2] is not None else math.inf))[0]
    return {"method": m, "reason": f"highest mean F1 with UWB noise On at {size} people ({f1:.2f}), "
                                   f"{_fmt(ms)} ms per frame"}


def _qualifier(method: str, report: dict) -> str:
    on = _mean(report, method, "on", "f1")
    b = best(report)
    top = _mean(report, b["method"], "on", "f1") if b["method"] else None
    if on is None:
        q = "no reference crowding to score on these simulated runs"
    elif method == b["method"]:
        q = "best on these simulated runs"
    elif top is not None and top - on <= 0.05 + 1e-12:
        q = "about as good as the best on these simulated runs"
    else:
        q = "behind the best on these simulated runs"
    rob = _mean(report, method, "robustness", "")
    if rob is not None and rob < 0.8:
        q += "; loses more than 20 % of its F1 to UWB noise"
    return q


def verdict(method: str, report: dict) -> str:
    size = _largest(report)
    on, off = _mean(report, method, "on", "f1"), _mean(report, method, "off", "f1")
    fa, ms = _mean(report, method, "on", "false_alarms_per_min"), _mean(report, method, "on", "cost_median_ms")
    return (f"{LABELS[method]}: F1 {_fmt(on)} with UWB noise On, {_fmt(off)} Off; {_fmt(fa)} false alarms/min (On); "
            f"{_fmt(ms)} ms per frame at {size} people; {_qualifier(method, report)}")


def _params(m: str) -> str:
    return ", ".join(f"{k} {v:g}" if isinstance(v, (int, float)) else f"{k} {v}" for k, v in DEFAULTS[m].items())


def readme_block(report: dict) -> str:
    cfg = report["config"]
    size = _largest(report)
    sizes = ", ".join(str(s) for s in cfg["sizes"])
    lines = [
        f"Runs: crowd sizes {sizes}; {cfg['seeds']} seed(s) each; {cfg['minutes']:g} min of event time each; "
        f"alert threshold {cfg['threshold']:g} people/m²; reference = {REFERENCE} on the true positions (a reference "
        f"hotspot is a group at or above the threshold for 2 s); noise On and Off share each crowd run. "
        f"Values below are at {size} people, mean ± sd over seeds.",
        "",
        "| Method | Defaults | F1 (On / Off) | Precision (On / Off) | Recall (On / Off) | False alarms/min (On / Off) "
        "| Delay median / p95 s (On / Off) | Density MAE /m² (On / Off) | Flicker/min (On / Off) | Robustness "
        "| ms/frame median / p95 (On / Off) | Verdict |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for m in ALL_METHODS:
        r = report["results"].get(m, {}).get(size)
        if not r:
            continue
        on, off = r["on"], r["off"]
        pair = lambda k: f"{_ms(on[k])} / {_ms(off[k])}"  # noqa: E731
        delay = (f"{_ms(on['delay_median_s'], 1)}, {_ms(on['delay_p95_s'], 1)} / "
                 f"{_ms(off['delay_median_s'], 1)}, {_ms(off['delay_p95_s'], 1)}")
        cost = (f"{_ms(on['cost_median_ms'], 1)}, {_ms(on['cost_p95_ms'], 1)} / "
                f"{_ms(off['cost_median_ms'], 1)}, {_ms(off['cost_p95_ms'], 1)}")
        lines.append(f"| {LABELS[m]} | {_params(m)} | {pair('f1')} | {pair('precision')} | {pair('recall')} "
                     f"| {pair('false_alarms_per_min')} | {delay} | {pair('density_mae')} | {pair('flicker_per_min')} "
                     f"| {_ms(r['robustness'])} | {cost} | {_qualifier(m, report)} |")
    b = report.get("best") or best(report)
    lines += ["", f"Best on these simulated runs: {LABELS.get(b['method'], 'none')} ({b['reason']})."]
    lines += ["", "In the Live demo, pick the density **Method** and the **Alert at** level (people/m²) beside the "
                  "Crowd heatmap; a crowded spot alerts after 2 s and clears after 3 s below. **Reset** puts them back "
                  "to Grid / 2."]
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
    a = ap.parse_args(argv)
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
    jobs = [(size, seed) for size in a.sizes for seed in range(1, a.seeds + 1)]
    started = time.perf_counter()
    if a.jobs == 1:
        runs = [run_one(size, seed, a.minutes, a.threshold) for size, seed in jobs]
    else:
        with ProcessPoolExecutor(max_workers=a.jobs) as pool:
            futures = [pool.submit(run_one, size, seed, a.minutes, a.threshold) for size, seed in jobs]
            runs = []
            for (size, seed), f in zip(jobs, futures):
                runs.append(f.result())
                print(f"size {size} seed {seed} done ({time.perf_counter() - started:.0f} s)", file=sys.stderr,
                      flush=True)
    by_size: dict[int, list[dict]] = {}
    for (size, _seed), run in zip(jobs, runs):
        by_size.setdefault(size, []).append(run)
    results = {m: {} for m in ALL_METHODS}
    ref_counts = {}
    for size, per_seed in by_size.items():
        agg = aggregate(per_seed)
        for m in ALL_METHODS:
            results[m][str(size)] = agg[m]
        ref_counts[str(size)] = [run.get("reference_episodes") for run in per_seed]
    report = {
        "schema_version": 1,
        "generated": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "config": {"sizes": a.sizes, "seeds": a.seeds, "minutes": a.minutes, "frame_s": FRAME_S, "fresh_s": FRESH_S,
                   "threshold": a.threshold, "reference": REFERENCE, "crowd_model": DEFAULT_MODEL, "quick": a.quick,
                   "jobs": a.jobs, "wall_s": round(time.perf_counter() - started, 1)},
        "methods": {m: {"label": LABELS[m], "params": DEFAULTS[m], "demo": m in DEMO_METHODS} for m in ALL_METHODS},
        "results": results,
        "reference_episodes": ref_counts,
    }
    report = _clean(report)
    report["best"] = best(report)
    report["verdicts"] = {m: verdict(m, report) for m in ALL_METHODS}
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
