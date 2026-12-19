import pytest

from backend.attendee import DemoHub, IngestMessage
from backend.demo_venue import load_venue
from backend.heatmap import TrailMap, crowd_grid, trail_lines


@pytest.fixture
def hub(tmp_path):
    return DemoHub(load_venue(), tmp_path)


def send(hub, kind, tag, x, y, arrival):
    hub.ingest(IngestMessage(source="s", kind=kind, positions=[{"tag": tag, "x": x, "y": y}]), arrival)


def test_dwell_accumulates_time_in_the_right_cell():
    tm = TrailMap(9.0, 7.0)
    for _ in range(10):
        tm.add("P1", 1.1, 1.1, 1.0)
    g = tm.grid("P1")
    assert len(g) == 28 and len(g[0]) == 36
    assert g[4][4] == pytest.approx(10.0)
    assert sum(map(sum, g)) == pytest.approx(10.0)


def test_points_outside_the_room_are_ignored():
    tm = TrailMap(9.0, 7.0)
    tm.add("P1", -1.0, 2.0, 1.0)
    tm.add("P1", 3.0, 8.0, 1.0)
    assert sum(map(sum, tm.grid("P1"))) == 0 and tm.path("P1") == []


def test_trail_forgets_after_30_min():
    tm = TrailMap(9.0, 7.0, keep_s=1800)
    tm.add("P1", 1.1, 1.1, 1.0, t=100.0)
    tm.add("P1", 2.1, 1.1, 1.0, t=101.0)
    tm.prune(100.0 + 1801.0)
    assert tm.grid("P1")[4][4] == 0.0
    assert tm.grid("P1")[4][8] == pytest.approx(1.0)  # 101 s is still within 30 min
    tm.prune(101.0 + 1801.0)
    assert sum(map(sum, tm.grid("P1"))) == 0 and tm.path("P1") == []


def test_path_is_thinned_to_one_point_per_half_second():
    tm = TrailMap(9.0, 7.0)
    for i in range(20):
        tm.add("P1", 1.0 + i * 0.01, 1.0, 0.1, t=i * 0.1)
    path = tm.path("P1")
    assert len(path) == 4 and path[0][2] == 0.0 and path[1][2] == pytest.approx(0.5)


def test_crowd_grid_density():
    fixes = [type("F", (), {"x": 0.6, "y": 0.6})(), type("F", (), {"x": 0.9, "y": 0.9})()]
    g = crowd_grid(fixes, 9.0, 7.0)
    assert len(g) == 14 and len(g[0]) == 18
    assert g[1][1] == pytest.approx(8.0)
    assert sum(map(sum, g)) == pytest.approx(8.0)


def test_no_fix_adds_nothing(hub):
    send(hub, "simulated", "P1", 1.1, 1.1, 100.0)
    hub.tick(100.0)
    hub.tick(100.5)
    hub.tick(105.0)  # fix is stale (5 s old): nothing added
    hub.tick(106.0)
    assert hub._st.heat.grid("P1")[4][4] == pytest.approx(0.5)


def test_dwell_dt_is_capped_at_one_second(hub):
    send(hub, "simulated", "P1", 1.1, 1.1, 100.0)
    hub.tick(100.0)
    send(hub, "simulated", "P1", 1.1, 1.1, 110.0)
    hub.tick(110.0)
    assert hub._st.heat.grid("P1")[4][4] == pytest.approx(1.0)


def test_stopped_tag_is_forgotten_against_now(hub):
    send(hub, "simulated", "P1", 1.1, 1.1, 100.0)
    hub.tick(100.0)
    hub.tick(100.5)
    assert hub.trails()["P1"]
    hub.tick(100.0 + 1900.0)
    assert "P1" not in hub.trails()
    assert sum(map(sum, hub._st.heat.grid("P1"))) == 0


def test_snapshot_heat_follows_followed_tag(hub):
    snap = hub.snapshot(100.0)
    assert snap["heat"]["followed"] is None
    assert snap["heat"]["crowd"]["cell"] == 0.5 and len(snap["heat"]["crowd"]["grid"]) == 14
    send(hub, "simulated", "P1", 1.1, 1.1, 100.0)
    send(hub, "simulated", "P2", 1.2, 1.2, 100.0)
    hub.set_follow("P1")
    hub.tick(100.0)
    hub.tick(100.5)
    snap = hub.snapshot(100.5)
    f = snap["heat"]["followed"]
    assert f["tag"] == "P1" and f["cell"] == 0.25
    assert len(f["grid"]) == 28 and f["grid"][4][4] == pytest.approx(0.5)
    assert f["path"] and f["path"][0][:2] == [1.1, 1.1]
    assert snap["heat"]["crowd"]["grid"][2][2] == pytest.approx(8.0)  # both in cell (2,2)
    # within 1 s the grid is not repeated; path and crowd still are
    send(hub, "simulated", "P1", 1.1, 1.1, 101.0)
    hub.tick(101.0)
    snap2 = hub.snapshot(101.0)
    assert snap2["heat"]["followed"]["grid"] is None and snap2["heat"]["followed"]["path"] is None
    assert snap2["heat"]["crowd"]["grid"]
    hub.tick(101.6)
    send(hub, "simulated", "P1", 1.1, 1.1, 101.6)
    snap3 = hub.snapshot(101.6)
    assert snap3["heat"]["followed"]["grid"] is not None and snap3["heat"]["followed"]["path"]
    hub.set_follow(None)
    assert hub.snapshot(102.0)["heat"]["followed"] is None


def test_clear_trails_and_reset_empty_current_mode_only(hub):
    send(hub, "simulated", "P1", 1.1, 1.1, 100.0)
    hub.tick(100.0)
    hub.tick(100.5)
    hub.set_mode("realtime")
    send(hub, "actual", "T1", 1.1, 1.1, 100.0)
    hub.tick(100.0)
    hub.clear_trails()
    assert hub.trails() == {}
    hub.set_mode("simulation")
    assert "P1" in hub.trails()
    hub.clear_trails()
    assert hub.trails() == {} and sum(map(sum, hub._st.heat.grid("P1"))) == 0
    hub.tick(101.0)
    hub.reset()
    assert hub.trails() == {}


def test_grid_all_is_the_sum_of_all_trails_and_expires():
    tm = TrailMap(9, 7, keep_s=100)
    for i in range(20):
        tm.add("A", 1.1 + 0.2 * i, 1.1, 0.5, t=float(i))
        tm.add("B", 1.1, 1.1, 0.5, t=float(i))

    def both():
        return [pytest.approx([a + b for a, b in zip(ra, rb)], abs=1e-9) for ra, rb in zip(tm.grid("A"), tm.grid("B"))]
    assert tm.grid_all() == both()
    tm.prune(110.0)                                       # the first 10 s are too old now
    assert tm.grid_all() == both() and sum(map(sum, tm.grid_all())) == pytest.approx(10.0)
    tm.clear()
    assert sum(map(sum, tm.grid_all())) == 0


def test_snapshot_sends_everyones_trails_every_2_s_and_at_once_after_a_clear(hub):
    for tag in ("P1", "P2"):                              # nobody is followed: the Crowd heatmap does not need it
        send(hub, "simulated", tag, 1.1, 1.1, 100.0)
    hub.tick(100.0)
    hub.tick(100.5)
    got = hub.snapshot(100.5)["heat"]["trails"]
    assert got["cell"] == 0.25 and got["grid"][4][4] == pytest.approx(1.0)
    assert hub.snapshot(101.0)["heat"]["trails"]["grid"] is None
    hub.clear_trails()
    assert sum(map(sum, hub.snapshot(101.1)["heat"]["trails"]["grid"])) == 0
    assert hub.snapshot(103.2)["heat"]["trails"]["grid"] is not None


def test_everyones_recent_lines_break_at_gaps_and_jumps(hub):
    walk = [(1.0 + 0.5 * i, 1.0, float(i)) for i in range(5)]
    assert trail_lines(walk, 0.0, 0.1) == [[1.0, 1.0, 1.5, 1.0, 2.0, 1.0, 2.5, 1.0, 3.0, 1.0]]
    assert trail_lines(walk, 3.0, 0.1) == [[2.5, 1.0, 3.0, 1.0]]                              # only the recent part
    later = walk + [(3.1, 1.0, 20.0), (3.6, 1.0, 21.0), (8.0, 6.0, 22.0), (8.0, 5.5, 23.0)]   # a gap, then a jump
    assert [ln[:2] for ln in trail_lines(later, 0.0, 0.1)] == [[1.0, 1.0], [3.1, 1.0], [8.0, 6.0]]
    for i in range(6):                                                                        # both, nobody followed
        send(hub, "simulated", "P1", 1.0 + 0.3 * i, 1.1, 100.0 + i)
        send(hub, "simulated", "P2", 5.0, 2.0 + 0.3 * i, 100.0 + i)
        hub.tick(100.0 + i)
    assert set(hub.snapshot(105.0)["heat"]["trails"]["lines"]) == {"P1", "P2"}
