import random
import statistics
import time

import pytest

from backend.density import ALL_METHODS, make_method
from density_sets import A, B, room


N = 75   # Crowded at the default Max people (100); was 60, the old people limit


def crowd(seed=7, n=N):
    """Half the people spread over the free floor (rejection sampling), plus two packed groups of a quarter each."""
    rng, rm, pts = random.Random(seed), room(), []
    while len(pts) < n - 2 * (n // 4):
        p = (rng.uniform(0, rm.width), rng.uniform(0, rm.depth))
        if rm.free(*p):
            pts.append(p)
    for c in (A, B):
        k = 0
        while k < n // 4:
            p = (c[0] + rng.uniform(-0.45, 0.45), c[1] + rng.uniform(-0.45, 0.45))
            if rm.free(*p):
                pts.append(p)
                k += 1
    return pts


@pytest.mark.parametrize("name", ALL_METHODS)
def test_method_within_budget_at_crowded_level(name):
    """Each density method within its 20 ms per frame at N people (the hub frames at 20 Hz: 50 ms a frame)."""
    m, pts = make_method(name, room()), crowd()
    for _ in range(3):
        m.analyze(pts, 2.0)
    ms = []
    for _ in range(25):
        t0 = time.perf_counter()
        m.analyze(pts, 2.0)
        ms.append((time.perf_counter() - t0) * 1000)
    assert statistics.median(ms) <= 20.0, (name, sorted(ms))
