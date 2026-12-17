import math
import random

import pytest

from backend.density_geom import (Buckets, buffered_hull, clip_halfplane, clip_rect, convex_hull, disc, free_area,
                                  polygon_area)
from density_sets import CLUSTER6, room


def test_room_from_venue():
    r = room()
    assert (r.width, r.depth, len(r.obstacles)) == (9.0, 7.0, 8)
    assert r.free(4.5, 3.6) is False
    assert r.free(6.75, 1.75) is True
    assert r.in_bounds(-0.1, 1) is False


def test_hull_and_area():
    h = convex_hull([(0, 0), (1, 0), (1, 1), (0, 1), (0.5, 0.5)])
    assert len(h) == 4 and polygon_area(h) == pytest.approx(1.0)
    assert convex_hull([(1, 2)]) == [(1, 2)]
    assert convex_hull([(1, 2), (3, 4)]) == [(1, 2), (3, 4)]


def test_clip_halfplane_and_rect():
    sq = [(0, 0), (2, 0), (2, 2), (0, 2)]
    assert polygon_area(clip_halfplane(sq, 1, 0, 1)) == pytest.approx(2.0)
    assert polygon_area(clip_rect(sq, 1, 1, 3, 3)) == pytest.approx(1.0)


def test_disc_area():
    assert polygon_area(disc(0, 0, 2, 32)) == pytest.approx(16 * 4 * math.sin(2 * math.pi / 32))


def test_buffered_hull_of_rect():
    expect = 0.09 + 1.2 * 0.5 + 8 * 0.25 * math.sin(math.pi / 8)
    assert polygon_area(buffered_hull(CLUSTER6, 0.5)) == pytest.approx(expect, abs=1e-6)


def test_free_area_subtracts_tables():
    sq = [(3.5, 3.0), (5.5, 3.0), (5.5, 4.2), (3.5, 4.2)]
    assert free_area(sq, room()) == pytest.approx(2.4 - 1.6 * 0.8)


def test_buckets_match_brute_force():
    rng = random.Random(3)
    pts = [(rng.uniform(0, 9), rng.uniform(0, 7)) for _ in range(200)]
    b = Buckets(pts, 1.0)
    for _ in range(50):
        x, y, r = rng.uniform(-1, 10), rng.uniform(-1, 8), rng.uniform(0.1, 3.0)
        brute = sorted(i for i, p in enumerate(pts) if math.dist(p, (x, y)) <= r + 1e-9)
        assert sorted(b.near(x, y, r)) == brute
        k = rng.randint(1, 6)
        want = sorted((math.dist(p, (x, y)), i) for i, p in enumerate(pts) if math.dist(p, (x, y)) <= r + 1e-9)[:k]
        got = b.nearest(x, y, k, r)
        assert [i for _, i in got] == [i for _, i in want]
        assert [d for d, _ in got] == pytest.approx([d for d, _ in want])
