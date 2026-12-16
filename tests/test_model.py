"""Noise-free engineering checks; these do not execute the HW3 research catalog."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from math import hypot, inf, nan

import pytest

from backend.model import DEFAULT_THRESHOLD, IDS, THRESHOLD_RANGE, analyze, cell_at, exceeded_ids
from backend.simulator import Session, positions, source_frame, validate_threshold
from data_marks import needs_data


@pytest.mark.parametrize("x,y,expected", [
    (0, 0, "0,0"), (0.999999, 0.999999, "0,0"), (1, 0, "1,0"), (0, 1, "0,1"),
    (3.999999, 2.999999, "3,2"), (4, 3, "4,3"), (6, 2.5, "6,2"), (5.999999, 2.5, "5,2"),
    (8.5, 3, "8,3"), (8.5, 2.999999, "8,2"),
    (11.999999, 5.999999, "11,5"), (11, 5, "11,5"),
    (12, 3, "outside"), (4, 6, "outside"), (-0.000001, 2, "outside"),
    (1, -0.000001, "outside"), (12, 6, "outside"), (12.5, -1, "outside"),
])
def test_half_open_room_and_cell_boundaries(x, y, expected):
    assert cell_at(x, y) == expected


def test_every_cell_of_the_room_is_reachable_and_ids_are_floor_coordinates():
    seen = {cell_at(ix + 0.5, iy + 0.5) for ix in range(12) for iy in range(6)}
    assert seen == {f"{ix},{iy}" for ix in range(12) for iy in range(6)} and len(seen) == 72
    # lower/left edges belong to the cell, upper/right edges to the next one
    for ix in range(12):
        for iy in range(6):
            assert cell_at(ix, iy) == f"{ix},{iy}"


@pytest.mark.parametrize("coordinate", [None, nan, inf, -inf, "1", True, False, [], {}])
def test_bad_coordinates_are_invalid_without_coercion(coordinate):
    assert cell_at(coordinate, 1) == "invalid"
    assert cell_at(1, coordinate) == "invalid"


def test_invalid_missing_and_outside_positions_are_separate_and_json_safe():
    tags = [
        {"id": "tag_01", "x": nan, "y": 1},
        {"id": "tag_02", "x": 2},
        {"id": "tag_03", "x": None, "y": None},
        {"id": "tag_04", "x": 12, "y": 3},
        {"id": "tag_05", "x": 10, "y": 5},
    ]
    state = analyze(tags, DEFAULT_THRESHOLD)
    assert [point["cell"] for point in state["tags"]] == ["invalid"] * 3 + ["outside", "10,5"]
    assert state["tags"][0]["x"] is None
    assert state["tags"][1]["y"] is None
    assert state["tags"][2]["x"] is state["tags"][2]["y"] is None
    assert state["invalid"] == 3 and state["outside"] == 1
    assert state["assigned_count"] == 1 and state["tracked_count"] == 5
    assert state["assigned_count"] + state["outside"] + state["invalid"] == 5
    assert [(cell["id"], cell["occupancy"]) for cell in state["cells"]] == [("10,5", 1)]
    assert state["peak"] == 1 and state["peak_cell"] == "10,5" and state["exceeded"] == 0
    assert tags[0]["x"] is nan  # The producer's record is not rewritten.


def test_empty_room_has_no_cells_and_no_peak():
    tags = [{"id": identity, "x": 12, "y": 6} for identity in IDS]
    state = analyze(tags, DEFAULT_THRESHOLD)
    assert state["cells"] == [] and state["peak"] == 0 and state["peak_cell"] is None
    assert state["exceeded"] == 0 and state["outside"] == 5 and state["assigned_count"] == 0


@pytest.mark.parametrize("mutation", ["missing", "extra", "duplicate", "unexpected", "null_id", "list_id", "not_object"])
def test_malformed_identity_sets_are_rejected(mutation):
    tags = positions("dispersed", 0)
    if mutation == "missing":
        tags.pop()
    elif mutation == "extra":
        tags.append({"id": "tag_06", "x": 1, "y": 1})
    elif mutation == "duplicate":
        tags[-1]["id"] = "tag_01"
    elif mutation == "unexpected":
        tags[-1]["id"] = "tag_06"
    elif mutation == "null_id":
        tags[-1]["id"] = None
    elif mutation == "list_id":
        tags[-1]["id"] = []
    else:
        tags[-1] = None
    with pytest.raises(ValueError):
        analyze(tags, DEFAULT_THRESHOLD)


def test_count_at_or_above_threshold_alerts_and_one_below_does_not():
    # four people in cell (3,2) plus one exactly on its x=4 boundary (cell 4,2)
    tags = [{"id": identity, "x": x, "y": y}
            for identity, (x, y) in zip(IDS, [(3.1, 2.1), (3.9, 2.9), (3.0, 2.0), (3.999999, 2.5), (4.0, 2.5)])]
    state = analyze(tags, 4)
    assert [(c["id"], c["occupancy"]) for c in state["cells"]] == [("3,2", 4), ("4,2", 1)]
    four = state["cells"][0]
    assert four["density"] == 4.0 and four["threshold"] == 4 and four["exceeded"] is True   # 4 >= 4
    assert state["exceeded"] == 1 and exceeded_ids(state) == {"3,2"}
    assert analyze(tags, 5)["cells"][0]["exceeded"] is False                               # 4 < 5
    assert analyze(tags, 5)["exceeded"] == 0 and exceeded_ids(analyze(tags, 5)) == set()
    tags[-1]["x"] = 3.999999                                                                # fifth joins: 5 >= 5
    five = analyze(tags, 5)
    assert len(five["cells"]) == 1
    assert {k: v for k, v in five["cells"][0].items() if k not in ("size", "area", "needed")} == {
        "id": "3,2", "x": 3, "y": 2, "occupancy": 5, "density": 5.0, "threshold": 5, "exceeded": True}
    assert five["peak"] == 5 and five["peak_cell"] == "3,2" and five["exceeded"] == 1
    assert analyze(tags, 6)["exceeded"] == 0


def test_cells_are_sorted_by_count_then_row_then_column():
    tags = [{"id": identity, "x": x, "y": y}
            for identity, (x, y) in zip(IDS, [(9.5, 0.5), (2.5, 4.5), (1.5, 4.5), (2.2, 4.2), (11.5, 0.5)])]
    state = analyze(tags, DEFAULT_THRESHOLD)
    assert [c["id"] for c in state["cells"]] == ["2,4", "9,0", "11,0", "1,4"]
    assert state["peak_cell"] == "2,4" and state["peak"] == 2
    assert all(c["density"] == c["occupancy"] for c in state["cells"])   # 1 m2 cells


@pytest.mark.parametrize("scenario,cell", [("dispersed", None), ("convergence", "3,2"), ("narrow", "11,2")])
def test_reference_keyframes_repeatable_continuous_moving_paths(scenario, cell):
    keyframe = analyze(positions(scenario, 24), DEFAULT_THRESHOLD)
    if cell is None:
        assert keyframe["peak"] == 1 and keyframe["exceeded"] == 0 and len(keyframe["cells"]) == 5
    else:
        assert [(c["id"], c["occupancy"]) for c in keyframe["cells"]] == [(cell, 5)]
        assert keyframe["peak_cell"] == cell and exceeded_ids(keyframe) == {cell}
    initial = positions(scenario, 0)
    assert positions(scenario, 48) == initial
    assert positions(scenario, 24) == positions(scenario, 72)
    assert positions(scenario, 0.5) != initial
    assert analyze(initial, DEFAULT_THRESHOLD)["peak"] == 1   # every path starts dispersed
    previous = initial
    hot_frames = []
    for frame_id in range(1, 193):
        current = positions(scenario, frame_id / 2)
        assert current == positions(scenario, frame_id / 2)
        assert [tag["id"] for tag in current] == list(IDS)
        state = analyze(current, DEFAULT_THRESHOLD)
        assert state["assigned_count"] == 5 and state["outside"] == state["invalid"] == 0
        assert sum(c["occupancy"] for c in state["cells"]) == 5
        assert all(c["density"] == c["occupancy"] for c in state["cells"])
        assert exceeded_ids(state) <= ({cell} if cell else set())
        if state["exceeded"]:
            hot_frames.append(frame_id % 96)
        # continuous motion: at most 1 m/s, except the 10 m narrow-passage walk (at most 1.4 m/s, normal walking)
        step_limit = 0.7 if scenario == "narrow" else 0.5
        assert max(hypot(a["x"] - b["x"], a["y"] - b["y"]) for a, b in zip(current, previous)) < step_limit
        previous = current
    if cell is None:
        assert hot_frames == []
    else:
        # one contiguous alert window per 48 s cycle (about 16.5-30 s), containing the 24 s keyframe
        window = sorted(set(hot_frames))
        assert window == list(range(window[0], window[-1] + 1)) and window[0] < 48 < window[-1]
        assert 30 <= window[0] <= 36 and 56 <= window[-1] <= 62


def test_clean_ground_truth_is_independent_and_never_used_for_observed_counts():
    frame = source_frame("dispersed", 0)
    original = deepcopy(frame.ground_truth)
    frame.observed[0]["x"] = 12
    frame.observed[1].pop("y")
    session = Session()
    session._process(frame)
    snapshot = session.snapshot()
    assert snapshot["ground_truth"] == original
    assert snapshot["outside"] == snapshot["invalid"] == 1
    assert snapshot["assigned_count"] == 3
    snapshot["ground_truth"][0]["x"] = -999
    snapshot["tags"][0]["x"] = -999
    assert session.snapshot()["ground_truth"] == original
    assert session.snapshot()["tags"][0]["x"] == 12


def test_snapshot_describes_the_grid_and_has_no_zones():
    snapshot = Session().snapshot()
    assert snapshot["cell_m"] == 1 and snapshot["room"] == {"width": 12, "height": 6}
    assert snapshot["threshold"] == DEFAULT_THRESHOLD == 5 and snapshot["walls"] == []
    assert "zones" not in snapshot and "peak_cell" in snapshot and isinstance(snapshot["cells"], list)


class Clock:
    def __init__(self):
        self.time = datetime(2026, 10, 18, tzinfo=timezone.utc)

    def __call__(self):
        self.time += timedelta(milliseconds=1)
        return self.time.isoformat().replace("+00:00", "Z")


def test_controls_preserve_pause_and_source_timestamps_and_revision_order():
    session = Session(clock=Clock())
    first = session.snapshot()
    assert first["frame_id"] == first["elapsed"] == 0
    assert first["playback"] == "ready" and first["running"] is False
    session.pause()
    assert session.snapshot()["playback"] == "paused"  # Even at zero.
    session.start()
    for _ in range(48):
        session.tick()
    session.pause()
    paused = session.snapshot()
    assert paused["frame_id"] == 48 and paused["elapsed"] == 24
    assert paused["event_time"] <= paused["received_at"] <= paused["processed_at"] <= paused["emitted_at"]
    for _ in range(4):
        session.tick()
    heartbeat = session.snapshot()
    for key in ("session_id", "frame_id", "elapsed", "revision", "event_time", "received_at", "processed_at", "tags",
                "cells"):
        assert heartbeat[key] == paused[key]
    assert heartbeat["emitted_at"] > paused["emitted_at"]
    session.start()
    session.tick()
    assert session.frame_id == 49
    assert session.snapshot()["event_time"] > paused["event_time"]
    session.reset()
    reset = session.snapshot()
    assert reset["session_id"] != first["session_id"]
    assert reset["frame_id"] == reset["elapsed"] == 0
    assert reset["revision"] > heartbeat["revision"] > first["revision"]


def expected_transitions(scenario, frames, threshold=DEFAULT_THRESHOLD):
    """Independent replay of the rule: (frame_id, cell, kind) for every change after frame 0."""
    out, before = [], exceeded_ids(analyze(positions(scenario, 0), threshold))
    for frame_id in range(1, frames + 1):
        now = exceeded_ids(analyze(positions(scenario, frame_id / 2), threshold))
        out += [(frame_id, cell, "EXCEEDED") for cell in sorted(now - before)]
        out += [(frame_id, cell, "CLEARED") for cell in sorted(before - now)]
        before = now
    return out


@pytest.mark.parametrize("scenario,cell", [("convergence", "3,2"), ("narrow", "11,2")])
def test_transitions_only_once_then_clear_and_reset_history(scenario, cell):
    session = Session()
    session.set_scenario(scenario)
    session.start()
    for _ in range(48):
        session.tick()
    events = session.snapshot()["events"]
    assert [(event["cell"], event["kind"]) for event in events] == [(cell, "EXCEEDED")]
    assert 30 <= events[0]["frame_id"] < 48 and events[0]["elapsed"] == events[0]["frame_id"] / 2
    assert events[0]["occupancy"] == 5 and events[0]["density"] == 5.0 and "zone" not in events[0]
    assert events[0]["session_id"] == session.session_id
    for _ in range(48):
        session.tick()
    assert [(event["cell"], event["kind"]) for event in session.events] == [(cell, "EXCEEDED"), (cell, "CLEARED")]
    assert session.events[1]["occupancy"] < 5
    assert [(e["frame_id"], e["cell"], e["kind"]) for e in session.events] == expected_transitions(scenario, 96)
    assert len({event["id"] for event in session.events}) == 2
    session.reset()
    assert session.events == [] and not session.running
    assert session.scenario == scenario
    session.configure(2)
    assert session.threshold == 2 and session.events == []
    session.set_scenario("dispersed")
    assert session.threshold == 2 and session.events == []


def test_baseline_frames_never_create_events_even_when_already_congested():
    session = Session()
    session.begin_evaluation(source_frame("convergence", 48), 5)    # starts with all five in cell (3,2)
    assert exceeded_ids(session.state) == {"3,2"} and session.events == []
    session.process_evaluation(source_frame("convergence", 49))     # still congested: no transition
    assert session.events == []
    session.process_evaluation(source_frame("dispersed", 50))       # leaves: exactly one CLEARED
    assert [(e["cell"], e["kind"]) for e in session.events] == [("3,2", "CLEARED")]
    session.begin_evaluation(source_frame("convergence", 48), 5)    # a new baseline wipes the history
    assert session.events == []


@needs_data("jupedsim/corridor_convergence_n20.json")
def test_threshold_change_reestablishes_baseline_without_events():
    session = Session()
    session.set_people(20)
    session.set_scenario("jps_corridor_convergence")
    session.configure(2)
    assert session.state["exceeded"] >= 1                 # several cells already hold two people at frame 0
    assert session.events == []                           # configuration is not movement


def test_transition_history_is_bounded_and_ids_do_not_repeat():
    session = Session()
    session.set_scenario("narrow")
    session.start()
    for _ in range(96 * 52):
        session.tick()
    assert len(session.events) == 100
    assert len({event["id"] for event in session.events}) == 100
    assert session.events[0]["id"].endswith(":5")
    kinds = [event["kind"] for event in session.events]
    assert kinds == ["EXCEEDED", "CLEARED"] * 50          # strictly alternating, one event per transition


@pytest.mark.parametrize("value", [nan, inf, -inf, None, True, False, "5", 0, 1, 1.999, 21, 20.5, 5.5,
                                   4.000000000000001, -5, [], {}])
def test_threshold_validation_and_rejected_configuration_is_atomic(value):
    with pytest.raises(ValueError):
        validate_threshold(value)
    session = Session()
    before = session.snapshot()
    with pytest.raises(ValueError):
        session.configure(value)
    after = session.snapshot()
    before.pop("emitted_at")
    after.pop("emitted_at")
    assert after == before


def test_threshold_endpoints_and_whole_floats_are_accepted_as_integers():
    assert THRESHOLD_RANGE == (2, 20)
    for value, expected in ((2, 2), (20, 20), (5, 5), (5.0, 5), (2.0, 2)):
        result = validate_threshold(value)
        assert result == expected and type(result) is int
    session = Session()
    session.configure(20.0)
    assert session.threshold == 20 and type(session.threshold) is int


def test_instance_identity_survives_session_resets_but_not_backend_recreation():
    session = Session()
    first = session.snapshot()
    session.reset()
    session.set_scenario("convergence")
    session.configure(7)
    latest = session.snapshot()
    assert latest["instance_id"] == first["instance_id"]
    assert latest["session_id"] != first["session_id"]
    assert latest["revision"] > first["revision"]
    assert Session().snapshot()["instance_id"] != first["instance_id"]
