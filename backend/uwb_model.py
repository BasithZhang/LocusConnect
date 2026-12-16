"""UWB-like position error for the live simulator: Gaussian noise, body-blocked (NLOS) links, dropouts, delay.

Pure Python (`random`, `math`) so it is testable without numpy. Loosely after venue-sim's `uwb_stream`:
per-axis Gaussian noise σ; each body standing between the tag and an anchor adds a chance that the solve uses a
blocked link, which adds a larger error (σ_nlos, biased away from the true point); a reading is dropped with
probability `dropout`; it arrives `delay` seconds after it was measured. With `exact` on, none of that applies: the
reading is the true point, never dropped, and arrives at once (the 5 Hz per-tag rate limit still holds).
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass


@dataclass(frozen=True)
class Reading:
    tag: str
    x: float
    y: float
    t_measured: float
    t_arrive: float


class UwbModel:
    def __init__(self, anchors, sigma: float = 0.15, nlos_prob_per_body: float = 0.08, nlos_sigma: float = 0.6,
                 dropout: float = 0.03, delay: tuple[float, float] = (0.05, 0.30), rate_hz: float = 5,
                 seed: int | None = None):
        self.anchors = [tuple(a) for a in anchors]
        self.sigma = sigma
        self.nlos_prob_per_body = nlos_prob_per_body
        self.nlos_sigma = nlos_sigma
        self.dropout = dropout
        self.delay = delay
        self.period = 1.0 / rate_hz
        self.exact = False
        self.rng = random.Random(seed)
        self._last: dict[str, float] = {}

    def nlos_probability(self, bodies_between: int) -> float:
        """Chance that at least one blocked link spoils the fix."""
        return 1.0 - (1.0 - self.nlos_prob_per_body) ** max(0, bodies_between)

    def measure(self, tag: str, x: float, y: float, t: float, bodies_between: int) -> Reading | None:
        """One reading of the tag at time t, or None (faster than rate_hz for this tag, or dropped)."""
        last = self._last.get(tag)
        if last is not None and t - last < self.period - 1e-6:
            return None
        self._last[tag] = t
        if self.exact:
            return Reading(tag, x, y, t, t)
        rng = self.rng
        if rng.random() < self.dropout:
            return None
        ex, ey = rng.gauss(0.0, self.sigma), rng.gauss(0.0, self.sigma)
        if rng.random() < self.nlos_probability(bodies_between):
            # a blocked link reads long: the solve is pushed off by a larger, mostly radial error
            angle = rng.uniform(0.0, 2.0 * math.pi)
            mag = abs(rng.gauss(0.0, self.nlos_sigma))
            ex += mag * math.cos(angle)
            ey += mag * math.sin(angle)
        lo, hi = self.delay
        return Reading(tag, round(x + ex, 3), round(y + ey, 3), t, t + rng.uniform(lo, hi))

    def forget(self) -> None:
        """Drop the per-tag rate memory (after a reset)."""
        self._last.clear()
