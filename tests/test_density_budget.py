import random
import statistics
import time

import pytest

from backend.density import ALL_METHODS, make_method
from density_sets import A, B, room


def sixty(seed=7):
    """30 people spread over the free floor (rejection sampling), plus two packed groups of 15."""
    rng, rm, pts = random.Random(seed), room(), []
    while len(pts) < 30:
        p = (rng.uniform(0, rm.width), rng.uniform(0, rm.depth))
        if rm.free(*p):
            pts.append(p)
    for c in (A, B):
        n = 0
        while n < 15:
            p = (c[0] + rng.uniform(-0.45, 0.45), c[1] + rng.uniform(-0.45, 0.45))
            if rm.free(*p):
                pts.append(p)
                n += 1
    return pts


@pytest.mark.parametrize("name", ALL_METHODS)
def test_method_within_budget_at_sixty_people(name):
    m, pts = make_method(name, room()), sixty()
    for _ in range(3):
        m.analyze(pts, 2.0)
    ms = []
    for _ in range(25):
        t0 = time.perf_counter()
        m.analyze(pts, 2.0)
        ms.append((time.perf_counter() - t0) * 1000)
    assert statistics.median(ms) <= 20.0, (name, sorted(ms))
