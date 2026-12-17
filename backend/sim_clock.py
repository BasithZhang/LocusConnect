"""The Simulation's clock: fast-forward (x1 / x2 / x5 / x10) on simulated time.

At x1 the clock runs with the wall clock (plus whatever fast-forward gained earlier), as before. Faster, the live
simulator (scripts/live_sim.py) steps faster than real time and stamps every message with its own clock; this clock
then advances by exactly the simulated time the simulator has sent, and never more than the requested factor allows.
So a slow computer that reaches only x6 of a requested x10 runs every visit, dwell, alert, air value and stat at x6,
consistently, and `achieved()` says so. Without a simulator sending its clock it falls back to the wall's pace.
"""
from __future__ import annotations

import time
from collections import deque

SPEEDS = (1, 2, 5, 10)
STALE_S = 1.0          # wall seconds without a simulator clock -> back to the wall's pace
MAX_STEP_S = 5.0       # a simulator clock jump larger than this (a restart, a resync) is not credited
WINDOW_S = 3.0         # wall seconds of simulator clocks the achieved factor is measured over
MIN_SPAN_S = 0.5       # ... once it spans at least this long


class SimClock:
    def __init__(self, wall=time.time):
        self.wall = wall
        self.speed = 1
        w = wall()
        self._v = w              # the simulated time handed out last
        self._w = w              # wall time of that
        self._budget = 0.0       # simulated seconds the simulator has sent that the clock has not yet used
        self._last_sim: float | None = None
        self._last_obs: float | None = None   # wall time of the last simulator clock
        self._obs: deque = deque()            # (wall, credited simulated seconds so far)
        self._credit = 0.0

    def set_speed(self, n) -> None:
        if isinstance(n, bool) or not isinstance(n, int) or n not in SPEEDS:
            raise ValueError(f"speed must be one of {', '.join(f'x{s}' for s in SPEEDS)}")
        if n != self.speed:
            self._obs.clear()
        self.speed = n

    def _driven(self, w: float) -> bool:
        return self.speed > 1 and self._last_obs is not None and w - self._last_obs <= STALE_S

    def now(self) -> float:
        w = self.wall()
        dw = max(0.0, w - self._w)
        self._w = w
        if self._driven(w):
            adv = min(dw * self.speed, self._budget)
            self._budget -= adv
        else:
            adv, self._budget = dw, 0.0
        self._v += adv
        return self._v

    def observe(self, sim_t: float) -> None:
        """The simulator's clock on a message it sent."""
        w = self.wall()
        last, self._last_sim = self._last_sim, float(sim_t)
        self._last_obs = w
        if last is None:
            return
        d = sim_t - last
        if 0.0 < d <= MAX_STEP_S:
            self._budget += d
            self._credit += d
            self._obs.append((w, self._credit))
        while self._obs and w - self._obs[0][0] > WINDOW_S:
            self._obs.popleft()

    def achieved(self) -> float | None:
        """Simulated seconds per wall second over the last few seconds; None while unknown (no simulator clock)."""
        w = self.wall()
        if self._last_obs is None or w - self._last_obs > STALE_S or len(self._obs) < 2:
            return None
        (w0, c0), (w1, c1) = self._obs[0], self._obs[-1]
        if w1 - w0 < MIN_SPAN_S:
            return None
        return (c1 - c0) / (w1 - w0)

    def rate(self) -> float:
        """How fast the clock runs now (simulated seconds per wall second)."""
        if not self._driven(self.wall()):
            return 1.0
        a = self.achieved()
        return float(self.speed) if a is None else min(float(self.speed), a)

    def status(self) -> dict:
        a = self.achieved()      # bursty steps can read a little above the request; the clock never runs faster
        return {"requested": self.speed, "achieved": None if a is None else round(min(a, float(self.speed)), 1)}
