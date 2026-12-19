import math

import pytest

from backend.density import DEFAULTS, ALL_METHODS, build_method, make_method
from backend.density_geom import polygon_area
from density_sets import A, B, CLUSTER6, EMPTY, ONE, TWO, room

IMPLEMENTED = ALL_METHODS
RASTER = ("dbscan", "kde", "voronoi", "knn")   # methods on the FIELD_CELL raster (Grid keeps crowd_grid unchanged)


@pytest.mark.parametrize("name", IMPLEMENTED)
def test_empty_room(name):
    r = make_method(name, room()).analyze(EMPTY, 2.0)
    assert r.hotspots == [] and not any(v for row in r.grid for v in row)


@pytest.mark.parametrize("name", IMPLEMENTED)
def test_one_person_is_never_a_hotspot(name):
    assert make_method(name, room()).analyze(ONE, 1.0).hotspots == []


def test_grid_tight_cluster():
    (h,) = make_method("grid", room()).analyze(CLUSTER6, 2.0).hotspots     # 1 m cells by default, all free floor
    assert (h.people, h.density) == (6, 6.0)
    assert set(h.outline) == {(6.0, 1.0), (7.0, 1.0), (7.0, 2.0), (6.0, 2.0)}
    assert (h.x, h.y) == pytest.approx((6.75, 1.75))


@pytest.mark.parametrize("name", ["grid_1m", "lab_grid"])
def test_one_metre_grids_tight_cluster(name):
    (h,) = make_method(name, room()).analyze(CLUSTER6, 2.0).hotspots
    assert (h.people, h.density) == (6, 6.0)


def test_lab_grid_ignores_demo_threshold():
    pts = CLUSTER6[:4]                       # 4 people in one 1 m cell: 4 /m2 >= 2 but < 5
    assert make_method("grid_1m", room()).analyze(pts, 2.0).hotspots
    assert make_method("lab_grid", room()).analyze(pts, 2.0).hotspots == []


@pytest.mark.parametrize("cell, need", [(0.5, 2), (1.0, 5), (1.5, 12), (2.0, 20)])
def test_the_one_grid_is_the_midterm_rule_at_5(cell, need):
    """docs/CELL_GRID_RULE.md: at 5 /m2 a cell alerts at ceil(5 x its area) people, beside a table too."""
    from backend.density import DEFAULT_THRESHOLD, DEFAULTS, build_method, grid_params
    assert DEFAULT_THRESHOLD == 5.0 and DEFAULTS["grid"]["cell_m"] == 1.0
    m = build_method("grid", room(), grid_params(cell))
    x0, y0 = 3 * cell, 2 * cell
    pts = [(x0 + cell * (i + 0.5) / need, y0 + cell / 2) for i in range(need)]
    assert [h.people for h in m.analyze(pts, 5.0).hotspots] == [need]
    assert m.analyze(pts[1:], 5.0).hotspots == []


def test_dbscan_tight_cluster():
    (h,) = make_method("dbscan", room()).analyze(CLUSTER6, 2.0).hotspots
    assert h.people == 6 and h.density == pytest.approx(6 / polygon_area(h.outline), rel=1e-6)
    # The buffered hull of the 0.3 m square grown by b (half a body) is 0.09 + 1.2 b + 8 b^2 sin(pi / 8)
    # (test_buffered_hull_of_rect); 6 people over it.
    b = DEFAULTS["dbscan"]["buffer_m"]
    assert h.density == pytest.approx(6 / (0.09 + 1.2 * b + 8 * b * b * math.sin(math.pi / 8)), rel=1e-6)


@pytest.mark.parametrize("name", IMPLEMENTED)
def test_two_clusters(name):
    hs = make_method(name, room()).analyze(TWO, 2.0).hotspots
    near = lambda c: [h for h in hs if math.dist((h.x, h.y), c) <= 1.0]
    assert near(A) and near(B) and len(near(A)) + len(near(B)) == len(hs)


def test_dbscan_two_clusters_exact():
    hs = build_method("dbscan", room(), {**DEFAULTS["dbscan"], "eps_m": 0.65}).analyze(TWO, 2.0).hotspots   # 0.5 m apart
    assert sorted(h.people for h in hs) == [16, 16]


@pytest.mark.parametrize("name", IMPLEMENTED)
def test_points_outside_room_or_in_tables_never_crash(name):
    m = make_method(name, room())
    noisy = m.analyze(CLUSTER6 + [(-3, 2), (12, 1), (4.5, 3.6), (float("nan"), 1.0)], 2.0)
    clean = m.analyze(CLUSTER6 + [(4.5, 3.6)], 2.0)
    assert sorted(h.people for h in noisy.hotspots) == sorted(h.people for h in clean.hotspots)
    if name in RASTER:
        assert noisy.density_at(4.5, 3.6) == 0


def test_unknown_method_raises():
    with pytest.raises(ValueError, match="unknown density method 'foo'"):
        make_method("foo", room())


# --- Task 3: KDE, Voronoi, k-NN -------------------------------------------------------------------------------

from backend.density import FIELD_CELL  # noqa: E402
from backend.density_geom import Buckets  # noqa: E402
from density_sets import LAT_A  # noqa: E402


@pytest.mark.parametrize("pts", [TWO, CLUSTER6 + ONE, [(0.1, 3.0)]], ids=["two", "cluster+one", "wall"])
def test_kde_integrates_to_people_count(pts):
    r = make_method("kde", room()).analyze(pts, 2.0)
    assert sum(map(sum, r.grid)) * FIELD_CELL ** 2 == pytest.approx(len(pts), rel=1e-9)


def test_kde_tight_cluster():
    m = build_method("kde", room(), {"sigma_m": 0.65, "cut_sigmas": 2.5})
    (h,) = m.analyze(CLUSTER6, 1.5).hotspots
    assert h.people == 6
    assert m.analyze(CLUSTER6, 2.5).hotspots == []


def _lattice_area(p, pts, rm, step=None):
    """Free floor within 2 m of p and nearer to p than to anyone else, sampled on a 0.02 m grid by a flood fill
    from p (the cell is convex, so it is connected). Ruling: a 0.02 m grid cannot resolve the 0.15 m wide cells of
    CLUSTER6's two middle points within 5 % (7 or 8 samples across), so cells under 0.5 m2 are resampled at 0.01 m."""
    if step is None:
        a = _lattice_area(p, pts, rm, 0.02)
        return a if a >= 0.5 else _lattice_area(p, pts, rm, 0.01)
    b = Buckets(pts, 1.0)
    i0, j0 = round(p[0] / step), round(p[1] / step)
    seen, stack, count = {(i0, j0)}, [(i0, j0)], 0
    while stack:
        i, j = stack.pop()
        x, y = (i + 0.3) * step, (j + 0.3) * step   # samples never sit on a bisector of these sets
        if math.dist((x, y), p) > 2.0:
            continue
        (d, k), = b.nearest(x, y, 1, 4.0)
        if math.dist(pts[k], p) > 1e-9 and d < math.dist((x, y), p) - 1e-12:
            continue
        if rm.free(x, y):
            count += 1
        elif not rm.in_bounds(x, y):
            continue
        for n in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
            if n not in seen:
                seen.add(n)
                stack.append(n)
    return count * step * step


def test_voronoi_areas_match_sampling():
    rm = room()
    m = make_method("voronoi", rm)
    for pts, chosen in ((TWO, [LAT_A[5], LAT_A[6], LAT_A[9], LAT_A[10], LAT_A[1], LAT_A[4]]), (CLUSTER6, CLUSTER6)):
        dens = dict(zip(pts, m.person_densities(pts)))
        for p in chosen:
            assert 1 / dens[p] == pytest.approx(_lattice_area(p, pts, rm), rel=0.05), p


def test_voronoi_two_clusters():
    hs = make_method("voronoi", room()).analyze(TWO, 2.0).hotspots
    assert len(hs) == 2
    for c in (A, B):
        (h,) = [h for h in hs if math.dist((h.x, h.y), c) <= 0.3]
        assert h.people >= 4


def test_knn_tight_cluster():
    # with k = 7 a group needs at least 7 people, as the reference does (6 within 1 m read 6 / pi = 1.9 /m2)
    pts = CLUSTER6 + [(6.6, 1.75), (6.9, 1.75)]
    m = build_method("knn", room(), {"k": 7})
    (h,) = m.analyze(pts, 2.0).hotspots
    assert h.people == 8 and math.dist((h.x, h.y), (6.75, 1.75)) <= 0.1 and h.density >= 2
    assert m.analyze(CLUSTER6, 2.0).hotspots == []


@pytest.mark.parametrize("name", ["knn", "kde"])
def test_two_clusters_exact(name):
    hs = make_method(name, room()).analyze(TWO, 2.0).hotspots
    assert len(hs) == 2
    for c in (A, B):
        (h,) = [h for h in hs if math.dist((h.x, h.y), c) <= 0.3]
        assert h.people == 16


def test_knn_needs_k_people():
    r = make_method("knn", room()).analyze([(3.0, 2.0), (3.1, 2.0), (3.0, 2.15)], 2.0)
    assert r.hotspots == [] and not any(v for row in r.grid for v in row)


@pytest.mark.parametrize("name", ALL_METHODS + ("combined",))
def test_coincident_points_are_finite(name):
    r = make_method(name, room()).analyze(CLUSTER6 + [(6.75, 1.6)] * 3, 2.0)
    assert all(math.isfinite(v) for row in r.grid for v in row)
    assert all(math.isfinite(h.density) for h in r.hotspots)


def test_regions_need_two_people():
    m = make_method("kde", room())
    peak = max(map(max, m.analyze(ONE, 2.0).grid))
    assert m.analyze(ONE, 0.8 * peak).hotspots == []
