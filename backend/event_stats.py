"""Incremental event statistics for the role apps: attendance, flows, walking speeds, groups, booths, people and
leaving. Pure Python (no numpy); `observe` runs once per hub frame (20 Hz; every duration uses the hub clock's dt, which is
simulated time under fast-forward: the hub raises `dt_max` to match) and stays cheap.

Positions come in as any object with `kind`, `x`, `y` (and optionally `age`, seconds since it arrived), so the
hub's `Fix` works and tests can pass SimpleNamespace objects.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Mapping, Protocol, Sequence

from backend.crowd_rules import BROWSE_ZONE_M, FOLLOW_M
from backend.demo_venue import RectIndex, booth_capacity, door_distance, door_width, nearest_booth, nearest_door
from backend.density import LABELS, Result
from backend.density_alerts import AlertEvent
from backend.density_geom import Buckets, Room
from backend.environment import HIGH_PPM, POOR_PPM, RoomAir
from backend.presence import PresenceEvent

LEAVE_DOOR_M = 1.0
LEAVE_QUIET_S = 5.0
SIGNAL_LOST_S = 60.0   # silent this long away from the door: the visit ends at the last reading ("signal lost")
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
LAYOUT_CELL = 0.5   # metres: the layout occupancy grid
LAYOUT_CELLS_MAX = 40000


def layout_cell(width: float, depth: float) -> float:
    """The occupancy grid's cell: LAYOUT_CELL in a room; 1 m on a big venue (a 180 m festival ground: 22 000 cells
    instead of 89 000, so the report's dwell map stays light)."""
    return LAYOUT_CELL if width * depth / LAYOUT_CELL ** 2 <= LAYOUT_CELLS_MAX else 1.0
BLOCK_M = 2.0       # booth strips this close can block each other's crowds
CLEAR_FLOW = 1.3    # people per metre of door per second
FRESH_S = 1.0       # the hub's FRESH_S: a tag counts as present while its last fix is at most this old
DT_MAX = 1.0        # longest time one frame may add to a duration (at x1; the hub scales `dt_max` with fast-forward)
STILL_R_M = 0.6     # staying within this of where one stopped counts as standing still (UWB noise included)
NEAR_STUCK_S = 8.0  # standing still in an aisle this long: near-stuck
STUCK_S = 20.0      # ... this long: stuck (an aisle chat counts too)
DOOR_NEAR_M = 2.0   # first seen / last seen this close to a door: came in / went out by it
DOOR_QUEUE_M = 1.5  # people (not at a booth) slower than QUEUE_SPEED_MPS this close to a door queue at it
DOOR_JAM_N = 4      # a door with this many queuing is jammed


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
    left_reason: str | None = None   # "door", "signal lost" or "left" (the simulator said so)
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
    still: tuple[float, float, float] | None = None   # (t, x, y) where the current still spell began
    still_last: float | None = None         # last time seen within STILL_R_M of it


def _rect_gap(a, b) -> float:
    dx = max(a.x0 - b.x1, b.x0 - a.x1, 0.0)
    dy = max(a.y0 - b.y1, b.y0 - a.y1, 0.0)
    return math.hypot(dx, dy)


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
        self._tag_passes: dict[str, set[str]] = {}         # tag -> booths of its open passes (keys of _passes)
        self._near = RectIndex([(b.id, b.area) for b in venue.booths], max(BROWSE_ZONE_M, PASS_EXIT_M))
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
        # Task 3: air, safety, layout, noise
        self.air = RoomAir.from_venue(venue, ach)
        self.air_curve: list[tuple[float, float, float]] = []
        self.above_1000_s = 0.0
        self.above_1400_s = 0.0
        self.air_events: list[dict] = []
        self.above2_s = 0.0
        self.above4_s = 0.0
        self.peak_density: dict | None = None     # {"density", "t", "at": [x, y], "booth_id"}
        self.alerts: list[dict] = []            # one per group of people
        self.zones: list[dict] | None = None    # one per crowded zone (backend/staff.py), set when the event ends
        self.method: str | None = None
        self.threshold: float | None = None
        self._density_last: float | None = None
        self.noise_on_s = 0.0
        self.room = Room.from_venue(venue)
        self.layout_cell = layout_cell(venue.width, venue.depth)
        self.rows = max(1, math.ceil(venue.depth / self.layout_cell - 1e-9))
        self.cols = max(1, math.ceil(venue.width / self.layout_cell - 1e-9))
        self.occ: list[list[float]] = [[0.0] * self.cols for _ in range(self.rows)]
        self.spd: list[list[float]] = [[0.0] * self.cols for _ in range(self.rows)]
        self.block_s: dict[tuple[str, str], float] = {}
        bs = venue.booths
        self._block_pairs = [(a.id, b.id) for i, a in enumerate(bs) for b in bs[i + 1:]
                             if _rect_gap(a.area, b.area) <= BLOCK_M]
        # Stop & analyse (backend/analysis.py)
        self.dt_max = DT_MAX
        self.intents: dict[str, str] = {}          # tag -> the simulated person's intention (truth input only)
        self.still_occ: list[list[float]] = [[0.0] * self.cols for _ in range(self.rows)]   # person-s standing
        self.busy: list[list[float]] = [[0.0] * self.cols for _ in range(self.rows)]       # s with anyone there
        self.still_spells: list[tuple[float, float, float]] = []   # (x, y, seconds) still >= NEAR_STUCK_S in an aisle
        # per door (venue.doors order): came in, went out, person-seconds queuing, longest queue, seconds jammed
        self.doors: list[dict] = [{"in": 0, "out": 0, "queue_ps": 0.0, "queue_max": 0, "jam_s": 0.0}
                                  for _ in getattr(venue, "doors", ())]

    # ---------------------------------------------------------------- input

    def _minute(self, t: float) -> int:
        return max(0, int((t - self.started) // 60))

    def _flow(self, t: float, i: int) -> None:
        self.flows.setdefault(self._minute(t), [0, 0])[i] += 1

    def observe(self, now: float, fixes: Mapping[str, XY], presence: Sequence[PresenceEvent],
                at_booth: Callable[[str], str | None], noise: bool) -> list[str]:
        if self.ended is not None:
            return []
        dt = 0.0 if self._last is None else min(self.dt_max, max(0.0, now - self._last))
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
        self.air_curve.append((now, round(self.air.co2_ppm, 1), round(self.air.temp_c, 2)))

    def _frame(self, now: float, dt: float, fixes, at, noise: bool) -> None:
        was = self.air.alert
        self.air.step(len(fixes), dt)
        if self.air.co2_ppm > HIGH_PPM:
            self.above_1000_s += dt
        if self.air.co2_ppm > POOR_PPM:
            self.above_1400_s += dt
        if self.air.alert != was:
            self.air_events.append({"kind": "air", "level": "poor" if self.air.alert else "ok", "t": now,
                                    "co2_ppm": round(self.air.co2_ppm)})
        if noise:
            self.noise_on_s += dt
        if dt <= 0:
            return
        c, rows, cols, occ, spd, tracks = self.layout_cell, self.rows, self.cols, self.occ, self.spd, self._tracks
        busy = set()
        for tag, f in fixes.items():
            iy, ix = int(f.y // c), int(f.x // c)
            if 0 <= iy < rows and 0 <= ix < cols:
                occ[iy][ix] += dt
                v = tracks[tag].speed
                spd[iy][ix] += v * dt
                if v < MOVING_MPS:
                    self.still_occ[iy][ix] += dt
                busy.add((iy, ix))
        for iy, ix in busy:
            self.busy[iy][ix] += dt
        if self.doors:
            self._door_queues(dt, fixes, at)
        now_n = self._now
        for a, b in self._block_pairs:
            if (now_n[a] and now_n[a] >= booth_capacity(self._booth[a])
                    and now_n[b] and now_n[b] >= booth_capacity(self._booth[b])):
                self.block_s[(a, b)] = self.block_s.get((a, b), 0.0) + dt

    def _door_queues(self, dt: float, fixes, at) -> None:
        """People queuing at each door: slow, within DOOR_QUEUE_M of it and not standing at a booth."""
        doors, tracks = self.venue.doors, self._tracks
        counts = [0] * len(doors)
        for tag, f in fixes.items():
            if at.get(tag) is not None or tracks[tag].speed >= QUEUE_SPEED_MPS:
                continue
            for i, d in enumerate(doors):
                if d.distance(f.x, f.y) <= DOOR_QUEUE_M:
                    counts[i] += 1
                    break
        for st, n in zip(self.doors, counts):
            st["queue_ps"] += n * dt
            if n > st["queue_max"]:
                st["queue_max"] = n
            if n >= DOOR_JAM_N:
                st["jam_s"] += dt

    def _door_count(self, x: float, y: float, key: str) -> None:
        if not self.doors:
            return
        i = nearest_door(self.venue, x, y, "entrance" if key == "in" else "exit")
        if self.venue.doors[i].distance(x, y) <= DOOR_NEAR_M:
            self.doors[i][key] += 1

    def set_ach(self, ach) -> None:
        self.air.set_ach(ach)

    def clear_s(self, people: int) -> float:
        return people / (door_width(self.venue) * CLEAR_FLOW)

    def on_density(self, now: float, result: Result | None, events: Sequence[AlertEvent], method: str,
                   threshold: float) -> None:
        if self.ended is not None:
            return
        dt = 0.0 if self._density_last is None else min(self.dt_max, max(0.0, now - self._density_last))
        self._density_last = now
        self.method, self.threshold = method, float(threshold)
        if result is not None:
            top = max((max(row) for row in result.grid if row), default=0.0)
            if top >= 2.0:
                self.above2_s += dt
            if top >= 4.0:
                self.above4_s += dt
            if result.hotspots:
                h = result.hotspots[0]
                if self.peak_density is None or h.density > self.peak_density["density"]:
                    self.peak_density = {"density": round(h.density, 2), "t": now, "at": [round(h.x, 2), round(h.y, 2)],
                                         "booth_id": nearest_booth(self.venue, h.x, h.y)}
        for e in events:
            if e.kind == "alert":
                self.alerts.append({"t": e.t, "people": e.people, "density": round(e.density, 2),
                                    "booth_id": nearest_booth(self.venue, e.x, e.y)})

    def _see(self, tag: str, f: XY, now: float) -> None:
        x, y = float(f.x), float(f.y)
        arrival = now - float(getattr(f, "age", 0.0) or 0.0)
        p = self.people.get(tag)
        if p is None:
            p = self.people[tag] = PersonStats(tag, f.kind, now, arrival, (x, y))
            self._tracks[tag] = _Track((now, x, y), (x, y))
            self._flow(now, 0)
            self._door_count(x, y, "in")
        elif p.left_at is not None:
            if arrival <= p.left_at:
                return   # a reading that was already in flight when the person left: not a return
            p.left_at, p.left_reason = None, None
            self._flow(now, 0)
            self._door_count(x, y, "in")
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
        self._still_update(tr, x, y, now)
        self._pass_update(tag, x, y)

    def _still_update(self, tr: _Track, x: float, y: float, now: float) -> None:
        if tr.still is not None and math.hypot(x - tr.still[1], y - tr.still[2]) <= STILL_R_M:
            tr.still_last = now
            return
        self._end_still(tr)
        tr.still, tr.still_last = (now, x, y), now

    def _end_still(self, tr: _Track) -> None:
        """Record a still spell of NEAR_STUCK_S or more that happened in an aisle (not in a booth's strip)."""
        if tr.still is None or tr.still_last is None:
            return
        t0, x, y = tr.still
        secs = tr.still_last - t0
        tr.still = tr.still_last = None
        if secs >= NEAR_STUCK_S - 1e-9 and self.room.free(x, y) and not any(b.area.contains(x, y) for b in
                                                                              self.venue.booths):
            self.still_spells.append((x, y, secs))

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
        near = self._near.near(x, y)              # every other booth is further than BROWSE_ZONE_M and PASS_EXIT_M
        mine = self._tag_passes.get(tag)
        if mine:
            for bid in [b for b in mine if b not in near]:
                self._end_pass((tag, bid))
        for bid in near:
            key = (tag, bid)
            d = self._booth[bid].area.distance_outside(x, y)
            if key in self._passes:
                if d > PASS_EXIT_M:
                    self._end_pass(key)
            elif d <= BROWSE_ZONE_M:
                self._open_pass(key, False)

    def _open_pass(self, key: tuple[str, str], stopped: bool) -> None:
        self._passes[key] = stopped
        self._tag_passes.setdefault(key[0], set()).add(key[1])

    def _end_pass(self, key: tuple[str, str]) -> None:
        stopped = self._passes.pop(key)
        mine = self._tag_passes.get(key[0])
        if mine is not None:
            mine.discard(key[1])
        if not stopped:
            self.booths[key[1]].passers += 1

    def _end_passes(self, tag: str) -> None:
        for bid in list(self._tag_passes.get(tag, ())):
            self._end_pass((tag, bid))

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
            self._open_pass(key, True)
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
        """Quiet by the door for 5 s: left by the door. Silent for a minute anywhere else (a tag handed back at the
        desk, a flat battery): signal lost, and the visit ends at the last reading, so it does not run on to End event."""
        left = []
        for tag, p in self.people.items():
            if p.left_at is not None or now - p.last_seen < LEAVE_QUIET_S - 1e-9:
                continue
            if door_distance(self.venue, *p.last_xy) <= LEAVE_DOOR_M:
                self._leave(p, p.last_seen + LEAVE_QUIET_S, "door")
                left.append(tag)
            elif now - p.last_seen >= SIGNAL_LOST_S - 1e-9:
                self._leave(p, p.last_seen, "signal lost")
                left.append(tag)
        return left

    def _leave(self, p: PersonStats, t: float, reason: str) -> None:
        p.left_at, p.left_reason = t, reason
        if reason in ("door", "left"):
            self._door_count(*p.last_xy, "out")
        for v in p.visits:
            if v[2] is None:
                v[2] = max(v[1], t)
        self._flow(t, 1)
        self._present.discard(p.tag)
        self._end_passes(p.tag)
        tr = self._tracks.get(p.tag)
        if tr is not None:
            self._end_still(tr)

    def mark_left(self, tag: str, now: float) -> bool:
        p = self.people.get(tag)
        if p is None or p.left_at is not None or self.ended is not None:
            return False
        self._leave(p, now, "left")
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
        el = GROUP_EVERY_S if self._group_last is None else min(self.dt_max * 2, now - self._group_last)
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
        for tr in self._tracks.values():
            self._end_still(tr)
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
                "avg_dwell_s": None if avg is None else round(avg, 1), "peak_t": bs.peak_t}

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
            "safety": self._safety(now),
            "env": self.air.as_dict() | {
                "curve": [[round(t, 1), c, tc] for t, c, tc in self.air_curve if t >= cut],
                "above_1000_s": round(self.above_1000_s, 1), "above_1400_s": round(self.above_1400_s, 1)},
        }

    def _safety(self, now: float) -> dict:
        pk = self.peak_density
        n = 0 if self.ended is not None else self.present(now)
        return {"method": self.method, "method_label": LABELS.get(self.method) if self.method else None,
                "threshold": self.threshold, "peak_density": pk["density"] if pk else None,
                "peak_booth_id": pk["booth_id"] if pk else None, "peak_t": pk["t"] if pk else None,
                "above2_s": round(self.above2_s, 1), "above4_s": round(self.above4_s, 1),
                "alerts_n": len(self.alerts), "clear_s": round(self.clear_s(n), 1)}

    def _flows_since(self, t: float) -> tuple[int, int]:
        """Entries and exits in the minute buckets that overlap the last 60 s (minute resolution)."""
        m0 = self._minute(t)
        i = o = 0
        for m, (a, b) in self.flows.items():
            if m >= m0:
                i += a
                o += b
        return i, o
