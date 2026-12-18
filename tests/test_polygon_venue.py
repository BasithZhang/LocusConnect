"""Polygon venues (room.json "walkable"): the NYCU Daxue Rd festival from the midterm layout."""
import pytest

from backend.demo_venue import Door, complement_rects, in_walkable, load_venue, place_name


def test_complement_of_an_l_shape_is_exact():
    outer = [(0, 0), (10, 0), (10, 10), (4, 10), (4, 4), (0, 4)]
    rects = complement_rects(outer, (), 10, 10)
    assert sum((r.x1 - r.x0) * (r.y1 - r.y0) for r in rects) == pytest.approx(36.0)
    assert any(r.x0 == 0 and r.y0 == 4 and r.x1 == 4 and r.y1 == 10 for r in rects)


def test_complement_counts_holes():
    outer = [(0, 0), (10, 0), (10, 10), (0, 10)]
    rects = complement_rects(outer, ([(2, 2), (4, 2), (4, 5), (2, 5)],), 10, 10)
    assert sum((r.x1 - r.x0) * (r.y1 - r.y0) for r in rects) == pytest.approx(6.0)


def test_door_on_an_inner_edge():
    d = Door("top", 2.0, 6.0, "exit", 20.0, 30.0, at=10.0)
    assert d.point(3.0, 0.5) == (3.0, 10.5)
    assert d.local(3.0, 10.5) == (3.0, 0.5)
    assert d.mid == (4.0, 10.0) and d.to_json()["at"] == 10.0
    assert Door("bottom", 0, 1, room_d=7.0).point(0.5, 1.0) == (0.5, 6.0)      # unchanged without "at"


def test_festival_venue_loads():
    v = load_venue("nycu_festival")
    assert v.width > 100 and v.depth > 100 and v.walkable is not None
    assert len(v.booths) == 25 and v.pitch_booth == "main_stage"
    assert [d.role for d in v.doors].count("entrance") == 2 and [d.role for d in v.doors].count("exit") == 3
    walk = v.width * v.depth - sum((r.x1 - r.x0) * (r.y1 - r.y0) for r in v.outside)
    assert walk == pytest.approx(10864, rel=0.01)                 # venue-sim's walkable area, 10,863.9 m2
    assert "OpenStreetMap" in v.attribution and v.buildings
    for d in v.doors:                                            # every door is on the walkable outline
        x, y = d.point((d.a + d.b) / 2, 0.5)
        assert in_walkable(v, x, y), d
    assert not in_walkable(v, 10, 10)                            # the buildings' corner
    assert all(in_walkable(v, (b.area.x0 + b.area.x1) / 2, (b.area.y0 + b.area.y1) / 2) for b in v.booths)
    assert place_name(v, 89.7, 105.0) == ("Main stage", "booth")


def test_classroom_has_no_polygon():
    v = load_venue()
    assert v.walkable is None and v.outside == () and v.pitch_booth == "startup"
