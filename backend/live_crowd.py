"""Live JuPedSim crowd for the attendee demo's simulator (scripts/live_sim.py).

People come in at the door, visit 2-5 booths (popularity x a random interest), stand (lognormal dwell, median 45 s) inside each booth's
presence strip, sometimes browse in between, and leave by the door; arrivals keep the count near `people`.

JuPedSim (model chosen by `model=`, see crowd_models.py) does the walking on the room minus tables/desk. Each agent sits in one
direct-steering journey; this class routes on the walkable area (kept 0.3 m off walls and tables) and sets the
agent's target to the next waypoint. Never imported by the fog node (backend/app.py): JuPedSim is optional.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

import jupedsim as jps
import shapely
from shapely.geometry import MultiPolygon, Point, box
from shapely.ops import nearest_points

from backend import crowd_rules as cr
from backend.crowd_metrics import AgentInfo
from backend.crowd_models import MODELS, agent_parameters
from backend.demo_venue import Booth, DemoVenue, booth_capacity

SIM_DT = 0.05            # JuPedSim step
CLEARANCE = 0.3          # standing / routing points keep this far from walls and tables (agent radius 0.2)
MIN_GAP = 0.5            # standing goals in a booth strip keep this far apart
GAP_MARGIN = 0.05        # spawn / place / re-add keep r_a + r_b + this between agent centres
REACHED = 0.3            # goal reached within this distance
WAYPOINT_REACHED = 0.4
STUCK_S = 6.0            # no progress this long -> pick another point
BOOTHS_PER_PERSON = (2, 5)
ENTRY_DEPTHS = (CLEARANCE + 0.05, 0.8, 1.2, 1.6)  # arrival spots, metres inside the door wall
ENTRY_MARGIN_Y = 0.1      # the doorway zone reaches this far past the deepest arrival spot ...
ENTRY_MARGIN_X = 0.3      # ... and this far beside the door
BROWSE_PROB = 0.25       # chance of a short wander between two booths
PEOPLE_MIN, PEOPLE_MAX = 1, 60
DEFAULT_MODEL = "cfsm"
SHUFFLE_DONE = 0.05      # a shuffle is finished within this of its target
SPEED_EPS = 1e-4         # write desired_speed only when it changed by more than this
STANDING = ("stay", "wait", "stop", "gather")
BRAKING = ("walk", "follow", "leave")


@dataclass
class _Person:
    tag: str
    aid: int | None
    walk: float                      # personal walking speed
    radius: float
    patience: float
    plan: list[str]
    offset: tuple[float, float] = (0.0, 0.0)
    cmd: float = 0.0                 # speed currently sent to jupedsim
    group: str | None = None
    rolled: set[str] = field(default_factory=set)
    phase: str = "walk"              # walk | stay | wait | stop | leave
    booth: str | None = None         # booth being walked to / stood at
    goal: tuple[float, float] = (0.0, 0.0)
    path: list[tuple[float, float]] = field(default_factory=list)
    stay_start: float = 0.0
    stay_until: float = 0.0
    best: float = math.inf           # closest distance to the goal so far
    progress_t: float = 0.0          # when `best` last improved
    anchor: tuple[float, float] | None = None      # where a standing person shuffles around
    shuffle_to: tuple[float, float] | None = None  # current shuffle target (None: standing still)
    next_shuffle: float = 0.0
    wait_until: float = 0.0          # patience runs out (phase wait)
    stop_until: float = 0.0          # unplanned stop ends (phase stop)


class LiveCrowd:
    def __init__(self, venue: DemoVenue, people: int = 25, seed: int | None = None, dt: float = SIM_DT,
                 tag_prefix: str = "S", model: str = DEFAULT_MODEL):
        if model not in MODELS:
            raise ValueError(f"unknown model {model!r}; one of cfsm, avm, sfm, cfsm_v3")
        self.model_name = model
        self._spec = MODELS[model]
        self.tag_prefix = tag_prefix  # one per simulator run, so a restarted run never reuses an earlier tag id
        self.venue = venue
        self.target = _clamp_people(people)
        self.rng = random.Random(seed)
        self.dt = dt
        self.time = 0.0
        self._acc = 0.0
        self._booths: dict[str, Booth] = {b.id: b for b in venue.booths}
        room = box(0.0, 0.0, venue.width, venue.depth)
        walk = room.difference(shapely.union_all([box(o.x0, o.y0, o.x1, o.y1) for o in venue.obstacles]))
        self.walkable = _largest(walk)
        self.safe = _largest(walk.buffer(-CLEARANCE))
        self.routing = jps.RoutingEngine(self.safe)
        self.sim = jps.Simulation(model=self._spec.make(self.rng), geometry=self.walkable, dt=dt)
        self._stage = self.sim.add_direct_steering_stage()
        self._journey = self.sim.add_journey(jps.JourneyDescription([self._stage]))
        self._start_fresh()

    # ------------------------------------------------------------ public API

    def step(self, dt: float) -> list[tuple[str, float, float]]:
        """Advance by dt seconds (in SIM_DT steps); exact positions of the people in the room."""
        self._acc += dt
        while self._acc >= self.dt - 1e-9:
            self._acc -= self.dt
            self._tick()
        return self.positions()

    def positions(self) -> list[tuple[str, float, float]]:
        out = []
        for p in self.people.values():
            if p.aid is None:
                continue
            x, y = self.sim.agent(p.aid).position
            out.append((p.tag, round(x, 3), round(y, 3)))
        return out

    def agents(self) -> list[AgentInfo]:
        """Per-person state, in the same order as positions()."""
        out = []
        for p in self.people.values():
            if p.aid is None:
                continue
            x, y = self.sim.agent(p.aid).position
            out.append(AgentInfo(tag=p.tag, x=round(x, 3), y=round(y, 3), radius=p.radius, phase=p.phase,
                                 group=p.group, booth=p.booth, goal_dist=math.dist((x, y), p.goal),
                                 walk_speed=p.walk, cmd_speed=p.cmd))
        return out

    def place(self, tag: str, x: float, y: float) -> None:
        """Move that person to (x, y) (snapped to the nearest walkable point); they carry on from there."""
        p = self.people.get(tag)
        if p is None:
            return
        if p.aid is not None:
            self.sim.mark_agent_for_removal(p.aid)
            p.aid = None
        self._pending[tag] = self._snap(x, y)  # re-added at the nearest free spot as soon as there is one

    def set_people(self, n: int) -> None:
        n = _clamp_people(n)
        if n > self.target:  # a higher target is a new arrival wave
            self._wave_end = self.time + cr.WAVE_S
        self.target = n

    def reset(self) -> None:
        """Everyone out, tag counter restarts, arrivals begin again."""
        for p in self.people.values():
            if p.aid is not None:
                self.sim.mark_agent_for_removal(p.aid)
        self._start_fresh(at=self.time)

    def pop_finished(self) -> list[tuple[str, str, float]]:
        """Booth stays that ended since the last call: (tag, booth_id, seconds stood)."""
        out, self._finished = self._finished, []
        return out

    # ------------------------------------------------------------ internals

    def _start_fresh(self, at: float = 0.0) -> None:
        self.people: dict[str, _Person] = {}
        self._pending: dict[str, tuple[float, float]] = {}
        self._finished: list[tuple[str, str, float]] = []
        self.stops: list[tuple[str, str, float]] = []    # (tag, booth_id, seconds): unplanned stops started
        self.skipped: list[tuple[str, str, float]] = []  # (tag, booth_id, seconds waited): patience ran out
        self._counter = 0
        self._next_arrival = at
        self._wave_end = at + cr.WAVE_S

    def _tick(self) -> None:
        self.sim.iterate()
        self.time += self.dt
        for tag, spot in list(self._pending.items()):
            p = self.people.get(tag)
            if p is None or self._readd(p, spot):
                del self._pending[tag]  # otherwise the person stays pending and is retried next step
        for p in list(self.people.values()):
            if p.aid is not None:
                self._update(p)
        for p in self.people.values():
            if p.aid is not None:
                self._control_speed(p)
        self._balance()

    def _near_planned_booth(self, p: _Person, pos) -> bool:
        ids = ([p.booth] if p.booth else []) + p.plan
        return any(self._booths[b].area.distance_outside(*pos) <= cr.BROWSE_ZONE_M for b in ids)

    def _target_speed(self, p: _Person) -> float:
        """Situation speed before ramping: standing phases are 0, browsing near a planned booth is slower."""
        pos = self.sim.agent(p.aid).position
        if p.phase == "wait" and p.anchor is None:  # still walking to the queue spot
            return cr.situation_speed(p.walk, "walk", False)
        if p.phase in ("stay", "wait") and p.shuffle_to is not None:
            gap = math.dist(pos, p.shuffle_to)
            if gap > SHUFFLE_DONE:  # a short step: slow down into it so it does not overshoot the strip edge
                return min(cr.BROWSE_FACTOR * p.walk, max(cr.BRAKE_FLOOR, 2.0 * gap))
        if p.phase in STANDING:
            return 0.0
        return cr.situation_speed(p.walk, p.phase, self._near_planned_booth(p, pos))

    def _control_speed(self, p: _Person) -> None:
        """Ramp the agent's desired speed towards the situation speed, braking for the final goal."""
        agent = self.sim.agent(p.aid)
        want = self._target_speed(p)
        if p.phase in BRAKING or (p.phase == "wait" and p.anchor is None):
            gap = max(0.0, math.dist(agent.position, p.goal) - REACHED)
            want = min(want, max(cr.BRAKE_FLOOR, math.sqrt(2 * cr.DECEL * gap)))
        if want > p.cmd:
            cmd = min(want, p.cmd + cr.ACCEL * self.dt)
        else:
            cmd = max(want, p.cmd - cr.DECEL * self.dt)
        if abs(cmd - p.cmd) > SPEED_EPS:
            p.cmd = cmd
            agent.model.desired_speed = cmd

    def _readd(self, p: _Person, spot: tuple[float, float]) -> bool:
        """Put a pending person back into the simulation; False (stay pending) when there is no free spot."""
        free = self._free_spot(spot, ignore=p.tag)
        if free is None:
            return False
        try:
            p.aid = self._add_agent(free, p)
        except RuntimeError:  # jupedsim refused the spot (too close to a neighbour): try again next step
            return False
        if p.phase == "stay":
            self._end_stay(p)
            self._next_leg(p)
        else:
            if p.phase == "wait":
                p.anchor = None  # walk back to the queue spot first
            self._route(p, p.goal)
        return True

    def _add_agent(self, spot: tuple[float, float], p: _Person) -> int:
        p.cmd = 0.0  # a newly added agent starts from rest; the speed controller ramps it up
        aid = self.sim.add_agent(agent_parameters(
            self._spec, self.rng, spot, self._journey, self._stage, p.cmd, p.radius))
        self.sim.agent(aid).target = spot
        return aid

    def _balance(self) -> None:
        active = [p for p in self.people.values() if p.phase != "leave"]
        if len(active) > self.target:  # early leavers
            for p in self.rng.sample(active, len(active) - self.target):
                if p.phase == "stay":
                    self._end_stay(p)
                p.plan = []
                self._leave(p)
        elif len(active) < self.target and self.time >= self._next_arrival:
            if self._arrive():
                if self.time < self._wave_end:
                    gap = cr.wave_gap(self.rng, self.time, self._wave_end, self.target - len(active) - 1)
                else:
                    gap = cr.arrival_gap(self.rng)
                self._next_arrival = self.time + gap

    def _entry_spot(self) -> tuple[float, float] | None:
        """First free, walkable spot just inside the door: across its width, a few depths in.

        No random draws, so a blocked retry costs none and the run stays deterministic."""
        d0, d1 = self.venue.door
        xs = [d0 + CLEARANCE + (d1 - d0 - 2 * CLEARANCE) * k / 4 for k in range(5)]
        for y in ENTRY_DEPTHS:
            for x in xs:
                spot = (x, y)
                if (self.safe.contains(Point(spot))
                        and not any(_in_area(b, x, y) for b in self._booths.values())
                        and self._is_free(spot, ignore=None)):
                    return spot
        return None

    def _arrive(self) -> bool:
        spot = self._entry_spot()
        if spot is None:
            return False
        tag = f"{self.tag_prefix}{self._counter + 1:03d}"
        p = _Person(tag=tag, aid=None, walk=cr.walk_speed(self.rng), radius=cr.radius(self.rng),
                    patience=cr.patience(self.rng), plan=self._choose_booths(), offset=cr.jitter_offset(self.rng))
        try:
            p.aid = self._add_agent(spot, p)
        except RuntimeError:
            return False
        self._counter += 1
        self.people[tag] = p
        self._next_leg(p, browse=False)
        return True

    def _choose_booths(self) -> list[str]:
        k = min(self.rng.randint(*BOOTHS_PER_PERSON), len(self._booths))
        weights = {b.id: max(b.popularity, 0.0) * self.rng.random() for b in self._booths.values()}
        plan = []
        for _ in range(k):
            ids = [i for i in weights if i not in plan and weights[i] > 0]
            if not ids:
                break
            plan.append(self.rng.choices(ids, weights=[weights[i] for i in ids])[0])
        return plan

    def _update(self, p: _Person) -> None:
        pos = self.sim.agent(p.aid).position
        if p.phase == "stay":
            if self.time >= p.stay_until:
                self._end_stay(p)
                self._next_leg(p)
            else:
                self._shuffle(p, in_strip=True)
            return
        if p.phase == "stop":
            if self.time >= p.stop_until:
                p.phase = "walk"
                self._route(p, p.goal)
            return
        if p.phase == "wait":
            if self._wait(p, pos):
                return
        elif p.phase == "walk" and self._roll_stops(p, pos):
            return
        d = math.dist(pos, p.goal)
        if d < REACHED and not self._short_of_strip(p, pos):
            self._reached(p, pos)
            return
        if d < p.best - 0.1:
            p.best, p.progress_t = d, self.time
        elif self.time - p.progress_t > STUCK_S:
            self._unstick(p, pos)
            return
        if len(p.path) > 1 and math.dist(pos, p.path[0]) < WAYPOINT_REACHED:
            p.path.pop(0)
            self.sim.agent(p.aid).target = p.path[0]

    def _short_of_strip(self, p: _Person, pos) -> bool:
        """Close to the standing goal but still outside the strip: keep walking in before standing."""
        return p.phase == "walk" and p.booth is not None and not _in_area(self._booths[p.booth], *pos)

    def _occupancy(self, booth_id: str) -> int:
        """People using the booth: walking to it, standing at it, or paused on the way (a stop keeps the slot)."""
        return sum(1 for q in self.people.values() if q.booth == booth_id and q.phase in ("walk", "stay", "stop"))

    def _wait(self, p: _Person, pos) -> bool:
        """One tick of a person waiting at a full booth; True when nothing else is needed this tick."""
        booth = self._booths[p.booth]
        if self._occupancy(booth.id) < booth_capacity(booth):
            p.phase = "walk"
            self._route(p, self._standing_point(booth, ignore=p.tag))
            return True
        if self.time >= p.wait_until:
            self.skipped.append((p.tag, booth.id, self.time - (p.wait_until - p.patience)))
            self._next_leg(p, browse=False)
            return True
        if p.anchor is None:
            if math.dist(pos, p.goal) >= REACHED:
                return False  # still walking to the queue spot
            self._start_standing(p, pos)
        self._shuffle(p, in_strip=False)
        return True

    def _roll_stops(self, p: _Person, pos) -> bool:
        """Each booth passed within the browse zone rolls once for an unplanned stop; True when one starts."""
        if self._in_entry(pos) or self._in_aisle(pos):
            return False  # nobody pauses in the doorway; the roll waits until they are further in
        for b in self._booths.values():
            if b.id in p.rolled or b.id == p.booth or b.area.distance_outside(*pos) > cr.BROWSE_ZONE_M:
                continue
            p.rolled.add(b.id)
            if self.rng.random() < cr.STOP_PROB:
                secs = cr.stop_duration(self.rng)
                p.phase, p.stop_until = "stop", self.time + secs
                self.sim.agent(p.aid).target = tuple(pos)
                self.stops.append((p.tag, b.id, secs))
                return True
        return False

    def _start_standing(self, p: _Person, pos) -> None:
        p.anchor, p.shuffle_to = tuple(pos), None
        p.next_shuffle = self.time + cr.shuffle_gap(self.rng)

    def _shuffle(self, p: _Person, in_strip: bool) -> None:
        """Every 5-15 s a standing person shifts a little (within SHUFFLE_M of where they stand)."""
        if self.time < p.next_shuffle:
            return
        p.next_shuffle = self.time + cr.shuffle_gap(self.rng)
        booth = self._booths.get(p.booth) if in_strip else None
        for _ in range(10):
            r, a = self.rng.uniform(0.0, cr.SHUFFLE_M), self.rng.uniform(0.0, 2 * math.pi)
            cand = (p.anchor[0] + r * math.cos(a), p.anchor[1] + r * math.sin(a))
            if booth is not None and not (_in_area(booth, *cand) and booth.area.x0 + 0.1 <= cand[0] <= booth.area.x1 - 0.1
                                          and booth.area.y0 + 0.1 <= cand[1] <= booth.area.y1 - 0.1):
                continue  # inside the strip with a 0.1 m margin, so a neighbour's push does not take them out
            if self.safe.contains(Point(cand)) and self._is_free(cand, ignore=p.tag, margin=0.1):
                p.shuffle_to = cand
                self.sim.agent(p.aid).target = cand
                return

    def _reached(self, p: _Person, pos) -> None:
        if p.phase == "leave":
            self.sim.mark_agent_for_removal(p.aid)
            del self.people[p.tag]
        elif p.booth is not None:
            self._stay(p, pos)
        else:
            self._next_leg(p, browse=False)

    def _unstick(self, p: _Person, pos) -> None:
        booth = self._booths.get(p.booth) if p.booth else None
        if p.phase == "walk" and booth is not None and _in_area(booth, *pos):
            self._stay(p, pos)  # close enough: stand here
        elif p.phase == "leave":
            self._route(p, self._door_point())
        elif p.phase == "wait" and booth is not None:
            spot = self._queue_spot(booth, p)
            if spot is None:
                self._next_leg(p, browse=False)  # nowhere to queue: move on
            else:
                self._route(p, spot)
        elif booth is not None:
            self._route(p, self._standing_point(booth, ignore=p.tag))
        else:
            self._next_leg(p, browse=False)

    def _stay(self, p: _Person, pos) -> None:
        p.phase = "stay"
        p.stay_start = self.time
        p.stay_until = self.time + cr.dwell(self.rng)
        self._start_standing(p, pos)
        self.sim.agent(p.aid).target = tuple(pos)

    def _end_stay(self, p: _Person) -> None:
        if p.booth is not None:
            self._finished.append((p.tag, p.booth, self.time - p.stay_start))
        p.booth = None
        p.phase = "walk"

    def _next_leg(self, p: _Person, browse: bool = True) -> None:
        if not p.plan:
            self._leave(p)
            return
        p.phase = "walk"
        if browse and self.rng.random() < BROWSE_PROB:
            p.booth = None
            self._route(p, self._random_point())
            return
        booth = self._booths[p.plan.pop(0)]
        p.booth = booth.id
        if self._occupancy(booth.id) >= booth_capacity(booth):  # full: queue nearby until room or patience ends
            spot = self._queue_spot(booth, p)
            if spot is None:  # nowhere to queue: skip this booth
                self._next_leg(p, browse=False)
                return
            p.phase, p.anchor, p.wait_until = "wait", None, self.time + p.patience
            self._route(p, spot)
            return
        self._route(p, self._standing_point(booth, ignore=p.tag))

    def _leave(self, p: _Person) -> None:
        p.phase = "leave"
        p.booth = None
        if p.aid is not None:
            self._route(p, self._door_point())
        else:
            p.goal = self._door_point()

    def _route(self, p: _Person, goal: tuple[float, float]) -> None:
        p.goal = goal
        p.best, p.progress_t = math.inf, self.time
        if p.aid is None:
            return
        start = self.sim.agent(p.aid).position
        frm = start if self.routing.is_routable(start) else self._snap(*start)
        try:
            path = list(self.routing.compute_waypoints(frm, goal))[1:]
        except RuntimeError:
            path = []
        path = [self._jittered(w, p.offset) for w in path[:-1]] + path[-1:]
        p.path = path or [goal]
        self.sim.agent(p.aid).target = p.path[0]

    # ------------------------------------------------------------ geometry helpers

    def _snap(self, x: float, y: float) -> tuple[float, float]:
        pt = Point(x, y)
        if self.safe.contains(pt):
            return (x, y)
        q = nearest_points(self.safe, pt)[0]
        # step a hair inside so the point is strictly walkable
        c = self.safe.representative_point()
        v = (c.x - q.x, c.y - q.y)
        n = math.hypot(*v) or 1.0
        cand = (q.x + 0.01 * v[0] / n, q.y + 0.01 * v[1] / n)
        return cand if self.safe.contains(Point(cand)) else (q.x, q.y)

    def _is_free(self, spot, ignore: str | None, radius: float | None = None, margin: float = GAP_MARGIN) -> bool:
        """True when a person of `radius` at `spot` clears every other agent (and pending spot) by r_a + r_b + margin."""
        if radius is None:
            radius = self.people[ignore].radius if ignore in self.people else cr.RADIUS_RANGE[1]
        for p in self.people.values():
            if p.tag == ignore:
                continue
            other = self.sim.agent(p.aid).position if p.aid is not None else self._pending.get(p.tag)
            if other is not None and math.dist(other, spot) < radius + p.radius + margin:
                return False
        return True

    def _free_spot(self, spot, ignore: str | None, radius: float | None = None) -> tuple[float, float] | None:
        """`spot` or the nearest free walkable point around it; None when there is none."""
        if self._is_free(spot, ignore, radius):
            return spot
        for r in (0.3, 0.5, 0.7, 1.0, 1.4):
            for k in range(12):
                a = 2 * math.pi * k / 12
                cand = (spot[0] + r * math.cos(a), spot[1] + r * math.sin(a))
                if self.safe.contains(Point(cand)) and self._is_free(cand, ignore, radius):
                    return cand
        return None

    def _in_aisle(self, pt) -> bool:
        """The entry aisle: the walkway just inside the door, not counting a booth's own strip."""
        d0, d1 = self.venue.door
        return (pt[1] < ENTRY_DEPTHS[-1] + 1.2 and d0 - 0.4 <= pt[0] <= d1 + 1.5
                and not any(b.area.contains(*pt) for b in self._booths.values()))

    def _in_entry(self, pt) -> bool:
        """The doorway zone: arrivals appear here, so nobody stops or queues in it."""
        d0, d1 = self.venue.door
        return pt[1] < ENTRY_DEPTHS[-1] + ENTRY_MARGIN_Y and d0 - ENTRY_MARGIN_X <= pt[0] <= d1 + ENTRY_MARGIN_X

    def _jittered(self, pt, offset) -> tuple[float, float]:
        """pt shifted by offset, else by half of it, else pt itself: the first that is inside the safe area."""
        for k in (1.0, 0.5):
            cand = (pt[0] + k * offset[0], pt[1] + k * offset[1])
            if self.safe.contains(Point(cand)):
                return cand
        return (pt[0], pt[1])

    def _queue_spot(self, booth: Booth, p: _Person) -> tuple[float, float] | None:
        """A free walkable point just outside the booth's strip (within 1 m of it, not in the doorway); None if none."""
        a = booth.area
        for _ in range(30):
            cand = (self.rng.uniform(a.x0 - 1.0, a.x1 + 1.0), self.rng.uniform(a.y0 - 1.0, a.y1 + 1.0))
            if (self.safe.contains(Point(cand)) and 0.0 < a.distance_outside(*cand) <= 1.0
                    and not self._in_entry(cand) and not self._in_aisle(cand) and self._is_free(cand, ignore=p.tag)):
                return cand
        return None

    def _standing_point(self, booth: Booth, ignore: str | None) -> tuple[float, float]:
        taken = [q.goal for q in self.people.values() if q.tag != ignore and q.booth == booth.id and q.phase != "wait"]
        a = booth.area
        fallback = None
        for _ in range(40):
            cand = (self.rng.uniform(a.x0, a.x1), self.rng.uniform(a.y0, a.y1))
            if not _in_area(booth, *cand) or not self.safe.contains(Point(cand)):
                continue
            if all(math.dist(cand, t) >= MIN_GAP for t in taken):
                return cand
            fallback = fallback or cand
        return fallback or self._snap((a.x0 + a.x1) / 2, (a.y0 + a.y1) / 2)

    def _door_point(self) -> tuple[float, float]:
        d0, d1 = self.venue.door
        return (self.rng.uniform(d0 + CLEARANCE, d1 - CLEARANCE), CLEARANCE + 0.05)

    def _random_point(self) -> tuple[float, float]:
        x0, y0, x1, y1 = self.safe.bounds
        for _ in range(50):
            cand = (self.rng.uniform(x0, x1), self.rng.uniform(y0, y1))
            if self.safe.contains(Point(cand)):
                return cand
        return self._snap(self.venue.width / 2, self.venue.depth / 2)


def _in_area(booth: Booth, x: float, y: float) -> bool:
    return booth.area.contains(x, y) and not booth.table.contains(x, y)


def _largest(geom):
    if isinstance(geom, MultiPolygon):
        return max(geom.geoms, key=lambda g: g.area)
    return geom


def _clamp_people(n: int) -> int:
    return max(PEOPLE_MIN, min(PEOPLE_MAX, int(n)))
