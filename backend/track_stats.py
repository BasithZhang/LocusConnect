"""Statistics of one tag's position track, the same way for a real LEAPS recording and for the simulator's readings
(scripts/fit_uwb_noise.py fits the UWB noise model with them; tests compare noise On against them).

A track is [(t, x, y, z_or_None), ...] sorted by t. Jitter is the distance of each point from the centred 1 s moving
mean of the track (so walking is mostly removed); an outlier is a point whose jitter is over OUTLIER_M.
"""
from __future__ import annotations

import math
import statistics

WINDOW_S = 1.0
GAP_S = 0.3
OUTLIER_M = 0.5


def pct(values, q: float) -> float:
    v = sorted(values)
    if not v:
        return float("nan")
    k = (len(v) - 1) * q
    lo = int(math.floor(k))
    hi = min(len(v) - 1, lo + 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def residuals(track) -> list[tuple[float, float, float]]:
    """(t, rx, ry): each point minus the mean of the points within WINDOW_S / 2 of it (at least 3 points)."""
    out = []
    j0 = 0
    n = len(track)
    for i, p in enumerate(track):
        t = p[0]
        while track[j0][0] < t - WINDOW_S / 2:
            j0 += 1
        j1 = i
        while j1 + 1 < n and track[j1 + 1][0] <= t + WINDOW_S / 2:
            j1 += 1
        w = track[j0:j1 + 1]
        if len(w) < 3:
            continue
        mx = sum(q[1] for q in w) / len(w)
        my = sum(q[2] for q in w) / len(w)
        out.append((t, p[1] - mx, p[2] - my))
    return out


def lag1(res, period: float) -> float:
    """Lag-1 autocorrelation of the residuals over consecutive samples one `period` apart (both axes pooled)."""
    pairs = [(a, b) for a, b in zip(res, res[1:]) if abs(b[0] - a[0] - period) < 0.3 * period
             and math.hypot(a[1], a[2]) <= OUTLIER_M and math.hypot(b[1], b[2]) <= OUTLIER_M]
    if len(pairs) < 5:
        return float("nan")
    num = sum(a[1] * b[1] + a[2] * b[2] for a, b in pairs)
    den = sum(a[1] ** 2 + a[2] ** 2 for a, _ in pairs)
    return num / den if den > 0 else float("nan")


def stats(track, period: float = 0.1) -> dict:
    """Effective rate, gaps, jitter, outliers, speed spikes, residual correlation and z spread of one track."""
    track = sorted(track, key=lambda p: p[0])
    if len(track) < 5:
        return {"n": len(track)}
    dur = track[-1][0] - track[0][0]
    dts = [b[0] - a[0] for a, b in zip(track, track[1:])]
    speeds = [math.hypot(b[1] - a[1], b[2] - a[2]) / (b[0] - a[0])
              for a, b in zip(track, track[1:]) if b[0] - a[0] > 1e-6]
    res = residuals(track)
    jit = [math.hypot(rx, ry) for _, rx, ry in res]
    zs = [p[3] for p in track if len(p) > 3 and p[3] is not None]
    return {
        "n": len(track),
        "duration_s": dur,
        "hz": (len(track) - 1) / dur if dur > 0 else float("nan"),
        "period_s": statistics.median(dts),
        "gaps": sum(1 for d in dts if d > GAP_S),
        "gaps_per_min": 60.0 * sum(1 for d in dts if d > GAP_S) / dur if dur > 0 else float("nan"),
        "gap_lengths": [d for d in dts if d > GAP_S],
        "jitter_median": statistics.median(jit) if jit else float("nan"),
        "jitter_p95": pct(jit, 0.95),
        "outlier_share": sum(1 for j in jit if j > OUTLIER_M) / len(jit) if jit else float("nan"),
        "speed_p95": pct(speeds, 0.95),
        "speed_median": statistics.median(speeds) if speeds else float("nan"),
        "lag1": lag1(res, period),
        "z_sd": statistics.pstdev(zs) if len(zs) > 1 else float("nan"),
    }


def pooled(tracks, period: float = 0.1) -> dict:
    """stats() over several tracks: medians and p95s over all their points, rates and gaps over their total time."""
    tracks = [sorted(t, key=lambda p: p[0]) for t in tracks if len(t) >= 5]
    jit, speeds, zs, dts, gaps = [], [], [], [], []
    n = 0
    dur = 0.0
    lags = []
    for tr in tracks:
        n += len(tr) - 1
        dur += tr[-1][0] - tr[0][0]
        res = residuals(tr)
        jit += [math.hypot(rx, ry) for _, rx, ry in res]
        speeds += [math.hypot(b[1] - a[1], b[2] - a[2]) / (b[0] - a[0]) for a, b in zip(tr, tr[1:]) if b[0] - a[0] > 1e-6]
        zs += [p[3] for p in tr if len(p) > 3 and p[3] is not None]
        d = [b[0] - a[0] for a, b in zip(tr, tr[1:])]
        dts += d
        gaps += [x for x in d if x > GAP_S]
        lg = lag1(res, period)
        if not math.isnan(lg):
            lags.append(lg)
    if not tracks or dur <= 0:
        return {"n": 0}
    return {
        "n": n + len(tracks), "duration_s": dur, "hz": n / dur, "period_s": statistics.median(dts),
        "gaps": len(gaps), "gaps_per_min": 60.0 * len(gaps) / dur, "gap_lengths": gaps,
        "jitter_median": statistics.median(jit), "jitter_p95": pct(jit, 0.95),
        "outlier_share": sum(1 for j in jit if j > OUTLIER_M) / len(jit),
        "speed_p95": pct(speeds, 0.95), "speed_median": statistics.median(speeds),
        "lag1": statistics.mean(lags) if lags else float("nan"),
        "z_sd": statistics.pstdev(zs) if len(zs) > 1 else float("nan"),
    }
