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
from backend.density_score import (TimeScore, mean_sd, reference_density, reference_hotspots, robustness,  # noqa: E402
                                   score_run)
from backend.live_crowd import DEFAULT_MODEL, LiveCrowd  # noqa: E402
from backend.uwb_model import UwbModel  # noqa: E402
from live_sim import bodies_between  # noqa: E402

SIZES = (20, 40, 60)
SEEDS = 5
MINUTES = 10.0
QUICK_SEEDS = 1
QUICK_MINUTES = 2.0
FRAME_S = 0.2            # the study was run at the old 5 Hz send rate; kept so its results stay comparable
CONDITIONS = ("on", "off")
MARK_START = "<!-- density-methods:start -->"
MARK_END = "<!-- density-methods:end -->"
SCORES = ("time_precision", "time_recall", "time_f1", "precision", "recall", "f1", "false_alarms_per_min", "delay_median_s", "delay_p95_s", "density_mae",
          "flicker_per_min", "cost_median_ms", "cost_p95_ms")
REFERENCE = "people within 1.0 m, self included, / π m²"
OWN_REF = {"lab_grid": 5.0}           # baselines with a fixed rule, also scored against a reference at that level
INFLATED = 1.25                       # time-F1 On above this many times Off: flagged as noise-inflated
LOSS = 0.8                            # robustness below this: "loses more than 20 %"...
LOSS_MIN_OFF = 0.1                    # ...but only when time-F1 Off is at least this
OWN_KEYS = ("time_precision", "time_recall", "time_f1", "precision", "recall", "f1", "false_alarms_per_min")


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
    timed = {c: {m: TimeScore() for m in ALL_METHODS} for c in CONDITIONS}
    own_ref = {m: AlertTracker(on_s=2.0, off_s=0.0) for m in OWN_REF}
    own_timed = {c: {m: TimeScore() for m in OWN_REF} for c in CONDITIONS}
    crowded = {"main": 0, **{m: 0 for m in OWN_REF}}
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
        ref_tracker.update(t, reference_hotspots(truth, threshold))
        ref_now = _active(ref_tracker, t)
        crowded["main"] += bool(ref_now)
        own_now = {}
        for m, level in OWN_REF.items():
            own_ref[m].update(t, reference_hotspots(truth, level))
            own_now[m] = _active(own_ref[m], t)
            crowded[m] += bool(own_now[m])
        for c in CONDITIONS:
            pts = fresh_fixes(latest[c], t)
            for m, meth in methods.items():
                t0 = time.perf_counter()
                res = meth.analyze(pts, threshold)
                cost[c][m].append((time.perf_counter() - t0) * 1000.0)
                changes[c][m] += len(trackers[c][m].update(t, res.hotspots))
                outlines = [(tr.hotspot.x, tr.hotspot.y) for tr in trackers[c][m].alerting()]
                timed[c][m].add(outlines, ref_now)
                if m in OWN_REF:
                    own_timed[c][m].add(outlines, own_now[m])
                e = err[c][m]
                for (x, y), d in zip(truth, ref):
                    e[0] += abs(res.density_at(x, y) - d)
                e[1] += len(truth)
    ref_tracker.finish(t)
    refs = ref_tracker.episodes
    for tr in own_ref.values():
        tr.finish(t)
    out = {}
    for c in CONDITIONS:
        out[c] = {}
        for m in ALL_METHODS:
            trackers[c][m].finish(t)
            s = score_run(trackers[c][m].episodes, refs, minutes, changes[c][m])
            ts = timed[c][m].scores()
            s.update({k: ts[k] for k in ("time_precision", "time_recall", "time_f1")})
            s["density_mae"] = err[c][m][0] / err[c][m][1] if err[c][m][1] else None
            s["cost_median_ms"] = _nan_none(percentile(cost[c][m], 50))
            s["cost_p95_ms"] = _nan_none(percentile(cost[c][m], 95))
            out[c][m] = s
    out["reference_episodes"] = len(refs)
    out["reference_crowded_share"] = crowded["main"] / frames if frames else None
    out["own_reference"] = {}
    for m, level in OWN_REF.items():
        o = {"threshold": level, "reference_crowded_share": crowded[m] / frames if frames else None}
        for c in CONDITIONS:
            s = score_run(trackers[c][m].episodes, own_ref[m].episodes, minutes, changes[c][m])
            ts = own_timed[c][m].scores()
            s.update({k: ts[k] for k in ("time_precision", "time_recall", "time_f1")})
            o[c] = {k: s[k] for k in OWN_KEYS}
        out["own_reference"][m] = o
    return out


def _active(tracker: AlertTracker, t: float) -> list[Point]:
    """Centres of the reference hotspots that are crowded (2 s or longer) and seen in this frame."""
    return [(tr.hotspot.x, tr.hotspot.y) for tr in tracker.alerting() if tr.last_seen == t]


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
    return [m for m in ALL_METHODS if m in report["results"] and m not in OWN_REF]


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
    if method in OWN_REF:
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
        "Time-F1 is the main score. Time precision is the share of alert time spent within 1.5 m of real crowding; "
        "time recall is the share of crowded time that has an alert within 1.5 m. Per-alert F1 (shown second) "
        "counts an alert as right if it touches real crowding even once, so a few long, wandering alerts score well "
        "there.",
        f"How often the reference finds crowding ({thr:g} people/m² or more for 2 s): "
        + ", ".join(f"{_pct(share.get(s))} of the time at {s} people" for s in sizes)
        + ". When crowding is almost always somewhere, an alert anywhere near the crowd is easily \"right\", so "
          "look at time precision too.",
    ]
    if "grid" in report["results"]:
        p_on = _mean(report, "grid", "on", "time_precision")
        f_on, f_off = _mean(report, "grid", "on", "time_f1"), _mean(report, "grid", "off", "time_f1")
        near = "" if p_on is None else f"; only {100 * p_on:.0f} % of its alert time with noise On is near real crowding"
        out.append(
            f"Grid counts people in 0.5 m squares and needs at least 2 in one square, so it really alerts at about "
            f"8 people/m², whatever the Alert at level says. Exact positions rarely put two people in one square; "
            f"UWB noise pulls positions together, so with noise On Grid shows extra, noise-made outlines in dense "
            f"crowds. That is why its time-F1 is {_fmt(f_on)} with noise On but {_fmt(f_off)} Off at {size} people"
            f"{near}.")
    if "dbscan" in report["results"]:
        out.append(
            "DBSCAN, at its default settings (neighbours within 1 m, at least 3), links people into chains, so "
            "most of a busy room becomes a few big groups. Its density is people over the whole group's area, "
            f"which comes out low, so it rarely reaches {thr:g} people/m².")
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


def _params(m: str) -> str:
    return ", ".join(f"{k} {v:g}" if isinstance(v, (int, float)) else f"{k} {v}" for k, v in DEFAULTS[m].items())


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
    for m in ALL_METHODS:
        if m not in report["results"]:
            continue
        cells = []
        for s in sizes:
            r = report["results"][m].get(s)
            if not r:
                cells.append("—")
                continue
            if m in OWN_REF:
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
        lines.append(f"| {LABELS[m]} | {_params(m)} | {pair('time_f1')} | {pair('time_precision')} "
                     f"| {pair('time_recall')} | {pair('f1')} | {pair('false_alarms_per_min')} | {delay} "
                     f"| {pair('density_mae')} | {pair('flicker_per_min')} | {_ms(r['robustness'])} | {cost} "
                     f"| {_qualifier(m, report)} |")
    b = report.get("best") or best(report)
    lines += ["", f"Best on these simulated runs: {LABELS.get(b['method'], 'none')} ({b['reason']})."]
    lines += ["", "Notes:", ""] + [f"- {n}" for n in (report.get("notes") or notes(report))]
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
    ref_counts, crowded_share = {}, {}
    for size, per_seed in by_size.items():
        agg = aggregate(per_seed)
        for m in ALL_METHODS:
            results[m][str(size)] = agg[m]
        ref_counts[str(size)] = [run.get("reference_episodes") for run in per_seed]
        crowded_share[str(size)] = mean_sd([run.get("reference_crowded_share") for run in per_seed])
    report = {
        "schema_version": 2,
        "generated": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "config": {"sizes": a.sizes, "seeds": a.seeds, "minutes": a.minutes, "frame_s": FRAME_S, "fresh_s": FRESH_S,
                   "threshold": a.threshold, "reference": REFERENCE, "crowd_model": DEFAULT_MODEL, "quick": a.quick,
                   "jobs": a.jobs, "wall_s": round(time.perf_counter() - started, 1)},
        "methods": {m: {"label": LABELS[m], "params": DEFAULTS[m], "demo": m in DEMO_METHODS} for m in ALL_METHODS},
        "results": results,
        "reference_episodes": ref_counts,
        "reference_crowded_share": crowded_share,
    }
    report = _clean(report)
    report["best"] = best(report)
    report["verdicts"] = {m: verdict(m, report) for m in ALL_METHODS}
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
