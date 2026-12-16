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
