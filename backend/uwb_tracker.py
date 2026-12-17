"""The fog node's display tracker: what a UWB tracking pipeline does with noisy fixes before they are drawn.

Per tag, on every fix (in measurement-time order):
  1. speed gate: a fix that would need more than GATE_MPS from the track (plus GATE_M of noise) is an outlier;
  2. Hampel test on the innovation (the fix minus the track's prediction): more than HAMPEL_K scaled MADs above the
     median of the recent innovations (at least HAMPEL_FLOOR_M) is an outlier;
  3. a constant-velocity Kalman filter (per axis, white-acceleration process noise Q_ACC, measurement noise R_M)
     takes the fixes that pass.
RESET_N rejected fixes in a row that agree with each other (within RESET_M) mean the person really is there (a long
dropout, a re-entry): the track restarts on them. A drag (place) restarts it on the dragged point.

estimate(tag, now) predicts the track to `now`: plain constant velocity for PREDICT_S, then the velocity fades
(time constant FADE_S), and after BRIDGE_S without a fix the dot stands still: a dropout is bridged by prediction
for at most BRIDGE_S, never flung across the room. The estimate is kept inside the room and out of the tables.

With UWB noise On the crowd density and its alerts use this estimate (backend/attendee.py, _density_points): a stray
reading neither makes nor breaks a crowd. Presence, stats, recordings and the recorded trails use the fixes as
received.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

GATE_MPS = 2.5           # nobody in the room moves faster than this
GATE_M = 0.3             # plus this much position noise between two fixes
HAMPEL_N = 9             # innovations kept for the Hampel test
HAMPEL_K = 3.0
HAMPEL_FLOOR_M = 0.5
HUBER_M = 0.25           # a fix that passes but is more than this off the prediction counts with less weight
RESET_N = 3              # this many rejected fixes in a row ...
RESET_M = 0.25            # ... all within this of their mean: re-initialise there
Q_MOVE = 0.5             # white-acceleration spectral density (m^2/s^3) while the person walks ...
Q_STILL = 0.005          # ... and while they stand: a standing dot stays put instead of wandering with the noise
STILL_MPS, MOVE_MPS = 0.3, 0.7   # the walking speed of the last WINDOW_S of fixes (a straight-line fit) sets the
WINDOW_S = 2.0                     # process noise between those two (below: Q_STILL, above: Q_MOVE)
R_M = 0.12               # fix noise (m, 1 sigma): LEAPS slow + white error
V_MAX = 2.5              # the velocity estimate is clipped to this
PREDICT_S = 0.2          # pure constant-velocity prediction this long after the last fix ...
FADE_S = 0.25            # ... then the velocity fades with this time constant ...
BRIDGE_S = 0.6           # ... and after this long without a fix the estimate stands still
EDGE_M = 0.15            # the estimate keeps this far inside the walls and off the tables
PATH_EVERY_S = 0.5       # display trail: one point every half second (like the hub's trails) ...
PATH_KEEP = 3600         # ... at most this many per tag (30 min)


@dataclass
class _Axis:
    p: float
    v: float = 0.0
    pp: float = R_M * R_M     # covariance [[pp, pv], [pv, vv]]
    pv: float = 0.0
    vv: float = 1.0

    def predict(self, dt: float, q: float) -> None:
        self.p += self.v * dt
        pp = self.pp + 2 * dt * self.pv + dt * dt * self.vv + q * dt ** 3 / 3
        pv = self.pv + dt * self.vv + q * dt * dt / 2
        self.pp, self.pv, self.vv = pp, pv, self.vv + q * dt

    def update(self, z: float, r2: float) -> None:
        s = self.pp + r2
        kp, kv = self.pp / s, self.pv / s
        r = z - self.p
        self.p += kp * r
        self.v += kv * r
        self.pp, self.pv, self.vv = (1 - kp) * self.pp, (1 - kp) * self.pv, self.vv - kv * self.pv


@dataclass
class _Track:
    t: float
    ax: _Axis
    ay: _Axis
    innov: deque = field(default_factory=lambda: deque(maxlen=HAMPEL_N))
    rejected: list = field(default_factory=list)
    path: deque = field(default_factory=lambda: deque(maxlen=PATH_KEEP))
    recent: deque = field(default_factory=lambda: deque(maxlen=40))   # accepted fixes (t, x, y)
    fixes: int = 1
    outliers: int = 0


def _start(x: float, y: float, t: float) -> _Track:
    return _Track(t, _Axis(x), _Axis(y))


def _process_noise(recent, now: float) -> float:
    """Q_STILL .. Q_MOVE from the speed of a least-squares line through the fixes of the last WINDOW_S."""
    pts = [p for p in recent if now - p[0] <= WINDOW_S]
    if len(pts) < 4:
        return Q_MOVE
    n = len(pts)
    mt = sum(p[0] for p in pts) / n
    stt = sum((p[0] - mt) ** 2 for p in pts)
    if stt <= 1e-9:
        return Q_MOVE
    mx, my = sum(p[1] for p in pts) / n, sum(p[2] for p in pts) / n
    vx = sum((p[0] - mt) * (p[1] - mx) for p in pts) / stt
    vy = sum((p[0] - mt) * (p[2] - my) for p in pts) / stt
    w = min(1.0, max(0.0, (math.hypot(vx, vy) - STILL_MPS) / (MOVE_MPS - STILL_MPS)))
    return Q_STILL + (Q_MOVE - Q_STILL) * w


class DisplayTracker:
    def __init__(self, width: float, depth: float, obstacles=()):
        self.width, self.depth = width, depth
        self.boxes = [(o.x0 - EDGE_M, o.y0 - EDGE_M, o.x1 + EDGE_M, o.y1 + EDGE_M) for o in obstacles]
        self.tracks: dict[str, _Track] = {}

    def clear(self) -> None:
        self.tracks.clear()

    def forget(self, tag: str) -> None:
        self.tracks.pop(tag, None)

    def reset(self, tag: str, x: float, y: float, t: float) -> None:
        """Restart the track exactly there (a drag): no filtering lag behind the presenter's hand."""
        old = self.tracks.get(tag)
        self.tracks[tag] = tr = _start(x, y, t)
        if old is not None:
            tr.path = old.path

    def add(self, tag: str, x: float, y: float, t: float) -> bool:
        """One fix measured at time t. Returns False when it was rejected as an outlier (or is older than the track)."""
        tr = self.tracks.get(tag)
        if tr is None:
            self.tracks[tag] = _start(x, y, t)
            return True
        dt = t - tr.t
        if dt < 0:
            return False                       # a delayed, older fix: the track has moved on
        px, py = tr.ax.p + tr.ax.v * dt, tr.ay.p + tr.ay.v * dt
        d = math.hypot(x - px, y - py)
        ok = math.hypot(x - tr.ax.p, y - tr.ay.p) <= GATE_M + GATE_MPS * dt
        if ok and len(tr.innov) >= 4:
            s = sorted(tr.innov)
            med = s[len(s) // 2]
            mad = sorted(abs(v - med) for v in s)[len(s) // 2]
            ok = d <= max(HAMPEL_FLOOR_M, med + HAMPEL_K * 1.4826 * mad)
        if not ok:
            tr.outliers += 1
            tr.rejected = tr.rejected[-(RESET_N - 1):] + [(x, y, t)]
            rj = tr.rejected[-RESET_N:]
            if len(rj) == RESET_N:
                mx, my = sum(p[0] for p in rj) / RESET_N, sum(p[1] for p in rj) / RESET_N
                if all(math.hypot(p[0] - mx, p[1] - my) <= RESET_M for p in rj):
                    path = tr.path
                    self.tracks[tag] = tr = _start(mx, my, t)
                    tr.path = path
            return False
        tr.rejected.clear()
        tr.innov.append(d)
        tr.recent.append((t, x, y))
        q = _process_noise(tr.recent, t)
        tr.ax.predict(dt, q)
        tr.ay.predict(dt, q)
        r2 = R_M * R_M * max(1.0, (d / HUBER_M) ** 2)   # robust: a doubtful fix moves the track less
        tr.ax.update(x, r2)
        tr.ay.update(y, r2)
        sp = math.hypot(tr.ax.v, tr.ay.v)
        if sp > V_MAX:
            tr.ax.v *= V_MAX / sp
            tr.ay.v *= V_MAX / sp
        tr.t = t
        tr.fixes += 1
        return True

    def estimate(self, tag: str, now: float) -> tuple[float, float, float, float] | None:
        """(x, y, vx, vy) of the track at `now`; None for an unknown tag."""
        tr = self.tracks.get(tag)
        if tr is None:
            return None
        h = max(0.0, now - tr.t)
        vx, vy = tr.ax.v, tr.ay.v
        if h <= PREDICT_S:
            dx, f = h, 1.0
        else:
            hb = min(h, BRIDGE_S) - PREDICT_S
            dx = PREDICT_S + FADE_S * (1.0 - math.exp(-hb / FADE_S))
            f = 0.0 if h >= BRIDGE_S else math.exp(-hb / FADE_S)
        x, y = self.clamp(tr.ax.p + vx * dx, tr.ay.p + vy * dx)
        return x, y, vx * f, vy * f

    def record(self, tag: str, now: float) -> None:
        """Add the estimate at `now` to the tag's display trail (one point per PATH_EVERY_S)."""
        tr = self.tracks.get(tag)
        if tr is None or (tr.path and now - tr.path[-1][2] < PATH_EVERY_S - 1e-6):
            return
        e = self.estimate(tag, now)
        tr.path.append((e[0], e[1], now))

    def path(self, tag: str) -> list[tuple[float, float, float]]:
        """The tag's display trail: [(x, y, t)], oldest first."""
        tr = self.tracks.get(tag)
        return list(tr.path) if tr is not None else []

    def clear_paths(self) -> None:
        for tr in self.tracks.values():
            tr.path.clear()

    def clamp(self, x: float, y: float) -> tuple[float, float]:
        """Inside the room (EDGE_M off the walls) and out of every table (pushed to the nearest edge + EDGE_M)."""
        x = min(max(x, EDGE_M), self.width - EDGE_M)
        y = min(max(y, EDGE_M), self.depth - EDGE_M)
        for x0, y0, x1, y1 in self.boxes:
            if x0 < x < x1 and y0 < y < y1:
                d = [(x - x0, (x0, y)), (x1 - x, (x1, y)), (y - y0, (x, y0)), (y1 - y, (x, y1))]
                x, y = min(d)[1]
        return x, y
