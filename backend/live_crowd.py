"""Live JuPedSim crowd for the Live demo's simulator (scripts/live_sim.py).

People come in at an entrance (spread over the entrances by width) with an intention (crowd_rules.INTENTIONS: pitch listener, exhibitor talker, browser,
goal-directed, social) that sets which booths they visit (popularity x a random interest), how long they stand there
(lognormal) and how they walk. On top: hurry/dawdle pace drift, look-around pauses, aisle chats, turning back to a booth
just passed, and group members drifting off and regrouping. They stand close (bodies ~0.4 m apart) and leave by the
exit nearest along the walkable path; arrivals keep the count near `people`, and a changed target is reached gradually
(set_people). Doors are spans on any wall (DemoVenue.doors, role both / entrance / exit); every door rule below works in
the door's own frame (along the wall, depth into the room), so the original single top-wall door behaves as before.

JuPedSim (model chosen by `model=`, see crowd_models.py) does the walking on the room minus tables, the stage,
closed areas, obstacles and barriers (BARRIER_M thick walls). Each agent sits in one
direct-steering journey; this class routes on the walkable area (kept 0.3 m off walls and tables) and sets the
agent's target to the next waypoint. Never imported by the fog node (backend/app.py): JuPedSim is optional.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

import jupedsim as jps
import shapely
from shapely.geometry import LineString, MultiPolygon, Point, box
from shapely.ops import nearest_points

from backend import crowd_rules as cr
from backend.crowd_metrics import AgentInfo
from backend.crowd_models import MODELS, agent_parameters
from backend.demo_venue import BARRIER_M, Booth, DemoVenue, Door, RectIndex, booth_capacity
from backend.talks import timetable_of

SIM_DT = 0.05            # JuPedSim step
CLEARANCE = 0.3          # standing / routing points keep this far from walls and tables (agent radius 0.2)
GAP_MARGIN = 0.02        # spawn / place / re-add / standing spots keep r_a + r_b + this between agent centres
REACHED = 0.3            # goal reached within this distance
WAYPOINT_REACHED = 0.4
STUCK_S = 6.0            # no progress this long -> pick another point
BOOTHS_PER_PERSON = (2, 5)
ENTRY_DEPTHS = (CLEARANCE + 0.05, 0.75, 1.15, 1.55)  # arrival spots, metres inside the door wall ...
ENTRY_SIDE_M = 0.0         # ... across the door and this far beside it (people fan out as they step in) ...
ENTRY_SPOTS_X = 8          # ... at this many places across
ARRIVALS_PER_TICK = 2      # up to this many units (or group members) step in at once, side by side
LEAVING_ALLOWANCE = 1.15   # the room holds at most this x the target, counting people on their way out
ENTRY_MARGIN_Y = 0.1      # the doorway zone reaches this far past the deepest arrival spot ...
ENTRY_MARGIN_X = 0.3      # ... and this far beside the door
PEOPLE_MIN, PEOPLE_MAX = 1, 300   # 300: the hard ceiling of the Live demo's Max people setting
DEFAULT_MODEL = "cfsm"
SHUFFLE_DONE = 0.05      # a shuffle is finished within this of its target
SPEED_EPS = 1e-4         # write desired_speed only when it changed by more than this
STANDING = ("stay", "wait", "stop", "look", "chat", "gather")
PAUSED = ("stop", "look", "chat")  # a pause on the way: the person keeps its booth slot
BRAKING = ("walk", "leave")
SLOT_RADIUS = (0.45, 0.7)  # a follower's slot: this far from its leader, in the half behind it
FAR_M = 2.5              # a follower farther than this from its leader routes round obstacles
FOLLOW_TICK_S = 0.25     # followers retarget this often
LAG_SLOWDOWN = 0.7       # a leader walks at this fraction of its pace while a member lags
FOLLOW_CATCH_UP = 1.2    # a lagging follower walks this much faster than the leader
GIVE_UP_LEAVE = 2          # a person who gives up this many booths in a row leaves
NUDGE_M = (0.8, 1.5)         # a stuck person first steps aside this far
QUEUE_M = 1.0              # people waiting for a full booth stand within this of its strip
SNAP_INSET = 0.02          # snapped points lie this far inside the safe area
LEAVE_REACHED = 0.8        # a leaver is out of the door within this of its door point
CATCH_UP_M = 0.4           # a follower this far behind its slot walks faster than the leader
HEADING_STEP_M = 0.4        # a leader's heading is updated after it has moved this far
STAND_INSET = 0.2          # a standing person keeps this far from the strip's edge
GATHER_MAX_S = 8.0       # a leader at the door waits at most this long for its members
SLOW_M = 0.2               # someone who moved less than this in the last second is (nearly) standing ...
BLOCK_S = 1.5              # ... and a mover that got no BLOCK_M closer to its waypoint in BLOCK_S re-plans
BLOCK_M = 0.15             #     its way round everyone who is (nearly) standing
CROWD_ROUTING_S = 1.0      # the routing round standing people is rebuilt at most this often
YIELD_MAX_M = 0.5          # a standing person steps at most this far aside to let someone by
LOOKAHEAD_M = 0.7          # a walker aims about this far ahead along its route (each person 0.55-0.9 m, LOOKAHEAD_RANGE),
LOOKAHEAD_RANGE = (0.55, 0.9)  # so corners are cut a little, differently by each person, not drawn as one perfect arc ...
AIM_PHASES = ("walk", "leave", "wait", "follow")  # ... in these phases (wait: while still walking to the queue spot)
SLOT_TURN_RAD_S = math.radians(200)  # a follower's slot swings round its leader at most this fast (was 120: too orbit-like)
SLOT_EASE_S = 0.5          # and its aim point eases to the slot (relative to the leader) with this time constant
FOLLOW_GAIN = 0.8          # beside a walking leader a follower keeps its place with speed: leader's pace + this x
                           # (metres it is behind its slot)
PACE_S = 0.25              # net pace = distance moved over this window (jostling back and forth cancels out)
# Gait (the tag on a walking body, and the stride): positions() report the body centre plus a lateral sway of
# SWAY_M (per person) at the step frequency SWAY_HZ, faded in with the walking pace (none standing); the walking speed
# carries a small, quickly changing stride fluctuation (STRIDE_SD, time constant STRIDE_TAU_S) on top of the slow
# hurry / dawdle drift. Drawn from their own random stream, so the crowd's other choices stay as they were.
SWAY_M = (0.008, 0.012)     # was 0.03-0.05: at the 20 Hz stream that wobble showed (noise-Off heading-rate p95 30 -> 50)
SWAY_HZ = (1.8, 2.0)
SWAY_FULL_MPS = 0.5        # the sway is full from this walking pace up
STRIDE_SD = 0.06
STRIDE_TAU_S = 1.5
PACE_MARGIN = 0.4          # someone hemmed in asks for at most their net pace + this (m/s): no full-speed pushing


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
    group: str | None = None         # leader's tag (the leader too); None for a solo person
    members: list[str] = field(default_factory=list)  # leader only: its members' tags
    slot: tuple[float, float] = (0.0, 0.0)  # member only: where to stand, (along, across) the leader's heading
    heading_from: tuple[float, float] = (0.0, 0.0)  # leader only: where the heading was last measured from
    heading: tuple[float, float] = (0.0, 1.0)  # leader only: direction it last walked in
    gave_up: int = 0                 # booths given up in a row because the way was blocked
    stucks: int = 0                  # consecutive stuck timeouts on the way to the current booth
    stay_dwell: float = 0.0          # how long the stay lasts once everyone is in
    follow_t: float = 0.0            # next follow retarget
    route_t: float = -math.inf       # last follow route
    still_pos: tuple[float, float] | None = None  # where it last moved (jostled in place check)
    still_t: float = 0.0
    ref_d: float = math.inf          # member stuck check: closest it has been to where it should be
    ref_t: float = 0.0
    rolled: set[str] = field(default_factory=set)
    phase: str = "walk"              # walk | follow | stay | wait | stop | gather | leave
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
    sample: tuple[float, float] | None = None  # position a second ago (slow check)
    slow: bool = False               # moved less than SLOW_M in the last second
    blk_wp: tuple[float, float] | None = None  # waypoint the blocked check measures against ...
    blk_d: float = math.inf          # ... the distance to it at blk_t
    blk_t: float = 0.0
    slot_heading: tuple[float, float] | None = None  # member only: the smoothed heading its slot hangs off
    aim: tuple[float, float] | None = None  # member only: the eased point it walks to
    aim_off: tuple[float, float] | None = None  # member only: that point's eased offset from the leader
    aim_t: float = 0.0               # when slot_heading / aim were last eased
    pace_from: tuple[float, float, float] | None = None  # (t, x, y) the net pace is measured from
    pace: float = math.inf           # net pace over the last PACE_S (inf: not measured yet)
    intent: str = "browser"          # crowd_rules.INTENTIONS key (a group shares its leader's)
    drift: float = 1.0               # hurry / dawdle factor on the walking speed (drifts within PACE_DRIFT)
    until: float = 0.0               # a look-around pause or an aisle chat ends then
    chats: int = 0                   # aisle chats so far
    back: tuple[str, float] | None = None  # (booth, when): turn back to a booth just passed
    visited: set[str] = field(default_factory=set)
    drift_until: float = 0.0         # member drifting off from its group: regroups then
    lookahead: float = LOOKAHEAD_M   # how far ahead along its route it aims (corner cutting)
    sway: float = 0.0                # gait: lateral sway amplitude (m), step frequency (Hz) and phase
    sway_hz: float = 1.9
    sway_ph: float = 0.0
    stride: float = 0.0              # stride fluctuation of the walking speed (a fraction, about +-STRIDE_SD)
    door: int = 0                    # index (venue.doors) of the entrance it came in by
    exit: int | None = None          # index of the exit it leaves by (chosen when it starts to leave)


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
        self.gait_rng = random.Random(None if seed is None else seed * 7919 + 13)   # gait only (sway, stride)
        self.dt = dt
        self.time = 0.0
        self.timetable = timetable_of(venue, venue.pitch_booth)   # booths.json "schedule": the talks of the day
        self._acc = 0.0
        self._booths: dict[str, Booth] = {b.id: b for b in venue.booths}
        self._browse = RectIndex([(b, b.area) for b in venue.booths], cr.BROWSE_ZONE_M)   # booths in browse reach
        room = box(0.0, 0.0, venue.width, venue.depth)
        solid = [box(o.x0, o.y0, o.x1, o.y1) for o in venue.obstacles]
        solid += [LineString(b).buffer(BARRIER_M / 2) for b in venue.barriers if len(b) >= 2]
        walk = room.difference(shapely.union_all(solid))
        self.walkable = _largest(walk)
        self.safe = _largest(walk.buffer(-CLEARANCE))
        shapely.prepare(self.safe)  # covers() checks of aim chords run every tick
        self._inner = self.safe.buffer(-SNAP_INSET)
        self._floor = _largest(walk.buffer(-cr.RADIUS_RANGE[1]))  # where a body clears walls and tables  # snapping lands inside this, clear of the boundary
        self.routing = jps.RoutingEngine(self.safe)
        doors = list(venue.doors)
        usable = [i for i, d in enumerate(doors) if self.safe.covers(Point(*d.point((d.a + d.b) / 2, CLEARANCE + 0.05)))]
        usable = usable or list(range(len(doors)))   # a door cut off from the main floor is not used
        self._entries = [i for i in usable if doors[i].entrance] or usable
        self._exits = [i for i in usable if doors[i].exit] or usable
        self._entry_w = [doors[i].width for i in self._entries]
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
        """Where each person's tag is: the body centre (agents()) plus the gait's lateral sway while walking."""
        out = []
        for p in self.people.values():
            if p.aid is None:
                continue
            x, y = self._pos(p.aid)
            sx, sy = self._sway(p)
            out.append((p.tag, round(x + sx, 3), round(y + sy, 3)))
        return out

    def _sway(self, p: _Person) -> tuple[float, float]:
        pace = p.pace if math.isfinite(p.pace) else 0.0
        w = min(1.0, max(0.0, (pace - 0.1) / (SWAY_FULL_MPS - 0.1)))
        if w <= 0.0 or p.sway <= 0.0:
            return (0.0, 0.0)
        ox, oy = self.sim.agent(p.aid).orientation
        n = math.hypot(ox, oy)
        if n < 1e-9:
            return (0.0, 0.0)
        s = w * p.sway * math.sin(2.0 * math.pi * p.sway_hz * self.time + p.sway_ph)
        return (-oy / n * s, ox / n * s)

    def agents(self) -> list[AgentInfo]:
        """Per-person state, in the same order as positions()."""
        out = []
        for p in self.people.values():
            if p.aid is None:
                continue
            x, y = self._pos(p.aid)
            out.append(AgentInfo(tag=p.tag, x=round(x, 3), y=round(y, 3), radius=p.radius, phase=p.phase,
                                 group=p.group, booth=p.booth, goal_dist=math.dist((x, y), p.goal),
                                 walk_speed=p.walk, cmd_speed=p.cmd, intent=p.intent))
        return out

    def intents(self) -> dict[str, str]:
        """Each person's intention, by tag."""
        return {p.tag: p.intent for p in self.people.values()}

    def group_of(self) -> dict[str, str | None]:
        """Each person's group (the leader's tag; None for a solo person), by tag."""
        return {p.tag: p.group for p in self.people.values()}

    def level(self) -> int:
        """People in the room who are not on their way out (what the crowd level counts)."""
        return sum(1 for p in self.people.values() if p.phase not in ("leave", "gather"))

    def place(self, tag: str, x: float, y: float) -> None:
        """Move that person to (x, y) (snapped to the nearest walkable point); they carry on from there."""
        p = self.people.get(tag)
        if p is None:
            return
        spot = self._snap(x, y)
        self._detach(p, spot)  # a dragged group member carries on alone
        if p.aid is not None:
            self.sim.mark_agent_for_removal(p.aid)
            p.aid = None
        self._pending[tag] = spot  # re-added at the nearest free spot as soon as there is one

    def set_people(self, n: int) -> None:
        """A new crowd level. Never sudden: a higher target streams in at the door over cr.ramp_s(deficit) (the
        opening wave is only for the start or a reset); a lower one sends people home one group at a time, over
        about cr.LOWER_S."""
        n = _clamp_people(n)
        if n > self.target:
            self._wave_end = min(self._wave_end, self.time)
            c0 = min(self.level(), self.target)
            self._ramp = (self.time, c0, n, cr.ramp_s(n - c0))
        elif n < self.target:
            self._ramp = None
        self.target = n

    def ramping(self) -> tuple[int, int] | None:
        """(people now, target) while the room is filling up or emptying towards a new level; None when settled."""
        now = self.level()
        return (now, self.target) if abs(now - self.target) > 1 else None

    def reset(self) -> None:
        """Everyone out, tag counter restarts, arrivals begin again."""
        for p in self.people.values():
            if p.aid is not None:
                self.sim.mark_agent_for_removal(p.aid)
        self._start_fresh(at=self.time)

    def pop_left(self) -> list[str]:
        """Tags removed at the door since the last call (people who left the room)."""
        out, self._left = self._left, []
        return out

    def pop_finished(self) -> list[tuple[str, str, float]]:
        """Booth stays that ended since the last call: (tag, booth_id, seconds stood)."""
        out, self._finished = self._finished, []
        return out

    # ------------------------------------------------------------ internals

    def _start_fresh(self, at: float = 0.0) -> None:
        self.people: dict[str, _Person] = {}
        self._pending: dict[str, tuple[float, float]] = {}
        self._finished: list[tuple[str, str, float]] = []
        self._left: list[str] = []   # tags removed at the door, for pop_left()
        self.stops: list[tuple[str, str, float]] = []    # (tag, booth_id, seconds): unplanned stops started
        self.skipped: list[tuple[str, str, float]] = []  # (tag, booth_id, seconds waited): patience ran out
        self.chats: list[tuple[str, str, float, float]] = []  # (tag, tag, start, seconds): aisle chats started
        self.looks: list[tuple[str, float, float]] = []       # (tag, start, seconds): look-around pauses
        self.turn_backs: list[tuple[str, str, float]] = []    # (tag, booth_id, when): went back to a booth passed
        self.drifts: list[tuple[str, float, float]] = []      # (member tag, start, seconds): drifted off its group
        self._ramp: tuple[float, int, int, float] | None = None   # (start, people then, target, seconds) filling up
        self._t0 = at                 # start of this run: the talk timetable counts from here
        self._next_leave = at
        self._door_queue: list[_Person] = []  # group members waiting to spawn at the door
        self._crowd_routing: tuple | None = None  # (time, routing engine, its area, area inset) round standing people
        self._next_sample = at
        self._size: int | None = None  # the next arriving unit's size, drawn once and kept until it fits
        self._next_door: int | None = None   # ... and its entrance (several entrances: drawn by width, kept too)
        self._counter = 0
        self._next_arrival = at
        self._wave_end = at + cr.WAVE_S
        self._pos_cache: dict[int, tuple[float, float]] = {}

    def _pos(self, aid: int) -> tuple[float, float]:
        """An agent's position, read from JuPedSim once per step (a lookup table: positions only change when the
        simulation iterates, and the crowd rules ask for the same agents many times a step)."""
        c = self._pos_cache
        v = c.get(aid)
        if v is None:
            v = c[aid] = tuple(self.sim.agent(aid).position)
        return v

    def _tick(self) -> None:
        self.sim.iterate()
        self._pos_cache = {}
        self.time += self.dt
        for tag, spot in list(self._pending.items()):
            p = self.people.get(tag)
            if p is None or self._readd(p, spot):
                del self._pending[tag]  # otherwise the person stays pending and is retried next step
        self._spawn_member()
        if self.time >= self._next_sample:
            self._next_sample = self.time + 1.0
            for p in self.people.values():
                if p.aid is not None:
                    pos = self._pos(p.aid)
                    p.slow = p.sample is not None and math.dist(pos, p.sample) < SLOW_M
                    p.sample = tuple(pos)
                    p.drift = cr.drift_pace(self.rng, p.drift)
            self._lively()
        for p in list(self.people.values()):
            if p.aid is not None and p.tag in self.people:
                self._update(p)
        k = self.dt / STRIDE_TAU_S
        g = self.gait_rng
        for p in self.people.values():
            if p.aid is not None:
                p.stride = max(-0.15, min(0.15, p.stride * (1.0 - k) + STRIDE_SD * math.sqrt(2.0 * k) * g.gauss(0.0, 1.0)))
                self._steer(p)
                self._control_speed(p)
        self._balance()

    def _steer(self, p: _Person) -> None:
        """Walkers aim at a point LOOKAHEAD_M ahead along their route (pure pursuit), so the heading turns smoothly
        through a corner. The chord to that point must stay inside the safe area (CLEARANCE off walls and tables);
        otherwise the aim falls back to the plain waypoint, as before."""
        if p.phase not in AIM_PHASES or (p.phase == "wait" and p.anchor is not None) or not p.path:
            return
        if p.phase == "follow" and len(p.path) < 2:  # walking beside the leader: _follow aims
            return
        agent = self.sim.agent(p.aid)
        agent.target = self._aim(p, self._pos(p.aid))

    def _aim(self, p: _Person, pos) -> tuple[float, float]:
        wp = tuple(p.path[0])
        d0 = math.dist(pos, wp)
        if len(p.path) < 2 or d0 >= p.lookahead:
            return wp
        nxt = p.path[1]
        seg = math.dist(wp, nxt)
        if seg < 1e-6:
            return wp
        ahead = min(p.lookahead - d0, seg)
        for r in (ahead, 0.5 * ahead):
            cand = (wp[0] + (nxt[0] - wp[0]) * r / seg, wp[1] + (nxt[1] - wp[1]) * r / seg)
            if self.safe.covers(LineString([tuple(pos), cand])):
                return cand
        return wp

    def _near_planned_booth(self, p: _Person, pos) -> bool:
        ids = ([p.booth] if p.booth else []) + p.plan
        return any(self._booths[b].area.distance_outside(*pos) <= cr.BROWSE_ZONE_M for b in ids)

    def _target_speed(self, p: _Person) -> float:
        """Situation speed before ramping: standing phases are 0, browsing near a planned booth is slower."""
        pos = self._pos(p.aid)
        if p.phase == "follow":
            return self._follow_speed(p, pos)
        if p.phase == "drift":
            gap = math.dist(pos, p.goal)
            return 0.0 if gap < REACHED else min(cr.BROWSE_FACTOR * self._pace(p), max(cr.BRAKE_FLOOR, math.sqrt(2 * cr.DECEL * gap)))
        if p.phase == "wait" and p.anchor is None:  # still walking to the queue spot
            return cr.situation_speed(self._pace(p), "walk", False)
        if p.phase in STANDING and p.shuffle_to is not None:
            gap = math.dist(pos, p.shuffle_to)
            if gap > SHUFFLE_DONE:  # a short step: slow down into it so it does not overshoot the strip edge
                return min(cr.BROWSE_FACTOR * p.walk, max(cr.BRAKE_FLOOR, 2.0 * gap))
        if p.phase in STANDING:
            return 0.0
        return cr.situation_speed(self._pace(p), p.phase, self._near_planned_booth(p, pos))

    def _pace(self, p: _Person) -> float:
        """Walking speed now: personal speed x the intention's pace x the hurry/dawdle drift, in the spec clip."""
        return min(cr.WALK_MAX, max(cr.WALK_MIN, p.walk * cr.INTENTIONS[p.intent]["pace"] * p.drift * (1.0 + p.stride)))

    def _control_speed(self, p: _Person) -> None:
        """Ramp the agent's desired speed towards the situation speed, braking for the final goal."""
        agent = self.sim.agent(p.aid)
        want = self._target_speed(p)
        if p.members and want > 0.0:
            if self._member_lags(p, self._pos(p.aid)):
                want *= LAG_SLOWDOWN  # let the group catch up
        if p.phase in BRAKING or (p.phase == "wait" and p.anchor is None):
            gap = max(0.0, math.dist(self._pos(p.aid), p.goal) - REACHED)
            want = min(want, max(cr.BRAKE_FLOOR, math.sqrt(2 * cr.DECEL * gap)))
        pos = self._pos(p.aid)
        if p.pace_from is None or self.time - p.pace_from[0] >= PACE_S - 1e-9:
            if p.pace_from is not None:
                p.pace = math.dist(pos, p.pace_from[1:]) / (self.time - p.pace_from[0])
            p.pace_from = (self.time, pos[0], pos[1])
        # hemmed in: ask only a little more than the pace the crowd allows (a follower may push to keep up)
        cap = math.inf if p.phase == "follow" else p.pace + PACE_MARGIN
        if want > p.cmd:
            cmd = min(want, p.cmd + cr.ACCEL * self.dt)
        else:
            cmd = max(want, p.cmd - cr.DECEL * self.dt)
        cmd = min(cmd, max(cr.BRAKE_FLOOR, cap))   # the speed it walks at is already below the cap: no jolt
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
        p.pace_from, p.pace = None, math.inf
        aid = self.sim.add_agent(agent_parameters(
            self._spec, self.rng, spot, self._journey, self._stage, p.cmd, p.radius))
        self.sim.agent(aid).target = spot
        return aid

    def _cap(self) -> int:
        """How many people the room may hold now: the target, or while filling up a count that climbs to it."""
        if self._ramp is None:
            return self.target
        t0, c0, goal, dur = self._ramp
        k = (self.time - t0) / dur
        if k >= 1.0 or goal != self.target:
            self._ramp = None
            return self.target
        return min(self.target, c0 + math.ceil((goal - c0) * k))

    def _balance(self) -> None:
        active = [p for p in self.people.values() if p.phase not in ("leave", "gather")]  # leavers have already left the count
        if len(active) > self.target:  # early leavers: one whole unit (a group or a solo person) every leave_gap()
            if self.time < self._next_leave:
                return
            units = [p for p in active if p.group in (None, p.tag)]
            self.rng.shuffle(units)
            units.sort(key=lambda u: u.phase == "stay")  # people between booths go first; those talking finish later
            if units:
                u = units[0]
                if u.phase == "stay":
                    self._end_stay(u)
                u.plan = []
                self._leave(u)
                excess = len(active) - self.target
                self._next_leave = self.time + cr.leave_gap(math.ceil(excess / 1.6))   # ~1.6 people per unit
            return
        cap = self._cap()
        for _ in range(ARRIVALS_PER_TICK * len(self._entries)):   # side by side: up to two units per 1 m door at once
            if not self._arrival(cap, len(active)):
                break
            active = [p for p in self.people.values() if p.phase not in ("leave", "gather")]

    def _arrival(self, cap: int, active: int) -> bool:
        """One arriving unit if one is due and fits (and a door spot is free); True when one came in."""
        # arrivals keep the people who are staying at the target (those on their way out are replaced), but never
        # let the room hold more than LEAVING_ALLOWANCE over it: a room full of leavers and arrivals jams the door
        room = min(cap - active, math.floor(cap * LEAVING_ALLOWANCE) + 2 - len(self.people))
        if room > 0 and self.time >= self._next_arrival and len(self._door_queue) <= 1:
            made = self._arrive(room)
            if made:
                if self.time < self._wave_end:
                    gap = cr.wave_gap(self.rng, self.time, self._wave_end, self.target - active)
                elif self._ramp is not None:
                    gap = cr.ramp_gap(self.rng, self.target - active, self._ramp[0] + self._ramp[3] - self.time)
                    gap = 0.0 if gap <= cr.GAP_MIN and self.rng.random() < 0.5 else gap   # sometimes two at once
                else:
                    gap = cr.arrival_gap(self.rng)
                self._next_arrival = self.time + gap
                return True
        return False

    def _entry_spot(self, door: int | None = None) -> tuple[tuple[float, float], int] | None:
        """First free, walkable spot just inside an entrance (`door` first, then the others): across its width, a few
        depths in. (spot, door index), or None when every entrance is blocked.

        No random draws, so a blocked retry costs none and the run stays deterministic."""
        order = self._entries if door is None else [door] + [i for i in self._entries if i != door]
        for i in order:
            d = self.venue.doors[i]
            n = ENTRY_SPOTS_X
            xs = [d.a - ENTRY_SIDE_M + (d.b - d.a + 2 * ENTRY_SIDE_M) * k / (n - 1) for k in range(n)]
            for y in ENTRY_DEPTHS:
                for x in xs:
                    spot = d.point(x, y)
                    if (self.safe.contains(Point(spot))
                            and not any(_in_area(b, *spot) for b in self._booths.values())
                            and self._is_free(spot, ignore=None)):
                        return spot, i
        return None

    def _new_person(self, plan: list[str]) -> _Person:
        self._counter += 1
        tag = f"{self.tag_prefix}{self._counter:03d}"
        p = _Person(tag=tag, aid=None, walk=cr.walk_speed(self.rng), radius=cr.radius(self.rng),
                    patience=cr.patience(self.rng), plan=plan, offset=cr.jitter_offset(self.rng))
        g = self.gait_rng
        p.lookahead = g.uniform(*LOOKAHEAD_RANGE)
        p.sway, p.sway_hz, p.sway_ph = g.uniform(*SWAY_M), g.uniform(*SWAY_HZ), g.uniform(0.0, 2.0 * math.pi)
        self.people[tag] = p
        return p

    def _arrive(self, room: int = 1) -> int:
        """A solo person or a group arrives (at most `room` people); how many people that is, 0 when the door is blocked."""
        if self._next_door is None:
            self._next_door = (self._entries[0] if len(self._entries) == 1
                               else self.rng.choices(self._entries, weights=self._entry_w)[0])
        found = self._entry_spot(self._next_door)
        if found is None:
            return 0
        spot, door = found
        if self._size is None:
            self._size = cr.group_size(self.rng)
        self._size = min(self._size, self.target)  # a group bigger than the whole target comes in cut to it
        if self._size > room and self.time >= self._wave_end:
            return 0  # after the wave a group that fits the target waits outside until there is room for all of it
        size, self._size, self._next_door = min(self._size, room), None, None
        intent = cr.intention(self.rng, pitch=self.venue.pitch_booth in self._booths)  # no Startup Alley: no pitch
        p = self._new_person(self._choose_booths(intent))
        p.intent, p.door = intent, door
        try:
            p.aid = self._add_agent(spot, p)
        except RuntimeError:
            del self.people[p.tag]
            self._counter -= 1
            return 0
        self._next_leg(p, browse=False)
        if size > 1:
            p.group = p.tag
            for _ in range(size - 1):  # members share the leader's plan; they spawn one per tick
                m = self._new_person([])
                m.intent, m.door = intent, door
                r, a = self.rng.uniform(*SLOT_RADIUS), self.rng.uniform(math.pi / 2, 3 * math.pi / 2)
                m.group, m.phase, m.slot = p.tag, "follow", (r * math.cos(a), r * math.sin(a))
                p.members.append(m.tag)
                self._door_queue.append(m)
        return size

    def _spawn_member(self) -> None:
        """At most ARRIVALS_PER_TICK queued group members enter per tick (side by side), when a door spot is free."""
        for _ in range(ARRIVALS_PER_TICK * len(self._entries)):
            if not self._door_queue:
                return
            m = self._door_queue[0]
            found = self._entry_spot(m.door)   # the members come in by their leader's door (another if it is blocked)
            if found is None:
                return
            spot, m.door = found
            try:
                m.aid = self._add_agent(spot, m)
            except RuntimeError:
                return
            self._door_queue.pop(0)
            m.goal, m.path, m.ref_d, m.ref_t = spot, [spot], math.inf, self.time

    def _choose_booths(self, intent: str = "browser") -> list[str]:
        """The booths an arrival plans to visit, by its intention (popularity x a random interest picks which)."""
        weights = {b.id: max(b.popularity, 0.0) * self.rng.random() for b in self._booths.values()}
        plan = []
        if intent == "pitch" and self.venue.pitch_booth in self._booths:
            plan.append(self.venue.pitch_booth)  # the talk first, then maybe one more booth
            k = 1 + (1 if self.rng.random() < cr.PITCH_EXTRA_PROB else 0)
        else:
            k = self.rng.randint(*cr.INTENTIONS[intent]["booths"])
        k = min(max(k, 1), len(self._booths))
        for _ in range(k):
            ids = [i for i in weights if i not in plan and weights[i] > 0]
            if not ids:
                break
            plan.append(self.rng.choices(ids, weights=[weights[i] for i in ids])[0])
        return plan

    def _update(self, p: _Person) -> None:
        pos = self._pos(p.aid)
        if p.phase in STANDING or p.phase == "stop":
            p.still_pos = None
        if p.group not in (None, p.tag) and p.group not in self.people:
            p.group = None  # the leader is gone: carry on alone
        if p.phase == "follow":
            self._follow(p, pos)
            return
        if p.phase == "gather":
            self._gather(p)
            return
        if p.phase == "stay":
            if p.stay_until == math.inf and p.group in (None, p.tag):
                self._all_in(p)  # also a leader whose last member was dropped: its stay starts counting
            if self.time >= p.stay_until:
                booth = p.booth
                self._end_stay(p)
                for m in self._members(p):
                    if m.phase == "stay" or m.phase == "drift" or (m.phase == "walk" and m.booth == booth):
                        if m.phase == "stay":  # the whole group leaves the booth in the same tick
                            self._end_stay(m)
                        m.booth = None  # a member off on its own (drifting, or on its way back) joins in too
                        m.phase, m.path, m.route_t, m.follow_t, m.ref_d = "follow", [], -math.inf, 0.0, math.inf
                self._next_leg(p)
            else:
                self._shuffle(p, in_strip=True)
            return
        if p.phase == "stop":
            if self.time >= p.stop_until:
                p.phase = "walk"
                self._route(p, p.goal)
            return
        if p.phase in ("look", "chat"):
            if self.time >= p.until:
                p.phase, p.shuffle_to = "walk", None
                self._route(p, p.goal)
            return
        if p.phase == "drift":
            self._drift(p, pos)
            return
        if p.phase == "wait":
            if self._wait(p, pos):
                return
        elif p.phase == "walk":
            if p.group not in (None, p.tag) and self._member_stuck(p, pos, p.goal):
                return
            if self._roll_stops(p, pos) or self._turn_back(p, pos) or self._look_around(p, pos):
                return
        d = math.dist(pos, p.goal)
        if d < (LEAVE_REACHED if p.phase == "leave" else REACHED) and not self._short_of_strip(p, pos):
            self._reached(p, pos)
            return
        if d < p.best - 0.1:
            p.best, p.progress_t = d, self.time
        elif self.time - p.progress_t > STUCK_S:
            self._unstick(p, pos)
            return
        if p.still_pos is None or math.dist(pos, p.still_pos) >= 0.15:  # jostled in place without getting anywhere
            p.still_pos, p.still_t = tuple(pos), self.time
        elif self.time - p.still_t > STUCK_S:
            p.still_pos = None
            self._unstick(p, pos)
            return
        if self._occupied_waypoint(p, pos):
            return
        self._replan_if_blocked(p, pos)
        if len(p.path) > 1 and math.dist(pos, p.path[0]) < WAYPOINT_REACHED:
            p.path.pop(0)
            self.sim.agent(p.aid).target = p.path[0]

    def _short_of_strip(self, p: _Person, pos) -> bool:
        """Close to the standing goal but still outside the strip: keep walking in before standing."""
        return p.phase == "walk" and p.booth is not None and not _in_area(self._booths[p.booth], *pos)

    def _occupancy(self, booth_id: str) -> int:
        """People using the booth: walking to it, standing at it, or paused on the way (a stop keeps the slot)."""
        return sum(1 for q in self.people.values() if q.booth == booth_id and q.phase in ("walk", "stay") + PAUSED)

    def _full(self, booth: Booth, p: _Person) -> bool:
        """No room for p (and its group) at the booth; an empty booth always takes a group."""
        n = self._occupancy(booth.id)
        return n > 0 and n + 1 + sum(1 for t in p.members if t in self.people) > booth_capacity(booth)

    def _wait(self, p: _Person, pos) -> bool:
        """One tick of a person waiting at a full booth; True when nothing else is needed this tick."""
        booth = self._booths[p.booth]
        if not self._full(booth, p):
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
        if p.group not in (None, p.tag) or self._in_entry(pos) or self._in_aisle(pos):
            return False  # followers never stop on their own, and nobody pauses in the doorway; the roll waits until they are further in
        for b in self._browse.near(*pos):        # in venue order, like every booth; the others are out of reach
            if b.id in p.rolled or b.id == p.booth or b.area.distance_outside(*pos) > cr.BROWSE_ZONE_M:
                continue
            p.rolled.add(b.id)
            if (p.back is None and b.id not in p.plan and b.id not in p.visited
                    and self.rng.random() < cr.TURN_BACK_PROB):  # passed it, then thinks better of it
                p.back = (b.id, self.time + self.rng.uniform(*cr.TURN_BACK_AFTER_S))
                continue
            if self.rng.random() < cr.STOP_PROB:
                secs = cr.stop_duration(self.rng)
                p.phase, p.stop_until, p.shuffle_to = "stop", self.time + secs, None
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
            if self._members(p):
                p.phase, p.stay_start, p.shuffle_to = "gather", self.time, None  # wait at the door for the members
                self.sim.agent(p.aid).target = tuple(pos)
            else:
                self._remove(p)
        elif p.booth is not None:
            self._stay(p, pos)
        else:
            self._next_leg(p, browse=False)

    def _unstick(self, p: _Person, pos) -> None:
        booth = self._booths.get(p.booth) if p.booth else None
        p.stucks += 1
        if (p.phase == "walk" and booth is not None and _in_area(booth, *pos)
                and booth.area.x0 + 0.1 <= pos[0] <= booth.area.x1 - 0.1 and booth.area.y0 + 0.1 <= pos[1] <= booth.area.y1 - 0.1):
            self._stay(p, pos)  # close enough: stand here (a neighbour's push must not take them out of the strip)
        elif p.phase == "leave":
            self._nudge(p, self._leave_point(p))
        elif p.phase == "wait" and booth is not None:
            spot = self._queue_spot(booth, p)
            if spot is None:
                self._next_leg(p, browse=False)  # nowhere to queue: move on
            else:
                self._route(p, spot)
        elif booth is not None:
            if p.stucks >= 2 and p.group in (None, p.tag):  # the way stays blocked: give the booth up
                gave_up = p.gave_up + 1
                if gave_up >= GIVE_UP_LEAVE:  # blocked again and again: go home
                    p.plan = []
                self._next_leg(p, browse=False)
                p.gave_up = gave_up
            else:
                self._nudge(p, self._standing_point(booth, ignore=p.tag))
        else:
            self._next_leg(p, browse=False)

    def _nudge(self, p: _Person, goal: tuple[float, float]) -> None:
        """Route to goal, first stepping aside to a free spot 0.8-1.5 m away: breaks a deadlock in a dense crowd."""
        self._route(p, goal)
        pos = self._pos(p.aid)
        for _ in range(8):
            r, a = self.rng.uniform(*NUDGE_M), self.rng.uniform(0.0, 2 * math.pi)
            cand = (pos[0] + r * math.cos(a), pos[1] + r * math.sin(a))
            if self.safe.contains(Point(cand)) and not self._in_entry(cand) and self._is_free(cand, ignore=p.tag):
                p.path.insert(0, cand)
                self.sim.agent(p.aid).target = cand
                return

    def _stay(self, p: _Person, pos) -> None:
        p.phase, p.gave_up = "stay", 0
        p.stay_start = self.time
        if p.booth is not None:
            p.visited.add(p.booth)
        if p.group in (None, p.tag):
            p.stay_dwell = self._dwell(p)
            # a group's dwell starts once every member is in (see _all_in)
            p.stay_until = math.inf if self._members(p) else self._stay_end(p)
        else:
            p.stay_until = math.inf  # members end their stay with the leader
        spot = self._inside_strip(p, pos)
        self._start_standing(p, spot)
        self.sim.agent(p.aid).target = spot

    def _inside_strip(self, p: _Person, pos) -> tuple[float, float]:
        """Where to stand: here, or a little further in when here is within STAND_INSET of the strip's edge (neighbours push)."""
        booth = self._booths.get(p.booth) if p.booth else None
        if booth is not None:
            a = booth.area
            cand = (min(max(pos[0], a.x0 + STAND_INSET), a.x1 - STAND_INSET), min(max(pos[1], a.y0 + STAND_INSET), a.y1 - STAND_INSET))
            if math.dist(cand, pos) < 0.4 and _in_area(booth, *cand) and self.safe.contains(Point(cand)):
                return cand
        return tuple(pos)

    def _end_stay(self, p: _Person) -> None:
        if p.booth is not None:
            self._finished.append((p.tag, p.booth, self.time - p.stay_start))
        p.booth = None
        p.phase = "walk"

    def _next_leg(self, p: _Person, browse: bool = True) -> None:
        p.stucks = 0
        if not p.plan:
            self._leave(p)
            return
        p.phase = "walk"
        if browse and self.rng.random() < cr.INTENTIONS[p.intent]["wander"]:
            p.booth = None
            self._route(p, self._random_point())
            return
        # the first planned booth with room; when every one is full, queue for the first
        i = next((k for k, b in enumerate(p.plan) if not self._full(self._booths[b], p)), 0)
        booth = self._booths[p.plan.pop(i)]
        p.booth = booth.id
        if self._full(booth, p):  # full: queue nearby until room or patience ends
            spot = self._queue_spot(booth, p)
            if spot is None:  # nowhere to queue: skip this booth
                self._next_leg(p, browse=False)
                return
            p.phase, p.anchor, p.wait_until = "wait", None, self.time + p.patience
            self._route(p, spot)
            return
        self._route(p, self._standing_point(booth, ignore=p.tag))

    def _leave(self, p: _Person, exit: int | None = None) -> None:
        p.phase = "leave"
        p.booth = None
        p.exit = exit if exit is not None else self._choose_exit(p)
        for t in list(p.members):  # the whole group leaves
            m = self.people.get(t)
            if m is None:
                continue
            if m.aid is None:  # still queued at the door: never comes in
                self._drop_queued(m)
                continue
            if m.phase == "stay":
                self._end_stay(m)
            self._leave(m, p.exit)   # by the leader's exit
        if p.aid is not None:
            self._route(p, self._leave_point(p))
        else:
            p.goal = self._leave_point(p)

    # ------------------------------------------------------------ intentions and lively behaviours

    def _dwell(self, p: _Person) -> float:
        """How long p's unit stands at its booth: the talk for a pitch listener at Startup Alley, else by intention."""
        if p.intent == "pitch" and p.booth == self.venue.pitch_booth:
            end = self._talk_end()
            if end is not None:
                return max(cr.DWELL_MIN, end - self.time)
        return cr.intent_dwell(self.rng, p.intent)

    def _stay_end(self, p: _Person) -> float:
        if p.intent == "pitch" and p.booth == self.venue.pitch_booth:
            end = self._talk_end()   # stays until the end of the talk (the next one if this one is nearly over)
            if end is not None:
                return end
        return self.time + p.stay_dwell

    def _talk_end(self) -> float | None:
        """When the talk a pitch listener now stays for ends (sim time); None: no talk on or soon, an ordinary stop.
        The schedule counts from the start of this run, so it agrees with the "Now speaking" panel."""
        if self.timetable is None:
            return cr.talk_end(self.time)
        end = self.timetable.talk_end(self.time - self._t0)
        return None if end is None else end + self._t0

    def _free_to_pause(self, p: _Person, pos) -> bool:
        """A solo person or leader walking, outside the doorway and the entry aisle (the way in stays clear)."""
        return (p.phase == "walk" and p.group in (None, p.tag) and p.aid is not None
                and not self._in_entry(pos) and not self._in_aisle(pos))

    def _look_around(self, p: _Person, pos) -> bool:
        """Now and then a walker pauses 2-6 s to look around (browsers often, goal-directed people rarely)."""
        rate = cr.INTENTIONS[p.intent]["look"] / 60.0
        if not self._free_to_pause(p, pos) or math.dist(pos, p.goal) < 1.0 or self.rng.random() >= rate * self.dt:
            return False
        secs = self.rng.uniform(*cr.LOOK_S)
        p.phase, p.until, p.shuffle_to = "look", self.time + secs, None
        self.sim.agent(p.aid).target = tuple(pos)
        self.looks.append((p.tag, self.time, secs))
        return True

    def _turn_back(self, p: _Person, pos) -> bool:
        """A walker who passed a booth a few seconds ago goes back to it (its current booth waits in the plan)."""
        if p.back is None or self.time < p.back[1] or p.group not in (None, p.tag):
            return False
        bid, p.back = p.back[0], None
        booth = self._booths[bid]
        if bid == p.booth or self._full(booth, p) or self._in_entry(pos):
            return False
        if p.booth is not None:
            p.plan.insert(0, p.booth)
        p.booth = bid
        self._route(p, self._standing_point(booth, ignore=p.tag))
        self.turn_backs.append((p.tag, bid, self.time))
        return True

    def _lively(self) -> None:
        """Once a second: two walkers who meet may stop to chat; a group member standing with its group may drift off."""
        walkers = []
        for p in self.people.values():
            if p.aid is None:
                continue
            pos = tuple(self._pos(p.aid))
            if (self._free_to_pause(p, pos) and p.cmd > 0.2 and p.chats < (2 if p.intent == "social" else 1)
                    and not any(b.area.contains(*pos) for b in self._booths.values())):
                walkers.append((p, pos))
            elif p.phase == "stay" and p.group not in (None, p.tag):
                self._maybe_drift(p, pos)
        for i, (a, pa) in enumerate(walkers):
            if a.phase != "walk":
                continue
            for b, pb in walkers[i + 1:]:
                if b.phase != "walk" or math.dist(pa, pb) > cr.CHAT_M:
                    continue
                w = (cr.INTENTIONS[a.intent]["chat"] + cr.INTENTIONS[b.intent]["chat"]) / 2
                if self.rng.random() < cr.CHAT_RATE * w:
                    self._chat(a, pa, b, pb)
                    break

    def _chat(self, a: _Person, pa, b: _Person, pb) -> None:
        """a and b stop and chat for 20-90 s, each stepping towards the other to stand about 0.6 m apart."""
        secs = self.rng.uniform(*cr.CHAT_S)
        d = max(1e-6, math.dist(pa, pb))
        ux, uy = (pb[0] - pa[0]) / d, (pb[1] - pa[1]) / d
        mid = ((pa[0] + pb[0]) / 2, (pa[1] + pb[1]) / 2)
        half = max(0.3, (a.radius + b.radius) / 2 + 0.1)
        for q, pos, sgn in ((a, pa, -1.0), (b, pb, 1.0)):
            q.phase, q.until, q.chats = "chat", self.time + secs, q.chats + 1
            spot = (mid[0] + sgn * ux * half, mid[1] + sgn * uy * half)
            if (math.dist(spot, pos) < d / 2 + 0.05 and self.safe.contains(Point(spot)) and not self._in_entry(spot)
                    and not self._in_aisle(spot) and self._is_free(spot, ignore=q.tag, margin=0.0)):
                q.shuffle_to = spot
                self.sim.agent(q.aid).target = spot
            else:
                q.shuffle_to = None
                self.sim.agent(q.aid).target = tuple(pos)
        self.chats.append((a.tag, b.tag, self.time, secs))

    def _maybe_drift(self, m: _Person, pos) -> None:
        """A member standing with its group wanders up to DRIFT_M off for 10-40 s (another booth, a look round)."""
        leader = self.people.get(m.group)
        if (leader is None or leader.aid is None or leader.phase != "stay" or leader.stay_until == math.inf
                or leader.stay_until - self.time < 15.0 or self.rng.random() >= cr.DRIFT_RATE):
            return
        until = min(self.time + self.rng.uniform(*cr.DRIFT_S), leader.stay_until - 3.0)
        if until - self.time < 5.0:
            return
        spot = None
        for b in self._booths.values():
            if b.id != leader.booth and b.area.distance_outside(*pos) <= cr.DRIFT_M - 0.5:
                cand = self._standing_point(b, ignore=m.tag)
                if math.dist(cand, pos) <= cr.DRIFT_M and self._is_free(cand, ignore=m.tag):
                    spot = cand
                    break
        for _ in range(8 if spot is None else 0):
            r, a = self.rng.uniform(1.5, cr.DRIFT_M), self.rng.uniform(0.0, 2 * math.pi)
            cand = (pos[0] + r * math.cos(a), pos[1] + r * math.sin(a))
            if (self.safe.contains(Point(cand)) and not self._in_entry(cand) and not self._in_aisle(cand)
                    and self._is_free(cand, ignore=m.tag)):
                spot = cand
                break
        if spot is None:
            return
        self._end_stay(m)
        m.phase, m.drift_until = "drift", until
        m.ref_d, m.ref_t = math.inf, self.time  # the member stuck clock starts now, not when it last walked
        self._route(m, spot)
        self.drifts.append((m.tag, self.time, until - self.time))

    def _drift(self, p: _Person, pos) -> None:
        """A drifting member: walk to its spot and stand; back to the group when the time is up or the group moves on."""
        leader = self.people.get(p.group) if p.group else None
        if leader is None or leader.aid is None:  # the group is gone: carry on alone
            p.phase, p.group = "walk", None
            self._next_leg(p)
            return
        if self._member_stuck(p, pos, p.goal):  # cannot get anywhere: drops out of the group like any member
            return
        if self.time >= p.drift_until or leader.phase != "stay":
            if leader.phase == "stay" and leader.booth is not None:
                p.phase, p.booth, p.ref_d = "walk", leader.booth, math.inf  # rejoin the group at its booth
                self._route(p, self._standing_point(self._booths[p.booth], ignore=p.tag))
            else:
                p.phase, p.path, p.route_t, p.follow_t, p.ref_d = "follow", [], -math.inf, 0.0, math.inf
            return
        agent = self.sim.agent(p.aid)
        if math.dist(pos, p.goal) < REACHED:
            p.path = [p.goal]
            agent.target = p.goal
        elif len(p.path) > 1 and math.dist(pos, p.path[0]) < WAYPOINT_REACHED:
            p.path.pop(0)
            agent.target = p.path[0]

    # ------------------------------------------------------------ groups

    def groups(self) -> dict[str, list[str]]:
        """Each leader's tag -> its members' tags (groups that still have members)."""
        return {p.tag: [t for t in p.members if t in self.people] for p in self.people.values()
                if p.members and any(t in self.people for t in p.members)}

    def _members(self, leader: _Person) -> list[_Person]:
        """The leader's members that are in the room (spawned)."""
        return [m for t in leader.members if (m := self.people.get(t)) is not None and m.aid is not None]

    def _member_lags(self, leader: _Person, pos) -> bool:
        return any(math.dist(self._pos(m.aid), pos) > cr.FOLLOW_M for m in self._members(leader))

    def _follow_speed(self, p: _Person, pos) -> float:
        leader = self.people.get(p.group)
        if leader is None or leader.aid is None:
            return 0.0
        gap = math.dist(pos, p.goal)
        if gap > CATCH_UP_M:  # a little behind its slot: catch up
            return min(cr.WALK_MAX, max(p.walk, leader.cmd) * FOLLOW_CATCH_UP)
        if leader.cmd < 0.05:  # the leader is standing: settle into the slot
            return 0.0 if gap <= 0.1 else min(cr.BROWSE_FACTOR * p.walk, max(cr.BRAKE_FLOOR, 2.0 * gap))
        hx, hy = p.slot_heading or leader.heading
        behind = (p.goal[0] - pos[0]) * hx + (p.goal[1] - pos[1]) * hy  # < 0: ahead of the slot
        top = min(cr.WALK_MAX, max(p.walk, leader.cmd) * FOLLOW_CATCH_UP)
        return max(0.0, min(top, leader.cmd + FOLLOW_GAIN * behind))

    def _follow(self, p: _Person, pos) -> None:
        """A member's tick while it follows its leader: keep to its slot, join the leader at a booth, drop out if stuck."""
        leader = self.people.get(p.group)
        if leader is None or leader.aid is None:
            return
        if leader.phase == "stay" and leader.booth is not None and leader.stay_until == math.inf:  # the group is at a booth: stand there too
            p.phase, p.booth, p.ref_d = "walk", leader.booth, math.inf
            self._route(p, self._standing_point(self._booths[p.booth], ignore=p.tag))
            return
        lead = tuple(self._pos(leader.aid))
        hx, hy = lead[0] - leader.heading_from[0], lead[1] - leader.heading_from[1]
        if math.hypot(hx, hy) > HEADING_STEP_M:  # the way the leader has actually been walking
            leader.heading = (hx / math.hypot(hx, hy), hy / math.hypot(hx, hy))
            leader.heading_from = lead
        dt = max(0.0, self.time - p.aim_t)
        p.aim_t = self.time
        p.slot_heading = _turn_towards(p.slot_heading or leader.heading, leader.heading, SLOT_TURN_RAD_S * dt)
        (hx, hy), (u, v) = p.slot_heading, p.slot
        slot = self._snap(lead[0] + u * hx - v * hy, lead[1] + u * hy + v * hx)
        p.goal = slot
        off = (slot[0] - lead[0], slot[1] - lead[1])
        if p.aim_off is None or dt > 1.0:
            p.aim_off = off
        else:  # low-pass of the slot's offset from the leader: it eases when the slot swings or is snapped, yet the
            k = 1.0 - math.exp(-dt / SLOT_EASE_S)   # aim still moves with the leader (no lag behind a walking leader)
            p.aim_off = (p.aim_off[0] + (off[0] - p.aim_off[0]) * k, p.aim_off[1] + (off[1] - p.aim_off[1]) * k)
        p.aim = (lead[0] + p.aim_off[0], lead[1] + p.aim_off[1])
        if not self.safe.covers(Point(p.aim)):  # eased across a table corner: back onto the safe area
            p.aim = self._snap(*p.aim)
        if self._member_stuck(p, pos, slot):
            return
        gap = math.dist(pos, slot)
        if p.still_pos is None or math.dist(pos, p.still_pos) >= 0.15 or not 0.5 <= gap <= cr.FOLLOW_M:
            p.still_pos, p.still_t = tuple(pos), self.time
        agent = self.sim.agent(p.aid)
        if self.time >= p.follow_t:
            p.follow_t = self.time + FOLLOW_TICK_S
            if math.dist(pos, lead) <= FAR_M and self.safe.covers(LineString([tuple(pos), p.aim])):
                p.path = [p.aim]
            elif self.time >= p.route_t + 1.0:  # far or round a table: route at most once a second
                p.route_t = self.time
                self._route(p, slot)
        if len(p.path) == 1 and math.dist(pos, lead) <= FAR_M:  # walking straight to the slot: follow the eased aim
            p.path[0] = p.aim
            agent.target = p.aim
        if len(p.path) > 1 and math.dist(pos, p.path[0]) < WAYPOINT_REACHED:
            p.path.pop(0)
            agent.target = p.path[0]

    def _member_stuck(self, p: _Person, pos, target) -> bool:
        """A member more than FOLLOW_M from where it should be, without moving 0.1 m for MEMBER_STUCK_S, drops out."""
        d = math.dist(pos, target)
        if d <= cr.FOLLOW_M or d < p.ref_d - 0.1:  # close enough, or 0.1 m closer than before: not stuck
            p.ref_d, p.ref_t = d, self.time
            return False
        if self.time - p.ref_t < cr.MEMBER_STUCK_S:
            return False
        leader = self.people.get(p.group)
        plan = list(leader.plan) if leader is not None else []
        self._unlink(p)
        p.plan = plan
        if p.phase in ("follow", "drift"):
            p.phase = "walk"
        self._next_leg(p)
        return True

    def _unlink(self, m: _Person) -> None:
        """Take a member out of its leader's group (it becomes solo); the leader goes solo when none are left."""
        leader = self.people.get(m.group)
        m.group, m.ref_d = None, math.inf
        if leader is not None and m.tag in leader.members:
            leader.members.remove(m.tag)
            if not leader.members and leader.phase != "gather":
                leader.group = None

    def _all_in(self, leader: _Person) -> None:
        """The leader's stay starts counting once every spawned member is standing at the booth."""
        members = self._members(leader)
        if all(m.phase == "stay" and m.booth == leader.booth for m in members):
            leader.stay_until = self._stay_end(leader)
            for q in [leader] + members:
                q.stay_start = self.time

    def _gather(self, p: _Person) -> None:
        """A leader at the door waits (standing beside it) until its members have left."""
        if not self._members(p) or self.time - p.stay_start > GATHER_MAX_S:
            for m in self._members(p):
                m.group = None
            p.members = []
            self._remove(p)

    def _remove(self, p: _Person) -> None:
        self.sim.mark_agent_for_removal(p.aid)
        del self.people[p.tag]
        self._left.append(p.tag)
        if p.group not in (None, p.tag):
            self._unlink(p)

    def _drop_queued(self, m: _Person) -> None:
        self._door_queue.remove(m)
        del self.people[m.tag]
        self._unlink(m)

    def _detach(self, p: _Person, spot) -> None:
        """place(): the dragged person leaves its group. A leader's first spawned member takes over."""
        if p.group is None:
            return
        if p.group != p.tag:  # a member
            leader = self.people.get(p.group)
            plan = list(leader.plan) if leader is not None else []
            if p in self._door_queue:
                self._door_queue.remove(p)
            self._unlink(p)
            p.plan = plan
            if p.phase in ("follow", "drift"):
                p.phase, p.goal = "walk", spot
            return
        heirs = [self.people[t] for t in p.members if t in self.people]
        new = next((m for m in heirs if m.aid is not None), None)
        for m in heirs:
            if m is not new and m.aid is None:  # still queued and nobody to follow: never comes in
                self._drop_queued(m)
        p.group, p.members = None, []
        if p.phase == "gather":
            p.phase = "leave"
        if new is None:
            return
        rest = [m.tag for m in heirs if m is not new and m.tag in self.people]
        new.group, new.members, new.plan, new.stay_dwell = (new.tag if rest else None), rest, list(p.plan), p.stay_dwell
        for t in rest:
            self.people[t].group = new.tag
        if new.phase == "follow":  # the group was walking: the heir carries on where the leader was heading
            if p.phase == "wait":
                new.phase, new.booth, new.wait_until, new.anchor = "wait", p.booth, p.wait_until, None
                self._route(new, p.goal)
            else:
                new.phase, new.booth = "walk", p.booth
                self._route(new, self._standing_point(self._booths[p.booth], ignore=new.tag) if p.booth else p.goal)
        elif new.phase == "stay":
            new.stay_until = p.stay_until

    def _choose_exit(self, p: _Person) -> int:
        """The exit nearest along the walkable path from where p is (straight-line distance when it cannot route)."""
        if len(self._exits) == 1:
            return self._exits[0]
        if p.aid is None:   # not on the floor (pending re-add): straight-line nearest from where it will be
            where = self._pending.get(p.tag) or (self.venue.width / 2, self.venue.depth / 2)
            return min(self._exits, key=lambda i: self.venue.doors[i].distance(*where))
        start = self._pos(p.aid)
        frm = start if self.routing.is_routable(start) else self._snap(*start)
        best, best_d = self._exits[0], math.inf
        for i in self._exits:
            d = self.venue.doors[i]
            goal = d.point((d.a + d.b) / 2, CLEARANCE + 0.05)
            try:
                path = [frm] + list(self.routing.compute_waypoints(frm, goal))[1:]
                length = sum(math.dist(a, b) for a, b in zip(path, path[1:]))
            except RuntimeError:
                length = math.inf
            if length < best_d:
                best, best_d = i, length
        if not math.isfinite(best_d):
            best = min(self._exits, key=lambda i: self.venue.doors[i].distance(*start))
        return best

    def _exit_door(self, p: _Person) -> Door:
        if p.exit is None:
            p.exit = self._choose_exit(p)
        return self.venue.doors[p.exit]

    def _leave_point(self, p: _Person) -> tuple[float, float]:
        """The exit, or for a leader with members a spot at the wall beside it (keeps the doorway clear while it waits)."""
        if not any(t in self.people for t in p.members):
            return self._door_point(p)
        d = self._exit_door(p)
        for s in (d.b + 0.35, d.a - 0.35):
            spot = d.point(s, CLEARANCE + 0.05)
            if self.safe.contains(Point(spot)):
                return spot
        return self._door_point(p)

    def _route(self, p: _Person, goal: tuple[float, float]) -> None:
        p.goal = goal
        p.best, p.progress_t = math.inf, self.time
        if p.aid is None:
            return
        start = self._pos(p.aid)
        frm = start if self.routing.is_routable(start) else self._snap(*start)
        try:
            path = list(self.routing.compute_waypoints(frm, goal))[1:]
        except RuntimeError:
            path = []
        path = [self._jittered(w, p.offset) for w in path[:-1]] + path[-1:]
        if frm != start:  # pushed off the routable area (against a wall or table): step back onto it first,
            path.insert(0, frm)  # or the straight line to the first waypoint can run into a table corner
        p.path = path or [goal]
        self.sim.agent(p.aid).target = p.path[0]

    def _occupied_waypoint(self, p: _Person, pos) -> bool:
        """Someone stands (or has nearly stopped) on p's next waypoint: move the waypoint off them, or pick a new
        goal when it is the goal itself. True when p was re-routed."""
        wp = tuple(p.path[0] if p.path else p.goal)
        for q in self.people.values():
            if q is p or q.aid is None or not (q.slow or q.phase in STANDING):
                continue
            qp = self._pos(q.aid)
            need = p.radius + q.radius + GAP_MARGIN
            dq = math.dist(wp, qp)
            if dq >= need:
                continue
            if len(p.path) > 1:  # a corner of the route: step round the person standing on it
                base = math.atan2(wp[1] - qp[1], wp[0] - qp[0]) if dq > 1e-6 else math.atan2(pos[1] - qp[1], pos[0] - qp[0])
                for k in (0, 1, -1, 2, -2, 3, -3):
                    a = base + k * math.pi / 6
                    cand = (qp[0] + need * math.cos(a), qp[1] + need * math.sin(a))
                    if self._floor.contains(Point(cand)) and self._is_free(cand, ignore=p.tag, margin=0.0):
                        p.path[0] = cand
                        self.sim.agent(p.aid).target = cand
                        return False
                return False
            if math.dist(pos, wp) > 3.0:
                return False  # far off yet: they may have moved on by then
            if p.phase == "leave":
                self._route(p, self._leave_point(p))
                return True
            if p.phase == "walk" and p.booth is not None:
                self._route(p, self._standing_point(self._booths[p.booth], ignore=p.tag))
                return True
            return False
        return False

    def _replan_if_blocked(self, p: _Person, pos) -> None:
        """A mover that has not got closer to its waypoint for BLOCK_S re-plans round everyone (nearly) standing."""
        wp = tuple(p.path[0] if p.path else p.goal)
        d = math.dist(pos, wp)
        if p.blk_wp != wp or d < p.blk_d - BLOCK_M:
            p.blk_wp, p.blk_d, p.blk_t = wp, d, self.time
            return
        if self.time - p.blk_t < BLOCK_S or p.cmd < 0.2:
            return
        p.blk_d, p.blk_t = d, self.time
        path = self._crowd_path(pos, p.goal)
        if path:
            p.path = path
            p.blk_wp, p.blk_d = tuple(path[0]), math.dist(pos, path[0])
            self.sim.agent(p.aid).target = path[0]
        self._ask_way(p, pos, tuple(p.path[0] if p.path else p.goal))

    def _ask_way(self, p: _Person, pos, wp) -> None:
        """The nearest person standing right in front of blocked p steps just far enough aside for p to pass."""
        n = math.dist(pos, wp)
        if n < 0.05:
            return
        fx, fy = (wp[0] - pos[0]) / n, (wp[1] - pos[1]) / n
        best = None
        for q in self.people.values():
            if q is p or q.aid is None or q.phase not in STANDING or (q.phase == "wait" and q.anchor is None):
                continue
            qp = self._pos(q.aid)
            rx, ry = qp[0] - pos[0], qp[1] - pos[1]
            along, cross = rx * fx + ry * fy, fx * ry - fy * rx  # cross > 0: q is to p's left
            need = p.radius + q.radius + GAP_MARGIN
            if 0 < along < n + q.radius and abs(cross) < need and along <= need + 0.6 and (best is None or along < best[0]):
                best = (along, q, qp, cross, need)
        if best is None:
            return
        _, q, qp, cross, need = best
        booth = self._booths.get(q.booth) if q.phase == "stay" and q.booth else None
        own = 1.0 if cross >= 0 else -1.0
        for sgn in (own, -own):
            shift = need - abs(cross) if sgn == own else need + abs(cross)
            if shift > YIELD_MAX_M:
                continue
            cand = (qp[0] - sgn * fy * shift, qp[1] + sgn * fx * shift)
            if booth is not None and not _in_area(booth, *cand):
                continue
            if self._floor.contains(Point(cand)) and self._is_free(cand, ignore=q.tag, margin=0.0):
                q.shuffle_to = cand
                self.sim.agent(q.aid).target = cand
                return

    def _crowd_path(self, start, goal) -> list[tuple[float, float]] | None:
        """Waypoints from start to goal round everyone standing or nearly standing; None when there is no such way."""
        if self._crowd_routing is None or self.time - self._crowd_routing[0] >= CROWD_ROUTING_S:
            discs = [Point(self._pos(q.aid)).buffer(q.radius + cr.RADIUS_RANGE[1] - 0.03, quad_segs=3)
                     for q in self.people.values() if q.aid is not None and (q.slow or q.phase in STANDING)]
            area = _largest(self.safe.difference(shapely.union_all(discs))) if discs else self.safe
            inner = _largest(area.buffer(-SNAP_INSET)) if area.area > 0.5 else None
            engine = jps.RoutingEngine(area) if inner is not None and not inner.is_empty else None
            self._crowd_routing = (self.time, engine, area, inner)
        _, engine, area, inner = self._crowd_routing
        if engine is None:
            return None
        ends = []
        for pt, reach in ((start, 0.6), (goal, 1.0)):
            pt = tuple(pt)
            if engine.is_routable(pt):
                ends.append(pt)
                continue
            near = nearest_points(inner, Point(pt))[0].coords[0]
            if math.dist(near, pt) > reach or not engine.is_routable(near):
                return None
            ends.append(near)
        try:
            path = list(engine.compute_waypoints(ends[0], ends[1]))[1:]
        except RuntimeError:
            return None
        if ends[0] != tuple(start):  # step onto the free floor first
            path.insert(0, ends[0])
        if ends[1] != tuple(goal):
            path.append(tuple(goal))
        return path or None

    # ------------------------------------------------------------ geometry helpers

    def _snap(self, x: float, y: float) -> tuple[float, float]:
        """The nearest point of the safe area, a hair inside it (so the router accepts it)."""
        pt = Point(x, y)
        if self.safe.contains(pt):
            return (x, y)
        return nearest_points(self._inner, pt)[0].coords[0]

    def _is_free(self, spot, ignore: str | None, radius: float | None = None, margin: float = GAP_MARGIN) -> bool:
        """True when a person of `radius` at `spot` clears every other agent (and pending spot) by r_a + r_b + margin."""
        if radius is None:
            radius = self.people[ignore].radius if ignore in self.people else cr.RADIUS_RANGE[1]
        for p in self.people.values():
            if p.tag == ignore:
                continue
            other = self._pos(p.aid) if p.aid is not None else self._pending.get(p.tag)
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
        """The entry aisle: the walkway just inside a door, not counting a booth's own strip."""
        for d in self.venue.doors:
            u, dep = d.local(*pt)
            L = self.venue.width if d.wall in ("top", "bottom") else self.venue.depth
            lo, hi = (d.a - 0.4, d.b + 1.5) if (d.a + d.b) / 2 < L / 2 else (d.a - 1.5, d.b + 0.4)  # towards the room
            if dep < ENTRY_DEPTHS[-1] + 1.2 and lo <= u <= hi:
                return not any(b.area.contains(*pt) for b in self._booths.values())
        return False

    def _in_entry(self, pt) -> bool:
        """A doorway zone: arrivals appear here and leavers go out here, so nobody stops or queues in it."""
        for d in self.venue.doors:
            u, dep = d.local(*pt)
            if dep < ENTRY_DEPTHS[-1] + ENTRY_MARGIN_Y and d.a - ENTRY_MARGIN_X <= u <= d.b + ENTRY_MARGIN_X:
                return True
        return False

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
            cand = (self.rng.uniform(a.x0 - QUEUE_M, a.x1 + QUEUE_M), self.rng.uniform(a.y0 - QUEUE_M, a.y1 + QUEUE_M))
            if (self.safe.contains(Point(cand)) and 0.0 < a.distance_outside(*cand) <= QUEUE_M
                    and not self._in_entry(cand) and not self._in_aisle(cand) and self._is_free(cand, ignore=p.tag)):
                return cand
        return None

    def _standing_point(self, booth: Booth, ignore: str | None) -> tuple[float, float]:
        me = self.people[ignore].radius if ignore in self.people else cr.RADIUS_RANGE[1]
        taken = [(q.goal, q.radius) for q in self.people.values()
                 if q.tag != ignore and q.booth == booth.id and q.phase != "wait"]
        a = booth.area
        fallback = None
        for _ in range(40):
            cand = (self.rng.uniform(a.x0, a.x1), self.rng.uniform(a.y0, a.y1))
            if not _in_area(booth, *cand) or not self.safe.contains(Point(cand)):
                continue
            if (all(math.dist(cand, t) >= me + r + GAP_MARGIN for t, r in taken)
                    and self._is_free(cand, ignore=ignore, margin=0.0)):  # body clearance only: people stand close
                return cand  # (nobody's goal and nobody standing there now)
            fallback = fallback or cand
        return fallback or self._snap((a.x0 + a.x1) / 2, (a.y0 + a.y1) / 2)

    def _door_point(self, p: _Person | None = None) -> tuple[float, float]:
        """A point just inside p's exit (the first exit without p), across its width; a free one when someone stands
        on the drawn point."""
        d = self._exit_door(p) if p is not None else self.venue.doors[self._exits[0]]
        u, y = self.rng.uniform(d.a + CLEARANCE, d.b - CLEARANCE), CLEARANCE + 0.05
        if not self._is_free(d.point(u, y), ignore=None, margin=0.0):  # someone stands there: the nearest free spot along the door
            for k in sorted(range(5), key=lambda k: abs(d.a + CLEARANCE + (d.b - d.a - 2 * CLEARANCE) * k / 4 - u)):
                cand = d.point(d.a + CLEARANCE + (d.b - d.a - 2 * CLEARANCE) * k / 4, y)
                if self._is_free(cand, ignore=None, margin=0.0):
                    return cand
        return d.point(u, y)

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


def _turn_towards(cur: tuple[float, float], want: tuple[float, float], max_rad: float) -> tuple[float, float]:
    """Unit vector `cur` turned towards unit vector `want` by at most max_rad."""
    a, b = math.atan2(cur[1], cur[0]), math.atan2(want[1], want[0])
    d = (b - a + math.pi) % (2 * math.pi) - math.pi
    a += max(-max_rad, min(max_rad, d))
    return (math.cos(a), math.sin(a))


def _clamp_people(n: int) -> int:
    return max(PEOPLE_MIN, min(PEOPLE_MAX, int(n)))
