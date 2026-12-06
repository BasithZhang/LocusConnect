"""Evaluation instrumentation engineering checks, never research-run evidence."""

import asyncio
from copy import deepcopy
import json
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from backend.app import create_app
from backend.evaluation import (EvaluationConflict, EvaluationRunner, active_cells, active_event_ids,
                                canonical_json, metrics_for)
from backend.fixtures import load_fixtures, observations
from backend.model import analyze
from backend.simulator import Session, SourceFrame


class Clock:
    def __init__(self):
        self.now = 100.0
        self.hook = None

    def __call__(self):
        return self.now

    async def sleep(self, seconds):
        if self.hook:
            self.hook()
        self.now += seconds
        await asyncio.sleep(0)


def ack_payload(snapshot, viewer):
    return {"viewer_id": viewer, "run_id": snapshot["evaluation"]["run_id"],
            "case_id": snapshot["evaluation"]["case_id"],
            **{key: snapshot[key] for key in ("instance_id", "session_id", "frame_id", "revision")},
            "render_token": snapshot["evaluation"]["render_token"],
            "active_cells": active_cells(snapshot),
            "event_ids": active_event_ids(snapshot)}


def prepared_runner(tmp_path):
    clock = Clock()
    runner = EvaluationRunner(Session(), asyncio.Lock(), tmp_path, clock=clock, sleep=clock.sleep)
    viewer, connection = str(uuid4()), object()
    runner.register_viewer(viewer, connection)
    case = load_fixtures()["cases"][10]
    runner.run = {"run_id": str(uuid4())}
    (runner.runs / runner.run["run_id"]).mkdir()
    runner._status["status"] = "running"
    runner.selected_viewer, runner.selected_connection = viewer, connection
    runner.current = {"case": case, "frames": [], "events": [], "acks": []}
    runner.context = {"active": True, "run_id": runner.run["run_id"], "case_id": case["case_id"],
                      "case_index": 11, "total_cases": 20, "phase": "frames"}
    for packet in observations(case):
        frame = SourceFrame(packet["frame_id"], packet["elapsed"], "source", packet["ground_truth"], packet["observed"])
        if frame.frame_id == 0:
            runner.session.begin_evaluation(frame, 5)
        else:
            runner.session.process_evaluation(frame)
        runner.current["frames"].append({"frame_id": frame.frame_id})
    return runner, clock, viewer, connection


def test_metrics_have_known_confusion_density_denominators_and_nulls():
    empty = metrics_for([], [])
    for name in ("accuracy", "recall", "false_alert_rate", "density_mae", "alert_success_rate",
                 "latency_mean_s", "latency_max_s", "classification_target_met", "latency_target_met"):
        assert empty[name] is None
    rows = [{"confusion": confusion, "density_pairs": pairs, "density_mae": error, "noise_free_mismatches": 0}
            for confusion, pairs, error in (("TP", 3, .2), ("FP", 6, .1), ("TN", 3, 0), ("FN", 3, .1))]
    crossings = [{"outcome": "within_2s", "latency_s": .5} for _ in range(9)]
    crossings.append({"outcome": "missing", "latency_s": None})
    metrics = metrics_for(rows, crossings)
    assert [metrics[key] for key in ("TP", "FP", "TN", "FN")] == [1, 1, 1, 1]
    assert metrics["accuracy"] == metrics["recall"] == metrics["false_alert_rate"] == .5
    assert metrics["density_pairs"] == 15 and metrics["density_mae"] == pytest.approx(.1)
    assert metrics["crossings_total"] == 10 and metrics["alert_success_rate"] == .9
    assert metrics["latency_samples"] == 9 and metrics["latency_mean_s"] == .5
    assert metrics["latency_target_met"] is True and metrics["classification_target_met"] is False
    assert metrics_for(rows[:1], []) ["false_alert_rate"] is None


def test_ack_requires_successfully_published_exact_selected_socket_and_first_receipt(tmp_path):
    runner, clock, viewer, connection = prepared_runner(tmp_path)
    # HTTP and other clients cannot obtain the selected render token.
    assert "render_token" not in runner.snapshot()["evaluation"]
    assert "render_token" not in runner.snapshot(viewer, object())["evaluation"]
    snapshot = runner.snapshot(viewer, connection)
    payload = ack_payload(snapshot, viewer)
    assert payload["active_cells"] == ["3,2"] and len(payload["event_ids"]) == 1   # C01 ends with five in cell 3,2
    with pytest.raises(EvaluationConflict):
        runner.acknowledge(payload)
    runner.published(payload["render_token"])
    for key, value in (("viewer_id", str(uuid4())), ("run_id", str(uuid4())), ("case_id", "N01"),
                       ("instance_id", str(uuid4())), ("session_id", str(uuid4())), ("frame_id", 2),
                       ("revision", 0), ("render_token", str(uuid4())),
                       ("active_cells", []), ("active_cells", ["3,3"]), ("active_cells", ["3,2", "3,3"]),
                       ("event_ids", []), ("event_ids", [str(uuid4())])):
        with pytest.raises(EvaluationConflict):
            runner.acknowledge({**payload, key: value})
    for key in ("active_cells", "event_ids"):
        with pytest.raises(EvaluationConflict):
            runner.acknowledge({**payload, key: payload[key] * 2})
    first = runner.acknowledge(payload)
    clock.now += 5
    duplicate = runner.acknowledge(payload)
    assert first["accepted"] and duplicate["duplicate"]
    assert duplicate["received_at"] == first["received_at"]
    assert len(runner.current["acks"]) == 1
    assert runner.current["acks"][0]["received_monotonic"] == 100
    runner.unregister_viewer(connection)
    runner.register_viewer(viewer, object())
    with pytest.raises(EvaluationConflict):
        runner.acknowledge(payload)


def test_active_event_ids_excludes_cleared_history_and_previous_onset():
    snapshot = {"cells": [{"id": "3,2", "exceeded": True}, {"id": "4,2", "exceeded": False},
                          {"id": "11,5", "exceeded": True}],
                "events": [{"id": "old", "cell": "3,2", "kind": "EXCEEDED"},
                           {"id": "clear", "cell": "3,2", "kind": "CLEARED"},
                           {"id": "new", "cell": "3,2", "kind": "EXCEEDED"},
                           {"id": "inactive", "cell": "4,2", "kind": "EXCEEDED"},
                           {"id": "corner", "cell": "11,5", "kind": "EXCEEDED"},
                           {"id": "cleared-elsewhere", "cell": "0,0", "kind": "CLEARED"}]}
    assert active_cells(snapshot) == ["11,5", "3,2"]
    assert active_event_ids(snapshot) == ["corner", "new"]


def current_case():
    case = load_fixtures()["cases"][10]  # Independently known C01: cell 3,2 first holds five on frame 6.
    session = Session()
    frames = []
    for packet in observations(case):
        source = SourceFrame(packet["frame_id"], packet["elapsed"], "source", packet["ground_truth"], packet["observed"])
        if source.frame_id == 0:
            session.begin_evaluation(source, 5)
        else:
            session.process_evaluation(source)
        state = session.snapshot()
        frames.append({"frame_id": source.frame_id, "received_monotonic": source.elapsed,
                       "cells": state["cells"], "outside": state["outside"]})
    return {"case": case, "frames": frames, "events": session.events, "acks": []}


@pytest.mark.parametrize("latency,outcome", [(0, "within_2s"), (2, "within_2s"), (2.001, "late"), (None, "missing")])
def test_crossing_deadline_uses_receipt_clock_and_retains_failure_denominator(tmp_path, latency, outcome):
    runner = EvaluationRunner(Session(), asyncio.Lock(), tmp_path)
    current = current_case()
    event = current["events"][0]
    assert event["cell"] == "3,2" and event["frame_id"] == 6 and event["kind"] == "EXCEEDED"
    assert [(e["cell"], e["kind"]) for e in current["events"]] == [("3,2", "EXCEEDED")]   # one transition only
    if latency is not None:
        current["acks"] = [{"event_ids": [event["id"]], "active_cells": ["3,2"],
                            "received_monotonic": 3.0 + latency}]
    case, crossings = runner._case_results(current)
    assert case["observed_cells"] == {"3,2": 5}
    assert case["observed_peak"] == 5 and case["observed_peak_cell"] == "3,2" and case["observed_outside"] == 0
    # every cell occupied in the observed or clean frame: 5+5+5+5+3+2+1+1+1 cell-frames
    assert case["density_pairs"] == sum(len(frame["reference_cells"]) for frame in current["case"]["frames"]) == 28
    assert case["density_mae"] == 0
    assert case["noise_free_mismatches"] == 0 and case["confusion"] == "TP"
    assert len(crossings) == case["crossings_total"] == 1
    assert crossings[0]["outcome"] == outcome
    assert crossings[0]["latency_s"] == pytest.approx(latency) if latency is not None else crossings[0]["latency_s"] is None


@pytest.mark.parametrize("event_frame", [5, 9])
def test_early_or_out_of_window_events_cannot_count_as_detection(tmp_path, event_frame):
    runner = EvaluationRunner(Session(), asyncio.Lock(), tmp_path)
    current = current_case()
    event = current["events"][0]
    event["frame_id"] = event_frame
    current["acks"] = [{"event_ids": [event["id"]], "active_cells": ["3,2"], "received_monotonic": 3.5}]
    _, crossings = runner._case_results(current)
    assert crossings[0]["outcome"] == "missing" and crossings[0]["event_id"] is None
    if event_frame == 5:
        assert crossings[0]["early_preexisting_event_ids"] == [event["id"]]


def test_earliest_one_to_one_observed_onset_and_negative_or_inactive_ack_rejected(tmp_path):
    runner = EvaluationRunner(Session(), asyncio.Lock(), tmp_path)
    current = current_case()
    first = current["events"][0]
    second = {**first, "id": "later", "frame_id": 7}
    other_cell = {**first, "id": "elsewhere", "cell": "3,3", "frame_id": 6}
    current["events"] += [second, other_cell]
    current["acks"] = [{"event_ids": [second["id"]], "active_cells": ["3,2"], "received_monotonic": 3.5},
                       {"event_ids": [first["id"]], "active_cells": [], "received_monotonic": 3.5},
                       {"event_ids": [first["id"]], "active_cells": ["3,3"], "received_monotonic": 3.5},
                       {"event_ids": [first["id"]], "active_cells": ["3,2"], "received_monotonic": 2.5}]
    _, crossings = runner._case_results(current)
    assert crossings[0]["event_id"] == first["id"] and crossings[0]["outcome"] == "missing"
    current["case"]["crossings"].append(deepcopy(current["case"]["crossings"][0]))
    _, crossings = runner._case_results(current)
    assert [crossing["event_id"] for crossing in crossings] == [first["id"], "later"]


def expected_density_pairs():
    """Cell-frame pairs of the full study: every cell occupied in the observed or the clean frame."""
    total = 0
    for case in load_fixtures()["cases"]:
        for packet, frame in zip(observations(case), case["frames"]):
            observed = {cell["id"] for cell in analyze(packet["observed"], case["threshold"])["cells"]}
            total += len(observed | set(frame["reference_cells"]))
    return total


def test_complete_instrumented_engineering_run_persists_and_recovers_latest(tmp_path):
    async def scenario():
        clock = Clock()
        runner = EvaluationRunner(Session(), asyncio.Lock(), tmp_path, clock=clock, sleep=clock.sleep)
        viewer, connection = str(uuid4()), object()
        runner.register_viewer(viewer, connection)
        seen = set()
        def render():
            if runner.context and runner.current and runner.current["frames"]:
                snapshot = runner.snapshot(viewer, connection)
                identity = (snapshot["session_id"], snapshot["frame_id"], snapshot["revision"])
                if identity not in seen:
                    seen.add(identity)
                    payload = ack_payload(snapshot, viewer)
                    runner.published(payload["render_token"])
                    runner.acknowledge(payload)
        clock.hook = render
        status = runner.start(viewer)
        await runner.task
        assert runner.status()["status"] == "completed"
        assert runner.latest["metrics"]["case_count"] == 20
        assert runner.latest["metrics"]["density_pairs"] == expected_density_pairs()
        assert runner.latest["metrics"]["noise_free_mismatches"] == 0
        assert runner.latest["metrics"]["TP"] == runner.latest["metrics"]["TN"] == 10
        assert runner.latest["metrics"]["FP"] == runner.latest["metrics"]["FN"] == 0
        assert runner.latest["metrics"]["crossings_total"] == 10
        assert runner.latest["metrics"]["alerts_within_2s"] + runner.latest["metrics"]["alerts_missing"] == 10
        fixtures = {case["case_id"]: case for case in load_fixtures()["cases"]}
        for row in runner.latest["cases"]:
            final = fixtures[row["case_id"]]["frames"][8]
            if fixtures[row["case_id"]]["noise"]["distribution"] == "none":
                assert row["observed_cells"] == final["reference_cells"] and row["density_mae"] == 0
                assert row["observed_outside"] == final["reference_outside"]
            assert (row["observed_peak"] >= 5) == (row["reference_class"] == "Congested")
            if row["reference_class"] == "Congested":
                assert row["observed_peak_cell"] == next(iter(final["reference_cells"]))
        assert {c["cell"] for c in runner.latest["crossings"]} == {c["cell"] for case in fixtures.values()
                                                                   for c in case["crossings"]}
        assert runner.session.snapshot()["playback"] == "ready" and runner.session.frame_id == 0
        assert runner.context is None
        run_id = status["run_id"]
        result = runner.get_run(run_id)
        assert result["manifest"]["actual_executed_case_ids"] == [case["case_id"] for case in load_fixtures()["cases"]]
        assert "dist/app.js" in result["manifest"]["source_files_sha256"]
        assert len(result["manifest"]["artifact_sha256"]) == 5
        saved = runner.artifact(run_id, "frames.jsonl").read_bytes()
        assert sum(json.loads(line)["type"] == "frame" for line in saved.splitlines()) == 180
        restored = EvaluationRunner(Session(), asyncio.Lock(), tmp_path)
        assert restored.latest == result
        assert restored.artifact(run_id, "frames.jsonl").read_bytes() == saved
        assert restored.artifact(run_id, "../run.json") is None
        assert restored.artifact(run_id, "run.json") is None
        assert restored.get_run("../" + run_id) is None
    asyncio.run(scenario())


def test_immediate_cancellation_and_process_interruption_never_publish_latest(tmp_path):
    async def scenario():
        for cancel in (True, False):
            directory = tmp_path / str(cancel)
            runner = EvaluationRunner(Session(), asyncio.Lock(), directory)
            viewer = str(uuid4())
            runner.register_viewer(viewer, object())
            run_id = runner.start(viewer)["run_id"]
            if cancel:
                runner.cancel(run_id)
                await runner.task
            else:
                await runner.shutdown()
            run = runner.get_run(run_id)
            assert run["status"] == ("cancelled" if cancel else "failed")
            assert run["cases"] == [] and run["metrics"]["case_count"] == 0
            assert runner.latest is None and not (directory / "latest.json").exists()
            assert not runner.active and runner.session.playback == "ready"
    asyncio.run(scenario())


def test_crashed_progress_recovers_as_incomplete_without_fabricated_completed_rows(tmp_path):
    async def scenario():
        runner = EvaluationRunner(Session(), asyncio.Lock(), tmp_path)
        viewer = str(uuid4())
        runner.register_viewer(viewer, object())
        run_id = runner.start(viewer)["run_id"]
        progress = (tmp_path / "runs" / run_id / "progress.json").read_bytes()
        runner.cancel(run_id)
        await runner.task
        directory = tmp_path / "runs" / run_id
        (directory / "run.json").unlink()
        (directory / "progress.json").write_bytes(progress)
        recovered = EvaluationRunner(Session(), asyncio.Lock(), tmp_path)
        result = recovered.get_run(run_id)
        assert result["status"] == "failed" and "interrupted" in result["error"].lower()
        assert result["metrics"]["case_count"] == 0 and result["metrics"]["accuracy"] is None
        assert recovered.latest is None
    asyncio.run(scenario())


def test_api_requires_live_viewer_locks_controls_cancels_and_whitelists_artifacts(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        assert client.get("/api/evaluation/latest").json() is None
        viewer = str(uuid4())
        assert client.post("/api/evaluation/start", json={"viewer_id": viewer}).status_code == 409
        assert client.post("/api/evaluation/start", json={"viewer_id": "bad"}).status_code == 422
        with client.websocket_connect("/ws") as websocket:
            assert websocket.receive_json()["type"] == "state"
            websocket.send_json({"type": "evaluation_viewer", "viewer_id": viewer})
            ready = websocket.receive_json()
            assert ready == {"type": "evaluation_viewer_ready", "viewer_id": viewer}
            started = client.post("/api/evaluation/start", json={"viewer_id": viewer})
            assert started.status_code == 200
            run_id = started.json()["run_id"]
            assert client.post("/api/control", json={"action": "start"}).status_code == 409
            assert client.post("/api/evaluation/start", json={"viewer_id": viewer}).status_code == 409
            assert client.post("/api/evaluation/cancel", json={"run_id": str(uuid4())}).status_code == 409
            snapshot = websocket.receive_json()
            assert snapshot["evaluation"]["case_index"] == 1 and snapshot["frame_id"] <= 1
            assert "render_token" not in client.get("/api/state").json()["evaluation"]
            payload = ack_payload(snapshot, viewer)
            assert client.post("/api/evaluation/ack", json=payload).status_code == 200
            assert client.post("/api/evaluation/ack", json=payload).json()["duplicate"] is True
            assert client.post("/api/evaluation/ack", json={**payload, "revision": -1}).status_code == 422
            assert client.post("/api/evaluation/cancel", json={"run_id": run_id}).status_code == 200
            deadline = monotonic() + 2
            while client.get("/api/evaluation/status").json()["status"] == "running" and monotonic() < deadline:
                sleep(.01)
            assert client.get("/api/evaluation/status").json()["status"] == "cancelled"
            assert client.post("/api/evaluation/ack", json=payload).status_code == 409
            assert client.post("/api/control", json={"action": "reset"}).status_code == 200
            assert client.get("/api/evaluation/latest").json() is None
            assert client.get(f"/api/evaluation/runs/{run_id}").json()["status"] == "cancelled"
            assert client.get(f"/api/evaluation/runs/{run_id}/artifacts/manifest.json").status_code == 200
            assert client.get(f"/api/evaluation/runs/{run_id}/artifacts/run.json").status_code == 404
            assert client.get(f"/api/evaluation/runs/{run_id}/artifacts/%2e%2e%2frun.json").status_code == 404
            assert client.get("/api/evaluation/runs/not-a-uuid").status_code == 404


def test_noise_free_outside_and_cell_count_mismatches_are_counted(tmp_path):
    runner = EvaluationRunner(Session(), asyncio.Lock(), tmp_path)
    current = current_case()
    current["frames"][3] = {**current["frames"][3], "outside": 1}             # fog reported somebody outside
    cells = deepcopy(current["frames"][8]["cells"])
    cells[0]["occupancy"] = 4                                                # and one person short in cell 3,2
    current["frames"][8] = {**current["frames"][8], "cells": cells}
    case, _ = runner._case_results(current)
    assert case["noise_free_mismatches"] == 2
    assert case["density_pairs"] == 28 and case["density_mae"] == pytest.approx(1 / 28)


def test_render_ack_api_bounds_active_cells_to_the_72_room_cells(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        payload = {"viewer_id": str(uuid4()), "run_id": str(uuid4()), "case_id": "C01", "instance_id": str(uuid4()),
                   "session_id": str(uuid4()), "frame_id": 0, "revision": 0, "render_token": str(uuid4()),
                   "event_ids": []}
        too_many = [f"{ix},{iy}" for ix in range(12) for iy in range(6)] + ["0,0"]
        assert client.post("/api/evaluation/ack", json={**payload, "active_cells": too_many}).status_code == 422
        assert client.post("/api/evaluation/ack", json={**payload, "active_cells": [3]}).status_code == 422
        assert client.post("/api/evaluation/ack", json={**payload, "active_zones": ["A"]}).status_code == 422
        # well-formed but no run is accepting acknowledgements
        assert client.post("/api/evaluation/ack", json={**payload, "active_cells": too_many[:72]}).status_code == 409
