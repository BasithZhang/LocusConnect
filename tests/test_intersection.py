"""Corridor + intersection room (JuPedSim replays jps_corridor_*): layout, crowd story, fog processing, UWB vs truth."""

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.model import DEFAULT_THRESHOLD, analyze, cell_at, exceeded_ids, ids_for
from backend.simulator import (CORRIDOR_PRESETS, CORRIDOR_WALLS, PEOPLE_CHOICES, REPLAY_DIR, REPLAYS, Session,
                               people_available, positions, replay_frames, replay_walls, source_frame)

S = "jps_corridor_narrow"
pytestmark = pytest.mark.skipif(not (REPLAY_DIR / "corridor_narrow.json").exists(), reason="corridor replays not exported")

CROSS_X, CORRIDOR_Y = (6, 8), (2, 4)          # north-south corridor x 6-8, east-west corridor y 2-4 (dashboard coords)
CORRIDOR_RUNS = tuple(s for s in REPLAYS if "corridor_" in s)


def in_wall(x, y, walls, margin=0.05):
    return any(w["x0"] + margin < x < w["x1"] - margin and w["y0"] + margin < y < w["y1"] - margin for w in walls)


def wall_cells(walls):
    """1 m cells lying entirely under a partition: nobody can ever stand there."""
    return {f"{ix},{iy}" for ix in range(12) for iy in range(6)
            if any(w["x0"] <= ix and ix + 1 <= w["x1"] and w["y0"] <= iy and iy + 1 <= w["y1"] for w in walls)}


def in_intersection(t):
    return CROSS_X[0] <= t["x"] <= CROSS_X[1] and CORRIDOR_Y[0] <= t["y"] <= CORRIDOR_Y[1]


def wall_set(walls):
    return {tuple(float(w[k]) for k in ("x0", "y0", "x1", "y1")) for w in walls}


def fog_transitions(frames, threshold, people, key="observed"):
    """Independent replay of the cell rule over one input stream: [(frame_index, cell, kind)], one per changed cell
    (within a frame in row-then-column order, as the fog node emits them)."""
    out, before = [], None
    for k, frame in enumerate(frames):
        now = exceeded_ids(analyze(frame[key], threshold, ids_for(people)))
        if before is not None:
            for c in sorted(now ^ before, key=lambda c: (int(c.split(",")[1]), int(c.split(",")[0]))):
                out.append((k, c, "EXCEEDED" if c in now else "CLEARED"))
        before = now
    return out


def play(scenario, people=5, threshold=DEFAULT_THRESHOLD):
    s = Session()
    s.set_people(people)
    s.set_scenario(scenario)
    s.configure(threshold)
    s.start()
    for _ in range(len(replay_frames(scenario, people)) + 3):
        s.tick()
    return s


def test_layout_walls_and_walkable_cells():
    walls = replay_walls(S)
    assert len(walls) == 4 and wall_set(walls) == wall_set(CORRIDOR_WALLS)
    blocked = wall_cells(walls)
    # walls + walkable floor = the whole 12 x 6 m room, in whole 1 m cells
    assert sum((w["x1"] - w["x0"]) * (w["y1"] - w["y0"]) for w in walls) == len(blocked) == 40
    assert 72 - len(blocked) == 32
    walkable = {f"{ix},{iy}" for ix in range(12) for iy in range(6)} - blocked
    assert walkable == ({f"{ix},{iy}" for ix in range(12) for iy in (2, 3)} |
                        {f"{ix},{iy}" for ix in (6, 7) for iy in range(6)})
    # every corridor crowd size has the same room; the open lab has no partitions
    for scenario in CORRIDOR_RUNS:
        for n in people_available(scenario):
            assert wall_set(replay_walls(scenario, n)) == wall_set(CORRIDOR_WALLS)
    assert replay_walls("jps_narrow") == () and replay_walls("narrow") == ()
    assert all(replay_walls(s) == CORRIDOR_WALLS for s in CORRIDOR_PRESETS)


@pytest.mark.parametrize("scenario", CORRIDOR_RUNS)
def test_nobody_walks_through_a_wall(scenario):
    for n in people_available(scenario):
        walls, blocked = replay_walls(scenario, n), wall_cells(replay_walls(scenario, n))
        for f in replay_frames(scenario, n):
            for t in f["ground_truth"]:
                if scenario.endswith("mixed") and cell_at(t["x"], t["y"]) == "outside":
                    # not in the room yet / any more: parked just outside the north or south door (corridor arms)
                    assert t["y"] in (-0.5, 6.5) and CROSS_X[0] <= t["x"] <= CROSS_X[1], (n, t)
                    continue
                assert not in_wall(t["x"], t["y"], walls), (n, f.get("frame_id"), t)
                assert cell_at(t["x"], t["y"]) not in blocked | {"outside", "invalid"}, (n, t)
                assert CORRIDOR_Y[0] <= t["y"] <= CORRIDOR_Y[1] or CROSS_X[0] <= t["x"] <= CROSS_X[1], t


def test_people_cross_the_intersection_from_all_four_arms():
    """Convergence run: people start in all four arms and every one of them reaches the junction, together."""
    frames = replay_frames("jps_corridor_convergence")
    seen = {}                                   # tag -> arms visited (W, E, N, S) and whether it passed the junction
    for f in frames:
        for t in f["ground_truth"]:
            arm = ("W" if t["x"] < CROSS_X[0] else "E" if t["x"] > CROSS_X[1] else
                   "N" if t["y"] < CORRIDOR_Y[0] else "S" if t["y"] > CORRIDOR_Y[1] else "X")
            seen.setdefault(t["id"], set()).add(arm)
    arms = set().union(*seen.values())
    assert {"W", "E", "N", "S", "X"} <= arms
    assert all("X" in a for a in seen.values()) and len(seen) == 5        # every participant passes the junction
    assert max(sum(in_intersection(t) for t in f["ground_truth"]) for f in frames) == 5   # they all meet there
    # in the narrow run people also come through the junction on their way east
    narrow = {}
    for f in replay_frames(S):
        for t in f["ground_truth"]:
            narrow.setdefault(t["id"], set()).add("X" if in_intersection(t) else "-")
    assert sum("X" in a for a in narrow.values()) >= 3


def test_counterflow_in_the_corridor():
    """15-person convergence: the west arm walks east while the east arm walks west, at the same time."""
    frames = replay_frames("jps_corridor_convergence", 15)
    both = 0
    for a, b in zip(frames, frames[2:]):                                  # 1 s apart
        dx = {t["id"]: t2["x"] - t["x"] for t, t2 in zip(a["ground_truth"], b["ground_truth"])
              if CORRIDOR_Y[0] <= t["y"] <= CORRIDOR_Y[1]}
        both += any(v > 0.5 for v in dx.values()) and any(v < -0.5 for v in dx.values())
    assert both >= 2                                                       # east- and westbound at the same time


@pytest.mark.parametrize("scenario", CORRIDOR_RUNS)
def test_cell_counts_match_known_positions_without_noise(scenario):
    for n in people_available(scenario):
        for f in replay_frames(scenario, n):
            out = analyze(f["ground_truth"], DEFAULT_THRESHOLD, ids_for(n))
            manual = {}
            for t in f["ground_truth"]:
                if 0 <= t["x"] < 12 and 0 <= t["y"] < 6:
                    key = f"{int(t['x'] // 1)},{int(t['y'] // 1)}"
                    manual[key] = manual.get(key, 0) + 1
            assert {c["id"]: c["occupancy"] for c in out["cells"]} == manual
            assert all(c["density"] == c["occupancy"] and c["exceeded"] == (c["occupancy"] >= DEFAULT_THRESHOLD)
                       for c in out["cells"])
            assert out["assigned_count"] + out["outside"] == n and not wall_cells(CORRIDOR_WALLS) & set(manual)
            assert out["outside"] == 0 or scenario.endswith("mixed")     # only the room with doors has people outside


def test_corridor_end_congestion_raises_and_clears_alerts():
    frames = replay_frames(S)
    # the 5-person run piles people into the dead end of the east corridor (x >= 8, y 2-4)
    truth_peaks = [analyze(f["ground_truth"], DEFAULT_THRESHOLD) for f in frames]
    best = max(truth_peaks, key=lambda st: st["peak"])
    ix, iy = (int(v) for v in best["peak_cell"].split(","))
    assert ix >= 8 and CORRIDOR_Y[0] <= iy < CORRIDOR_Y[1] and best["peak"] >= 4
    # the UWB stream reaches a lower peak; alerting at that peak must raise and clear in the dead end
    threshold = max(analyze(f["observed"], DEFAULT_THRESHOLD)["peak"] for f in frames)
    assert 2 <= threshold <= best["peak"]
    s = play(S, threshold=threshold)
    got = [(e["frame_id"], e["cell"], e["kind"]) for e in s.events]
    assert got == fog_transitions(frames, threshold, 5)
    kinds = [kind for _, _, kind in got]
    assert "EXCEEDED" in kinds and "CLEARED" in kinds
    assert all(int(c.split(",")[0]) >= 8 for _, c, _ in got)                # all in the east corridor
    assert not s.running and s.playback == "paused"                         # plays once


def test_uwb_classification_against_truth_is_reported_per_frame():
    """Per frame: congested (some cell >= 5) from UWB vs from the true positions, on the 20-person intersection run."""
    scenario, n = "jps_corridor_convergence", 20
    agree = total = tp = fn = fp = 0
    for f in replay_frames(scenario, n):
        truth = analyze(f["ground_truth"], DEFAULT_THRESHOLD, ids_for(n))["exceeded"] > 0
        used = analyze(f["observed"], DEFAULT_THRESHOLD, ids_for(n))["exceeded"] > 0
        total += 1
        agree += truth == used
        tp += truth and used
        fn += truth and not used
        fp += used and not truth
    assert tp + fn >= 20 and tp >= 1                                       # congested frames exist and some are seen
    from backend.results import validate_run
    row = validate_run(scenario, "uwb", n)
    assert (row["TP"], row["FN"], row["FP"], row["frames"]) == (tp, fn, fp, total)
    assert row["accuracy"] == pytest.approx(agree / total)


def test_api_and_snapshot_carry_walls():
    with TestClient(create_app()) as client:
        r = client.post("/api/control", json={"action": "scenario", "scenario": S})
        assert r.status_code == 200, r.text
        snap = r.json()
        assert snap["scenario"] == S and len(snap["walls"]) == 4 and len(snap["anchors"]) == 4
        assert wall_set(snap["walls"]) == wall_set(CORRIDOR_WALLS)
        assert "zones" not in snap and snap["cell_m"] == 1 and snap["room"] == {"width": 12, "height": 6}
        assert snap["threshold"] == DEFAULT_THRESHOLD
        assert not wall_cells(CORRIDOR_WALLS) & {c["id"] for c in snap["cells"]}
        assert S in REPLAYS


def test_threshold_is_the_same_rule_in_every_room():
    """No per-room threshold any more: the user's people-per-cell value survives every room change."""
    s = Session()
    s.configure(7)
    s.set_scenario(S)
    assert s.threshold == 7
    s.set_scenario("jps_narrow")
    assert s.threshold == 7
    s.set_scenario("corridor_convergence")
    s.configure(3)
    s.set_scenario("jps_convergence")
    assert s.threshold == 3
    assert Session().threshold == DEFAULT_THRESHOLD == 5


@pytest.mark.parametrize("scenario", CORRIDOR_RUNS)
def test_each_corridor_movement_gives_its_expected_alerts(scenario):
    for n in people_available(scenario):
        frames = replay_frames(scenario, n)
        truth_hot = {c for f in frames for c in exceeded_ids(analyze(f["ground_truth"], DEFAULT_THRESHOLD, ids_for(n)))}
        if scenario.endswith("dispersed"):
            assert truth_hot == set()                                       # normal: nobody crowds
        elif scenario.endswith("convergence"):                              # everyone meets in the intersection
            if n <= 20:
                assert truth_hot == {"7,3"}
            else:                                                           # a bigger crowd spills one cell further
                assert "7,3" in truth_hot and all(abs(int(c.split(",")[0]) - 7) + abs(int(c.split(",")[1]) - 3) <= 1
                                                  for c in truth_hot)
        elif scenario.endswith("mixed"):                                    # crowding at the attraction or the exit queue
            assert all(c not in wall_cells(CORRIDOR_WALLS) for c in truth_hot)
            assert all(6 <= int(c.split(",")[0]) <= 7 for c in truth_hot)     # intersection / north-south arms only
        elif n > 5:                                                         # narrow: the east corridor dead end
            assert truth_hot and all(int(c.split(",")[0]) >= 8 and c.split(",")[1] in ("2", "3") for c in truth_hot)
        s = play(scenario, n)
        got = [(e["frame_id"], e["cell"], e["kind"]) for e in s.events]
        want = fog_transitions(frames, DEFAULT_THRESHOLD, n)
        assert got == want[-100:]                                           # fog alerts follow the UWB stream only
        last = {} if len(want) <= 100 else None                             # (the session keeps the newest 100)
        if last is None:
            continue
        for _, cell, kind in got:                                           # alternating per cell
            assert last.get(cell, "CLEARED") != kind
            last[cell] = kind
        walls = replay_walls(scenario, n)
        assert all(not in_wall(t["x"], t["y"], walls) for f in frames for t in f["ground_truth"])


# --- scripted (exact) corridor movements and the results table

@pytest.mark.parametrize("scenario,congested", [("corridor_dispersed", set()), ("corridor_convergence", {"7,3"}),
                                                 ("corridor_narrow", {"11,2"})])
def test_scripted_corridor_paths_stay_in_the_corridors(scenario, congested):
    walls = replay_walls(scenario)
    assert walls == CORRIDOR_WALLS and len(walls) == 4
    blocked = wall_cells(walls)
    seen, peak = set(), 0
    for k in range(97):
        tags = positions(scenario, k * 0.5)
        assert not any(in_wall(t["x"], t["y"], walls) for t in tags), (k, tags)
        state = analyze(tags, DEFAULT_THRESHOLD)
        assert state["assigned_count"] == 5 and not blocked & {c["id"] for c in state["cells"]}
        seen |= exceeded_ids(state)
        peak = max(peak, state["peak"])
    assert seen == congested and peak == (5 if congested else 1)


def test_scripted_corridor_session_alerts_and_snapshot():
    s = Session()
    s.set_scenario("corridor_narrow")
    snap = s.snapshot()
    assert len(snap["walls"]) == 4 and snap["anchors"] == [] and s.threshold == DEFAULT_THRESHOLD
    s.start()
    for _ in range(96):
        s.tick()
    assert [(e["cell"], e["kind"]) for e in s.events] == [("11,2", "EXCEEDED"), ("11,2", "CLEARED")]


def test_scenario_results_cover_every_room_and_are_consistent():
    with TestClient(create_app()) as client:
        rows = client.get("/api/scenario-results").json()
    assert len(rows) == 14                                             # 12 + the two mixed JuPedSim rooms
    assert {(r["room"], r["positions"]) for r in rows} == {(a, b) for a in ("Open lab 12 x 6 m", "Corridor + intersection")
                                                          for b in ("Scripted (exact)", "JuPedSim + UWB")}
    expected_cells = {"convergence": ["3,2"], "narrow": ["11,2"], "corridor_convergence": ["7,3"],
                      "corridor_narrow": ["11,2"], "dispersed": [], "corridor_dispersed": []}
    for r in rows:
        assert r["threshold"] == DEFAULT_THRESHOLD and r["cell_m"] == 1
        assert r["positions_inside_walls"] == 0
        assert r["TP"] + r["FN"] + r["FP"] + r["TN"] == r["frames"]
        assert r["accuracy"] == pytest.approx((r["TP"] + r["TN"]) / r["frames"])
        assert r["missed_cells"] == sorted(set(r["congested_cells"]) - set(r["alerted_cells"]))
        assert r["false_alert_cells"] == sorted(set(r["alerted_cells"]) - set(r["congested_cells"]))
        assert r["alerted_cells"] == sorted({e["cell"] for e in r["events"] if e["kind"] == "EXCEEDED"})
        if r["positions"] == "Scripted (exact)":
            assert r["accuracy"] == 1.0 and r["count_mae"] == 0 and r["missing_readings"] == 0
            assert r["congested_cells"] == r["alerted_cells"] == expected_cells[r["scenario"]]
            assert not r["missed_cells"] and not r["false_alert_cells"]
            assert r["peak_true_cell"] == r["peak_fog_cell"] == (5 if r["congested_cells"] else 1)
            assert [e["kind"] for e in r["events"]] == (["EXCEEDED", "CLEARED"] if r["congested_cells"] else [])
        else:
            # the dashboard rows replay the 5-person runs (UWB noise can bunch readings, so the fog's fullest cell
            # may exceed the true one in the mixed room)
            assert r["frames"] == len(replay_frames(r["scenario"]))
            if not r["scenario"].endswith("mixed"):
                assert r["peak_fog_cell"] <= r["peak_true_cell"]
        if r["movement"] == "Dispersed":
            assert r["congested_cells"] == [] and r["accuracy"] == 1.0 and r["FP"] == 0
    assert set(CORRIDOR_PRESETS) <= {r["scenario"] for r in rows}


def test_playback_speed_control():
    with TestClient(create_app()) as client:
        r = client.post("/api/control", json={"action": "speed", "speed": 5})
        assert r.status_code == 200 and r.json()["speed"] == 5
        assert client.post("/api/control", json={"action": "speed", "speed": 3}).status_code == 422
        assert client.post("/api/control", json={"action": "start", "speed": 5}).status_code == 422
        client.post("/api/control", json={"action": "speed", "speed": 1})
    s = Session()
    s.set_speed(10)
    s.begin_evaluation(source_frame("dispersed", 0), DEFAULT_THRESHOLD)
    assert s.speed == 1                                   # the evaluation always runs at real time


def test_controlled_validation_true_positions_and_uwb_model():
    with TestClient(create_app()) as client:
        v = client.get("/api/validation").json()
    assert v["threshold"] == DEFAULT_THRESHOLD and v["cell_m"] == 1 and v["window_s"] == 2.0
    truth, uwb = v["summary"]["True positions"], v["summary"]["UWB model"]
    runs = sum(len(people_available(s)) for s in REPLAYS)
    assert truth["runs"] == uwb["runs"] == runs and len(v["runs"]) == 2 * runs
    # the exported sizes, plus any size simulated on request from the Live Monitor
    assert truth["people_sizes"] == uwb["people_sizes"] and set(PEOPLE_CHOICES) <= set(truth["people_sizes"])
    # fed the true positions, the fog node reproduces the reference exactly
    assert truth["accuracy"] == 1.0 and truth["false_alerts"] == 0 and truth["detected_within_2s"] == truth["crossings"] > 0
    assert truth["classification_target_met"] and truth["alert_target_met"]
    assert all(r["mean_delay_s"] in (None, 0.0) for r in v["runs"] if r["input"] == "True positions")
    # fed the UWB model: the summary is exactly the sum of its runs, and the HW3 target flags follow the numbers
    rows = [r for r in v["runs"] if r["input"] == "UWB model"]
    for key in ("crossings", "detected_within_2s", "false_alerts", "frames", "congested_frames", "normal_frames"):
        assert uwb[key] == sum(r[key] for r in rows), key
    assert uwb["congested_frames"] == truth["congested_frames"] >= 10 and uwb["normal_frames"] >= 10
    assert uwb["classification_target_met"] == (uwb["accuracy"] >= 0.90)
    assert uwb["alert_target_met"] == (uwb["crossings"] > 0 and uwb["detected_within_2s"] / uwb["crossings"] >= 0.90)
    assert uwb["peak_fog_cell"] >= 1 and truth["peak_true_cell"] >= 5
    # the dispersed runs never alert at the exported sizes (up to 20 people in 72 m2), with either input;
    # much larger crowds simulated on request (e.g. 60) do bunch up, so they are not part of this check
    assert all(r["crossings"] == r["false_alerts"] == r["FP"] == 0 and r["accuracy"] == 1.0
               for r in v["runs"] if r["movement"] == "Dispersed" and r["people"] <= 20)


# --- crowd size (People menu): 10 / 15 / 20 people in both rooms (JuPedSim runs)

@pytest.mark.parametrize("n", [10, 15, 20])
def test_more_people_in_the_open_lab(n):
    for move in ("dispersed", "convergence", "narrow"):
        scenario = "jps_" + move
        frames = replay_frames(scenario, n)
        s = Session()
        s.set_scenario(scenario)
        s.set_people(n)
        snap = s.snapshot()
        assert snap["people"] == n and len(snap["tags"]) == n and s.threshold == DEFAULT_THRESHOLD
        truth_hot = {c for f in frames for c in exceeded_ids(analyze(f["ground_truth"], DEFAULT_THRESHOLD, ids_for(n)))}
        assert bool(truth_hot) == (move != "dispersed"), (move, n)       # the true crowd gathers in convergence/narrow
        s.start()
        for _ in range(len(frames)):
            s.tick()
        assert [(e["frame_id"], e["cell"], e["kind"]) for e in s.events] == fog_transitions(frames, DEFAULT_THRESHOLD, n)
        if move == "dispersed":
            assert s.events == []


def test_people_rules():
    for scenario in ("dispersed", "corridor_narrow"):                 # scripted: generated for any size
        assert people_available(scenario) == PEOPLE_CHOICES
    for scenario in REPLAYS:                                           # JuPedSim: the exported sizes (5 always)
        assert 5 in people_available(scenario)
        if not scenario.endswith("mixed"):
            assert set(PEOPLE_CHOICES) <= set(people_available(scenario))
    s = Session()
    s.configure(7)
    s.set_scenario("jps_convergence")
    s.set_people(20)
    assert s.threshold == 7 and s.snapshot()["people"] == 20         # crowd size never changes the rule
    s.set_people(5)
    assert s.threshold == 7
    s.set_people(10)
    s.set_scenario("jps_corridor_narrow")                             # the choice carries over to another room
    snap = s.snapshot()
    assert snap["people"] == snap["people_choice"] == 10 and s.threshold == 7
    with TestClient(create_app()) as client:
        for bad in (0, 100, 5.5, True, "7", None):                     # any whole number 1-99 is allowed
            assert client.post("/api/control", json={"action": "people", "people": bad}).status_code == 422
        r = client.post("/api/control", json={"action": "people", "people": 7})   # scripted: generated at once
        assert r.status_code == 200 and r.json()["people"] == r.json()["people_choice"] == 7
        r = client.post("/api/control", json={"action": "people", "people": 10})
        assert r.status_code == 200 and r.json()["people_choice"] == 10
        client.post("/api/control", json={"action": "people", "people": 5})
