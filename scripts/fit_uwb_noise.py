"""Fit the live simulator's UWB noise model (backend/uwb_model.LeapsNoise) to LEAPS tag-stream recordings.

    python scripts/fit_uwb_noise.py leaps_tag_stream.csv "leaps_tag_stream (1).csv" ... [--json]

Reads the CSVs (backend/leaps_csv.py; read only, nothing is written), drops a file that is only the start of another
one, and measures them with backend/track_stats.py: effective rate, gaps, jitter around the 1 s moving mean,
outliers, speed spikes, lag-1 correlation of the error, z spread. Residual statistics use the tracks split at gaps
over SPLIT_S (a moving mean across a long gap means nothing). Then:
  * dropouts straight from the timing: p_drop = slots missed inside short gaps (<= 0.3 s) over all slots there;
    burst_per_s = gaps over 0.3 s per second; burst_mean_s = their mean length minus one slot (capped);
  * the error by simulation: a walk at WALK_MPS with a 0.04 m gait sway, measured through LeapsUwbModel, and a
    coordinate search over sigma_slow, phi, sigma_white and p_outlier so that the simulated jitter median and p95,
    speed p95, outlier share and lag-1 correlation match the recordings (same seeds for every candidate);
  * z_sd: the spread of z in the recordings.
Prints the recordings' statistics, the fitted parameters as JSON, and a LeapsNoise(...) line to paste into
backend/uwb_model.py.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import leaps_csv, track_stats as ts  # noqa: E402
from backend.uwb_model import LeapsNoise, LeapsUwbModel  # noqa: E402

SPLIT_S = 1.0
WALK_MPS = 0.8
SIM_S = 900.0
TARGETS = ("jitter_median", "jitter_p95", "speed_p95", "outlier_share", "lag1")


def load(paths: list[str]) -> list[tuple[str, list]]:
    files = []
    for p in paths:
        frames = leaps_csv.parse(Path(p).read_bytes())
        for tag in leaps_csv.tags_of(frames):
            files.append((f"{Path(p).name}:{tag}", [(f.t, f.x, f.y, f.z) for f in frames if f.tag == tag]))
    keep = []
    for name, tr in files:   # a recording that is just the start of a longer one would count twice
        prefix_of = [n for n, o in files if n != name and len(o) > len(tr) and
                     all(a[1:3] == b[1:3] for a, b in zip(tr, o))]
        if prefix_of:
            print(f"skip {name}: the first {len(tr)} frames of {prefix_of[0]}", file=sys.stderr)
        else:
            keep.append((name, tr))
    return keep


def split(track, gap_s: float = SPLIT_S) -> list[list]:
    out, cur = [], []
    for p in track:
        if cur and p[0] - cur[-1][0] > gap_s:
            out.append(cur)
            cur = []
        cur.append(p)
    if cur:
        out.append(cur)
    return [s for s in out if len(s) >= 10]


def dropout_fit(tracks, period: float) -> dict:
    slots = missed = 0
    gaps = []
    dur = 0.0
    for tr in tracks:
        dur += tr[-1][0] - tr[0][0]
        for a, b in zip(tr, tr[1:]):
            n = max(1, round((b[0] - a[0]) / period))
            if b[0] - a[0] > ts.GAP_S + 1e-6:
                gaps.append(b[0] - a[0])
            else:
                slots += n
                missed += n - 1
    mean_gap = sum(min(g, LeapsNoise.burst_max_s) for g in gaps) / len(gaps) if gaps else 0.5
    free = dur - sum(gaps)        # bursts start only between bursts
    return {"p_drop": missed / slots if slots else 0.0, "burst_per_s": len(gaps) / free if free > 0 else 0.0,
            "burst_mean_s": max(period, mean_gap - period)}


def walk(seconds: float, period: float, seed: int, room=(6.0, 6.0)) -> list[tuple[float, float, float]]:
    """A random-waypoint walk at WALK_MPS with a lateral gait sway (0.04 m at 1.9 Hz), sampled every period."""
    rng = random.Random(seed)
    x, y = room[0] / 2, room[1] / 2
    gx, gy = rng.uniform(0, room[0]), rng.uniform(0, room[1])
    out = []
    t = 0.0
    while t < seconds:
        dx, dy = gx - x, gy - y
        d = math.hypot(dx, dy)
        if d < 0.2:
            gx, gy = rng.uniform(0, room[0]), rng.uniform(0, room[1])
            continue
        step = min(d, WALK_MPS * period)
        ux, uy = dx / d, dy / d
        x, y = x + ux * step, y + uy * step
        s = 0.04 * math.sin(2 * math.pi * 1.9 * t)
        out.append((t, x - uy * s, y + ux * s))
        t += period
    return out


def simulate(params: LeapsNoise, seconds: float = SIM_S, seed: int = 1) -> list[list]:
    model = LeapsUwbModel(params=params, seed=seed)
    track = []
    for t, x, y in walk(seconds, model.period, seed + 100):
        r = model.measure("T", x, y, round(t, 6), 0, z=1.1)
        if r is not None:
            track.append((r.t_measured, r.x, r.y, r.z))
    return [track]


def measure(tracks) -> dict:
    """Pooled statistics: timing over the whole tracks, residuals over the pieces between long gaps."""
    whole = ts.pooled(tracks)
    pieces = ts.pooled([s for tr in tracks for s in split(tr)])
    return {**whole, **{k: pieces[k] for k in TARGETS}}


def loss(sim: dict, real: dict) -> float:
    return sum(((sim[k] - real[k]) / max(abs(real[k]), 0.05)) ** 2 for k in TARGETS)


def fit(real: dict, start: LeapsNoise, seconds: float = SIM_S, rounds: int = 4) -> tuple[LeapsNoise, dict]:
    p = start
    best = loss(measure(simulate(p, seconds)), real)
    for _ in range(rounds):
        for name in ("sigma_slow", "phi", "sigma_white", "p_outlier"):
            cur = getattr(p, name)
            if name == "phi":
                cands = [min(0.97, max(0.05, cur + d)) for d in (-0.2, -0.1, 0.1, 0.2)]
            else:
                cands = [cur * f for f in (0.6, 0.8, 1.25, 1.5)]
            for c in cands:
                q = dataclasses.replace(p, **{name: round(c, 4)})
                score = loss(measure(simulate(q, seconds)), real)
                if score < best:
                    p, best = q, score
    return p, measure(simulate(p, seconds))


def summary(s: dict) -> dict:
    keys = ("hz", "gaps_per_min", "jitter_median", "jitter_p95", "outlier_share", "speed_p95", "lag1", "z_sd")
    return {k: round(s[k], 3) for k in keys if k in s}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("csv", nargs="+")
    ap.add_argument("--seconds", type=float, default=SIM_S, help="simulated seconds per candidate")
    ap.add_argument("--rounds", type=int, default=4)
    ap.add_argument("--json", action="store_true", help="print only the JSON")
    a = ap.parse_args(argv)
    files = load(a.csv)
    tracks = [tr for _, tr in files]
    real = measure(tracks)
    period = real["period_s"]
    drops = dropout_fit(tracks, period)
    zs = [p[3] for tr in tracks for p in tr if p[3] is not None]
    z_sd = (sum((z - sum(zs) / len(zs)) ** 2 for z in zs) / len(zs)) ** 0.5 if len(zs) > 1 else LeapsNoise.z_sd
    start = dataclasses.replace(LeapsNoise(), rate_hz=round(1.0 / period, 3), z_sd=round(z_sd, 3),
                                **{k: round(v, 4) for k, v in drops.items()})
    params, sim = fit(real, start, a.seconds, a.rounds)
    out = {"files": [n for n, _ in files], "real": summary(real), "simulated": summary(sim),
           "params": dataclasses.asdict(params)}
    print(json.dumps(out, indent=1))
    if not a.json:
        fields = ", ".join(f"{k}={v!r}" for k, v in dataclasses.asdict(params).items())
        print(f"LeapsNoise({fields})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
