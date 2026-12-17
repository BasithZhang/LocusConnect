"""Incremental event statistics for the role apps: attendance, flows, walking speeds, groups, booths, people and
leaving. Pure Python (no numpy); `observe` runs once per 4 Hz hub frame and stays cheap.

Positions come in as any object with `kind`, `x`, `y` (and optionally `age`, seconds since it arrived), so the
hub's `Fix` works and tests can pass SimpleNamespace objects.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Mapping, Protocol, Sequence

from backend.crowd_rules import BROWSE_ZONE_M, FOLLOW_M
from backend.demo_venue import booth_capacity, door_distance
from backend.density_geom import Buckets
from backend.presence import PresenceEvent

LEAVE_DOOR_M = 1.0
LEAVE_QUIET_S = 5.0
SPEED_WINDOW_S = 1.0
WALK_MIN_MPS = 0.2
MOVING_MPS = 0.3
PASS_EXIT_M = 2.0
QUEUE_M = 1.0
QUEUE_SPEED_MPS = 0.3
DISTANCE_STEP_M = 0.5
SAMPLE_S = 10.0
CURVE_KEEP_S = 1800.0
GROUP_EVERY_S = 1.0
GROUP_PAIR_S = 20.0
GROUP_HEADING_DEG = 45.0
GROUP_SEED_S = 3.0     # moving together this long first, then standing together also counts
DWELL_BINS = (0, 30, 60, 120, 240)
SPEED_BIN = 0.2
FRESH_S = 1.0       # the hub's FRESH_S: a tag counts as present while its last fix is at most this old
DT_MAX = 1.0        # longest time one frame may add to a duration


class XY(Protocol):
    kind: str
    x: float
    y: float


@dataclass
class PersonStats:
    tag: str
    kind: str
    first_seen: float
    last_seen: float
    last_xy: tuple[float, float]
    left_at: float | None = None
    distance_m: float = 0.0
    visits: list[list] = field(default_factory=list)   # [booth_id, start, end | None]

    def total_s(self, now: float) -> float:
        end = self.left_at if self.left_at is not None else now
        return max(0.0, end - self.first_seen)

    def time_at(self, now: float) -> dict[str, float]:
        end_now = self.left_at if self.left_at is not None else now
        out: dict[str, float] = {}
        for bid, start, end in self.visits:
            out[bid] = out.get(bid, 0.0) + max(0.0, (end if end is not None else end_now) - start)
        return out


def _bin_labels() -> list[str]:
    edges = list(DWELL_BINS)
    return [f"{a}–{b} s" for a, b in zip(edges, edges[1:])] + [f"{edges[-1]} s +"]


@dataclass
class BoothStats:
    visits: int = 0
    stoppers: int = 0
    passers: int = 0
    dwell: list[float] = field(default_factory=list)
    peak_now: int = 0
    peak_t: float | None = None
    now_samples: list[tuple[float, int]] = field(default_factory=list)

    def avg_dwell(self) -> float | None:
        return sum(self.dwell) / len(self.dwell) if self.dwell else None

    def conversion(self) -> float | None:
        n = self.stoppers + self.passers
        return self.stoppers / n if n else None

    def bins(self) -> list[tuple[str, int]]:
        counts = [0] * len(DWELL_BINS)
        for d in self.dwell:
            i = len(DWELL_BINS) - 1
            while i > 0 and d < DWELL_BINS[i]:
                i -= 1
            counts[i] += 1
        return list(zip(_bin_labels(), counts))


@dataclass
class _Track:
    """Per-tag working state that is not part of the person's own stats."""
    anchor: tuple[float, float, float]      # (t, x, y) of the speed window
    dist_pt: tuple[float, float]            # last point counted into distance walked
    speed: float = 0.0
    heading: float | None = None            # radians
    speed_t: float | None = None            # when speed was measured


def _angle_diff(a: float, b: float) -> float:
    d = abs(a - b) % (2 * math.pi)
    return min(d, 2 * math.pi - d)


class EventStats:
    def __init__(self, venue, started: float, ach: float = 3.0):
        self.venue = venue
        self.started = float(started)
        self.ended: float | None = None
        self.ended_by: str | None = None
        self.people: dict[str, PersonStats] = {}
        self.booths: dict[str, BoothStats] = {b.id: BoothStats() for b in venue.booths}
        self._booth = {b.id: b for b in venue.booths}
        self.curve: list[tuple[float, int]] = []
        self.flows: dict[int, list[int]] = {}
        self.speed_hist: dict[int, int] = {}
        self.pair_s: dict[tuple[str, str], float] = {}
        self.peak = 0
        self.peak_t: float | None = None
        self._tracks: dict[str, _Track] = {}
        self._passes: dict[tuple[str, str], bool] = {}   # (tag, booth) -> stopped (an arrive happened in the pass)
        self._now: dict[str, int] = {b.id: 0 for b in venue.booths}
        self._queue: dict[str, int] = {b.id: 0 for b in venue.booths}
        self._present: set[str] = set()
        self._last: float | None = None
        self._next_sample = self.started
        self._next_group = self.started
        self._group_last: float | None = None
        self._speed_sum = 0.0
        self._speed_n = 0
        self._pair_moving: dict[tuple[str, str], float] = {}
        self._orphans: dict[tuple[str, str], float] = {}   # visits of tags with no fix yet (presence-only input)

    # ---------------------------------------------------------------- input

    def _minute(self, t: float) -> int:
        return max(0, int((t - self.started) // 60))

    def _flow(self, t: float, i: int) -> None:
        self.flows.setdefault(self._minute(t), [0, 0])[i] += 1

    def observe(self, now: float, fixes: Mapping[str, XY], presence: Sequence[PresenceEvent],
                at_booth: Callable[[str], str | None], noise: bool) -> list[str]:
        if self.ended is not None:
            return []
        dt = 0.0 if self._last is None else min(DT_MAX, max(0.0, now - self._last))
        self._last = now
        for tag, f in fixes.items():
            self._see(tag, f, now)
        for e in presence:
            self._presence(e)
        left = self._door_leavers(now)
        at = {tag: at_booth(tag) for tag in fixes}
        self._booth_counts(now, fixes, at)
        n = len(fixes)
        if n > self.peak:
            self.peak, self.peak_t = n, now
        while now >= self._next_sample:
            self.curve.append((now, n))
            self._sample(now, n)
            self._next_sample += SAMPLE_S
        if now >= self._next_group:
            self._pairs(now, fixes)
            self._next_group = now + GROUP_EVERY_S
        self._frame(now, dt, fixes, at, noise)
        return left

    def _sample(self, now: float, n: int) -> None:
        """Hook for the 10 s samples (Task 3 adds air)."""

    def _frame(self, now: float, dt: float, fixes, at, noise: bool) -> None:
        """Hook for per-frame accumulators (Task 3 adds air, layout and noise)."""

    def _see(self, tag: str, f: XY, now: float) -> None:
        x, y = float(f.x), float(f.y)
        arrival = now - float(getattr(f, "age", 0.0) or 0.0)
        p = self.people.get(tag)
        if p is None:
            p = self.people[tag] = PersonStats(tag, f.kind, now, arrival, (x, y))
            self._tracks[tag] = _Track((now, x, y), (x, y))
            self._flow(now, 0)
        elif p.left_at is not None:
            if arrival <= p.left_at:
                return   # a reading that was already in flight when the person left: not a return
            p.left_at = None
            self._flow(now, 0)
            self._tracks[tag] = _Track((now, x, y), (x, y))
        p.last_seen = max(p.last_seen, arrival)
        p.last_xy = (x, y)
        p.kind = f.kind
        self._present.add(tag)
        tr = self._tracks[tag]
        d = math.hypot(x - tr.dist_pt[0], y - tr.dist_pt[1])
        if d >= DISTANCE_STEP_M:
            p.distance_m += d
            tr.dist_pt = (x, y)
        t0, x0, y0 = tr.anchor
        if now - t0 >= SPEED_WINDOW_S - 1e-9:
            el = now - t0
            v = math.hypot(x - x0, y - y0) / el
            tr.speed, tr.speed_t = v, now
            tr.heading = math.atan2(y - y0, x - x0) if v > 0 else None
            tr.anchor = (now, x, y)
            self._walk_sample(tag, v)
        self._pass_update(tag, x, y)

    def _walk_sample(self, tag: str, v: float) -> None:
        if v < WALK_MIN_MPS or self._at_booth_now(tag):
            return
        b = int(v / SPEED_BIN + 1e-9)
        self.speed_hist[b] = self.speed_hist.get(b, 0) + 1
        self._speed_sum += v
        self._speed_n += 1

    def _at_booth_now(self, tag: str) -> bool:
        return any(v[2] is None for v in self.people[tag].visits) if tag in self.people else False

    def _pass_update(self, tag: str, x: float, y: float) -> None:
        for bid, b in self._booth.items():
            key = (tag, bid)
            d = b.area.distance_outside(x, y)
            if key in self._passes:
                if d > PASS_EXIT_M:
                    self._end_pass(key)
            elif d <= BROWSE_ZONE_M:
                self._passes[key] = False

    def _end_pass(self, key: tuple[str, str]) -> None:
        stopped = self._passes.pop(key)
        if not stopped:
            self.booths[key[1]].passers += 1

    def _end_passes(self, tag: str) -> None:
        for key in [k for k in self._passes if k[0] == tag]:
            self._end_pass(key)

    def _presence(self, e: PresenceEvent) -> None:
        bs = self.booths.get(e.booth_id)
        if bs is None:
            return
        p = self.people.get(e.tag)
        if e.kind == "arrive":
            bs.visits += 1
            key = (e.tag, e.booth_id)
            if not self._passes.get(key, False):
                bs.stoppers += 1
            self._passes[key] = True
            if p is not None:
                p.visits.append([e.booth_id, e.t, None])
            else:
                self._orphans[(e.tag, e.booth_id)] = e.t
        else:
            start = None
            if p is not None:
                for v in reversed(p.visits):
                    if v[0] == e.booth_id:
                        start = v[1]
                        if v[2] is None:
                            v[2] = e.t
                        break
            if start is None:
                start = self._orphans.pop((e.tag, e.booth_id), None)
            if start is not None:
                bs.dwell.append(max(0.0, e.t - start))

    def _door_leavers(self, now: float) -> list[str]:
        left = []
        for tag, p in self.people.items():
            if p.left_at is not None or now - p.last_seen < LEAVE_QUIET_S - 1e-9:
                continue
            if door_distance(self.venue, *p.last_xy) <= LEAVE_DOOR_M:
                self._leave(p, p.last_seen + LEAVE_QUIET_S)
                left.append(tag)
        return left

    def _leave(self, p: PersonStats, t: float) -> None:
        p.left_at = t
        for v in p.visits:
            if v[2] is None:
                v[2] = max(v[1], t)
        self._flow(t, 1)
        self._present.discard(p.tag)
        self._end_passes(p.tag)

    def mark_left(self, tag: str, now: float) -> bool:
        p = self.people.get(tag)
        if p is None or p.left_at is not None or self.ended is not None:
            return False
        self._leave(p, now)
        return True

    def _booth_counts(self, now: float, fixes, at: dict[str, str | None]) -> None:
        now_n = {bid: 0 for bid in self._booth}
        for tag, bid in at.items():
            if bid in now_n:
                now_n[bid] += 1
        queue = {bid: 0 for bid in self._booth}
        full = [bid for bid, n in now_n.items() if n and n >= booth_capacity(self._booth[bid])]
        for bid in full:
            b = self._booth[bid]
            for tag, f in fixes.items():
                if at.get(tag) is not None:
                    continue
                d = b.area.distance_outside(f.x, f.y)
                if 0 < d <= QUEUE_M and self._tracks[tag].speed < QUEUE_SPEED_MPS:
                    queue[bid] += 1
        for bid, n in now_n.items():
            bs = self.booths[bid]
            if n > bs.peak_now:
                bs.peak_now, bs.peak_t = n, now
            if not bs.now_samples or now - bs.now_samples[-1][0] >= SAMPLE_S:
                bs.now_samples.append((now, n))
        self._now, self._queue = now_n, queue

    def _pairs(self, now: float, fixes) -> None:
        """Every GROUP_EVERY_S: pairs within FOLLOW_M that move together (both at MOVING_MPS or more, headings within
        GROUP_HEADING_DEG) add the elapsed time. A pair that has already moved together for GROUP_SEED_S also keeps
        adding while both stand still side by side (a group waiting at a booth); strangers standing at the same
        booth never moved together, so they add nothing."""
        el = GROUP_EVERY_S if self._group_last is None else min(DT_MAX * 2, now - self._group_last)
        self._group_last = now
        pts, info = [], []
        for tag, f in fixes.items():
            tr = self._tracks.get(tag)
            if tr is None or tr.speed_t is None or now - tr.speed_t > 2 * SPEED_WINDOW_S:
                continue
            pts.append((float(f.x), float(f.y)))
            info.append((tag, tr.speed >= MOVING_MPS and tr.heading is not None, tr.heading))
        if len(pts) < 2:
            return
        idx = Buckets(pts, FOLLOW_M)
        lim = math.radians(GROUP_HEADING_DEG)
        for i, (x, y) in enumerate(pts):
            a, mov_a, h = info[i]
            for j in idx.near(x, y, FOLLOW_M):
                if j <= i:
                    continue
                b, mov_b, hb = info[j]
                key = (a, b) if a < b else (b, a)
                if mov_a and mov_b:
                    if _angle_diff(h, hb) < lim:
                        self._pair_moving[key] = self._pair_moving.get(key, 0.0) + el
                        self.pair_s[key] = self.pair_s.get(key, 0.0) + el
                elif not mov_a and not mov_b and self._pair_moving.get(key, 0.0) >= GROUP_SEED_S - 1e-9:
                    self.pair_s[key] = self.pair_s.get(key, 0.0) + el

    def freeze(self, now: float, by: str = "end") -> None:
        if self.ended is not None:
            return
        for key in list(self._passes):
            self._end_pass(key)
        for p in self.people.values():
            for v in p.visits:
                if v[2] is None:
                    v[2] = max(v[1], now)
                    self.booths[v[0]].dwell.append(v[2] - v[1])
        self.ended, self.ended_by = now, by

    # ---------------------------------------------------------------- output

    def groups(self) -> list[list[str]]:
        parent: dict[str, str] = {}

        def find(a: str) -> str:
            while parent.setdefault(a, a) != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        for (a, b), sec in self.pair_s.items():
            if sec >= GROUP_PAIR_S - 1e-9:
                ra, rb = find(a), find(b)
                if ra != rb:
                    parent[max(ra, rb)] = min(ra, rb)
        out: dict[str, list[str]] = {}
        for a in parent:
            out.setdefault(find(a), []).append(a)
        return sorted(sorted(g) for g in out.values() if len(g) > 1)

    def present(self, now: float) -> int:
        return sum(1 for p in self.people.values() if p.left_at is None and now - p.last_seen <= FRESH_S + 1e-9)

    def so_far(self) -> int:
        return len(self.people)

    def _clock(self, now: float) -> float:
        return self.ended if self.ended is not None else now

    def avg_visit_s(self, now: float) -> float | None:
        now = self._clock(now)
        if not self.people:
            return None
        return sum(p.total_s(now) for p in self.people.values()) / len(self.people)

    def _booth_row(self, bid: str) -> dict:
        bs = self.booths[bid]
        conv, avg = bs.conversion(), bs.avg_dwell()
        frozen = self.ended is not None
        return {"id": bid, "now": 0 if frozen else self._now.get(bid, 0), "queue": 0 if frozen else self._queue.get(bid, 0),
                "visits": bs.visits, "stoppers": bs.stoppers, "passers": bs.passers,
                "conversion": None if conv is None else round(conv, 3),
                "avg_dwell_s": None if avg is None else round(avg, 1)}

    def booth_live(self, booth_id: str, now: float) -> dict:
        row = self._booth_row(booth_id)
        row["peak_t"] = self.booths[booth_id].peak_t
        return row

    def live(self, now: float) -> dict:
        clock = self._clock(now)
        avg = self.avg_visit_s(now)
        cut = clock - CURVE_KEEP_S
        flows_in, flows_out = self._flows_since(clock - 60.0)
        return {
            "attendance": {"now": 0 if self.ended is not None else self.present(now), "so_far": self.so_far(),
                           "peak": self.peak, "peak_t": self.peak_t,
                           "avg_visit_s": None if avg is None else round(avg, 1)},
            "flows": {"in_last_min": flows_in, "out_last_min": flows_out,
                      "per_min": [[m, i, o] for m, (i, o) in sorted(self.flows.items())]},
            "booths": [self._booth_row(b.id) for b in self.venue.booths],
            "curve": [[round(t, 1), n] for t, n in self.curve if t >= cut],
        }

    def _flows_since(self, t: float) -> tuple[int, int]:
        """Entries and exits in the minute buckets that overlap the last 60 s (minute resolution)."""
        m0 = self._minute(t)
        i = o = 0
        for m, (a, b) in self.flows.items():
            if m >= m0:
                i += a
                o += b
        return i, o
