"""Scenario results for the Live Monitor rooms: what the fog node concluded from the positions it received, compared
with the exact simulated positions. One row per scenario (open lab / corridor room x scripted / JuPedSim + UWB x
movement). Read-only: runs its own private sessions and never touches the dashboard's session.

The rule everywhere: the room is cut into 1 m x 1 m cells; a cell is congested when it holds >= 5 people."""

from functools import lru_cache

from .model import CELL_SIZES, DEFAULT_THRESHOLD, analyze, ids_for, people_needed
from .simulator import (CORRIDOR_PRESETS, OPEN_PRESETS, REPLAYS, SCENARIOS, Session, people_available, replay_frames,
                        replay_walls, source_frame)

THRESHOLD = DEFAULT_THRESHOLD          # people per 1 m2 cell
SCRIPTED_FRAMES = 97                   # one 48 s scripted cycle at 2 Hz


def describe(scenario):
    jps = scenario.startswith("jps_")
    room = "corridor" if "corridor_" in scenario else "open"
    move = scenario.removeprefix("jps_").removeprefix("corridor_")
    return {"room": "Corridor + intersection" if room == "corridor" else "Open lab 12 x 6 m",
            "positions": "JuPedSim + UWB" if jps else "Scripted (exact)",
            "movement": {"dispersed": "Dispersed", "convergence": "Convergence", "narrow": "Narrow passage",
                         "mixed": "Mixed: enter, stand, pass through"}[move]}


def frames_of(scenario, people=5):
    if scenario in REPLAYS:
        return [(f["ground_truth"], f["observed"]) for f in replay_frames(scenario, people)]
    out = []
    for k in range(SCRIPTED_FRAMES):
        f = source_frame(scenario, k, clock=lambda: "")
        out.append((f.ground_truth, f.observed))
    return out


def _cells(tags, threshold=THRESHOLD, cell_m=1):
    state = analyze(tags, threshold, ids_for(len(tags)), cell_m)
    return {c["id"]: c["occupancy"] for c in state["cells"]}


def _hot(tags, threshold=THRESHOLD, cell_m=1):
    """Cells whose density reaches the threshold (people_needed scales with the cell area)."""
    return {c["id"] for c in analyze(tags, threshold, ids_for(len(tags)), cell_m)["cells"] if c["exceeded"]}


def _compare(frames, threshold=THRESHOLD, cell_m=1):
    """Frame classification (any cell >= threshold), congested cell-frames found, and the per-cell count error."""
    out = dict(TP=0, FN=0, FP=0, TN=0, cell_frames=0, cell_found=0, cell_false=0, err=0.0, pairs=0, peak_t=0, peak_u=0,
               congested=set())
    for truth, used in frames:
        ct, cu = _cells(truth, threshold, cell_m), _cells(used, threshold, cell_m)
        hot_t, hot_u = _hot(truth, threshold, cell_m), _hot(used, threshold, cell_m)
        out["TP"] += bool(hot_t) and bool(hot_u)
        out["FN"] += bool(hot_t) and not hot_u
        out["FP"] += bool(hot_u) and not hot_t
        out["TN"] += not hot_t and not hot_u
        out["cell_frames"] += len(hot_t)
        out["cell_found"] += len(hot_t & hot_u)
        out["cell_false"] += len(hot_u - hot_t)
        for c in set(ct) | set(cu):
            out["err"] += abs(ct.get(c, 0) - cu.get(c, 0))
            out["pairs"] += 1
        out["peak_t"] = max(out["peak_t"], max(ct.values(), default=0))
        out["peak_u"] = max(out["peak_u"], max(cu.values(), default=0))
        out["congested"] |= hot_t
    return out


@lru_cache(maxsize=None)
def scenario_result(scenario):
    walls = replay_walls(scenario)
    frames = frames_of(scenario)
    r = _compare(frames)
    missing = sum(1 for _, used in frames for p in used if p.get("x") is None)
    in_wall = sum(1 for truth, _ in frames for p in truth for w in walls
                  if w["x0"] < p["x"] < w["x1"] and w["y0"] < p["y"] < w["y1"])
    # the fog node's own alert events, from a private session playing the same frames
    s = Session()
    s.configure(THRESHOLD)
    s.set_scenario(scenario)
    s.start()
    for _ in range(len(frames) - 1):
        s.tick()
    alerted = sorted({e["cell"] for e in s.events if e["kind"] == "EXCEEDED"})
    n = r["TP"] + r["FP"] + r["TN"] + r["FN"]
    return {"scenario": scenario, **describe(scenario), "threshold": THRESHOLD, "cell_m": 1, "frames": len(frames),
            "accuracy": (r["TP"] + r["TN"]) / n, "recall": r["TP"] / (r["TP"] + r["FN"]) if r["TP"] + r["FN"] else None,
            "false_alert_rate": r["FP"] / (r["FP"] + r["TN"]) if r["FP"] + r["TN"] else None,
            "TP": r["TP"], "FN": r["FN"], "FP": r["FP"], "TN": r["TN"],
            "congested_cell_frames": r["cell_frames"], "congested_cell_frames_found": r["cell_found"],
            "false_cell_frames": r["cell_false"],
            "count_mae": r["err"] / r["pairs"] if r["pairs"] else 0.0,
            "peak_true_cell": r["peak_t"], "peak_fog_cell": r["peak_u"], "missing_readings": missing,
            "congested_cells": sorted(r["congested"]), "alerted_cells": alerted,
            "missed_cells": sorted(r["congested"] - set(alerted)), "false_alert_cells": sorted(set(alerted) - r["congested"]),
            "events": [{"elapsed": e["elapsed"], "cell": e["cell"], "kind": e["kind"]} for e in s.events],
            "positions_inside_walls": in_wall}


def all_results():
    order = [*OPEN_PRESETS, *(f"jps_{k}" for k in OPEN_PRESETS), "jps_mixed",
             *CORRIDOR_PRESETS, *(f"jps_{k}" for k in CORRIDOR_PRESETS), "jps_corridor_mixed"]
    return [scenario_result(s) for s in order if s in SCENARIOS]


# ----------------------------------------------------------------------------- controlled validation (JuPedSim runs)
# Every JuPedSim run of the Live Monitor rooms is fed through the fog node twice: once with the TRUE positions as input
# and once with the simulated UWB readings (noise, walls, bodies, dropouts, delay). Reference = the true positions.
#   classification   per frame: congested (some 1 m2 cell holds >= 5 people) or normal, vs the reference
#   crossings        every reference EXCEEDED crossing of a cell must produce a fog EXCEEDED alert for that cell within
#                    2 s of simulated time (late or missing = failure); fog alerts with no reference crossing within
#                    2 s = false alerts
#   processing       backend time from receiving a frame to its result (wall clock, this machine)
# Browser render latency is measured by the controlled evaluation (scripted fixtures, ACK from the dashboard).

import time as _time

from .simulator import SourceFrame

CROSSING_WINDOW_S = 2.0
JPS_RUNS = tuple(f"jps_{k}" for k in OPEN_PRESETS) + ("jps_mixed",) + tuple(f"jps_{k}" for k in CORRIDOR_PRESETS)     + ("jps_corridor_mixed",)


def _reference_crossings(frames, threshold=THRESHOLD, cell_m=1, use=0):
    """EXCEEDED onsets per cell; use=0 from the true positions, use=1 from the positions the fog node received."""
    out, before = [], None
    for k, pair in enumerate(frames):
        hot = _hot(pair[use], threshold, cell_m)
        if before is not None:
            out += [{"cell": c, "t": k * 0.5} for c in sorted(hot - before)]
        before = hot
    return out


def validate_run(scenario, source, people=5):
    """source: 'truth' (fog fed the exact positions) or 'uwb' (fog fed the UWB readings)."""
    frames = frames_of(scenario, people)
    fed_frames = [(truth, truth if source == "truth" else used) for truth, used in frames]
    s = Session()
    s.set_scenario(scenario)
    proc = []
    for k, (truth, fed) in enumerate(fed_frames):
        frame = SourceFrame(k, k * 0.5, "", truth, fed)
        t0 = _time.perf_counter()
        if k == 0:
            s.begin_evaluation(frame, THRESHOLD)
        else:
            s.process_evaluation(frame)
        proc.append(_time.perf_counter() - t0)
    r = _compare(fed_frames)
    alerts = [{"cell": e["cell"], "t": e["elapsed"]} for e in s.events if e["kind"] == "EXCEEDED"]
    used_alerts, delays, missed = set(), [], []
    for c in _reference_crossings(frames):
        match = [i for i, a in enumerate(alerts) if i not in used_alerts and a["cell"] == c["cell"]
                 and abs(a["t"] - c["t"]) <= CROSSING_WINDOW_S]
        if match:
            i = min(match, key=lambda i: abs(alerts[i]["t"] - c["t"]))
            used_alerts.add(i)
            delays.append(alerts[i]["t"] - c["t"])
        else:
            missed.append(c)
    false_alerts = [a for i, a in enumerate(alerts) if i not in used_alerts]
    n = r["TP"] + r["FP"] + r["TN"] + r["FN"]
    return {"scenario": scenario, **describe(scenario), "people": people,
            "input": "True positions" if source == "truth" else "UWB model", "threshold": THRESHOLD, "frames": n, "congested_frames": r["TP"] + r["FN"], "normal_frames": r["TN"] + r["FP"],
            "accuracy": (r["TP"] + r["TN"]) / n, "TP": r["TP"], "FN": r["FN"], "FP": r["FP"], "TN": r["TN"],
            "peak_true_cell": r["peak_t"], "peak_fog_cell": r["peak_u"],
            "crossings": len(delays) + len(missed), "detected_within_2s": len(delays), "missed_crossings": len(missed),
            "false_alerts": len(false_alerts), "mean_delay_s": sum(delays) / len(delays) if delays else None,
            "max_delay_s": max(delays) if delays else None,
            "processing_mean_ms": 1000 * sum(proc) / len(proc), "processing_max_ms": 1000 * max(proc)}


@lru_cache(maxsize=None)
def validation():
    rows = [validate_run(s, src, n) for src in ("truth", "uwb") for s in JPS_RUNS if s in SCENARIOS
            for n in people_available(s)]
    summary = {}
    for src in ("True positions", "UWB model"):
        r = [x for x in rows if x["input"] == src]
        tp, fn, fp, tn = (sum(x[k] for x in r) for k in ("TP", "FN", "FP", "TN"))
        n = tp + fn + fp + tn
        crossings = sum(x["crossings"] for x in r)
        within = sum(x["detected_within_2s"] for x in r)
        summary[src] = {"runs": len(r), "people_sizes": sorted({x["people"] for x in r}), "frames": tp + fn + fp + tn, "congested_frames": tp + fn,
                        "normal_frames": tn + fp, "accuracy": (tp + tn) / n if n else None,
                        "recall": tp / (tp + fn) if tp + fn else None, "false_alert_rate": fp / (fp + tn) if fp + tn else None,
                        "crossings": crossings, "detected_within_2s": within,
                        "alert_success_rate": within / crossings if crossings else None,
                        "false_alerts": sum(x["false_alerts"] for x in r),
                        "peak_true_cell": max((x["peak_true_cell"] for x in r), default=0),
                        "peak_fog_cell": max((x["peak_fog_cell"] for x in r), default=0),
                        "processing_max_ms": max((x["processing_max_ms"] for x in r), default=0),
                        "classification_target_met": n > 0 and (tp + tn) / n >= 0.90,
                        "alert_target_met": crossings > 0 and within / crossings >= 0.90}
    return {"window_s": CROSSING_WINDOW_S, "threshold": THRESHOLD, "cell_m": 1, "summary": summary, "runs": rows,
            "cell_sizes": cell_size_comparison()}


def _match(reference, alerts):
    """(crossings detected within the window, unmatched alerts), one alert per crossing, same cell."""
    used, found = set(), 0
    for c in reference:
        match = [i for i, a in enumerate(alerts) if i not in used and a["cell"] == c["cell"]
                 and abs(a["t"] - c["t"]) <= CROSSING_WINDOW_S]
        if match:
            used.add(min(match, key=lambda i: abs(alerts[i]["t"] - c["t"])))
            found += 1
    return found, len(alerts) - len(used)


@lru_cache(maxsize=None)
def cell_size_comparison():
    """The same JuPedSim runs (every room, movement and crowd size) at each grid cell size, alert at 5 people per cell.
    Shows how the cell size trades UWB robustness against spatial detail."""
    out = []
    runs = [(s, n) for s in JPS_RUNS if s in SCENARIOS for n in people_available(s)]
    data = {(s, n): frames_of(s, n) for s, n in runs}
    for m in CELL_SIZES:
        thr = THRESHOLD                                    # 5 persons/m2: 2 / 5 / 12 / 20 people per cell
        for src in ("truth", "uwb"):
            tp = fn = fp = tn = crossings = found = false = 0
            for key in runs:
                frames = data[key]
                fed = [(t, t if src == "truth" else u) for t, u in frames]
                r = _compare(fed, thr, m)
                tp, fn, fp, tn = tp + r["TP"], fn + r["FN"], fp + r["FP"], tn + r["TN"]
                ref = _reference_crossings(frames, thr, m)
                alerts = _reference_crossings(fed, thr, m, use=1)
                f, x = _match(ref, alerts)
                crossings, found, false = crossings + len(ref), found + f, false + x
            n = tp + fn + fp + tn
            out.append({"cell_m": m, "threshold": people_needed(thr, m * m), "density": thr,
                        "input": "True positions" if src == "truth" else "UWB model", "runs": len(runs), "frames": n,
                        "congested_frames": tp + fn, "accuracy": (tp + tn) / n if n else None,
                        "recall": tp / (tp + fn) if tp + fn else None,
                        "false_alert_rate": fp / (fp + tn) if fp + tn else None,
                        "crossings": crossings, "detected_within_2s": found, "false_alerts": false})
    return out


# ----------------------------------------------------------------------------- serving the validation without stalling the fog node
# validation() replays every JuPedSim run in data/jupedsim twice: about a minute of pure-Python work. Run in a thread of the
# server it holds the interpreter lock the whole time, so the live stream stutters, layout switches time out and every page
# waits. It is computed once in a separate process, shared by requests that arrive while it runs, and kept on disk
# (.runtime/, git-ignored) keyed by the replay files and the code that judges them, so a restart does not recompute it.

import hashlib as _hashlib
import json as _json
import os as _os
import threading as _threading
from concurrent.futures import ProcessPoolExecutor as _Pool
from multiprocessing import get_context as _get_context
from pathlib import Path as _Path

from . import simulator as _simulator

VALIDATION_CACHE = _Path(__file__).resolve().parent.parent / ".runtime" / "validation-cache.json"
_validation_lock = _threading.Lock()
_validation_memo: dict = {}


def _validation_key(files) -> str:
    h = _hashlib.sha256()
    for f in files:
        st = f.stat()
        h.update(f"{f.name}|{st.st_size}|{st.st_mtime_ns}\n".encode())
    here = _Path(__file__).resolve().parent
    for name in ("results.py", "model.py", "simulator.py"):
        h.update((here / name).read_bytes())
    return h.hexdigest()


def validation_shared():
    """validation(), computed at most once per set of replay files, outside this process, and remembered on disk."""
    files = sorted(_Path(_simulator.REPLAY_DIR).glob("*.json")) if _Path(_simulator.REPLAY_DIR).is_dir() else []
    if not files:
        return validation()                                  # no data: the empty result is instant
    with _validation_lock:                                   # later callers wait for the first one's answer
        key = _validation_key(files)
        if key in _validation_memo:
            return _validation_memo[key]
        try:
            saved = _json.loads(VALIDATION_CACHE.read_text(encoding="utf-8"))
            if saved.get("key") == key:
                _validation_memo[key] = saved["result"]
                return saved["result"]
        except (OSError, ValueError, KeyError, AttributeError):
            pass
        with _Pool(max_workers=1, mp_context=_get_context("spawn")) as pool:
            result = pool.submit(validation).result()
        _validation_memo.clear()
        _validation_memo[key] = result
        try:
            VALIDATION_CACHE.parent.mkdir(parents=True, exist_ok=True)
            tmp = VALIDATION_CACHE.with_suffix(f".{_os.getpid()}.tmp")
            tmp.write_text(_json.dumps({"key": key, "result": result}), encoding="utf-8")
            _os.replace(tmp, VALIDATION_CACHE)
        except OSError:
            pass                                             # the memory copy still serves this run
        return result
