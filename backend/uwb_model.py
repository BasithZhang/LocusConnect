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
from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Reading:
    tag: str
    x: float
    y: float
    t_measured: float
    t_arrive: float
    z: float | None = None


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


# ------------------------------------------------------------------ LEAPS-calibrated model (the live simulator's)

BURST_MIN_S = 0.25
UWB_RATES_HZ = (10, 20)   # the Live demo's "UWB update rate": 10 Hz (the LEAPS kit, as fitted) or 20 Hz
PHI_SLOT_S = 0.1          # phi (the slow error's lag-1 correlation) was fitted per 0.1 s
# What the recordings measured (backend/track_stats.py, pooled), and what the fitted model gives on a 0.8 m/s walk:
#                 rate Hz  gaps>0.3s/min  jitter median  jitter p95  outliers>0.5m  speed p95  lag-1  z sd
#   recordings     7.66      12.5           0.143 m       0.594 m      8.0 %       7.1 m/s   0.32  0.78 m
#   model          7.82      13.6           0.139 m       0.619 m      8.1 %       8.0 m/s   0.32  0.78 m
LEAPS_MEASURED = {"hz": 7.66, "gaps_per_min": 12.5, "jitter_median": 0.143, "jitter_p95": 0.594,
                  "outlier_share": 0.080, "speed_p95": 7.15, "lag1": 0.324, "z_sd": 0.775}


@dataclass(frozen=True)
class LeapsNoise:
    """Error of the LEAPS / Qorvo kit, fitted by scripts/fit_uwb_noise.py on three recordings of tag dc17
    (leaps_tag_stream*.csv, a 9 x 7 m classroom, anchors in the corners; not in the repo). Re-run the script on new
    recordings and paste its "LeapsNoise(...)" line here.

    Each reading is lost with p_drop; a dropout burst (no reading at all) starts with burst_per_s per
    second and lasts BURST_MIN_S plus an exponential, burst_mean_s on average (at most burst_max_s), so every burst is
    a gap of over 0.3 s between readings. The position error is a slow AR(1) part
    (sigma_slow, lag-1 correlation phi per 0.1 s: the solve wanders, it does not flicker) plus white sigma_white; with
    p_outlier (plus outlier_per_body for each body on a tag-anchor line) a reading jumps outlier_m off in a random
    direction, for one reading or (outlier_two of them) two. z has a Gaussian error z_sd.

    At another rate_hz (LeapsUwbModel.set_rate: 20 Hz) the per-reading statistics stay as fitted (p_drop, p_outlier,
    outlier_two, sigma_white: each reading is its own ranging solve) and the time-based ones keep their time scales
    (the slow error's correlation per second, bursts per second and their length, the delay)."""
    # fitted 2026-12-17 by scripts/fit_uwb_noise.py on leaps_tag_stream.csv and leaps_tag_stream (2).csv
    # ("(1)" is the start of "(2)" and was skipped)
    rate_hz: float = 10.0
    p_drop: float = 0.0272
    burst_per_s: float = 0.2725
    burst_mean_s: float = 0.8201
    burst_max_s: float = 3.0
    sigma_slow: float = 0.0576
    phi: float = 0.5
    sigma_white: float = 0.07
    p_outlier: float = 0.09
    outlier_per_body: float = 0.004     # not fitted (one tag, no crowd in the recordings)
    outlier_m: tuple[float, float] = (0.5, 0.9)
    outlier_two: float = 0.2
    z_sd: float = 0.775
    delay: tuple[float, float] = (0.02, 0.10)


@dataclass
class _TagNoise:
    t: float | None = None                    # when the slow error was last advanced
    ex: float = 0.0
    ey: float = 0.0
    burst_until: float = -math.inf
    out_left: int = 0
    out: tuple[float, float] = (0.0, 0.0)


class LeapsUwbModel:
    """The live simulator's UWB: LeapsNoise when noise is On; with `exact` (noise Off) every reading is the true
    point, every 1 / exact_rate_hz seconds (default: rate_hz), never dropped, never moved, never delayed."""

    def __init__(self, anchors=(), params: LeapsNoise | None = None, seed: int | None = None):
        self.anchors = [tuple(a) for a in anchors]
        self.params = params or LeapsNoise()
        self.exact = False
        self.exact_rate_hz: float | None = None   # noise Off: this rate (the live simulator: its own step rate)
        self.rng = random.Random(seed)
        self._last: dict[str, float] = {}
        self._state: dict[str, _TagNoise] = {}

    @property
    def period(self) -> float:
        if self.exact and self.exact_rate_hz:
            return 1.0 / self.exact_rate_hz
        return 1.0 / self.params.rate_hz

    def set_rate(self, hz: int) -> None:
        """The UWB update rate with noise On: 10 Hz (the LEAPS kit, as fitted) or 20 Hz."""
        if isinstance(hz, bool) or hz not in UWB_RATES_HZ:
            raise ValueError(f"UWB rate must be one of {UWB_RATES_HZ} Hz")
        self.params = replace(self.params, rate_hz=float(hz))

    def due(self, tag: str, t: float) -> bool:
        """Would measure() take a reading of that tag at t (the rate limit), before any loss?"""
        last = self._last.get(tag)
        return last is None or t - last >= self.period - 1e-6

    def measure(self, tag: str, x: float, y: float, t: float, bodies_between: int = 0,
                z: float | None = None) -> Reading | None:
        last = self._last.get(tag)
        if last is not None and t - last < self.period - 1e-6:
            return None
        self._last[tag] = t
        if self.exact:
            return Reading(tag, x, y, t, t, z)
        P, rng = self.params, self.rng
        st = self._state.setdefault(tag, _TagNoise())
        # the slow error wanders on even while readings are lost
        k = 1.0 if st.t is None else max(1.0, (t - st.t) / self.period)
        a = P.phi ** (k * self.period / PHI_SLOT_S)
        sd = P.sigma_slow * math.sqrt(max(0.0, 1.0 - a * a)) if st.t is not None else P.sigma_slow
        st.ex = (a * st.ex if st.t is not None else 0.0) + rng.gauss(0.0, sd)
        st.ey = (a * st.ey if st.t is not None else 0.0) + rng.gauss(0.0, sd)
        st.t = t
        if t < st.burst_until:
            return None
        if rng.random() < P.burst_per_s * self.period:
            short = BURST_MIN_S
            st.burst_until = t + min(P.burst_max_s, short + rng.expovariate(1.0 / max(0.01, P.burst_mean_s - short)))
            return None
        if rng.random() < P.p_drop:
            return None
        ox = oy = 0.0
        if st.out_left > 0:
            st.out_left -= 1
            ox, oy = st.out
        elif rng.random() < P.p_outlier + P.outlier_per_body * max(0, bodies_between):
            m, ang = rng.uniform(*P.outlier_m), rng.uniform(0.0, 2.0 * math.pi)
            st.out = (m * math.cos(ang), m * math.sin(ang))
            st.out_left = 1 if rng.random() < P.outlier_two else 0
            ox, oy = st.out
        rx = x + st.ex + rng.gauss(0.0, P.sigma_white) + ox
        ry = y + st.ey + rng.gauss(0.0, P.sigma_white) + oy
        rz = None if z is None else round(z + rng.gauss(0.0, P.z_sd), 3)
        lo, hi = P.delay
        return Reading(tag, round(rx, 3), round(ry, 3), t, t + rng.uniform(lo, hi), rz)

    def forget(self) -> None:
        self._last.clear()
        self._state.clear()
