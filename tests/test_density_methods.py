import math

import pytest

from backend.density import ALL_METHODS, make_method
from backend.density_geom import polygon_area
from density_sets import A, B, CLUSTER6, EMPTY, ONE, TWO, room

IMPLEMENTED = ("grid", "dbscan", "lab_grid", "grid_1m")
RASTER = ("dbscan", "kde", "voronoi", "knn")   # methods on the FIELD_CELL raster (Grid keeps crowd_grid unchanged)


@pytest.mark.parametrize("name", IMPLEMENTED)
def test_empty_room(name):
    r = make_method(name, room()).analyze(EMPTY, 2.0)
    assert r.hotspots == [] and not any(v for row in r.grid for v in row)


@pytest.mark.parametrize("name", IMPLEMENTED)
def test_one_person_is_never_a_hotspot(name):
    assert make_method(name, room()).analyze(ONE, 1.0).hotspots == []


def test_grid_tight_cluster():
    (h,) = make_method("grid", room()).analyze(CLUSTER6, 2.0).hotspots
    assert (h.people, h.density) == (6, 24.0)
    assert set(h.outline) == {(6.5, 1.5), (7.0, 1.5), (7.0, 2.0), (6.5, 2.0)}
    assert (h.x, h.y) == pytest.approx((6.75, 1.75))


@pytest.mark.parametrize("name", ["grid_1m", "lab_grid"])
def test_one_metre_grids_tight_cluster(name):
    (h,) = make_method(name, room()).analyze(CLUSTER6, 2.0).hotspots
    assert (h.people, h.density) == (6, 6.0)


def test_lab_grid_ignores_demo_threshold():
    pts = CLUSTER6[:4]                       # 4 people in one 1 m cell: 4 /m2 >= 2 but < 5
    assert make_method("grid_1m", room()).analyze(pts, 2.0).hotspots
    assert make_method("lab_grid", room()).analyze(pts, 2.0).hotspots == []


def test_dbscan_tight_cluster():
    (h,) = make_method("dbscan", room()).analyze(CLUSTER6, 2.0).hotspots
    assert h.people == 6 and h.density == pytest.approx(6 / polygon_area(h.outline), rel=1e-6)
    # Ruling: the plan's bound 4.3..5.0 contradicts its own geometry. The buffered hull of the 0.3 m square is
    # 0.09 + 1.2 * 0.5 + 8 * 0.25 * sin(pi / 8) = 1.455 m2 (test_buffered_hull_of_rect), so 6 / 1.455 = 4.12.
    assert 4.0 < h.density < 4.3


@pytest.mark.parametrize("name", IMPLEMENTED)
def test_two_clusters(name):
    hs = make_method(name, room()).analyze(TWO, 2.0).hotspots
    near = lambda c: [h for h in hs if math.dist((h.x, h.y), c) <= 1.0]
    assert near(A) and near(B) and len(near(A)) + len(near(B)) == len(hs)


def test_dbscan_two_clusters_exact():
    hs = make_method("dbscan", room()).analyze(TWO, 2.0).hotspots
    assert sorted(h.people for h in hs) == [16, 16]


@pytest.mark.parametrize("name", IMPLEMENTED)
def test_points_outside_room_or_in_tables_never_crash(name):
    m = make_method(name, room())
    noisy = m.analyze(CLUSTER6 + [(-3, 2), (12, 1), (4.5, 3.6), (float("nan"), 1.0)], 2.0)
    clean = m.analyze(CLUSTER6 + [(4.5, 3.6)], 2.0)
    assert sorted(h.people for h in noisy.hotspots) == sorted(h.people for h in clean.hotspots)
    assert noisy.hotspots
    if name in RASTER:
        assert noisy.density_at(4.5, 3.6) == 0


def test_unknown_method_raises():
    with pytest.raises(ValueError, match="unknown density method 'foo'"):
        make_method("foo", room())
