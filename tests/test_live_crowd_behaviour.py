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
    crowd.step(90.0)                                        # wave in (Task 5)
    times = []
    for _ in range(200):
        t0 = time.perf_counter(); crowd.step(SIM_DT); times.append((time.perf_counter() - t0) * 1000)
    assert len(crowd.positions()) >= 40                     # needs Task 5 wave: raise to >= 50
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
