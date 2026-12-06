"""Real ASGI API, background-source and WebSocket lifecycle checks."""

import csv
from pathlib import Path
from time import monotonic

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app


@pytest.fixture
def client():
    with TestClient(create_app()) as test_client:
        yield test_client


def without_emit(snapshot):
    return {key: value for key, value in snapshot.items() if key != "emitted_at"}


def test_health_static_dashboard_and_authoritative_planned_csv(client):
    assert client.get("/api/health").json() == {"status": "ok", "mode": "simulation"}
    assert client.get("/").status_code == 200
    assert "LocusConnect" in client.get("/").text
    assert client.get("/app.js").status_code == 200
    source = Path(__file__).resolve().parents[1] / "evaluation" / "PLANNED_TEST_CATALOG.csv"
    with source.open(newline="", encoding="utf-8") as file:
        expected = list(csv.DictReader(file))
    catalog = client.get("/api/catalog").json()
    assert catalog == expected and len(catalog) == 20
    assert all(row["execution_status"] == "Not run yet" for row in catalog)
    assert all(row["result"] == "" for row in catalog)


@pytest.mark.parametrize("payload", [
    {}, {"action": "bogus"}, {"action": "scenario"},
    {"action": "scenario", "scenario": "other"},
    {"action": "configure"}, {"action": "configure", "threshold": 0},
    {"action": "configure", "threshold": 1}, {"action": "configure", "threshold": 21},
    {"action": "configure", "threshold": 5.5}, {"action": "configure", "threshold": 0.1},
    {"action": "configure", "threshold": "5"}, {"action": "configure", "threshold": True},
    {"action": "configure", "threshold": None}, {"action": "configure", "threshold": [5]},
    {"action": "configure", "threshold": 5, "scenario": "narrow"},
    {"action": "start", "threshold": 5}, {"action": "reset", "unexpected": 1},
])
def test_invalid_controls_return_422_without_mutation(client, payload):
    before = client.get("/api/state").json()
    response = client.post("/api/control", json=payload)
    assert response.status_code == 422
    assert without_emit(client.get("/api/state").json()) == without_emit(before)


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity"])
def test_nonfinite_raw_json_is_rejected_without_invalid_json_response(client, literal):
    before = client.get("/api/state").json()
    response = client.post("/api/control", content='{"action":"configure","threshold":' + literal + '}',
                           headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    assert response.json()["detail"]
    assert without_emit(client.get("/api/state").json()) == without_emit(before)


def test_control_session_resets_are_independent_from_frame_and_global_revision(client):
    first = client.get("/api/state").json()
    assert first["playback"] == "ready" and first["frame_id"] == 0
    paused = client.post("/api/control", json={"action": "pause"}).json()
    assert paused["playback"] == "paused" and paused["frame_id"] == 0
    configured = client.post("/api/control", json={"action": "configure", "threshold": 7}).json()
    assert configured["threshold"] == 7 and configured["events"] == []
    scenario = client.post("/api/control", json={"action": "scenario", "scenario": "narrow"}).json()
    reset = client.post("/api/control", json={"action": "reset"}).json()
    assert len({snapshot["session_id"] for snapshot in (first, configured, scenario, reset)}) == 4
    assert first["revision"] < paused["revision"] < configured["revision"] < scenario["revision"] < reset["revision"]
    assert reset["scenario"] == "narrow" and reset["threshold"] == 7
    assert reset["playback"] == "ready" and not reset["running"]
    assert reset["frame_id"] == reset["elapsed"] == 0 and reset["events"] == []


def test_websocket_initial_state_2hz_data_and_paused_heartbeats(client):
    with client.websocket_connect("/ws") as websocket:
        first = websocket.receive_json()
        assert first["type"] == "state" and first["frame_id"] == 0
        assert first["playback"] == "ready"
        started = monotonic()
        ready_heartbeat = websocket.receive_json()
        assert 0.30 <= monotonic() - started < 2
        assert without_emit(ready_heartbeat) == without_emit(first)
        assert ready_heartbeat["emitted_at"] > first["emitted_at"]

        # A browser cannot bypass validated HTTP controls through this output stream.
        websocket.send_json({"action": "start"})
        assert websocket.receive_json()["playback"] == "ready"
        client.post("/api/control", json={"action": "start"})
        for _ in range(4):
            running = websocket.receive_json()
            if running["frame_id"] > 0:
                break
        assert running["playback"] == "running" and running["frame_id"] > 0
        assert running["elapsed"] == running["frame_id"] / 2
        assert running["tags"] != first["tags"]
        assert running["event_time"] > first["event_time"]

        paused = client.post("/api/control", json={"action": "pause"}).json()
        for _ in range(4):
            frozen = websocket.receive_json()
            if frozen["revision"] == paused["revision"]:
                break
        assert frozen["playback"] == "paused"
        heartbeat = websocket.receive_json()
        assert without_emit(heartbeat) == without_emit(paused)
        assert heartbeat["emitted_at"] > frozen["emitted_at"]
        client.post("/api/control", json={"action": "start"})
        for _ in range(4):
            resumed = websocket.receive_json()
            if resumed["frame_id"] > paused["frame_id"]:
                break
        assert resumed["frame_id"] > paused["frame_id"]
        assert resumed["session_id"] == paused["session_id"]


@pytest.mark.parametrize("value,expected", [(2, 2), (20, 20), (5, 5), (12.0, 12)])
def test_threshold_endpoints_and_whole_numbers_are_accepted_over_http(client, value, expected):
    state = client.post("/api/control", json={"action": "configure", "threshold": value})
    assert state.status_code == 200, state.text
    body = state.json()
    assert body["threshold"] == expected and isinstance(body["threshold"], int)
    assert body["events"] == [] and body["frame_id"] == 0
    assert all(cell["threshold"] == expected for cell in body["cells"])


def test_state_is_a_one_metre_grid_without_zones(client):
    state = client.get("/api/state").json()
    assert "zones" not in state and state["cell_m"] == 1 and state["room"] == {"width": 12, "height": 6}
    assert state["threshold"] == 5 and state["walls"] == []
    assert sum(cell["occupancy"] for cell in state["cells"]) == state["assigned_count"] == 5
    assert state["peak_cell"] == state["cells"][0]["id"] and state["peak"] == state["cells"][0]["occupancy"]
    assert all(point["cell"] == f"{int(point['x'])},{int(point['y'])}" for point in state["tags"])
