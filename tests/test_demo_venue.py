import math

import pytest

from backend.demo_venue import Alignment, Rect, load_venue


def overlaps(a: Rect, b: Rect) -> bool:
    return a.x0 < b.x1 and b.x0 < a.x1 and a.y0 < b.y1 and b.y0 < a.y1


def rect_gap(a: Rect, b: Rect) -> float:
    dx = max(a.x0 - b.x1, b.x0 - a.x1, 0.0)
    dy = max(a.y0 - b.y1, b.y0 - a.y1, 0.0)
    return math.hypot(dx, dy)


def on_same_wall(a: Rect, b: Rect) -> bool:
    return (a.x0 == b.x0 == 0.0) or (a.x1 == b.x1 == 9.0) or (a.y1 == b.y1 == 7.0)


def test_classroom_shape():
    v = load_venue()
    assert (v.width, v.depth) == (9.0, 7.0) and v.door == (0.5, 1.5)
    assert len(v.booths) == 7 and len(v.anchors) == 4
    assert {b.name for b in v.booths} == {"EdgeMind AI", "RoboForge", "Immersa XR", "ChipCraft Labs",
                                          "NestSense IoT", "GreenCompute", "Startup Alley"}
    assert len(v.obstacles) == 8
    assert (v.presence.enter_s, v.presence.leave_s, v.presence.leave_margin_m) == (4, 3, 0.5)
    assert v.alignment == {}


def test_tables_inside_room_and_aisles():
    v = load_venue()
    for o in v.obstacles:
        assert 0 <= o.x0 < o.x1 <= 9 and 0 <= o.y0 < o.y1 <= 7
    pairs = [(a, b) for i, a in enumerate(v.obstacles) for b in v.obstacles[i + 1:]]
    # aisles between facing tables are >= 1.2 m; neighbours on the same wall are 1.0 m apart (spec layout)
    assert min(rect_gap(a, b) for a, b in pairs if not on_same_wall(a, b)) >= 1.2
    assert min(rect_gap(a, b) for a, b in pairs) >= 1.0 - 1e-9


def test_presence_areas_do_not_overlap_tables_or_each_other():
    v = load_venue()
    for b in v.booths:
        assert all(not overlaps(b.area, o) for o in v.obstacles if o != b.table)
        assert all(not overlaps(b.area, c.area) for c in v.booths if c is not b)


def test_island_area_is_ring_around_table():
    v = load_venue()
    island = next(b for b in v.booths if b.id == "startup")
    assert overlaps(island.area, island.table)
    assert island.table.contains(4.5, 3.6) and island.area.contains(4.5, 2.5)


def test_rect_distance_outside():
    r = Rect(0, 0, 2, 1)
    assert r.contains(1, 0.5) and r.distance_outside(1, 0.5) == 0
    assert r.distance_outside(5, 1) == 3 and r.distance_outside(5, 5) == 5


def test_alignment_identity_and_transform():
    assert Alignment().apply(2.0, 3.0) == (2.0, 3.0)
    a = Alignment(dx=1, dy=0, rotation_deg=90, flip_y=False, scale=1)
    assert a.apply(1.0, 0.0) == pytest.approx((1.0, 1.0))
