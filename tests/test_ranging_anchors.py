"""A tag's position comes from the anchors around it, so only bodies on the lines to the nearest ones can spoil it."""
import math
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from live_sim import RANGING_ANCHORS, bodies_between_all, bodies_between_full, bodies_between_near  # noqa: E402


def _scene(n_people, n_anchors, seed=3):
    r = random.Random(seed)
    return ([(r.uniform(0, 60), r.uniform(0, 40)) for _ in range(n_people)],
            [(r.uniform(0, 60), r.uniform(0, 40), 3.0) for _ in range(n_anchors)])


def test_a_room_with_four_anchors_is_unchanged():
    pts, anchors = _scene(60, 4)
    which = list(range(0, 60, 2))
    assert bodies_between_near(pts, which, anchors) == bodies_between_all(pts, which, anchors)


def test_only_the_nearest_anchors_count():
    pts, anchors = _scene(200, 30)
    which = list(range(0, 200, 5))
    want = []
    for i in which:
        near = sorted(anchors, key=lambda a: math.hypot(a[0] - pts[i][0], a[1] - pts[i][1]))[:RANGING_ANCHORS]
        want.append(bodies_between_full(pts, [i], near)[0])
    assert bodies_between_near(pts, which, anchors) == want


def test_a_crowd_by_a_far_anchor_does_not_block_a_tag():
    anchors = [(0, 0, 3), (10, 0, 3), (0, 10, 3), (10, 10, 3), (180, 5, 3)]
    pts = [(5.0, 5.0)] + [(x, 5.0) for x in range(20, 170, 2)]
    assert bodies_between_all(pts, [0], anchors)[0] > 50
    assert bodies_between_near(pts, [0], anchors) == [0]


def test_nobody_due():
    assert bodies_between_near([(1, 1)], [], [(0, 0, 3)] * 9) == []
