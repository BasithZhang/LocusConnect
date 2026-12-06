"""Controlled study: how Gaussian position noise and the grid cell size affect the fog node's density estimate.

    <venue-sim>/.venv/Scripts/python.exe scripts/noise_study.py        (needs numpy; writes evaluation/noise_study.json)

Reference = the exact simulated positions. For every dataset, noise level sigma and cell size, every person's position
is displaced by independent 2D Gaussian noise N(0, sigma^2) in x and y (fresh draws per frame and per repetition), then
counted per cell exactly like the fog node: cell (floor(x/c), floor(y/c)); a cell is congested when its density reaches
5 persons/m2, i.e. it holds at least ceil(5 x cell area) people (lab cells cut short by the far wall use their real
area). The same measures are computed for the realistic UWB model's own readings (anchors, walls, bodies, NLOS) and
that model is placed on the sigma axis by its equivalent sigma (median 2D error / 1.1774, the Rayleigh median).

Measures (per dataset x sigma x cell, mean over repetitions with a 95% confidence interval):
  density_mae        mean |estimated - true| persons/m2 over every cell occupied in either (cell-frame pairs)
  count_mae          the same in people per cell
  bias_crowded       mean signed density error in truly congested cells (negative = noise thins crowds out)
  bias_sparse        mean signed density error in truly occupied but not congested cells
  precision, recall, f1   congested-cell detection over cell-frames (truth = exact positions)
  frame_accuracy     frames classified the same (some congested cell or none)
  peak_error         estimated minus true density of the fullest cell, per frame (persons/m2)
  flicker_per_min    congested-state changes per cell-minute ... reported as extra alert transitions per minute:
                     (estimated transitions - true transitions) / run minutes
  stay_probability   analytic chance that a person uniformly placed in a cell is still counted in it after the noise
Noise here is white (independent per frame); real UWB error is correlated over time, so flicker is an upper bound.
"""
import json
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.simulator import PRESETS, positions  # noqa: E402  scripted lab movements (exact positions)

SIGMAS = [0.0, 0.05, 0.1, 0.2, 0.3, 0.5, 0.75, 1.0]
CELLS = [0.5, 1.0, 1.5, 2.0, 3.0]
DENSITY = 5.0
RAYLEIGH_MEDIAN = math.sqrt(2 * math.log(2))      # median of |N(0, s^2 I2)| = 1.1774 s
VENUE_STEP_S = 2.0                                 # venue frames used: one every 2 s (0.5 s for the lab)


# ----------------------------------------------------------------------------- datasets: lists of runs
# a run = dict(frames=[(N_i x 2 truth array)], uwb=[(M_i x 2 observed array)] or None, dt, room=(w, h) or None)
def lab_runs():
    jdir = ROOT / "data" / "jupedsim"
    out = []
    for f in sorted(jdir.glob("*.json")):
        if f.name.endswith(".part.json"):
            continue
        d = json.loads(f.read_text(encoding="utf-8"))
        tr, ob, err = [], [], []
        for fr in d["frames"]:
            truth_by_id = {p["id"]: (p["x"], p["y"]) for p in fr["ground_truth"]}
            err += [math.hypot(p["x"] - truth_by_id[p["id"]][0], p["y"] - truth_by_id[p["id"]][1])
                    for p in fr["observed"] if p.get("x") is not None and 0 <= truth_by_id[p["id"]][1] < 6]
            t = np.array([[p["x"], p["y"]] for p in fr["ground_truth"]], float)
            o = np.array([[p["x"], p["y"]] for p in fr["observed"] if p.get("x") is not None], float).reshape(-1, 2)
            inside = (t[:, 0] >= 0) & (t[:, 0] < 12) & (t[:, 1] >= 0) & (t[:, 1] < 6)
            tr.append(t[inside])               # people outside the doors (mixed room) are not in the room
            ob.append(o)
        out.append({"name": f.stem, "frames": tr, "uwb": ob, "uwb_err": np.array(err), "dt": 0.5, "room": (12.0, 6.0)})
    return out


def scripted_runs():
    out = []
    for s in PRESETS:
        for n in (5, 20, 40):
            fr = [np.array([[p["x"], p["y"]] for p in positions(s, k * 0.5, 9, n)]) for k in range(97)]
            out.append({"name": f"{s}_n{n}", "frames": fr, "uwb": None, "dt": 0.5, "room": (12.0, 6.0)})
    return out


def venue_run(run_id):
    vdir = ROOT / "data" / "venues" / run_id
    meta = json.loads((vdir / "meta.json").read_text(encoding="utf-8"))
    dt = float(meta["sample_interval_s"])
    step = max(1, round(VENUE_STEP_S / dt))
    raw = (vdir / "truth.bin").read_bytes()
    rec_t = np.dtype([("k", "<u4"), ("x", "<f4"), ("y", "<f4")])
    times, frames, ids, off = [], [], [], 0
    for i in range(int(meta["times"])):
        cnt = int(np.frombuffer(raw, "<u4", 1, off)[0]); off += 4
        rec = np.frombuffer(raw, rec_t, cnt, off); off += 12 * cnt
        if i % step == 0:
            times.append(i * dt)
            frames.append(np.c_[rec["x"], rec["y"]].astype(float))
            ids.append(rec["k"].copy())
    # what the fog node receives: each tag's newest reading that has arrived by t and is at most 1 s old
    r = np.frombuffer((vdir / "readings.bin").read_bytes(),
                      np.dtype([("a", "<f4"), ("t", "<f4"), ("k", "<u4"), ("x", "<f4"), ("y", "<f4")]))
    order = np.lexsort((r["t"], r["k"]))
    r = r[order]
    uwb, err = [], []
    for t, fk, fxy in zip(times, ids, frames):
        m = (r["a"] <= t + 1e-6) & (r["t"] >= t - 1.0 - 1e-6)
        sub = r[m]
        if not len(sub):
            uwb.append(np.zeros((0, 2)))
            continue
        last = np.r_[sub["k"][1:] != sub["k"][:-1], True]      # newest per tag (sorted by tag, then time)
        sub = sub[last]
        uwb.append(np.c_[sub["x"], sub["y"]].astype(float))
        pos = {int(k): i for i, k in enumerate(fk)}             # error against the same person's true position
        idx = np.array([pos.get(int(k), -1) for k in sub["k"]])
        okk = idx >= 0
        err.append(np.hypot(sub["x"][okk] - fxy[idx[okk], 0], sub["y"][okk] - fxy[idx[okk], 1]))
    return {"name": run_id, "frames": frames, "uwb": uwb, "uwb_err": np.concatenate(err) if err else np.zeros(0),
            "dt": step * dt, "room": None,
            "people": int(meta.get("people") or 0)}


# ----------------------------------------------------------------------------- counting
def keyed(points_per_frame, c, room):
    """Cell keys (frame, ix, iy) of every in-room point, flattened for all frames."""
    fid = np.concatenate([np.full(len(p), i, np.int64) for i, p in enumerate(points_per_frame)]) \
        if points_per_frame else np.zeros(0, np.int64)
    xy = np.concatenate(points_per_frame) if points_per_frame else np.zeros((0, 2))
    if room is not None:
        ok = (xy[:, 0] >= 0) & (xy[:, 0] < room[0]) & (xy[:, 1] >= 0) & (xy[:, 1] < room[1])
        xy, fid = xy[ok], fid[ok]
    ix = np.floor(xy[:, 0] / c).astype(np.int64) + 100_000
    iy = np.floor(xy[:, 1] / c).astype(np.int64) + 100_000
    return (fid * 1_000_000 + ix) * 1_000_000 + iy


def area_of(keys, c, room):
    if room is None:
        return np.full(len(keys), c * c)
    ix = (keys // 1_000_000) % 1_000_000 - 100_000
    iy = keys % 1_000_000 - 100_000
    return np.minimum(c, room[0] - ix * c) * np.minimum(c, room[1] - iy * c)


def compare(truth, est, c, room, n_frames, dt):
    kt, nt = np.unique(keyed(truth, c, room), return_counts=True)
    ke, ne = np.unique(keyed(est, c, room), return_counts=True)
    keys = np.union1d(kt, ke)
    t = np.zeros(len(keys)); t[np.searchsorted(keys, kt)] = nt
    e = np.zeros(len(keys)); e[np.searchsorted(keys, ke)] = ne
    area = area_of(keys, c, room)
    need = np.maximum(1, np.ceil(DENSITY * area - 1e-9))
    ht, he = t >= need, e >= need
    derr = (e - t) / area
    out = {"pairs": int(len(keys)), "count_mae": float(np.mean(np.abs(e - t))) if len(keys) else 0.0,
           "density_mae": float(np.mean(np.abs(derr))) if len(keys) else 0.0,
           "tp": int((ht & he).sum()), "fp": int((~ht & he).sum()), "fn": int((ht & ~he).sum()),
           "crowded_sum": float(derr[ht].sum()), "crowded_n": int(ht.sum()),
           "sparse_sum": float(derr[(t > 0) & ~ht].sum()), "sparse_n": int(((t > 0) & ~ht).sum())}
    frame = keys // 1_000_000_000_000
    ft = np.zeros(n_frames, bool); ft[np.unique(frame[ht])] = True
    fe = np.zeros(n_frames, bool); fe[np.unique(frame[he])] = True
    out.update(f_agree=int((ft == fe).sum()), f_n=n_frames)
    # fullest cell per frame
    pt, pe = np.zeros(n_frames), np.zeros(n_frames)
    np.maximum.at(pt, frame, t / area)
    np.maximum.at(pe, frame, e / area)
    out.update(peak_sum=float((pe - pt).sum()))

    # congested-state transitions (alert events) along the frames
    def transitions(hot_keys):
        nxt = hot_keys + 1_000_000_000_000                    # same cell, next frame
        return int((~np.isin(hot_keys, nxt)).sum() + (~np.isin(nxt, hot_keys)).sum())
    out.update(trans_truth=transitions(keys[ht]), trans_est=transitions(keys[he]),
               minutes=n_frames * dt / 60.0)
    return out


def total(parts):
    s = {k: sum(p[k] for p in parts) for k in parts[0]}
    tp, fp, fn = s["tp"], s["fp"], s["fn"]
    prec = tp / (tp + fp) if tp + fp else None
    rec = tp / (tp + fn) if tp + fn else None
    f1 = 2 * tp / (2 * tp + fp + fn) if tp + fp + fn else None
    pairs = s["pairs"] or 1
    return {"density_mae": sum(p["density_mae"] * p["pairs"] for p in parts) / pairs,
            "count_mae": sum(p["count_mae"] * p["pairs"] for p in parts) / pairs,
            "bias_crowded": s["crowded_sum"] / s["crowded_n"] if s["crowded_n"] else None,
            "bias_sparse": s["sparse_sum"] / s["sparse_n"] if s["sparse_n"] else None,
            "precision": prec, "recall": rec, "f1": f1,
            "frame_accuracy": s["f_agree"] / s["f_n"] if s["f_n"] else None,
            "peak_error": s["peak_sum"] / s["f_n"] if s["f_n"] else None,
            "extra_alerts_per_min": (s["trans_est"] - s["trans_truth"]) / s["minutes"] if s["minutes"] else None,
            "truth_alerts_per_min": s["trans_truth"] / s["minutes"] if s["minutes"] else None,
            "crowded_cell_frames": s["crowded_n"], "cell_frames": s["pairs"]}


def mean_ci(values):
    v = [x for x in values if x is not None]
    if not v:
        return None, None
    m = float(np.mean(v))
    if len(v) < 2:
        return m, 0.0
    return m, float(1.96 * np.std(v, ddof=1) / math.sqrt(len(v)))


def stay_probability(sigma, c, n=2001):
    if sigma == 0:
        return 1.0
    u = (np.arange(n) + 0.5) / n * c
    z = lambda v: 0.5 * (1 + np.vectorize(math.erf)(v / (sigma * math.sqrt(2))))   # noqa: E731  normal CDF
    p1 = float(np.mean(z(c - u) - z(-u)))
    return p1 * p1


def study(dataset, runs, reps, rng):
    rows = []
    for c in CELLS:
        for s in SIGMAS:
            per_rep = []
            for r in range(reps if s > 0 else 1):
                parts = []
                for run in runs:
                    noisy = [p + rng.normal(0, s, p.shape) if s > 0 else p for p in run["frames"]]
                    parts.append(compare(run["frames"], noisy, c, run["room"], len(run["frames"]), run["dt"]))
                per_rep.append(total(parts))
            row = {"dataset": dataset, "sigma": s, "cell": c, "reps": len(per_rep),
                   "needed": int(max(1, math.ceil(DENSITY * c * c - 1e-9))), "stay_probability": stay_probability(s, c)}
            for k in per_rep[0]:
                if k in ("crowded_cell_frames", "cell_frames"):
                    row[k] = int(np.mean([p[k] for p in per_rep]))
                else:
                    row[k], row[k + "_ci"] = mean_ci([p[k] for p in per_rep])
            rows.append(row)
            print(f"  {dataset:10s} cell {c:3.1f} sigma {s:4.2f}  F1 {row['f1'] if row['f1'] is None else round(row['f1'], 3)}"
                  f"  dMAE {row['density_mae']:.3f}", flush=True)
    return rows


def uwb_reference(dataset, runs):
    """The realistic UWB model's readings, measured the same way, and its equivalent Gaussian sigma."""
    errs = np.concatenate([run["uwb_err"] for run in runs])     # each reading vs the same person's true position
    med = float(np.median(errs)) if len(errs) else None
    rows = []
    for c in CELLS:
        parts = [compare(run["frames"], run["uwb"], c, run["room"], len(run["frames"]), run["dt"]) for run in runs]
        rows.append({"dataset": dataset, "cell": c, **total(parts)})
    return {"median_error_m": med, "p90_error_m": float(np.percentile(errs, 90)) if len(errs) else None,
            "equivalent_sigma": med / RAYLEIGH_MEDIAN if med else None, "rows": rows}


def main():
    rng = np.random.default_rng(2026)
    datasets = []
    lab = lab_runs()
    scripted = scripted_runs()
    venues = [venue_run(v) for v in ("nycu_festival", "hsinchu_festival") if (ROOT / "data" / "venues" / v).exists()]
    spec = [("lab_scripted", "Lab, scripted crowds (exact paths; 5, 20, 40 people)", scripted, 10, None),
            ("lab_jps", "Lab, all JuPedSim runs (open + corridor, every crowd size)", lab, 10, lab)]
    for v in venues:
        label = {"nycu_festival": "Venue: NYCU campus festival (open area, 2,500 people)",
                 "hsinchu_festival": "Venue: Hsinchu temple festival (street network, 1,200 people)"}[v["name"]]
        spec.append((v["name"], label, [v], 5, [v]))
    rows, refs = [], {}
    for key, label, runs, reps, ref_runs in spec:
        print(key, len(runs), "runs", sum(len(r["frames"]) for r in runs), "frames", flush=True)
        datasets.append({"id": key, "label": label, "runs": len(runs), "frames": sum(len(r["frames"]) for r in runs),
                         "people_max": max(max((len(f) for f in r["frames"]), default=0) for r in runs), "reps": reps})
        rows += study(key, runs, reps, rng)
        if ref_runs:
            refs[key] = uwb_reference(key, ref_runs)
            print("  UWB model:", refs[key]["median_error_m"], "m median ->", refs[key]["equivalent_sigma"], flush=True)
    out = {"schema_version": 1, "density_threshold": DENSITY, "sigmas": SIGMAS, "cells": CELLS,
           "datasets": datasets, "rows": rows, "uwb_model": refs,
           "method": __doc__.strip().split("\n\n", 2)[2] if __doc__ else ""}
    path = ROOT / "evaluation" / "noise_study.json"
    path.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
    print("wrote", path, len(rows), "rows")




def measurement_error(run_id):
    """Median / p90 distance between each UWB reading and the same person's true position at the reading's own
    measurement time (pure measurement error, without the up-to-1 s staleness the fog node also sees)."""
    vdir = ROOT / "data" / "venues" / run_id
    meta = json.loads((vdir / "meta.json").read_text(encoding="utf-8"))
    dt = float(meta["sample_interval_s"])
    raw = (vdir / "truth.bin").read_bytes()
    rec_t = np.dtype([("k", "<u4"), ("x", "<f4"), ("y", "<f4")])
    truth, off = [], 0
    for _ in range(int(meta["times"])):
        cnt = int(np.frombuffer(raw, "<u4", 1, off)[0]); off += 4
        truth.append(np.frombuffer(raw, rec_t, cnt, off)); off += 12 * cnt
    r = np.frombuffer((vdir / "readings.bin").read_bytes(),
                      np.dtype([("a", "<f4"), ("t", "<f4"), ("k", "<u4"), ("x", "<f4"), ("y", "<f4")]))
    idx = np.clip(np.round(r["t"] / dt).astype(int), 0, len(truth) - 1)
    err = []
    for i in np.unique(idx):
        sel = r[idx == i]
        tr = truth[i]
        pos = np.full(int(max(tr["k"].max(initial=0), sel["k"].max(initial=0))) + 1, -1)
        pos[tr["k"]] = np.arange(len(tr))
        j = pos[sel["k"]]
        ok = j >= 0
        err.append(np.hypot(sel["x"][ok] - tr["x"][j[ok]], sel["y"][ok] - tr["y"][j[ok]]))
    e = np.concatenate(err)
    return float(np.median(e)), float(np.percentile(e, 90))


def add_measurement_errors():
    path = ROOT / "evaluation" / "noise_study.json"
    out = json.loads(path.read_text(encoding="utf-8"))
    for key, ref in out["uwb_model"].items():
        if (ROOT / "data" / "venues" / key).exists():
            ref["measurement_error_m"], ref["measurement_p90_m"] = measurement_error(key)
            print(key, "measurement error median", round(ref["measurement_error_m"], 3), "p90", round(ref["measurement_p90_m"], 3))
    path.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")


# ----------------------------------------------------------------------------- latency x noise
LATENCIES = [0.0, 0.5, 1.0, 1.5, 2.0, 3.0]       # s; the 2 Hz frames resolve 0.5 s steps
LAT_CELLS = [0.5, 1.0, 2.0]
VENUE_WINDOW = (60.0, 180.0)                      # s of each venue run at full 0.5 s resolution


def venue_frames_full(run_id):
    vdir = ROOT / "data" / "venues" / run_id
    meta = json.loads((vdir / "meta.json").read_text(encoding="utf-8"))
    dt = float(meta["sample_interval_s"])
    raw = (vdir / "truth.bin").read_bytes()
    rec_t = np.dtype([("k", "<u4"), ("x", "<f4"), ("y", "<f4")])
    frames, off = [], 0
    for i in range(int(meta["times"])):
        cnt = int(np.frombuffer(raw, "<u4", 1, off)[0]); off += 4
        rec = np.frombuffer(raw, rec_t, cnt, off); off += 12 * cnt
        if VENUE_WINDOW[0] <= i * dt <= VENUE_WINDOW[1]:
            frames.append(np.c_[rec["x"], rec["y"]].astype(float))
    return {"name": run_id, "frames": frames, "dt": dt, "room": None}


def lab_frames_full():
    out = []
    for f in sorted((ROOT / "data" / "jupedsim").glob("*.json")):
        if f.name.endswith(".part.json"):
            continue
        d = json.loads(f.read_text(encoding="utf-8"))
        fr = [np.array([[p["x"], p["y"]] for p in x["ground_truth"] if 0 <= p["x"] < 12 and 0 <= p["y"] < 6],
                       float).reshape(-1, 2) for x in d["frames"]]
        out.append({"name": f.stem, "frames": fr, "dt": 0.5, "room": (12.0, 6.0)})
    return out


def delayed(frames, lag_frames, sigma, rng):
    """What the fog node sees at frame f: the positions of frame f - lag, plus N(0, sigma^2) noise per axis."""
    out = []
    for f in range(len(frames)):
        xy = frames[max(0, f - lag_frames)]
        out.append(xy + rng.normal(0, sigma, xy.shape) if sigma > 0 else xy)
    return out


FRAME_KEY = 1_000_000_000_000


def onsets(hot_keys):
    """(frame, cell) where a cell becomes congested: hot now, not hot in the frame before."""
    on = hot_keys[~np.isin(hot_keys - FRAME_KEY, hot_keys)]
    return on // FRAME_KEY, on % FRAME_KEY


def hot_keys(points, c, room):
    k, n = np.unique(keyed(points, c, room), return_counts=True)
    return k[n >= np.maximum(1, np.ceil(DENSITY * area_of(k, c, room) - 1e-9))]


def timing(truth_pts, est_pts, c, room, dt, max_delay_s=10.0, early_s=2.0):
    """Match every true onset to the fog node's onset of the same cell (one-to-one, nearest in time)."""
    tf, tc = onsets(hot_keys(truth_pts, c, room))
    ef, ec = onsets(hot_keys(est_pts, c, room))
    by_cell = {}
    for i, (f, cc) in enumerate(zip(ef.tolist(), ec.tolist())):
        by_cell.setdefault(cc, []).append((f, i))
    delays, used = [], set()
    for f, cc in zip(tf.tolist(), tc.tolist()):
        cands = [(g, i) for g, i in by_cell.get(cc, ()) if i not in used and -early_s <= (g - f) * dt <= max_delay_s]
        if cands:
            g, i = min(cands, key=lambda x: abs(x[0] - f))
            used.add(i)
            delays.append((g - f) * dt)
    return len(tf), delays


def latency_study(reps=3, only=None):
    """Runs dataset by dataset and saves after each one (memory is tight on the lab PC; a rerun can resume with
    --only <dataset>)."""
    rng = np.random.default_rng(77)
    specs = [("lab_jps", "Lab, all JuPedSim runs", lab_frames_full)]
    for v, label in (("nycu_festival", "Venue: NYCU campus festival"), ("hsinchu_festival", "Venue: Hsinchu temple festival")):
        if (ROOT / "data" / "venues" / v).exists():
            specs.append((v, f"{label} ({int(VENUE_WINDOW[0])}-{int(VENUE_WINDOW[1])} s, every frame)",
                          lambda v=v: [venue_frames_full(v)]))
    for key, label, load in specs:
        if only and key not in only:
            continue
        runs = load()
        rows = []
        print("latency", key, flush=True)
        for c in LAT_CELLS:
            for s in SIGMAS:
                for lat in LATENCIES:
                    per = []
                    for _ in range(reps if s > 0 else 1):
                        parts, delays, ons = [], [], 0
                        for run in runs:
                            truth = run["frames"]
                            est = delayed(truth, int(round(lat / run["dt"])), s, rng)
                            parts.append(compare(truth, est, c, run["room"], len(truth), run["dt"]))
                            n_on, d = timing(truth, est, c, run["room"], run["dt"])
                            ons += n_on
                            delays += d
                        tot = total(parts)
                        d = np.array(delays)
                        per.append({"f1": tot["f1"], "recall": tot["recall"], "precision": tot["precision"],
                                    "density_mae": tot["density_mae"],
                                    "within_2s": float(((d >= -1e-9) & (d <= 2.0 + 1e-9)).sum() / ons) if ons else None,
                                    "matched_share": len(d) / ons if ons else None,
                                    "median_delay": float(np.median(d)) if len(d) else None,
                                    "onsets": ons})
                    row = {"dataset": key, "cell": c, "sigma": s, "latency": lat, "reps": len(per)}
                    for k in per[0]:
                        if k == "onsets":
                            row[k] = int(np.mean([p[k] for p in per]))
                        else:
                            row[k], row[k + "_ci"] = mean_ci([p[k] for p in per])
                    rows.append(row)
                last = rows[-len(LATENCIES):]
                print(f"  {key} cell {c} sigma {s}: within 2 s " + " ".join(
                    f"{r['latency']}s={'-' if r['within_2s'] is None else round(r['within_2s'], 2)}" for r in last), flush=True)
        save_latency(key, label, rows, reps)
        del runs


def save_latency(key, label, rows, reps):
    path = ROOT / "evaluation" / "noise_study.json"
    out = json.loads(path.read_text(encoding="utf-8"))
    old = out.get("latency") or {}
    datasets = [d for d in old.get("datasets", []) if d["id"] != key] + [{"id": key, "label": label}]
    order = ["lab_jps", "nycu_festival", "hsinchu_festival"]
    datasets.sort(key=lambda d: order.index(d["id"]) if d["id"] in order else 9)
    out["latency"] = {
        "latencies": LATENCIES, "cells": LAT_CELLS, "sigmas": SIGMAS, "reps": reps, "datasets": datasets,
        "rows": [r for r in old.get("rows", []) if r["dataset"] != key] + rows,
        "method": ("The fog node receives every position L seconds late (the frame from L s ago) plus Gaussian noise "
                   "sigma per axis; detection (F1) is scored against the CURRENT exact positions. Alert timing: every "
                   "true onset (a cell becoming congested in the exact positions) is matched one-to-one to the fog "
                   "node's onset for the same cell, from 2 s early to 10 s late; 'alerts within 2 s' = onsets matched "
                   "with a delay of 0-2 s out of all true onsets (late, early and missing alerts count as failures). "
                   "Frames are 0.5 s apart (2 Hz), so latency moves in 0.5 s steps; the venues use "
                   f"{int(VENUE_WINDOW[0])}-{int(VENUE_WINDOW[1])} s of the run at full resolution; {reps} noise "
                   "repetitions per condition.")}
    path.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
    print("saved latency results for", key, len(rows), "rows", flush=True)


if __name__ == "__main__":
    if "--latency-only" not in sys.argv:
        main()
        add_measurement_errors()
    only = sys.argv[sys.argv.index("--only") + 1:] if "--only" in sys.argv else None
    latency_study(only=only)
