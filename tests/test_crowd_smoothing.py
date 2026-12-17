"""Smooth walking in the live crowd: rounded route corners that keep the 0.3 m clearance, followers that ease
towards their slot, no full-speed pushing in a jam, and never a jump."""
import math

import pytest

jps = pytest.importorskip("jupedsim")
from shapely.geometry import LineString, Point  # noqa: E402

from backend import live_crowd as lc  # noqa: E402
from backend.demo_venue import load_venue  # noqa: E402
from backend.live_crowd import CLEARANCE, LiveCrowd, SIM_DT  # noqa: E402


def _walker(crowd):
    while not any(p.aid is not None and p.phase == "walk" for p in crowd.people.values()):
        crowd.step(0.2)
    return next(p for p in crowd.people.values() if p.aid is not None and p.phase == "walk")


def test_aim_rounds_an_open_corner():
    crowd = LiveCrowd(load_venue(), people=1, seed=3)
    p = _walker(crowd)
    # a right-angle corner on open floor: start -> wp (1.5 m east) -> nxt (1 m north), all inside the safe area
    corner = next((x, y) for x in [0.5 + 0.25 * i for i in range(40)] for y in [0.5 + 0.25 * j for j in range(30)]
                  if crowd.safe.buffer(-0.05).covers(LineString([(x - 1.5, y), (x, y), (x, y + 1.0)]).buffer(0.6)))
    wp, nxt = corner, (corner[0], corner[1] + 1.0)
    p.path = [wp, nxt]
    aim = crowd._aim(p, (wp[0] - 0.5, wp[1]))   # 0.5 m before the corner
    assert aim != wp
    assert LineString([wp, nxt]).distance(Point(aim)) < 1e-9   # on the next leg ...
    assert math.dist(wp, aim) == pytest.approx(lc.LOOKAHEAD_M - 0.5)   # ... LOOKAHEAD_M ahead along the route
    assert crowd._aim(p, (wp[0] - 1.5, wp[1])) == wp   # far from the corner: aims at the waypoint itself


def test_aim_never_cuts_into_the_clearance():
    """Every aim chord the crowd uses stays inside the safe area (CLEARANCE off walls and tables)."""
    crowd = LiveCrowd(load_venue(), people=40, seed=5)
    chords, cut = [], 0
    orig = crowd._aim

    def spy(p, pos):
        nonlocal cut
        aim = orig(p, pos)
        if aim != tuple(p.path[0]):
            cut += 1
            chords.append((tuple(pos), aim))
        return aim
    crowd._aim = spy
    crowd.step(90.0)
    assert cut > 100
    room = crowd.walkable
    for a, b in chords:
        assert crowd.safe.covers(LineString([a, b]))
        assert room.exterior.distance(Point(b)) >= CLEARANCE - 1e-6


def test_turn_towards_is_capped():
    h = lc._turn_towards((1.0, 0.0), (-1.0, 0.0), math.radians(6))
    assert math.degrees(math.atan2(h[1], h[0])) == pytest.approx(6.0, abs=1e-6) or \
        math.degrees(math.atan2(h[1], h[0])) == pytest.approx(-6.0, abs=1e-6)
    assert lc._turn_towards((1.0, 0.0), (0.0, 1.0), math.pi) == pytest.approx((0.0, 1.0))


def test_followers_ease_towards_their_slot():
    """Where a follower walks to moves a little each 0.05 s step, not in 0.25 s jumps. Before: p99 0.33 m and 2.3 %
    of steps over 0.2 m; now the target glides with the leader (p99 about 0.14 m, 0.6 % over 0.2 m)."""
    crowd = LiveCrowd(load_venue(), people=40, seed=31)
    last, jumps = {}, []
    for _ in range(int(150 / SIM_DT)):
        crowd.step(SIM_DT)
        for p in crowd.people.values():
            if p.aid is None or p.phase != "follow" or len(p.path) != 1:
                last.pop(p.tag, None)
                continue
            leader = crowd.people.get(p.group)
            if leader is None or leader.aid is None:
                continue
            t = tuple(crowd.sim.agent(p.aid).target)
            if p.tag in last:
                jumps.append(math.dist(t, last[p.tag]))
            last[p.tag] = t
    assert len(jumps) > 2000
    jumps.sort()
    assert jumps[int(0.99 * len(jumps))] <= 0.2, jumps[int(0.99 * len(jumps)):][:20]
    assert sum(1 for j in jumps if j > 0.2) / len(jumps) <= 0.01


def test_no_teleport_and_no_full_speed_push_in_a_jam():
    """Nobody moves more than 0.3 m in one step; someone hemmed in asks for at most its net pace + PACE_MARGIN."""
    crowd = LiveCrowd(load_venue(), people=60, seed=37)
    prev = {}
    for _ in range(int(120 / SIM_DT)):
        crowd.step(SIM_DT)
        for p in crowd.people.values():
            if p.aid is None:
                prev.pop(p.tag, None)
                continue
            pos = tuple(crowd.sim.agent(p.aid).position)
            if p.tag in prev:
                assert math.dist(pos, prev[p.tag]) <= 0.3
            prev[p.tag] = pos
            if p.pace != math.inf and p.phase != "follow":   # a follower may push to keep up with its group
                assert p.cmd <= max(0.2, p.pace + lc.PACE_MARGIN) + lc.SPEED_EPS
