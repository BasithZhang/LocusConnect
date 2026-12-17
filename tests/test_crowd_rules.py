import math, random, statistics
from backend import crowd_rules as cr

def _many(f, n=20000, seed=1):
    rng = random.Random(seed); return [f(rng) for _ in range(n)]

def test_walk_speed_distribution():
    v = _many(cr.walk_speed)
    assert min(v) >= 0.6 and max(v) <= 1.8
    assert abs(statistics.fmean(v) - 1.25) < 0.02 and 0.18 < statistics.pstdev(v) < 0.21

def test_uniform_draws_in_range():
    assert all(0.17 <= r <= 0.21 for r in _many(cr.radius))   # body radius, lively crowd §1 (was 0.18-0.25)
    assert all(5 <= p <= 30 for p in _many(cr.patience))
    assert all(5 <= s <= 20 for s in _many(cr.stop_duration))
    assert all(5 <= s <= 15 for s in _many(cr.shuffle_gap))
    assert all(0.8 * 2.0 <= x <= 1.2 * 2.0 for x in _many(lambda r: cr.vary(2.0, r)))

def test_dwell_lognormal():
    d = _many(cr.dwell)
    assert min(d) >= 10 and max(d) <= 240
    assert abs(statistics.median(d) - 45) < 2
    assert abs(statistics.pstdev([math.log(x) for x in d]) - 0.6) < 0.04

def test_group_sizes():
    g = _many(cr.group_size)
    groups = [x for x in g if x > 1]
    assert abs(len(groups) / len(g) - 0.4) < 0.015
    for size, share in ((2, 0.6), (3, 0.3), (4, 0.1)):
        assert abs(groups.count(size) / len(groups) - share) < 0.02

def test_arrival_gap():
    gaps = _many(cr.arrival_gap)
    assert min(gaps) >= 0.3 and max(gaps) <= 8.0 and 1.9 < statistics.fmean(gaps) < 2.1

def test_wave_fits_in_sixty_seconds():
    rng, now, left = random.Random(2), 0.0, 60
    while left:
        now += cr.wave_gap(rng, now, 60.0, left); left -= 1
    assert now <= 60.0

def test_jitter_offset_in_range():
    assert all(abs(dx) <= 0.3 and abs(dy) <= 0.3 for dx, dy in _many(cr.jitter_offset, 2000))

def test_situation_speed():
    assert cr.situation_speed(1.2, "walk", True) == 1.2 * 0.55
    assert cr.situation_speed(1.2, "walk", False) == 1.2
    assert cr.situation_speed(1.2, "leave", True) == 1.2 * 1.1

def test_same_seed_same_draws():
    assert _many(cr.dwell, 50, 9) == _many(cr.dwell, 50, 9)
