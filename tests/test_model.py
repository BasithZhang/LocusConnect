"""Noise-free engineering checks; these do not execute the HW3 research catalog."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from math import hypot, inf, nan

import pytest

from backend.model import IDS, analyze, zone_at
from backend.simulator import Session, positions, source_frame, validate_threshold


@pytest.mark.parametrize("x,y,expected", [
    (0, 0, "A"), (3.999999, 5.999999, "A"), (4, 0, "B"),
    (9.999999, 3, "B"), (10, 0, "C"), (11.999999, 5.999999, "C"),
    (12, 3, "outside"), (4, 6, "outside"), (-0.000001, 2, "outside"),
    (1, -0.000001, "outside"), (12, 6, "outside"),
])
def test_half_open_room_and_zone_boundaries(x, y, expected):
    assert zone_at(x, y) == expected


@pytest.mark.parametrize("coordinate", [None, nan, inf, -inf, "1", True, [], {}])
def test_bad_coordinates_are_invalid_without_coercion(coordinate):
    assert zone_at(coordinate, 1) == "invalid"
    assert zone_at(1, coordinate) == "invalid"


def test_invalid_missing_and_outside_positions_are_separate_and_json_safe():
    tags = [
        {"id": "tag_01", "x": nan, "y": 1},
        {"id": "tag_02", "x": 2},
        {"id": "tag_03", "x": None, "y": None},
        {"id": "tag_04", "x": 12, "y": 3},
        {"id": "tag_05", "x": 10, "y": 5},
    ]
    state = analyze(tags, 0.1)
    assert [point["zone"] for point in state["tags"]] == ["invalid"] * 3 + ["outside", "C"]
    assert state["tags"][0]["x"] is None
    assert state["tags"][1]["y"] is None
    assert state["tags"][2]["x"] is state["tags"][2]["y"] is None
    assert state["invalid"] == 3 and state["outside"] == 1
    assert state["assigned_count"] == 1 and state["tracked_count"] == 5
    assert state["assigned_count"] + state["outside"] + state["invalid"] == 5
    assert [zone["occupancy"] for zone in state["zones"]] == [0, 0, 1]
    assert tags[0]["x"] is nan  # The producer's record is not rewritten.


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
        analyze(tags, 0.1)


def test_full_precision_density_strict_equality_and_rounded_lookalikes():
    tags = [{"id": identity, "x": x, "y": 1}
            for identity, x in zip(IDS, [1, 2, 3, 5, 11])]
    below_rounded_value = analyze(tags, 0.12)["zones"][0]
    assert below_rounded_value["density"] == 3 / 24
    assert below_rounded_value["exceeded"] is True  # 0.125 > 0.12, even if display rounds.
    equal = analyze(tags, 0.125)["zones"][0]
    assert equal["exceeded"] is False
    assert analyze(tags, 0.13)["zones"][0]["exceeded"] is False


@pytest.mark.parametrize("scenario,expected", [
    ("dispersed", [2, 2, 1]), ("convergence", [3, 2, 0]), ("narrow", [1, 1, 3]),
])
def test_reference_keyframes_repeatable_continuous_moving_paths(scenario, expected):
    assert [zone["occupancy"] for zone in analyze(positions(scenario, 24), 0.1)["zones"]] == expected
    initial = positions(scenario, 0)
    assert positions(scenario, 48) == initial
    assert positions(scenario, 24) == positions(scenario, 72)
    assert positions(scenario, 0.5) != initial
    previous = initial
    for frame_id in range(1, 193):
        current = positions(scenario, frame_id / 2)
        assert current == positions(scenario, frame_id / 2)
        assert [tag["id"] for tag in current] == list(IDS)
        state = analyze(current, 0.1)
        assert state["assigned_count"] == 5 and state["outside"] == state["invalid"] == 0
        assert sum(zone["occupancy"] for zone in state["zones"]) == 5
        assert all(zone["density"] == zone["occupancy"] / zone["area"] for zone in state["zones"])
        assert max(hypot(a["x"] - b["x"], a["y"] - b["y"]) for a, b in zip(current, previous)) < 0.5
        previous = current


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
    for key in ("session_id", "frame_id", "elapsed", "revision", "event_time", "received_at", "processed_at", "tags"):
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


@pytest.mark.parametrize("scenario,zone", [("convergence", "A"), ("narrow", "C")])
def test_transitions_only_once_then_clear_and_reset_history(scenario, zone):
    session = Session()
    session.set_scenario(scenario)
    session.start()
    for _ in range(48):
        session.tick()
    events = session.snapshot()["events"]
    assert [(event["zone"], event["kind"]) for event in events] == [(zone, "EXCEEDED")]
    assert events[0]["frame_id"] <= 48
    assert events[0]["session_id"] == session.session_id
    for _ in range(48):
        session.tick()
    assert [(event["zone"], event["kind"]) for event in session.events] == [(zone, "EXCEEDED"), (zone, "CLEARED")]
    assert len({event["id"] for event in session.events}) == 2
    session.reset()
    assert session.events == [] and not session.running
    assert session.scenario == scenario
    session.configure(0.01)
    assert all(zone["exceeded"] for zone in session.state["zones"])
    assert session.events == []  # Configuration establishes active baseline, not movement.
    session.set_scenario("dispersed")
    assert session.threshold == 0.01 and session.events == []


def test_transition_history_is_bounded_and_ids_do_not_repeat():
    session = Session()
    session.set_scenario("narrow")
    session.start()
    for _ in range(96 * 52):
        session.tick()
    assert len(session.events) == 100
    assert len({event["id"] for event in session.events}) == 100
    assert session.events[0]["id"].endswith(":5")


@pytest.mark.parametrize("value", [nan, inf, -inf, None, True, "0.1", 0, 0.51, 0.105, 0.30000000000000004])
def test_threshold_validation_and_rejected_configuration_is_atomic(value):
    session = Session()
    before = session.snapshot()
    with pytest.raises(ValueError):
        session.configure(value)
    after = session.snapshot()
    before.pop("emitted_at")
    after.pop("emitted_at")
    assert after == before


def test_threshold_endpoints_are_accepted():
    assert validate_threshold(0.01) == 0.01
    assert validate_threshold(0.50) == 0.50


def test_instance_identity_survives_session_resets_but_not_backend_recreation():
    session = Session()
    first = session.snapshot()
    session.reset()
    session.set_scenario("convergence")
    session.configure(0.15)
    latest = session.snapshot()
    assert latest["instance_id"] == first["instance_id"]
    assert latest["session_id"] != first["session_id"]
    assert latest["revision"] > first["revision"]
    assert Session().snapshot()["instance_id"] != first["instance_id"]
