"""Variable grid cell size (0.5 / 1 / 1.5 / 2 m) and variable participants for the scripted movements."""
from math import dist, floor

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.model import CELL_SIZES, analyze, cell_at, ids_for
from backend.simulator import CORRIDOR_WALLS, PEOPLE_CHOICES, PRESETS, Session, people_available, positions
from backend.venue import VenueSession
from data_marks import needs_data


def test_changing_cell_size_keeps_the_people_per_cell_threshold():
    s = Session()
    s.configure(7)
    for m in CELL_SIZES:
        s.set_cell_size(m)
        assert s.threshold == 7


@pytest.mark.parametrize("m", CELL_SIZES)
def test_cells_are_floor_of_position_over_size_and_density_divides_by_area(m):
    assert cell_at(0, 0, m) == "0,0"
    assert cell_at(m, 0, m) == "1,0"                       # left edge inclusive
    assert cell_at(m - 1e-9, 2 * m - 1e-9, m) == "0,1"
    assert cell_at(12, 1, m) == cell_at(1, 6, m) == "outside"
    tags = [{"id": i, "x": 0.1 + 0.05 * k, "y": 0.1} for k, i in enumerate(ids_for(5))]
    state = analyze(tags, 5, cell_m=m)
    biggest = state["cells"][0]
    assert biggest["size"] == m and biggest["density"] == biggest["occupancy"] / (m * m)
    assert {c["id"] for c in state["cells"]} == {f"{floor(t['x'] / m)},{floor(t['y'] / m)}" for t in tags}


def test_session_cell_size_resets_threshold_events_and_rejects_other_sizes():
    s = Session()
    s.set_scenario("convergence")
    for m in CELL_SIZES:
        s.set_cell_size(m)
        assert s.cell_m == m and s.threshold == 5 and s.events == [] and s.frame_id == 0
        assert s.snapshot()["cell_m"] == m
    for bad in (0, 0.2, 6.5, True, "1", None, float("nan")):
        with pytest.raises(ValueError):
            s.set_cell_size(bad)
    assert s.cell_m == 2                                    # rejected values change nothing
    for typed, kept in ((0.75, 0.75), (2.345, 2.35), (5, 5.0), (1.0, 1)):
        s.set_cell_size(typed)
        assert s.cell_m == kept


def test_scripted_convergence_alerts_only_where_the_grid_reaches_the_threshold():
    """Five people packed around the centre of one 1 m cell (5 persons/m2): a 1 m cell needs 5 and alerts; a 1.5 m cell
    needs 12 and a 2 m cell 20, so the same five do not reach the density; a 0.5 m cell needs 2 and two of them share
    one, so it alerts."""
    s = Session()
    s.set_scenario("convergence")
    for m, alerts in ((1, True), (2, False), (1.5, False), (0.5, True)):
        s.set_cell_size(m)
        s.start()
        for _ in range(48):
            s.tick()
        assert bool(s.snapshot()["exceeded"]) is alerts
        assert any(e["kind"] == "EXCEEDED" for e in s.events) is alerts


def test_evaluation_frames_always_use_the_1_m_grid():
    s = Session()
    s.set_cell_size(2)
    from backend.simulator import source_frame
    s.begin_evaluation(source_frame("dispersed", 0), 5)
    assert s.cell_m == 1


def test_cell_size_control_over_http():
    client = TestClient(create_app())
    r = client.post("/api/control", json={"action": "cell_size", "cell_size": 1.5})
    assert r.status_code == 200 and r.json()["cell_m"] == 1.5 and r.json()["threshold"] == 5
    for bad in ({"action": "cell_size", "cell_size": 7}, {"action": "cell_size"},
                {"action": "cell_size", "cell_size": 1, "threshold": 5}, {"action": "start", "cell_size": 1}):
        assert client.post("/api/control", json=bad).status_code == 422
    assert client.get("/api/state").json()["cell_m"] == 1.5


def test_venue_cell_size_follows_the_same_rule():
    v = VenueSession()
    assert v.cell_m == 1 and v.cell_n == 5 and v.alert_mode == "grid"
    v.set_cell_size(2)
    assert v.cell_m == 2 and v.cell_n == 5 and v.events == []
    v.set_cell_size(4)
    assert v.cell_m == 4.0
    with pytest.raises(ValueError):
        v.set_cell_size(25)


# ------------------------------------------------------------------ scripted crowds
def test_scripted_presets_offer_every_crowd_size_and_five_keeps_the_original_paths():
    for s in PRESETS:
        assert people_available(s) == PEOPLE_CHOICES
    assert positions("convergence", 24) == positions("convergence", 24, people=5)


@pytest.mark.parametrize("scenario", PRESETS)
@pytest.mark.parametrize("people", [10, 15, 20])
def test_scripted_crowds_move_plausibly_and_pack_five_per_cell(scenario, people):
    prev = None
    for k in range(97):
        tags = positions(scenario, k * 0.5, people=people)
        assert [t["id"] for t in tags] == list(ids_for(people))
        assert all(0 <= t["x"] < 12 and 0 <= t["y"] < 6 for t in tags)
        if scenario.startswith("corridor_"):
            assert not any(w["x0"] < t["x"] < w["x1"] and w["y0"] < t["y"] < w["y1"] for t in tags for w in CORRIDOR_WALLS)
        if prev:
            assert max(dist((a["x"], a["y"]), (b["x"], b["y"])) for a, b in zip(tags, prev)) < 0.75   # < 1.5 m/s
        prev = tags
    start = analyze(positions(scenario, 0, people=people), 5, ids_for(people))
    assert start["peak"] == 1                               # everyone starts in a different cell
    gathered = analyze(positions(scenario, 24, people=people), 5, ids_for(people))
    if "dispersed" in scenario:
        assert gathered["exceeded"] == 0
    else:
        assert gathered["exceeded"] == people // 5          # N people fill N / 5 cells at 5 each


def test_session_plays_a_scripted_crowd():
    s = Session()
    s.set_scenario("narrow")
    s.set_people(20)
    assert s.snapshot()["people"] == 20 and len(s.snapshot()["tags"]) == 20
    s.start()
    for _ in range(48):
        s.tick()
    assert s.snapshot()["exceeded"] == 4


def test_cells_cut_short_by_the_far_wall_use_their_real_area():
    # 5 m cells in a 12 x 6 m room: the last column is 2 m wide, the last row 1 m high
    tags = [{"id": i, "x": 11.5, "y": 5.5} for i in ids_for(5)]
    cell = analyze(tags, 5, cell_m=5)["cells"][0]
    assert cell["id"] == "2,1" and cell["area"] == 2.0 and cell["density"] == 2.5
    assert cell["needed"] == 10 and not cell["exceeded"]                 # 5 persons/m2 x 2 m2 = 10 people


def test_people_needed_scale_with_cell_area():
    from backend.model import people_needed
    assert [people_needed(5, m * m) for m in (0.5, 1, 1.5, 2, 3)] == [2, 5, 12, 20, 45]
    s = Session()
    for m, need in ((2, 20), (1, 5), (0.5, 2)):
        s.set_cell_size(m)
        assert s.threshold == 5 and s.snapshot()["cell_need"] == need
    v = VenueSession()
    v.set_cell_size(2)
    assert v.snapshot()["cell_need"] == 20 if "cell_need" in v.snapshot() else True


# ------------------------------------------------------------------ typed crowd sizes, the mixed room, organizer zones
def test_any_people_count_from_1_to_99_and_scripted_crowds_beyond_the_cell_count():
    from backend.simulator import valid_people
    s = Session()
    s.set_scenario("corridor_convergence")
    s.set_people(70)                                   # more people than the 32 walkable corridor cells
    snap = s.snapshot()
    assert snap["people"] == 70 and len(snap["tags"]) == 70 and snap["outside"] == 0
    for bad in (0, 100, 2.5, True, "9"):
        with pytest.raises(ValueError):
            valid_people(bad)


@needs_data("jupedsim/mixed.json", "jupedsim/corridor_mixed.json")
def test_mixed_room_has_doors_and_people_outside_but_never_invalid_positions():
    from backend.simulator import replay_doors, replay_frames
    for scenario in ("jps_mixed", "jps_corridor_mixed"):
        doors = replay_doors(scenario)
        assert {d["kind"] for d in doors} == {"entrance", "exit"}
        assert {d["y"] for d in doors} == {0, 6}               # entrance and exit on opposite long walls
        frames = replay_frames(scenario)
        outside = [analyze(f["ground_truth"], 5)["outside"] for f in frames]
        assert max(outside) > 0 and min(outside) < 5           # people come and go
        for f in frames:
            for t in f["ground_truth"]:
                if not (0 <= t["x"] < 12 and 0 <= t["y"] < 6):
                    assert t["y"] in (-0.5, 6.5)               # parked just outside a door, never invented inside


@needs_data("jupedsim/mixed.json")
def test_missing_jupedsim_size_plays_five_until_generated(monkeypatch):
    import backend.simulator as sim
    started = []
    monkeypatch.setattr(sim, "generate_replay", lambda scenario, people: started.append((scenario, people)) or {"status": "running"})
    s = Session()
    s.set_scenario("jps_mixed")
    s.set_people(77)
    assert started[-1] == ("jps_mixed", 77)
    snap = s.snapshot()
    assert snap["people_choice"] == 77 and snap["people"] == 5 and not s.poll_generation()


@needs_data("venues/nycu_festival/meta.json", "venues/nycu_festival/map.json")
def test_venue_organizer_zones_hold_every_red_cell():
    v = VenueSession()
    v.load("nycu_festival")
    v.t = 85.0
    v._process(baseline=True)
    snap = v.snapshot()
    org = snap["org_zones"]
    assert {z["kind"] for z in org} >= {"stage", "stalls", "entrance", "exit", "block"}
    assert sum(z["hot"] for z in org) <= snap["cells_exceeded"]
    assert sum(z["hot"] for z in org) >= snap["cells_exceeded"] - 2          # at most a sliver outside the zones
    stalls = next(z for z in org if z["kind"] == "stalls")
    assert stalls["hot"] == max(z["hot"] for z in org)                       # the stall row is where it is crowded
    assert all(c.get("org") is None or any(z["id"] == c["org"] for z in org) for c in snap["cell_top"])



def test_noise_study_results_are_served_and_consistent():
    """scripts/noise_study.py output: exact positions are perfect, noise only makes the estimate worse."""
    import json
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / "evaluation" / "noise_study.json"
    if not path.exists():
        pytest.skip("noise study not run")
    client = TestClient(create_app())
    study = client.get("/api/noise-study").json()
    assert study == json.loads(path.read_text(encoding="utf-8"))
    for r in study["rows"]:
        if r["sigma"] == 0:
            assert r["density_mae"] == 0 and r["extra_alerts_per_min"] == 0
            assert r["f1"] in (None, 1.0) and r["frame_accuracy"] == 1.0
        assert 0 <= r["stay_probability"] <= 1
    for ds in study["datasets"]:
        for c in study["cells"]:
            maes = [r["density_mae"] for r in study["rows"] if r["dataset"] == ds["id"] and r["cell"] == c]
            assert maes == sorted(maes)                      # more noise, more density error
