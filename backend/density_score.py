"""The shared reference and the scorer for the density comparison.

Reference: for each person, the people within REF_RADIUS_M (the person included, the bound inclusive) divided by
pi * 1^2 m2. A reference hotspot is a group of people at or above the threshold, linked within 1.0 m. Reference
episodes come from AlertTracker(on_s=2.0, off_s=0.0) over the reference hotspots.

Two scores: TimeScore (the primary one) weighs every frame of alert time and of reference-crowded time;
score_run counts per alert episode, where one frame within 1.5 m is enough for a match. Pure Python.
"""
from __future__ import annotations

import math
import statistics
from collections import deque
from typing import Sequence

from backend.crowd_metrics import percentile
from backend.density import Hotspot
from backend.density_alerts import AlertTracker, Episode
from backend.density_geom import Buckets, Point, convex_hull, distance_to_shape

REF_RADIUS_M = 1.0          # the offline comparison at 2 /m2
LIVE_REF_RADIUS_M = 1 / math.sqrt(math.pi)   # the Live demo at 5 /m2: a 1 m2 disc, so 5 people in 1 m2 (the midterm rule)


def reference_tracker() -> AlertTracker:
    """Reference episodes: a reference hotspot crowded for 2 s, ended the frame it is gone (no grace, no merging)."""
    return AlertTracker(on_s=2.0, off_s=0.0, gap_s=0.0, absorb=False)


def reference_density(points: Sequence[Point], radius: float = REF_RADIUS_M) -> list[float]:
    pts = [(float(x), float(y)) for x, y in points]
    b = Buckets(pts, radius)
    return [round(len(b.near(x, y, radius)) / (math.pi * radius ** 2), 9) for x, y in pts]


def reference_hotspots(points: Sequence[Point], threshold: float, radius: float = REF_RADIUS_M) -> list[Hotspot]:
    return [h for h, _ in reference_groups(points, threshold, radius)]


def reference_groups(points: Sequence[Point], threshold: float,
                     radius: float = REF_RADIUS_M) -> list[tuple[Hotspot, list[int]]]:
    """reference_hotspots with each hotspot's members (indices into points)."""
    pts = [(float(x), float(y)) for x, y in points]
    dens = reference_density(pts, radius)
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
        out.append((Hotspot(sum(p[0] for p in members) / n, sum(p[1] for p in members) / n, n,
                            sum(dens[hot[i]] for i in group) / n, tuple(convex_hull(members))),
                    sorted(hot[i] for i in group)))
    return sorted(out, key=lambda hm: (-hm[0].density, hm[0].y, hm[0].x))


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


def time_f1(precision: float | None, recall: float | None) -> float | None:
    """F1 from precision and recall; None when both are undefined, 0 when either is undefined or both are 0."""
    if precision is None and recall is None:
        return None
    if precision is None or recall is None or precision + recall == 0:
        return 0.0
    return 2 * precision * recall / (precision + recall)


class TimeScore:
    """Time-based precision and recall, accumulated one frame at a time.

    Each frame adds the centres of the alert outlines active in that frame and the reference hotspots active in that
    frame (their outlines: the hull of the crowded people). Precision = the share of alert-time (alert outlines x
    frames) whose centre is within match_m of some reference crowding in the same frame. Recall = the share of
    reference-crowded time (reference hotspots x frames) with an active alert within match_m. A long alert that sits away from the crowd
    loses precision for every frame it does so, unlike the per-alert score, where one touching frame is enough.
    """

    def __init__(self, match_m: float = 1.5):
        self.match_m = match_m
        self.alert_frames = self.alert_hits = self.ref_frames = self.ref_hits = 0

    def add(self, alerts: Sequence[Point], refs: Sequence) -> None:
        """`refs`: the reference hotspots active in this frame, each as its centre (x, y) or as its outline (the
        hull of its people): an alert counts as near when its centre is within match_m of the outline (inside: 0),
        so in a crowd that fills half the room an alert over any part of it is right, not only one at its centre."""
        lim = self.match_m + 1e-9
        hit = [[distance_to_shape(a[0], a[1], r) <= lim for r in refs] for a in alerts]
        self.alert_frames += len(alerts)
        self.alert_hits += sum(any(row) for row in hit)
        self.ref_frames += len(refs)
        self.ref_hits += sum(any(hit[i][j] for i in range(len(alerts))) for j in range(len(refs)))

    def scores(self) -> dict[str, float | int | None]:
        p = self.alert_hits / self.alert_frames if self.alert_frames else None
        r = self.ref_hits / self.ref_frames if self.ref_frames else None
        return {"time_precision": p, "time_recall": r, "time_f1": time_f1(p, r),
                "alert_frames": self.alert_frames, "reference_frames": self.ref_frames}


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


class Agreement:
    """Live agreement between a method's alerts and the reference, for the Live demo's accuracy view: time-F1 (as
    TimeScore) over the last window_s and since the start. One add() per density frame."""

    def __init__(self, window_s: float = 120.0, match_m: float = 1.5):
        self.window_s, self.match_m = window_s, match_m
        self.total = TimeScore(match_m)
        self.frames: deque = deque()          # (t, alert_frames, alert_hits, ref_frames, ref_hits)
        self.started: float | None = None

    def add(self, t: float, alerts: Sequence[Point], refs: Sequence[Point]) -> None:
        if self.started is None:
            self.started = t
        one = TimeScore(self.match_m)
        one.add(alerts, refs)
        self.total.add(alerts, refs)
        self.frames.append((t, one.alert_frames, one.alert_hits, one.ref_frames, one.ref_hits))
        while self.frames and t - self.frames[0][0] > self.window_s:
            self.frames.popleft()

    @staticmethod
    def _f1(af, ah, rf, rh):
        p = ah / af if af else None
        r = rh / rf if rf else None
        return time_f1(p, r)

    def scores(self, t: float) -> dict:
        w = [sum(f[i] for f in self.frames) for i in range(1, 5)]
        tot = self.total
        return {"window_s": self.window_s,
                "seconds": 0.0 if self.started is None else round(t - self.started, 1),
                "f1_window": _round(self._f1(*w)),
                "f1_total": _round(self._f1(tot.alert_frames, tot.alert_hits, tot.ref_frames, tot.ref_hits))}


def _round(v):
    return None if v is None else round(v, 3)
