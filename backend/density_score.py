"""The shared reference and the scorer for the density comparison.

Reference: for each person, the people within REF_RADIUS_M (the person included, the bound inclusive) divided by
pi * 1^2 m2. A reference hotspot is a group of people at or above the threshold, linked within 1.0 m. Reference
episodes come from AlertTracker(on_s=2.0, off_s=0.0) over the reference hotspots. Pure Python.
"""
from __future__ import annotations

import math
import statistics
from typing import Sequence

from backend.crowd_metrics import percentile
from backend.density import Hotspot
from backend.density_alerts import Episode
from backend.density_geom import Buckets, Point, convex_hull

REF_RADIUS_M = 1.0


def reference_density(points: Sequence[Point]) -> list[float]:
    pts = [(float(x), float(y)) for x, y in points]
    b = Buckets(pts, REF_RADIUS_M)
    return [len(b.near(x, y, REF_RADIUS_M)) / (math.pi * REF_RADIUS_M ** 2) for x, y in pts]


def reference_hotspots(points: Sequence[Point], threshold: float) -> list[Hotspot]:
    pts = [(float(x), float(y)) for x, y in points]
    dens = reference_density(pts)
    hot = [i for i, d in enumerate(dens) if d >= threshold]
    sub = [pts[i] for i in hot]
    b = Buckets(sub, REF_RADIUS_M)
    seen = [False] * len(sub)
    out = []
    for s in range(len(sub)):
        if seen[s]:
            continue
        seen[s] = True
        stack, group = [s], []
        while stack:
            i = stack.pop()
            group.append(i)
            for j in b.near(sub[i][0], sub[i][1], REF_RADIUS_M):
                if not seen[j]:
                    seen[j] = True
                    stack.append(j)
        members = [sub[i] for i in group]
        n = len(members)
        out.append(Hotspot(sum(p[0] for p in members) / n, sum(p[1] for p in members) / n, n,
                           sum(dens[hot[i]] for i in group) / n, tuple(convex_hull(members))))
    return sorted(out, key=lambda h: (-h.density, h.y, h.x))


def match(alerts: list[Episode], refs: list[Episode], match_m: float = 1.5) -> dict[int, list[int]]:
    """Reference index -> indices of the alerts whose centroid came within match_m of it at a frame where both were
    active (alert samples count from the alert's start)."""
    alert_maps = []
    for a in alerts:
        start = a.start if a.start is not None else a.onset
        alert_maps.append({round(t, 3): (x, y) for t, x, y in a.samples if t >= start - 1e-9})
    out: dict[int, list[int]] = {}
    for ri, r in enumerate(refs):
        hits = []
        for ai, amap in enumerate(alert_maps):
            for t, x, y in r.samples:
                p = amap.get(round(t, 3))
                if p is not None and math.hypot(p[0] - x, p[1] - y) <= match_m + 1e-9:
                    hits.append(ai)
                    break
        if hits:
            out[ri] = hits
    return out


def _none_if_nan(v: float) -> float | None:
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else v


def score_run(alerts: list[Episode], refs: list[Episode], minutes: float, changes: int) -> dict[str, float | None]:
    m = match(alerts, refs)
    matched_alerts = {ai for hits in m.values() for ai in hits}
    precision = len(matched_alerts) / len(alerts) if alerts else None
    recall = len(m) / len(refs) if refs else None
    if not alerts and not refs:
        f1 = None
    elif not alerts or not refs:
        f1 = 0.0
    else:
        f1 = 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)
    delays = [max(0.0, min(alerts[ai].start for ai in hits) - refs[ri].onset) for ri, hits in m.items()]
    return {
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "false_alarms_per_min": (len(alerts) - len(matched_alerts)) / minutes,
        "delay_median_s": _none_if_nan(percentile(delays, 50)),
        "delay_p95_s": _none_if_nan(percentile(delays, 95)),
        "flicker_per_min": changes / minutes,
    }


def robustness(f1_on: float | None, f1_off: float | None) -> float | None:
    """F1 with UWB noise On over F1 with it Off; None when either is undefined or F1 Off is 0."""
    if f1_on is None or f1_off is None or f1_off == 0:
        return None
    return f1_on / f1_off


def mean_sd(values: list[float | None]) -> dict:
    vals = [float(v) for v in values if v is not None and not (isinstance(v, float) and math.isnan(v))]
    if not vals:
        return {"mean": None, "sd": None, "n": 0}
    return {"mean": statistics.fmean(vals), "sd": statistics.stdev(vals) if len(vals) > 1 else 0.0, "n": len(vals)}
