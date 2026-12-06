"""Venue Simulation: the fog node's processing of a venue-sim run (backend/venue.py) and its API."""

import pytest
from fastapi.testclient import TestClient

from backend import venue as venue_mod
from backend.app import create_app
from backend.venue import VenueRun, VenueSession, _in_polygons, run_ids

pytestmark = pytest.mark.skipif(not run_ids(), reason="no venue run exported (venue-sim/export_venue.py)")


def square(x0, y0, x1, y1, hole=None):
    return [{"outer": [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]], "holes": [hole] if hole else []}]


def test_point_in_polygon_with_holes():
    ring = square(0, 0, 10, 10, hole=[[4, 4], [6, 4], [6, 6], [4, 6], [4, 4]])
    assert _in_polygons(1, 1, ring) and not _in_polygons(5, 5, ring) and not _in_polygons(11, 5, ring)


def test_zone_lookup_matches_zone_polygons():
    r = VenueRun.get(run_ids()[0])
    for k, z in enumerate(r.zones[:40]):
        pts = z["rings"][0]["outer"]
        cx = sum(p[0] for p in pts[:-1]) / (len(pts) - 1)
        cy = sum(p[1] for p in pts[:-1]) / (len(pts) - 1)
        if _in_polygons(cx, cy, z["rings"]):
            assert r.zone_of(cx, cy) == k
    x0, y0, _, _ = r.map["bounds"]
    assert r.zone_of(x0 - 100, y0 - 100) == -1


def test_fixes_only_use_arrived_and_fresh_readings():
    r = VenueRun.get(run_ids()[0])
    t = 100.0
    fixes = r.fixes(t)
    assert 0 < len(fixes) <= r.meta["tags"]
    # every reading used has arrived by t and was measured within the last second
    import bisect
    hi = bisect.bisect_right(r.r_arrival, t + 1e-6)
    used = {(round(x, 3), round(y, 3)) for x, y in fixes.values()}
    ok = {(round(r.r_x[i], 3), round(r.r_y[i], 3)) for i in range(max(0, hi - 20000), hi) if r.r_t[i] >= t - 1.0 - 1e-6}
    assert used <= ok


def test_counts_come_from_uwb_and_truth_is_separate():
    s = VenueSession()
    s.seek(200.0)
    st = s.state
    assert st["assigned"] == sum(z["count"] for z in st["zones"]) <= st["fixes"] <= st["tags"]
    assert any(z["count"] != z["truth_count"] for z in st["zones"])          # UWB estimate is not the truth
    for z in st["zones"]:
        assert z["density"] == pytest.approx(z["count"] / z["area"])
        assert z["exceeded"] == (z["alerting"] and z["density"] > s.threshold)


def test_page_defaults_to_the_one_metre_grid_rule():
    s = VenueSession()
    snap = s.snapshot()
    assert snap["alert_mode"] == "grid" and snap["cell_n"] == 5
    assert {"cells", "cell_top", "cells_exceeded", "peak_cell"} <= set(snap)


def test_grid_cells_count_uwb_fixes_and_alert_at_cell_n_people():
    s = VenueSession()
    s.set_cell_n(2)
    s.seek(200.0)
    st = s.state
    flat = st["cells"]
    cells = {(flat[i], flat[i + 1]): (flat[i + 2], flat[i + 3]) for i in range(0, len(flat), 4)}
    assert sum(uwb for uwb, _ in cells.values()) == st["assigned"]            # walkable fixes, one cell each
    assert st["cells_exceeded"] == sum(uwb >= 2 for uwb, _ in cells.values())
    assert st["cells_truth_exceeded"] == sum(truth >= 2 for _, truth in cells.values())
    assert st["peak_cell"] == max(uwb for uwb, _ in cells.values())
    for c in st["cell_top"]:
        assert c["exceeded"] == (c["count"] >= 2) and c["truth_exceeded"] == (c["truth"] >= 2)
        assert cells[tuple(c["cell"])] == (c["count"], c["truth"])


def test_grid_events_only_on_cell_transitions_and_rule_changes_are_baselines():
    s = VenueSession()                                           # page default: 5 people per 1 m2 cell
    s.set_speed(1)
    assert s.events == [] and s.cell_n == 5
    state = {c: "EXCEEDED" for c in s._cells_on}                # cells already crowded at the 0:00 baseline
    s.start()
    log, seen = [], set()
    while s.running:                                             # collect every event (the page keeps the last 100)
        s.tick()
        new = [e for e in s.events if e["id"] not in seen]
        assert len(new) < venue_mod.MAX_EVENTS
        log += new
        seen |= {e["id"] for e in new}
    assert [int(e["id"].split(":")[1]) for e in log] == list(range(1, len(log) + 1))   # no gaps, no repeats
    for e in log:
        cell = tuple(e["cell"])
        assert state.get(cell, "CLEARED") != e["kind"]           # alternates EXCEEDED / CLEARED per cell
        state[cell] = e["kind"]
        assert e["zone"] == f"cell:{cell[0]},{cell[1]}"
        assert (e["count"] >= 5) == (e["kind"] == "EXCEEDED") and e["density"] == e["count"]
    assert any(e["kind"] == "EXCEEDED" for e in log)
    n = list(s.events)
    s.seek(10.0)
    assert s.events == n                                         # a jump is not movement
    s.set_cell_n(3)
    assert s.events == []                                        # a new rule starts a new log
    s.set_alert_mode("zones")
    assert s.events == [] and s.alert_mode == "zones"


@pytest.mark.parametrize("value", [1, 21, 0, 5.5, True, "5", None])
def test_cell_n_validation(value):
    s = VenueSession()
    with pytest.raises(ValueError):
        s.set_cell_n(value)
    assert s.cell_n == 5
    for ok in (2, 20):
        s.set_cell_n(ok)
        assert s.cell_n == ok
    with pytest.raises(ValueError):
        s.set_alert_mode("cells")
    assert s.alert_mode == "grid"


def test_events_only_on_transitions_and_not_on_seek_or_threshold_change():
    s = VenueSession()
    s.set_alert_mode("zones")                  # the named-zone density rule is still available
    s.configure(1.0)
    s.start()
    while s.running:
        s.tick()
    kinds = {}
    for e in s.events:
        assert kinds.get(e["zone"]) != e["kind"]           # alternates EXCEEDED / CLEARED per zone
        kinds[e["zone"]] = e["kind"]
    assert any(e["kind"] == "EXCEEDED" for e in s.events)
    n = len(s.events)
    s.seek(10.0)
    assert len(s.events) == n
    s.configure(2.0)
    assert s.events == [] and s.playback == "paused"


def test_small_zones_never_alert():
    s = VenueSession()
    s.set_alert_mode("zones")
    s.configure(0.1)
    for z in s.state["zones"]:
        if not z["alerting"]:
            assert not z["exceeded"]


def test_api_controls_layers_and_validation(tmp_path):
    client = TestClient(create_app(evaluation_dir=tmp_path))
    runs = client.get("/api/venue/runs").json()
    assert runs and runs[0]["id"] in run_ids()
    m = client.get("/api/venue/map").json()
    assert len(m["zones"]) == m["meta"]["zones"] and m["anchors"]
    assert client.get("/api/venue/state").json()["alert_mode"] == "grid"
    st = client.post("/api/venue/control", json={"action": "cell_n", "cell_n": 4}).json()
    assert st["cell_n"] == 4 and st["events"] == []
    st = client.post("/api/venue/control", json={"action": "alert_mode", "alert_mode": "zones"}).json()
    assert st["alert_mode"] == "zones"
    client.post("/api/venue/control", json={"action": "alert_mode", "alert_mode": "grid"})
    client.post("/api/venue/control", json={"action": "cell_n", "cell_n": 5})
    st = client.post("/api/venue/control", json={"action": "seek", "t": 150}).json()
    assert st["t"] == 150 and "truth_dots" not in st and "coverage" not in st
    st = client.post("/api/venue/control", json={"action": "layers", "layers": {"truth": True, "coverage": True}}).json()
    assert len(st["truth_dots"]) == 2 * st["people"] and len(st["coverage"]) == len(m["coverage"]["xs"])
    for bad in ({"action": "speed", "speed": 3}, {"action": "seek"}, {"action": "start", "t": 1},
                {"action": "threshold", "threshold": 50}, {"action": "load", "run": "nope"}, {"action": "bogus"},
                {"action": "alert_mode", "alert_mode": "cells"}, {"action": "cell_n", "cell_n": 1},
                {"action": "cell_n", "cell_n": 21}, {"action": "cell_n", "cell_n": 5.5},
                {"action": "cell_n", "cell_n": True}, {"action": "cell_n", "cell_n": "5"},
                {"action": "cell_n"}, {"action": "alert_mode", "alert_mode": "zones", "cell_n": 5}):
        assert client.post("/api/venue/control", json=bad).status_code == 422, bad


def test_venue_is_locked_during_lab_evaluation(tmp_path, monkeypatch):
    app = create_app(evaluation_dir=tmp_path)
    client = TestClient(app)
    monkeypatch.setattr(type(app.state.evaluation), "active", property(lambda self: True))
    assert client.post("/api/venue/control", json={"action": "start"}).status_code == 409


def test_plan_endpoint_describes_layout_anchors_and_coverage(tmp_path):
    client = TestClient(create_app(evaluation_dir=tmp_path))
    res = client.get("/api/venue/plan")
    if res.status_code == 404:
        pytest.skip("run exported without plan.json")
    plan = res.json()
    assert plan["anchors"]["count"] == len(client.get("/api/venue/map").json()["anchors"])
    levels = plan["coverage"]["levels"]
    assert [l["rho"] for l in levels] == sorted(l["rho"] for l in levels)
    assert all(len(l["cls"]) == len(plan["coverage"]["xs"]) for l in levels)
    assert levels[0]["fix_pct"] >= levels[-1]["fix_pct"]          # a denser crowd never improves coverage
    assert plan["studio"]["venue"] and plan["studio"]["layout"]


def test_positions_api_sources(tmp_path):
    client = TestClient(create_app(evaluation_dir=tmp_path))
    fixes = client.get("/api/venue/positions", params={"source": "fixes", "t": 120}).json()
    truth = client.get("/api/venue/positions", params={"source": "truth", "t": 120}).json()
    reads = client.get("/api/venue/positions", params={"source": "readings", "t": 120}).json()
    assert 0 < fixes["count"] <= truth["count"] and reads["count"] >= fixes["count"] * 0.5
    f = fixes["positions"][0]
    assert {"tag", "x", "y", "zone", "t_measured", "age_s"} <= set(f) and 0 <= f["age_s"] <= 1.0
    assert all(r["arrival_t"] <= 120 + 1e-3 for r in reads["positions"])
    assert len({p["tag"] for p in fixes["positions"]}) == fixes["count"]          # one fix per tag
    assert client.get("/api/venue/positions", params={"source": "bogus"}).status_code == 422
    assert client.get("/api/venue/positions", params={"t": -5}).status_code == 422


def test_studio_open_reports_missing_venue_sim(tmp_path, monkeypatch):
    import backend.app as app_mod
    monkeypatch.setattr(app_mod, "venue_sim_dir", lambda: tmp_path / "nowhere")
    monkeypatch.setattr(app_mod, "STUDIO_PORT", 1)                                  # nothing listens there
    client = TestClient(create_app(evaluation_dir=tmp_path))
    res = client.post("/api/studio/open")
    assert res.status_code == 503 and "venue-sim not found" in res.json()["detail"]


def test_loop_wraps_without_movement_events():
    s = VenueSession()
    s.set_loop(True)
    s.configure(1.0)
    s.start()
    for _ in range(int(s.run.duration / (s.speed * 0.25)) + 8):
        s.tick()
    assert s.running and s.loops == 1 and s.t <= 8 * s.speed * 0.25
    loops = [e for e in s.events if e["kind"] == "LOOP"]
    assert len(loops) == 1
    # no EXCEEDED/CLEARED raised by the jump itself: the event right after LOOP is not at t = 0
    i = s.events.index(loops[0])
    assert all(e["t"] > 0 for e in s.events[i + 1:])
    s.reset()
    assert s.loops == 0 and s.events == []


def test_continuous_moves_on_to_another_run_at_the_same_location():
    from collections import Counter
    loc = Counter(VenueRun.meta_of(i).get("location") for i in run_ids()).most_common(1)[0][0]
    hs = [i for i in run_ids() if VenueRun.meta_of(i).get("location") == loc]
    if len(hs) < 2:
        pytest.skip("needs two runs at one location")
    s = VenueSession()
    s.load(hs[0])
    s.set_loop("continuous")
    s.configure(1.0)
    s.start()
    first = s.run.id
    for _ in range(int(s.run.duration / (s.speed * 0.25)) + 4):
        s.tick()
    nxt = [e for e in s.events if e["kind"] == "NEXT"]
    assert len(nxt) == 1 and nxt[0]["run"] == s.run.id != first
    assert s.run.meta["location"] == VenueRun.meta_of(first)["location"]
    assert s.running and s.threshold == 1.0 and s.loops == 1
    with pytest.raises(ValueError):
        s.set_loop("forever")


def test_positions_stream_sends_fixes_and_truth():
    with TestClient(create_app()) as client:
        with client.websocket_connect("/ws/venue/positions?source=both") as ws:
            msg = ws.receive_json()
    assert msg["type"] == "venue_positions" and msg["run"]
    assert isinstance(msg["fixes"], list) and len(msg["truth"]) >= len(msg["fixes"])
    if msg["truth"]:
        assert {"x", "y", "zone"} <= set(msg["truth"][0])
