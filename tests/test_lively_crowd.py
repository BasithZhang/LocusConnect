"""Lively crowd (docs/superpowers/specs/2026-12-17-lively-crowd-planner-design.md §1-§3) and the crowd level ramp and
door move (2026-12-17-booths-privacy-crowd-level-door-design.md §3-§4): close bodies, intentions, aisle chats, turning
back, look-around pauses, pace drift, group drift and regroup, a gradual level change, the door right of the desk."""
import collections
import math
import random

import pytest

jps = pytest.importorskip("jupedsim")
from backend import crowd_metrics as cm  # noqa: E402
from backend import crowd_rules as cr  # noqa: E402
from backend.demo_venue import door_distance, load_venue  # noqa: E402
from backend.live_crowd import LiveCrowd  # noqa: E402

DT = 0.2


@pytest.fixture(scope="module")
def lively():
    """40 people, seed 5, 300 s, sampled every 0.2 s; also the finished stays with their end time."""
    crowd = LiveCrowd(load_venue(), people=40, seed=5)
    frames, finished, drift = [], [], {}
    for i in range(int(300 / DT)):
        crowd.step(DT)
        t = (i + 1) * DT
        frames.append((t, crowd.agents()))
        for tag, booth, secs in crowd.pop_finished():
            p = crowd.people.get(tag)
            finished.append((t, tag, booth, secs, p.intent if p else None, p is not None and p.group in (None, tag)))
        for p in crowd.people.values():
            drift.setdefault(p.tag, []).append(p.drift)
    return crowd, frames, finished, drift


def test_close_bodies_without_overlap(lively):
    """People stand shoulder to shoulder: many standing pairs closer than 0.5 m (centre to centre), none overlapping."""
    _, frames, _, _ = lively
    close = 0
    for _, agents in frames[::5]:
        standing = [a for a in agents if a.phase == "stay"]
        close += sum(1 for i, a in enumerate(standing) for b in standing[i + 1:] if math.hypot(a.x - b.x, a.y - b.y) < 0.5)
    assert close >= 50, close
    assert cm.overlaps(frames) == 0
    assert all(0.17 <= a.radius <= 0.21 for _, agents in frames[::50] for a in agents)


def test_no_teleport(lively):
    _, frames, _, _ = lively
    last = {}
    for t, agents in frames:
        for a in agents:
            if a.tag in last:
                assert math.hypot(a.x - last[a.tag][0], a.y - last[a.tag][1]) <= 0.3 * (DT / 0.05), (a.tag, t)
            last[a.tag] = (a.x, a.y)


def test_intention_shares():
    rng = random.Random(1)
    n = 20000
    counts = collections.Counter(cr.intention(rng) for _ in range(n))
    for name, spec in cr.INTENTIONS.items():
        assert abs(counts[name] / n - spec["share"]) < 0.015, (name, counts[name] / n)
    assert abs(sum(s["share"] for s in cr.INTENTIONS.values()) - 1.0) < 1e-9


def test_every_intention_shows_up_and_groups_share_one(lively):
    crowd, frames, _, _ = lively
    seen = {}
    for _, agents in frames:
        for a in agents:
            seen[a.tag] = (a.intent, a.group)
    assert set(i for i, _ in seen.values()) == set(cr.INTENTIONS)
    for tag, (intent, group) in seen.items():
        if group and group in seen:
            assert intent == seen[group][0]


def test_pitch_listeners_stay_for_the_talk(lively):
    _, _, finished, _ = lively
    talks = [(t, secs) for t, tag, booth, secs, intent, unit in finished
             if intent == "pitch" and booth == cr.PITCH_BOOTH and unit]
    assert len(talks) >= 3, talks
    for t, secs in talks:   # each ends when a talk ends, after at least PITCH_MIN_LEFT_S of it
        assert abs(t % cr.PITCH_CYCLE_S - cr.PITCH_TALK_S) <= DT + 1e-6, (t, secs)
        assert secs >= cr.PITCH_MIN_LEFT_S - 1


def test_talk_end_timetable():
    assert cr.talk_end(0.0) == cr.PITCH_TALK_S
    assert cr.talk_end(cr.PITCH_TALK_S - 10) == cr.PITCH_CYCLE_S + cr.PITCH_TALK_S   # nearly over: the next talk
    assert cr.talk_on(10.0) and not cr.talk_on(cr.PITCH_TALK_S + 5)


def test_aisle_chats_keep_the_door_clear(lively):
    crowd, frames, _, _ = lively
    v = load_venue()
    assert crowd.chats and all(cr.CHAT_S[0] <= s <= cr.CHAT_S[1] for *_, s in crowd.chats)
    chatting = [(t, a) for t, agents in frames for a in agents if a.phase == "chat"]
    assert chatting
    for t, a in chatting:
        assert door_distance(v, a.x, a.y) >= 1.4, (t, a.tag, a.x, a.y)
        assert not crowd._in_entry((a.x, a.y))


def test_turn_back_to_a_booth_passed(lively):
    crowd, _, finished, _ = lively
    assert crowd.turn_backs
    stood = {(tag, booth) for _, tag, booth, *_ in finished}
    assert any((tag, booth) in stood for tag, booth, _ in crowd.turn_backs)


def test_look_around_pauses(lively):
    crowd, _, _, _ = lively
    assert len(crowd.looks) >= 5
    assert all(cr.LOOK_S[0] <= s <= cr.LOOK_S[1] for _, _, s in crowd.looks)


def test_pace_drifts_within_range(lively):
    _, _, _, drift = lively
    values = [f for fs in drift.values() for f in fs]
    assert min(values) >= cr.PACE_DRIFT[0] and max(values) <= cr.PACE_DRIFT[1]
    long = [fs for fs in drift.values() if len(fs) > 300]
    assert long and all(max(fs) - min(fs) > 0.05 for fs in long)   # hurry and dawdle over a visit


def test_group_member_drifts_off_and_regroups(lively):
    crowd, frames, _, _ = lively
    assert crowd.drifts
    drifted = {tag for tag, _, _ in crowd.drifts}
    back = False
    for _, agents in frames:
        pos = {a.tag: a for a in agents}
        for a in agents:
            if a.tag in drifted and a.phase == "drift" and a.group in pos:
                assert math.hypot(a.x - pos[a.group].x, a.y - pos[a.group].y) <= cr.DRIFT_M + 3.0
    for tag, start, secs in crowd.drifts:   # later stood with the group again (same booth as its leader)
        for t, agents in frames:
            if t < start + secs:
                continue
            pos = {a.tag: a for a in agents}
            a = pos.get(tag)
            if a and a.group in pos and a.phase == "stay" and a.booth == pos[a.group].booth:
                back = True
                break
        if back:
            break
    assert back


def test_level_ramps_up_gradually_then_down():
    """Quiet -> Busy at the default Max people (100: 10 -> 50) streams in at the door in about 30-45 s (was 2-3 min:
    the user found it too slow), never as a wave; then -> Easy (25): people go home a unit at a time, in about
    30-45 s, never all at once."""
    levels = cr.level_counts(100)
    crowd = LiveCrowd(load_venue(), people=levels["quiet"], seed=2)
    crowd.step(60.0)
    crowd.set_people(levels["busy"])
    counts, reached = [crowd.level()], None
    for k in range(1, 61):                      # 60 s, one sample a second
        crowd.step(1.0)
        counts.append(crowd.level())
        if reached is None and counts[-1] >= levels["busy"] - 1:
            reached = k
    ups = [b - a for a, b in zip(counts, counts[1:])]
    assert max(ups) <= 8, counts                                   # a few side by side at the door, never a wave
    assert counts[10] < levels["busy"] - 10, counts                 # gradual: 10 s in, well short of the target
    assert reached is not None and 20 <= reached <= 50, (reached, counts)
    crowd.set_people(levels["easy"])
    downs, levels_down, done = [], [crowd.level()], None
    for k in range(1, 61):
        crowd.step(1.0)
        levels_down.append(crowd.level())
        if done is None and levels_down[-1] <= levels["easy"] + 1:
            done = k
    downs = [a - b for a, b in zip(levels_down, levels_down[1:])]
    assert max(downs) <= 4 * 3, levels_down                       # a few units (<= 4 people each) a second at most
    assert done is not None and 15 <= done <= 50, (done, levels_down)


def test_door_right_of_the_desk_and_people_use_it():
    v = load_venue()
    assert v.door == (7.5, 8.5)
    desk = next(o for o in v.obstacles if (o.x0, o.y0, o.x1, o.y1) == (3.5, 0.3, 5.5, 1.1))
    assert v.door[0] > desk.x1                  # facing the desk from inside the room, +x is the right
    crowd = LiveCrowd(v, people=12, seed=3)
    first, last = {}, {}
    for _ in range(int(240 / DT)):
        crowd.step(DT)
        for tag, x, y in crowd.positions():
            first.setdefault(tag, (x, y))
            last[tag] = (x, y)
        for tag in crowd.pop_left():
            # removed within LEAVE_REACHED (0.8 m) of its door point (0.35 m in), seen up to 0.2 s (<= 0.3 m) earlier
            assert door_distance(v, *last[tag]) <= 0.35 + 0.8 + 0.3, (tag, last[tag])
    assert first and all(door_distance(v, *xy) <= 1.7 for tag, xy in first.items())
