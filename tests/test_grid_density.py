"""Grid density per cell = people / the cell's free floor (booth tables, the stage and obstacles left out), with an
organizer-chosen cell size (0.5, 1, 1.5 or 2 m; default 1 m)."""
import pytest
from fastapi.testclient import TestClient

from backend.attendee import DemoHub, IngestMessage
from backend.density import GRID_CELLS, build_method, make_method
from backend.density_geom import Room
from backend.demo_venue import load_venue

PAIR = [(4.3, 2.3), (4.7, 2.3)]          # two people 40 cm apart in the middle of the free floor


def open_room():
    return Room(9.0, 7.0, ())


def test_a_pair_is_two_per_m2_not_eight():
    r = make_method("grid", open_room()).analyze(PAIR, 2.0)
    assert r.cell == 1.0
    assert max(map(max, r.grid)) == pytest.approx(2.0)


def test_small_cells_need_more_than_a_pair_to_alert_at_a_high_level():
    m = build_method("grid", open_room(), {"cell_m": 2.0, "min_people": 3})
    assert m.analyze(PAIR, 1.0).hotspots == []                 # 2 people / 4 m2 = 0.5 /m2
    three = PAIR + [(4.5, 2.6), (4.4, 2.8)]
    (h,) = m.analyze(three, 1.0).hotspots                      # 4 people / 4 m2 = 1.0 /m2
    assert h.people == 4 and h.density == pytest.approx(1.0)


def test_a_cell_half_covered_by_a_table_counts_its_free_half():
    room = Room(9.0, 7.0, ((0.0, 0.0, 0.5, 1.0),))             # the left half of cell (0..1, 0..1) is a table
    r = make_method("grid", room).analyze([(0.7, 0.3), (0.8, 0.7), (0.9, 0.5)], 2.0)
    assert r.grid[0][0] == pytest.approx(6.0)                   # 3 people / 0.5 m2
    (h,) = r.hotspots
    assert h.density == pytest.approx(6.0)


def test_every_cell_size_is_honest_for_a_tight_group():
    six = [(4.1 + 0.15 * (i % 3), 2.1 + 0.2 * (i // 3)) for i in range(6)]
    for c in GRID_CELLS:
        r = build_method("grid", open_room(), {"cell_m": c, "min_people": 2}).analyze(six, 1.0)
        total = sum(v * c * c for row in r.grid for v in row)
        assert total == pytest.approx(6.0)                      # density x area adds back up to the people


def hub(tmp_path):
    h = DemoHub(load_venue(), tmp_path)
    h.set_mode("realtime")
    return h


def test_hub_cell_setting_reaches_the_snapshot(tmp_path):
    h = hub(tmp_path)
    assert h.grid_cell == 1.0
    h.set_density("grid", 2.0, cell=0.5)
    h.ingest(IngestMessage(source="s", kind="actual", positions=[{"tag": "A", "x": 4.3, "y": 2.3},
                                                               {"tag": "B", "x": 4.4, "y": 2.4}]), 0.0)
    h.tick(0.0)
    d = h.snapshot(0.0)["density"]
    assert d["cell_m"] == 0.5 and d["cells"] == list(GRID_CELLS) and d["field"]["cell"] == 0.5
    with pytest.raises(ValueError):
        h.set_density("grid", 2.0, cell=0.7)
    h.set_density("knn", 3.0)                                   # the cell size is kept when it is not given
    assert h.grid_cell == 0.5


def test_control_accepts_the_cell(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCUSCONNECT_ATTENDEE_DIR", str(tmp_path / "att"))
    from backend.app import create_app
    with TestClient(create_app(evaluation_dir=tmp_path / "ev"), client=("127.0.0.1", 50000)) as c:
        r = c.post("/api/demo/control", json={"action": "density", "method": "grid", "threshold": 2.5, "cell": 1.5})
        assert r.status_code == 200, r.text
        assert r.json()["density"] == {"method": "grid", "threshold": 2.5, "cell_m": 1.5}
        r = c.post("/api/demo/control", json={"action": "density", "method": "grid", "threshold": 2.5, "cell": 0.7})
        assert r.status_code == 422
        r = c.post("/api/demo/control", json={"action": "density", "method": "knn", "threshold": 2})
        assert r.status_code == 200 and r.json()["density"]["cell_m"] == 1.5


def test_a_lone_pair_never_alerts_in_the_default_cell():
    assert make_method("grid", open_room()).analyze(PAIR, 2.0).hotspots == []        # 2 /m2, but only a pair
    trio = PAIR + [(4.5, 2.6)]
    (h,) = make_method("grid", open_room()).analyze(trio, 2.0).hotspots
    assert h.people == 3 and h.density == pytest.approx(3.0)
