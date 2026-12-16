"""venue-sim (JuPedSim + UWB) replays through the same fog path as the scripted presets."""

import pytest
from fastapi.testclient import TestClient

from backend import simulator
from backend.app import create_app
from backend.model import DEFAULT_THRESHOLD, analyze, exceeded_ids, ids_for
from backend.simulator import REPLAYS, Session, people_available, replay_frames, replay_path
from data_marks import needs_data

pytestmark = needs_data(*sorted({f"jupedsim/{replay_path(s).name}" for s in REPLAYS}))

# The JuPedSim runs were authored to reach the same gathering cells as the scripted presets (24 s = frame 47 of the
# export, which starts at 0.5 s once the first UWB readings have arrived). corridor_narrow: the five people queue
# into the east dead end, four of them in its last cell.
KEYFRAME = {"jps_convergence": ("3,2", 5), "jps_narrow": ("11,2", 5), "jps_corridor_convergence": ("7,3", 5),
            "jps_corridor_narrow": ("11,2", 4)}


def transitions(frames, threshold, people=5, key="observed"):
    out, before = [], None
    for k, frame in enumerate(frames):
        now = exceeded_ids(analyze(frame[key], threshold, ids_for(people)))
        if before is not None:
            for c in sorted(now ^ before, key=lambda c: (int(c.split(",")[1]), int(c.split(",")[0]))):
                out.append((k, c, "EXCEEDED" if c in now else "CLEARED"))
        before = now
    return out


@pytest.mark.parametrize("scenario", sorted(REPLAYS))
def test_replay_files_are_five_tag_frames_with_truth_kept_apart(scenario):
    frames = replay_frames(scenario)
    assert len(frames) >= 100
    key = analyze(frames[47]["ground_truth"], DEFAULT_THRESHOLD)
    if scenario in KEYFRAME:
        assert (key["peak_cell"], key["peak"]) == KEYFRAME[scenario]
    else:   # dispersed: nobody ever shares a cell with four others
        assert max(analyze(f["ground_truth"], DEFAULT_THRESHOLD)["peak"] for f in frames) < DEFAULT_THRESHOLD
    assert sum(c["occupancy"] for c in key["cells"]) == key["assigned_count"]
    if scenario.endswith("mixed"):                       # people come in and leave: the rest are outside the room
        assert key["assigned_count"] + key["outside"] == 5 and key["invalid"] == 0
    else:
        assert key["assigned_count"] == 5
    # observed comes from the UWB model, so it differs from ground truth (noise) but stays close
    # (a tag without a UWB reading yet has null coordinates; compare the ones that have one)
    truth = {t["id"]: t for t in frames[47]["ground_truth"]}
    pairs = [(truth[b["id"]], b) for b in frames[47]["observed"] if b["x"] is not None and b["y"] is not None
             and 0 <= truth[b["id"]]["y"] < 6]           # people outside the doors carry no UWB measurement
    assert len(pairs) >= 3
    for a, b in pairs:
        assert (a["x"], a["y"]) != (b["x"], b["y"]) and abs(a["x"] - b["x"]) < 1.5 and abs(a["y"] - b["y"]) < 1.5


@pytest.mark.parametrize("scenario", sorted(REPLAYS))
def test_larger_crowd_files_have_matching_identities(scenario):
    for n in people_available(scenario):
        frames = replay_frames(scenario, n)
        assert len(frames) >= 100
        for frame in (frames[0], frames[-1]):
            for key in ("ground_truth", "observed"):
                assert sorted(t["id"] for t in frame[key]) == list(ids_for(n))


@pytest.mark.parametrize("scenario,cell", [("jps_convergence", "3,2"), ("jps_narrow", "11,2")])
def test_five_person_uwb_stream_stays_below_the_cell_threshold_while_the_truth_reaches_it(scenario, cell):
    """With 5 people the UWB positions scatter over neighbouring cells: the fog (fed UWB) raises no alert at 5,
    although the true positions put all five in one cell."""
    frames = replay_frames(scenario)
    assert any(exceeded_ids(analyze(f["ground_truth"], DEFAULT_THRESHOLD)) == {cell} for f in frames)
    assert max(analyze(f["observed"], DEFAULT_THRESHOLD)["peak"] for f in frames) < DEFAULT_THRESHOLD
    session = Session()
    session.set_scenario(scenario)
    session.start()
    for _ in range(len(frames) + 5):
        session.tick()
    assert session.events == []


@pytest.mark.parametrize("scenario", ["jps_convergence", "jps_narrow"])
def test_replay_raises_and_clears_threshold_events_then_holds_last_frame(scenario):
    frames = replay_frames(scenario)
    threshold = max(analyze(f["observed"], DEFAULT_THRESHOLD)["peak"] for f in frames)   # what the UWB stream reaches
    assert threshold >= 2
    session = Session()
    session.set_scenario(scenario)
    session.configure(threshold)
    session.start()
    for _ in range(len(frames) + 5):
        session.tick()
    got = [(e["frame_id"], e["cell"], e["kind"]) for e in session.events]
    assert got == transitions(frames, threshold)                     # fog alerts follow the observed stream exactly
    assert got and got[0][2] == "EXCEEDED" and any(kind == "CLEARED" for _, _, kind in got)
    last = {}
    for _, cell, kind in got:                                         # one event per transition, alternating
        assert last.get(cell, "CLEARED") != kind
        last[cell] = kind
    assert all(e["occupancy"] >= threshold for e in session.events if e["kind"] == "EXCEEDED")
    assert all(e["occupancy"] < threshold for e in session.events if e["kind"] == "CLEARED")
    assert session.playback == "paused" and session.frame_id == len(frames) - 1
    session.reset()
    assert session.frame_id == 0 and session.scenario == scenario and session.events == []
    assert session.threshold == threshold


def test_fog_uses_observed_not_ground_truth():
    session = Session()
    session.set_scenario("jps_convergence")
    frame = replay_frames("jps_convergence")[0]
    assert [(t["x"], t["y"]) for t in session.snapshot()["tags"]] == [(t["x"], t["y"]) for t in frame["observed"]]
    assert session.snapshot()["ground_truth"] == frame["ground_truth"]
    assert session.snapshot()["cells"] == analyze(frame["observed"], DEFAULT_THRESHOLD)["cells"]


def test_missing_reading_is_reported_invalid_not_invented(monkeypatch):
    frames = list(replay_frames("jps_dispersed"))
    gap = {**frames[0], "observed": [{**frames[0]["observed"][0], "x": None, "y": None}, *frames[0]["observed"][1:]]}
    monkeypatch.setattr(simulator, "replay_frames", lambda scenario, people=5: (gap, *frames[1:]))
    session = Session()
    session.set_scenario("jps_dispersed")
    snap = session.snapshot()
    assert snap["invalid"] == 1 and snap["tags"][0]["cell"] == "invalid" and snap["tags"][0]["x"] is None
    assert snap["assigned_count"] == 4 and sum(c["occupancy"] for c in snap["cells"]) == 4


def test_api_accepts_replay_scenarios_and_reports_missing_data(monkeypatch, tmp_path):
    client = TestClient(create_app(evaluation_dir=tmp_path))
    state = client.post("/api/control", json={"action": "scenario", "scenario": "jps_narrow"}).json()
    assert state["scenario"] == "jps_narrow" and state["frame_id"] == 0
    replay_frames.cache_clear()
    monkeypatch.setattr(simulator, "REPLAY_DIR", tmp_path / "nothing-here")
    try:
        response = client.post("/api/control", json={"action": "scenario", "scenario": "jps_dispersed"})
        assert response.status_code == 422 and "Replay data missing" in response.json()["detail"]
        assert client.get("/api/state").json()["scenario"] == "jps_narrow"
    finally:
        replay_frames.cache_clear()
