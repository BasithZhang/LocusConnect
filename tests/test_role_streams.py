"""The role streams /ws/attendee and /ws/exhibitor (TestClient, fake clock as in test_attendee_api.py)."""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.app import create_app
from density_sets import RF6

EDGE = (1.3, 2.8)


@pytest.fixture
def app(tmp_path):
    return create_app(evaluation_dir=tmp_path / "evaluation", attendee_dir=tmp_path / "attendee")


@pytest.fixture
def clock(app):
    now = [1_800_000_000.0]
    app.state.demo_stream.clock = lambda: now[0]
    return now


@pytest.fixture
def client(app):
    with TestClient(app, client=("127.0.0.1", 50000)) as c:
        c.post("/api/demo/control", json={"action": "mode", "mode": "realtime"})
        yield c


def ingest(client, tag, x, y):
    r = client.post("/api/positions/ingest", json={"source": "s", "kind": "actual",
                                                   "positions": [{"tag": tag, "x": x, "y": y}]})
    assert r.status_code == 200


def step(client, app, clock, where: dict, seconds: float):
    for _ in range(int(seconds / 0.25)):
        for tag, (x, y) in where.items():
            ingest(client, tag, x, y)
        client.portal.call(app.state.demo_stream.frame)
        clock[0] += 0.25


def receive_until(ws, pred, limit=60):
    for _ in range(limit):
        f = ws.receive_json()
        if pred(f):
            return f
    raise AssertionError("no matching frame")


def test_ws_exhibitor_refuses_wrong_code(client, app):
    code = app.state.attendee.codes["edgemind"]
    wrong = "AAAAAA" if code != "AAAAAA" else "BBBBBB"
    for url in (f"/ws/exhibitor?booth=edgemind&code={wrong}", "/ws/exhibitor?booth=edgemind",
                f"/ws/exhibitor?booth=nowhere&code={code}"):
        with pytest.raises(WebSocketDisconnect) as err:
            with client.websocket_connect(url) as ws:
                ws.receive_json()
        assert err.value.code == 4403, url
    with client.websocket_connect(f"/ws/exhibitor?booth=edgemind&code={code}") as ws:
        f = ws.receive_json()
    assert f["booth"]["id"] == "edgemind" and f["role"] == "exhibitor"


def test_ws_attendee_rejects_bad_tag(client):
    with pytest.raises(WebSocketDisconnect) as err:
        with client.websocket_connect("/ws/attendee?tag=" + "x" * 33) as ws:
            ws.receive_json()
    assert err.value.code == 4422


def test_ws_attendee_streams_own_position_only(client, app, clock):
    with client.websocket_connect("/ws/attendee?tag=A") as ws:
        step(client, app, clock, {"A": (3.0, 1.5), "B": (6.4321, 4.5678)}, 1.0)
        frames = [ws.receive_json() for _ in range(3)]
    for f in frames:
        assert '"B"' not in str(f).replace("'", '"') and "6.4321" not in str(f)
    assert frames[-1]["me"]["tag"] == "A" and frames[-1]["role"] == "attendee"


def test_ws_attendee_gets_summary_url_after_leaving(client, app, clock):
    with client.websocket_connect("/ws/attendee?tag=L1") as ws:
        step(client, app, clock, {"L1": EDGE}, 6)
        step(client, app, clock, {"L1": (8.0, 0.5)}, 1)
        step(client, app, clock, {}, 6)
        f = receive_until(ws, lambda f: f["summary"]["ready"])
    assert f["summary"]["url"].startswith("/reports/me/realtime/") and "/L1.html?key=" in f["summary"]["url"]


def test_organizer_snapshot_keeps_everything(client, app, clock):
    with client.websocket_connect("/ws/demo") as ws:
        step(client, app, clock, {"A": (3.0, 1.5), "B": (6.0, 4.0)}, 0.5)
        snap = receive_until(ws, lambda s: len([t for t in s["tags"] if t["x"] is not None]) == 2)
    assert {"room", "event", "stats", "env", "density"} <= set(snap)


def test_ws_security_stream_contains_only_aggregate_alerts(client, app, clock):
    client.post("/api/demo/control", json={"action": "density", "method": "grid", "threshold": 2})
    points = {f"person-{i}": point for i, point in enumerate(RF6)}
    with client.websocket_connect("/ws/security") as ws:
        step(client, app, clock, points, 5)
        frame = receive_until(ws, lambda item: bool(item["zones"]))
    alert = frame["zones"][0]
    assert set(alert) == {"id", "where", "where_kind", "near", "groups", "people", "density", "since", "for_s", "level",
                          "clearing", "rect", "staff", "exit"}
    assert alert["people"] >= 2
    assert not ({"tags", "truth", "positions", "feed", "stats", "density"} & set(frame))
    assert not any(tag in str(frame) for tag in points)


def test_ws_security_requires_local_access_or_token(app):
    remote = TestClient(app, client=("192.0.2.1", 50000))
    with pytest.raises(WebSocketDisconnect) as error:
        with remote.websocket_connect("/ws/security") as ws:
            ws.receive_json()
    assert error.value.code == 4403


def test_exhibitor_socket_closed_when_codes_change(client, app, clock):
    hub = app.state.attendee
    code = hub.codes["edgemind"]
    with client.websocket_connect(f"/ws/exhibitor?booth=edgemind&code={code}") as ws:
        ws.receive_json()
        hub.codes["edgemind"] = "ZZZZZZ" if code != "ZZZZZZ" else "YYYYYY"
        with pytest.raises(WebSocketDisconnect) as err:
            for _ in range(20):
                client.portal.call(app.state.demo_stream.frame)
                ws.receive_json()
    assert err.value.code == 4403
