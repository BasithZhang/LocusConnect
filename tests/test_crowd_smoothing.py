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
    # ... the person's own look-ahead (LOOKAHEAD_RANGE, was one LOOKAHEAD_M for everyone) ahead along the route
    assert lc.LOOKAHEAD_RANGE[0] <= p.lookahead <= lc.LOOKAHEAD_RANGE[1]
    assert math.dist(wp, aim) == pytest.approx(p.lookahead - 0.5)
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


def _gait_run(seconds=40.0, people=20, seed=12):
    crowd = LiveCrowd(load_venue(), people=people, seed=seed)
    rows = []   # (t, tag, tag position, body centre, orientation, pace)
    for _ in range(int(seconds / 0.1)):
        tagpos = {t: (x, y) for t, x, y in crowd.step(0.1)}
        for p in crowd.people.values():
            if p.aid is None or p.tag not in tagpos:
                continue
            a = crowd.sim.agent(p.aid)
            rows.append((crowd.time, p.tag, tagpos[p.tag], tuple(a.position), tuple(a.orientation), p.pace))
    return crowd, rows


def test_gait_sway_is_lateral_small_and_only_while_walking():
    crowd, rows = _gait_run()
    walking = standing = 0
    for _, _, tp, body, (ox, oy), pace in rows:
        off = (tp[0] - body[0], tp[1] - body[1])
        assert math.hypot(*off) <= lc.SWAY_M[1] + 0.002
        if math.isfinite(pace) and pace >= lc.SWAY_FULL_MPS:
            walking += 1
            n = math.hypot(ox, oy)
            assert abs(off[0] * ox / n + off[1] * oy / n) <= 0.002          # across the walking direction only
        elif math.isfinite(pace) and pace < 0.1:
            standing += 1
            assert math.hypot(*off) <= 0.002                                 # a standing person does not sway
    assert walking > 200 and standing > 50


def test_gait_sway_runs_at_the_step_frequency():
    crowd, rows = _gait_run()
    by_tag = {}
    for t, tag, tp, body, (ox, oy), pace in rows:
        n = math.hypot(ox, oy) or 1.0
        by_tag.setdefault(tag, []).append((t, (tp[0] - body[0]) * -oy / n + (tp[1] - body[1]) * ox / n,
                                           math.isfinite(pace) and pace >= lc.SWAY_FULL_MPS))
    rates = []
    for seq in by_tag.values():
        run = []
        for t, s, walking in seq + [(0, 0, False)]:
            if walking:
                run.append((t, s))
                continue
            if len(run) >= 20:                                              # 2 s or more of walking
                flips = sum(1 for a, b in zip(run, run[1:]) if (a[1] > 0) != (b[1] > 0))
                rates.append(flips / 2 / (run[-1][0] - run[0][0]))
            run = []
    assert rates
    rates.sort()
    assert lc.SWAY_HZ[0] - 0.4 <= rates[len(rates) // 2] <= lc.SWAY_HZ[1] + 0.4


def test_stride_fluctuates_the_walking_speed():
    crowd = LiveCrowd(load_venue(), people=10, seed=4)
    seen = []
    for _ in range(200):
        crowd.step(0.1)
        seen += [p.stride for p in crowd.people.values() if p.aid is not None]
    sd = (sum(v * v for v in seen) / len(seen)) ** 0.5
    assert 0.03 <= sd <= 0.09 and max(abs(v) for v in seen) <= 0.15


def test_walks_are_not_ruler_straight():
    """With the sway, the tag's heading keeps changing a little: few 0.1 s steps keep it within 2 deg/s."""
    _, rows = _gait_run(60.0)
    by_tag = {}
    for t, tag, tp, *_ in rows:
        by_tag.setdefault(tag, []).append((t, *tp))
    turns = []
    for tr in by_tag.values():
        for a, b, c in zip(tr, tr[1:], tr[2:]):
            v1 = math.hypot(b[1] - a[1], b[2] - a[2]) / 0.1
            v2 = math.hypot(c[1] - b[1], c[2] - b[2]) / 0.1
            if v1 > 0.3 and v2 > 0.3:
                h1, h2 = math.atan2(b[2] - a[2], b[1] - a[1]), math.atan2(c[2] - b[2], c[1] - b[1])
                turns.append(abs((h2 - h1 + math.pi) % (2 * math.pi) - math.pi) / 0.1)
    assert len(turns) > 300
    assert sum(1 for v in turns if math.degrees(v) < 2.0) / len(turns) < 0.1
