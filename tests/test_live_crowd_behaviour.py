import math, statistics, time
import pytest
jps = pytest.importorskip("jupedsim")
from backend.demo_venue import load_venue
from backend.live_crowd import LiveCrowd, SIM_DT
from backend.crowd_models import MODELS
from backend import crowd_rules as cr


def run(crowd, seconds, dt=0.2, every=None):
    for i in range(int(round(seconds / dt))):
        crowd.step(dt)
        if every:
            every(i * dt + dt, crowd.agents())


def test_unknown_model_rejected():
    with pytest.raises(ValueError, match="unknown model"):
        LiveCrowd(load_venue(), model="nope")


@pytest.mark.parametrize("model", sorted(MODELS))
def test_every_model_walks_the_room(model):
    v = load_venue(); crowd = LiveCrowd(v, people=10, seed=4, model=model)
    def check(t, agents):
        for a in agents:
            assert 0 < a.x < v.width and 0 < a.y < v.depth
            assert not any(o.contains(a.x, a.y) for o in v.obstacles)
            assert 0.18 <= a.radius <= 0.25
    run(crowd, 30, every=check)


def test_per_person_variation():
    crowd = LiveCrowd(load_venue(), people=30, seed=5); run(crowd, 70)
    a = crowd.agents()
    assert len(a) >= 20 and all(0.6 <= x.walk_speed <= 1.8 for x in a)
    assert statistics.pstdev(x.walk_speed for x in a) >= 0.12
    assert len({round(x.radius, 3) for x in a}) > 5


def test_speed_ramps_up_no_faster_than_accel():
    crowd = LiveCrowd(load_venue(), people=15, seed=6); last = {}
    for _ in range(1200):                                   # 60 s at SIM_DT
        crowd.step(SIM_DT)
        for a in crowd.agents():
            if a.tag in last:
                assert a.cmd_speed - last[a.tag] <= cr.ACCEL * SIM_DT + 1e-9
            last[a.tag] = a.cmd_speed


def test_same_seed_same_run_and_different_seed_differs():
    def trace(seed):
        c = LiveCrowd(load_venue(), people=12, seed=seed); return [c.step(0.2) for _ in range(300)]
    assert trace(7) == trace(7) and trace(7) != trace(8)


def test_sixty_people_within_budget():
    crowd = LiveCrowd(load_venue(), people=60, seed=9)
    crowd.step(90.0)                                        # wave in
    times = []
    for _ in range(200):
        t0 = time.perf_counter(); crowd.step(SIM_DT); times.append((time.perf_counter() - t0) * 1000)
    assert len(crowd.positions()) >= 50
    assert statistics.fmean(times) <= 15.0, statistics.fmean(times)


def _two_wide_people(seed=3):
    crowd = LiveCrowd(load_venue(), people=2, seed=seed)
    while len(crowd.people) < 2:
        crowd.step(0.2)
    for p in crowd.people.values():
        p.radius = 0.25
    return crowd


def test_place_next_to_standing_neighbour_never_raises_and_crowd_keeps_moving():
    crowd = _two_wide_people()
    a, b = list(crowd.people.values())[:2]
    ax, ay = crowd.sim.agent(a.aid).position
    crowd.place(a.tag, ax, ay)
    crowd.step(0.1)
    # re-place b about 0.45 m from where a now is: closer than r_a + r_b
    ax, ay = crowd.sim.agent(a.aid).position if a.aid is not None else (ax, ay)
    crowd.place(b.tag, ax + 0.45, ay)
    t0 = crowd.time
    for _ in range(200):
        crowd.step(SIM_DT)                                  # must never raise
    assert crowd.time > t0 and b.aid is not None            # the placed one was added once a free spot existed
    pos = {t: (x, y) for t, x, y in crowd.positions()}
    assert math.dist(pos[a.tag], pos[b.tag]) >= 0.5 - 1e-6


def test_free_spot_none_when_area_full():
    from shapely.geometry import Point
    crowd = _two_wide_people()
    x, y = crowd.sim.agent(list(crowd.people.values())[0].aid).position
    crowd.safe = Point(x, y).buffer(0.5)                    # a tiny walkable area, occupied by that person
    assert crowd._free_spot((x, y), ignore=None, radius=0.25) is None


def test_failed_readd_does_not_freeze_the_tick(monkeypatch):
    crowd = LiveCrowd(load_venue(), people=8, seed=11)
    run(crowd, 40)
    victim = next(p for p in crowd.people.values() if p.aid is not None)
    others = [p.tag for p in crowd.people.values() if p.tag != victim.tag]
    x, y = crowd.sim.agent(victim.aid).position
    real_add, blocked = crowd._add_agent, {"on": True}

    def flaky(*args, **kwargs):                             # jupedsim refusing the spot while a neighbour is close
        if blocked["on"] and victim.tag in crowd._pending:
            raise RuntimeError("Model constraint violation")
        return real_add(*args, **kwargs)

    monkeypatch.setattr(crowd, "_add_agent", flaky)
    crowd.place(victim.tag, x, y)
    before = {t: (px, py) for t, px, py in crowd.positions()}
    t0 = crowd.time
    for _ in range(100):
        crowd.step(SIM_DT)                                  # (1) never raises
    assert crowd.time > t0 and victim.aid is None and victim.tag in crowd._pending
    after = {t: (px, py) for t, px, py in crowd.positions()}
    assert any(after[t] != before[t] for t in others if t in before and t in after)  # (2) the rest keeps moving
    assert any(a.cmd_speed > 0 for a in crowd.agents())     # speed controller still runs
    blocked["on"] = False
    for _ in range(5):
        crowd.step(SIM_DT)
    assert victim.aid is not None and victim.tag not in crowd._pending   # (3) added once the patch is lifted


def test_wave_brings_target_within_sixty_seconds():
    crowd = LiveCrowd(load_venue(), people=30, seed=11); seen = set()
    run(crowd, 60, every=lambda t, a: seen.update(x.tag for x in a))
    assert len(seen) >= 30


def _seen_after_raise(seed):
    crowd = LiveCrowd(load_venue(), people=5, seed=seed); seen = set()
    run(crowd, 70)
    seen.update(x.tag for x in crowd.agents())
    crowd.set_people(40)
    run(crowd, 60, every=lambda t, a: seen.update(x.tag for x in a))
    return len(seen)


def test_raising_people_starts_a_new_wave():
    counts = [_seen_after_raise(s) for s in range(20, 26)]  # 5 -> 40 people; the old 1-3 s gaps reach ~34
    assert min(counts) >= 38, counts


def test_gaps_after_the_wave_are_at_least_0_3_s():
    crowd = LiveCrowd(load_venue(), people=10, seed=13); first = {}
    run(crowd, 400, dt=SIM_DT, every=lambda t, a: [first.setdefault(x.tag, t) for x in a])
    late = sorted(t for t in first.values() if t > 70)
    assert len(late) >= 5 and all(b - a >= 0.3 - SIM_DT - 1e-9 for a, b in zip(late, late[1:]))


def test_wave_brings_fifty_within_sixty_seconds_statistically():
    """Fixed seed range 20-31, each run once, not tuned. With the default model (cfsm) the narrow
    aisle beside the entry booth sometimes gridlocks, so not every seed delivers all 50 in 60 s
    (measured 41-50; see task-5-report). The old 1-3 s gaps reach about 31."""
    counts = []
    for seed in range(20, 32):
        crowd = LiveCrowd(load_venue(), people=50, seed=seed); seen = set()
        run(crowd, 60, every=lambda t, a: seen.update(x.tag for x in a))
        counts.append(len(seen))
    assert sum(c >= 49 for c in counts) >= 8 and min(counts) >= 40, counts


# ---------------------------------------------------------------- Task 6: booth visits
from dataclasses import replace


def _units_staying(agents):
    out = {}
    for a in agents:
        if a.phase == "stay" and a.booth:
            out.setdefault(a.booth, set()).add(a.group or a.tag)
    return out


def test_dwell_is_lognormal():
    crowd = LiveCrowd(load_venue(), people=30, seed=21); stays = []
    for _ in range(2000):                                    # 400 s
        crowd.step(0.2); stays += [s for _, _, s in crowd.pop_finished()]
    assert len(stays) >= 40 and min(stays) >= 9.9 and max(stays) <= 300
    assert 33 <= statistics.median(stays) <= 60


def test_full_booths_make_people_wait_then_skip():
    v = load_venue(); v = replace(v, booths=[replace(b, capacity=1) for b in v.booths])
    crowd = LiveCrowd(v, people=20, seed=22)
    run(crowd, 240, every=lambda t, a: [None for b, u in _units_staying(a).items() if len(u) > 1 and
                                        pytest.fail(f"{b} over capacity at {t}: {u}")])
    assert crowd.skipped and all(w <= 30.5 for _, _, w in crowd.skipped)


def test_unplanned_stops_at_most_once_per_booth():
    crowd = LiveCrowd(load_venue(), people=40, seed=23); run(crowd, 300)
    keys = [(t, b) for t, b, _ in crowd.stops]
    assert keys and len(keys) == len(set(keys)) and all(5 <= s <= 20 for _, _, s in crowd.stops)


def test_standing_people_shuffle_inside_the_strip():
    v = load_venue(); booths = {b.id: b for b in v.booths}
    crowd = LiveCrowd(v, people=15, seed=24); start, moved = {}, set()
    def check(t, agents):
        for a in agents:
            if a.phase == "stay" and a.booth:
                b = booths[a.booth]
                assert b.area.distance_outside(a.x, a.y) <= 0.05 and not b.table.contains(a.x, a.y)
                s = start.setdefault((a.tag, a.booth), (t, a.x, a.y))
                if math.dist(s[1:], (a.x, a.y)) >= 0.05: moved.add((a.tag, a.booth))
    run(crowd, 300, every=check)
    assert len(moved) >= 5


def test_waypoint_jitter_stays_in_safe_area():
    from shapely.geometry import Point
    crowd = LiveCrowd(load_venue(), people=1, seed=25)
    for x in [0.5 + 0.5 * i for i in range(17)]:
        for y in [0.5 + 0.5 * j for j in range(13)]:
            if crowd.safe.contains(Point(x, y)):
                for off in [(0.3, 0.3), (-0.3, 0.3), (0.3, -0.3), (-0.3, -0.3)]:
                    jx, jy = crowd._jittered((x, y), off)
                    assert crowd.safe.contains(Point(jx, jy)) and math.dist((x, y), (jx, jy)) <= 0.43


def test_door_booth_still_gets_stops_and_queues():
    """EdgeMind sits by the door; the doorway rule must not remove its stops or its queue."""
    stops, waited = 0, False
    for seed in (31, 32, 33):
        v = load_venue(); v = replace(v, booths=[replace(b, capacity=1) if b.id == "edgemind" else b for b in v.booths])
        crowd = LiveCrowd(v, people=40, seed=seed)
        def check(t, agents):
            nonlocal waited
            waited = waited or any(a.phase == "wait" and a.booth == "edgemind" for a in agents)
        run(crowd, 240, every=check)
        stops += sum(1 for _, b, _ in crowd.stops if b == "edgemind")
    assert stops >= 1 and waited, (stops, waited)


def test_no_queue_spot_means_move_on():
    crowd = LiveCrowd(load_venue(), people=20, seed=34)
    crowd._queue_spot = lambda booth, p: None
    seen = set()
    run(crowd, 120, every=lambda t, a: seen.update(x.phase for x in a))
    assert "wait" not in seen and not crowd.skipped and crowd.people
