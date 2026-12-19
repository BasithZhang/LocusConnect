"""HTTP and WebSocket API of the Live demo (backend/attendee_api.py).

The 10 Hz producer runs for real, but its clock is replaced by a fake one (`stream.clock`) so presence (4 s to
arrive) can be walked through without sleeping; `frame()` is called on the app's event loop via the portal.
"""
import base64
import dataclasses
import time

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.attendee_api import merge_frame
from backend.demo_venue import Alignment

BOOTH = "edgemind"
BOOTH_SPOT = (1.3, 2.8)  # inside EdgeMind AI's presence strip
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 100
SNAPSHOT_KEYS = {"mode", "sources", "auto_reset", "follow", "tags", "truth", "booths", "event", "stats", "env",
                 "events", "feed", "heat", "sources_status", "sim"}


@pytest.fixture
def app(tmp_path):
    return create_app(evaluation_dir=tmp_path / "evaluation", attendee_dir=tmp_path / "attendee")


@pytest.fixture
def clock(app):
    now = [1_000_000.0]
    app.state.demo_stream.clock = lambda: now[0]
    return now


@pytest.fixture
def client(app):
    with TestClient(app, client=("127.0.0.1", 50000)) as c:
        yield c


def ingest(client, tag, x, y, kind="simulated", source="s"):
    r = client.post("/api/positions/ingest",
                    json={"source": source, "kind": kind, "positions": [{"tag": tag, "x": x, "y": y}]})
    assert r.status_code == 200, r.text
    return r


def walk(client, app, clock, tag, xy, seconds, kind="simulated"):
    """Stand at xy for `seconds` of fake time: a position and one frame every 0.5 s."""
    stream = app.state.demo_stream
    for _ in range(int(seconds / 0.5) + 1):
        ingest(client, tag, *xy, kind=kind)
        client.portal.call(stream.frame)
        clock[0] += 0.5
    clock[0] -= 0.5


def receive(ws):
    """The next /ws/demo frame merged into the ones before (fast frames carry only what moves), as the browser does."""
    ws._merged = merge_frame(getattr(ws, "_merged", None), ws.receive_json())
    return ws._merged


def frame_until(ws, pred, limit=40):
    for _ in range(limit):
        snap = receive(ws)
        if pred(snap):
            return snap
    raise AssertionError("no matching frame")


def tag_of(snap, tag):
    return next((t for t in snap["tags"] if t["tag"] == tag), None)


def visits_of(app, tag, booth=BOOTH):
    return [v for v in app.state.attendee.store.visits() if v.tag == tag and v.booth_id == booth]


def control(client, **body):
    return client.post("/api/demo/control", json=body)


# ---------------------------------------------------------------- input

def test_ingest_http_then_snapshot_has_tag(client, app, clock):
    r = ingest(client, "P1", 2.0, 3.0)
    assert r.json() == {"accepted": 1}
    client.portal.call(app.state.demo_stream.frame)
    with client.websocket_connect("/ws/demo") as ws:
        snap = frame_until(ws, lambda s: tag_of(s, "P1") is not None)
    t = tag_of(snap, "P1")
    assert (t["kind"], t["x"], t["y"]) == ("simulated", 2.0, 3.0)


def test_ingest_http_rejects_bad_input_and_hub_unchanged(client, app, clock):
    hub = app.state.attendee
    ok = {"tag": "P1", "x": 1.0, "y": 1.0}
    bad = [
        {"source": "s", "kind": "simulated", "positions": [{"tag": f"T{i}", "x": 1.0, "y": 1.0} for i in range(10_000)]},
        {"source": "s", "kind": "ghost", "positions": [ok]},
        {"source": "s", "kind": "simulated", "positions": [{**ok, "x": "1.0"}]},
        {"source": "s", "kind": "simulated", "positions": [{**ok, "x": 501.0}]},
    ]
    for body in bad:
        r = client.post("/api/positions/ingest", json=body)
        assert r.status_code == 422
        assert "1.0" not in r.text  # inputs are not echoed
    r = client.post("/api/positions/ingest", content=b'{"source":"s","kind":"simulated","positions":'
                                                     b'[{"tag":"P1","x":NaN,"y":1}]}',
                    headers={"content-type": "application/json"})
    assert r.status_code == 422
    assert hub.fixes(clock[0]) == {} and hub.source_status(clock[0]) == []


def test_ingest_ws_bad_frame_keeps_socket_open(client, app, clock):
    with client.websocket_connect("/ws/positions/ingest") as ws:
        ws.send_text('{"source":"s","kind":"simulated","positions":[{"tag":"P1","x":NaN,"y":1}]}')
        assert "error" in ws.receive_json()
        ws.send_text("not json")
        assert "error" in ws.receive_json()
        ws.send_text('{"source":"s","kind":"ghost","positions":[]}')
        assert "error" in ws.receive_json()
        ws.send_bytes(b"\x00\x01")
        assert "error" in ws.receive_json()
        assert app.state.attendee.fixes(clock[0]) == {}
        ws.send_json({"source": "s", "kind": "simulated", "positions": [{"tag": "P1", "x": 2.0, "y": 3.0}]})
        assert ws.receive_json() == {"accepted": 1}
    assert set(app.state.attendee.fixes(clock[0])) == {"P1"}


# ---------------------------------------------------------------- snapshots

def test_demo_ws_streams_snapshots(client):
    with client.websocket_connect("/ws/demo") as ws:
        a = receive(ws)             # a new viewer gets the last full snapshot first
        b = receive(ws)
        c = receive(ws)
    assert a["type"] == "full" and set(a) >= SNAPSHOT_KEYS and set(b) >= SNAPSHOT_KEYS and set(c) >= SNAPSHOT_KEYS
    assert a["mode"] == "simulation"


def test_two_phones_same_tag_same_state(client, app, clock):
    assert control(client, action="follow", tag="P1").status_code == 200
    with client.websocket_connect("/ws/demo") as ws1, client.websocket_connect("/ws/demo") as ws2:
        walk(client, app, clock, "P1", BOOTH_SPOT, 5.0)
        s1 = frame_until(ws1, lambda s: (tag_of(s, "P1") or {}).get("booth") == BOOTH)
        # the dots come in every frame, the booth counts with the next full snapshot (2 a second)
        s2 = frame_until(ws2, lambda s: (tag_of(s, "P1") or {}).get("booth") == BOOTH
                         and next(b for b in s["booths"] if b["id"] == BOOTH)["people"] == 1)
        assert s1["follow"] == s2["follow"] == "P1"
        assert tag_of(s1, "P1")["booth"] == tag_of(s2, "P1")["booth"] == BOOTH
    assert len(visits_of(app, "P1")) == 1
    booth = next(b for b in s2["booths"] if b["id"] == BOOTH)
    assert booth["visits"] == 1 and booth["people"] == 1


def test_reconnect_mid_visit_no_duplicate_visit(client, app, clock):
    control(client, action="follow", tag="P1")
    with client.websocket_connect("/ws/demo") as ws:
        walk(client, app, clock, "P1", BOOTH_SPOT, 5.0)
        frame_until(ws, lambda s: (tag_of(s, "P1") or {}).get("booth") == BOOTH)
    clock[0] += 0.5
    walk(client, app, clock, "P1", BOOTH_SPOT, 5.0)  # still there while the phone is away
    with client.websocket_connect("/ws/demo") as ws:
        s = frame_until(ws, lambda s: (tag_of(s, "P1") or {}).get("booth") == BOOTH)
        clock[0] += 0.5
        walk(client, app, clock, "P1", BOOTH_SPOT, 2.0)
        for _ in range(3):
            s = receive(ws)
            assert not [e for e in s["events"] if e["kind"] == "arrive"]
    assert tag_of(s, "P1")["booth"] == BOOTH
    assert len(visits_of(app, "P1")) == 1
    assert next(b for b in s["booths"] if b["id"] == BOOTH)["visits"] == 1


# ---------------------------------------------------------------- reviews and photos

def test_review_409_without_visit_and_200_after(client, app, clock):
    body = {"tag": "P1", "booth_id": BOOTH, "stars": 4, "text": "Great demo"}
    r = client.post("/api/demo/review", json=body)
    assert r.status_code == 409 and r.json() == {"detail": "Visit this booth first"}
    assert app.state.attendee.store.reviews() == []
    walk(client, app, clock, "P1", BOOTH_SPOT, 5.0)
    r = client.post("/api/demo/review", json=body)
    assert r.status_code == 200
    assert r.json()["stars"] == 4 and r.json()["kind"] == "simulated"
    assert client.post("/api/demo/review", json={**body, "stars": 6}).status_code == 422
    assert client.post("/api/demo/review", json={**body, "text": "x" * 281}).status_code == 422
    assert client.post("/api/demo/review", json={**body, "booth_id": "nope"}).status_code == 422
    assert len(app.state.attendee.store.reviews()) == 1


def test_photo_roundtrip_and_413(client, app, clock):
    body = {"tag": "P1", "booth_id": BOOTH, "jpeg_base64": base64.b64encode(JPEG).decode()}
    r = client.post("/api/demo/photo", json=body)
    assert r.status_code == 409 and r.json() == {"detail": "Visit this booth first"}
    walk(client, app, clock, "P1", BOOTH_SPOT, 5.0)
    r = client.post("/api/demo/photo", json=body)
    assert r.status_code == 200
    rec = r.json()
    assert rec["url"] == f"/api/demo/photo/{rec['id']}"
    got = client.get(rec["url"])
    assert got.status_code == 200 and got.headers["content-type"] == "image/jpeg" and got.content == JPEG
    big = base64.b64encode(b"\xff\xd8\xff" + b"0" * (2 * 1024 * 1024)).decode()
    assert client.post("/api/demo/photo", json={**body, "jpeg_base64": big}).status_code == 413
    assert client.post("/api/demo/photo", json={**body, "jpeg_base64": "not base64!!"}).status_code == 422
    not_jpeg = base64.b64encode(b"\x89PNG....").decode()
    assert client.post("/api/demo/photo", json={**body, "jpeg_base64": not_jpeg}).status_code == 422
    assert client.get("/api/demo/photo/" + "0" * 32).status_code == 404
    assert client.get("/api/demo/photo/..%2F..%2Fsecret").status_code == 404
    assert len(app.state.attendee.store.photos()) == 1


# ---------------------------------------------------------------- controls

def test_control_validation(client, app):
    hub = app.state.attendee
    assert control(client, action="people", n=0).status_code == 422
    assert control(client, action="people", n=hub.max_people + 1).status_code == 422   # above Max people (was 61)
    assert control(client, action="people", n="30").status_code == 422
    assert control(client, action="people").status_code == 422
    assert control(client, action="sources", actual=False, simulated=False).status_code == 422
    assert hub.sources == {"actual": True, "simulated": False}
    assert control(client, action="mode", mode="party").status_code == 422
    assert control(client, action="nope").status_code == 422
    assert control(client, action="reset", n=3).status_code == 422
    r = client.post("/api/demo/control", content=b'{"action":"place","tag":"P1","x":NaN,"y":1,"dragging":true}',
                    headers={"content-type": "application/json"})
    assert r.status_code == 422
    assert control(client, action="place", tag="P1", x=1.0, y=1.0).status_code == 422  # dragging missing
    assert control(client, action="follow", tag="").status_code == 422
    assert hub.people == 25
    for bad in ({"on": "yes"}, {"on": 1}, {}, {"on": False, "n": 1}):
        assert control(client, action="noise", **bad).status_code == 422
    assert hub.noise is True
    assert control(client, action="people", n=30).status_code == 200 and hub.people == 30


def test_control_actions_change_the_hub(client, app):
    hub = app.state.attendee
    r = control(client, action="mode", mode="realtime")
    assert r.status_code == 200 and r.json()["mode"] == "realtime" and hub.mode == "realtime"
    assert control(client, action="sources", actual=True, simulated=True).status_code == 200
    assert hub.sources == {"actual": True, "simulated": True}
    assert control(client, action="auto_reset", on=True).status_code == 200 and hub.auto_reset is True
    assert control(client, action="follow", tag="T01").status_code == 200 and hub.follow == "T01"
    assert control(client, action="follow", tag=None).status_code == 200 and hub.follow is None
    assert control(client, action="clear_trails").status_code == 200
    r = hub.store.add_review("T01", "actual", BOOTH, 5, "x", 1.0)
    assert control(client, action="hide", id=r["id"]).status_code == 200 and hub.store.is_hidden(r["id"])
    assert control(client, action="reset").status_code == 200 and hub.store.reviews(include_hidden=True) == []


def test_commands_reach_ingest_sockets(client, app, clock):
    hub = app.state.attendee
    with client.websocket_connect("/ws/positions/ingest") as sim:
        ingest(client, "P1", 2.0, 3.0)
        assert control(client, action="people", n=12).status_code == 200
        assert sim.receive_json() == {"cmd": "people", "n": 12}
        # while dragging, the dragged position wins over incoming input
        assert control(client, action="place", tag="P1", x=5.0, y=5.0, dragging=True).status_code == 200
        ingest(client, "P1", 2.0, 3.0)
        f = hub.fixes(clock[0])["P1"]
        assert (f.kind, f.x, f.y) == ("simulated", 5.0, 5.0)
        assert control(client, action="place", tag="P1", x=6.0, y=4.0, dragging=False).status_code == 200
        assert sim.receive_json() == {"cmd": "place", "tag": "P1", "x": 6.0, "y": 4.0}
        assert control(client, action="reset").status_code == 200
        assert sim.receive_json() == {"cmd": "reset"}
    assert hub.commands == []


def test_noise_control_snapshot_and_command(client, app, clock):
    hub = app.state.attendee
    assert hub.snapshot(clock[0])["noise"] is True
    with client.websocket_connect("/ws/positions/ingest") as sim:
        r = control(client, action="noise", on=False)
        assert r.status_code == 200 and r.json()["noise"] is False
        assert sim.receive_json() == {"cmd": "noise", "on": False}
        assert hub.snapshot(clock[0])["noise"] is False
        assert control(client, action="reset").status_code == 200   # reset puts the noise back on
        assert sim.receive_json() == {"cmd": "noise", "on": True}
        assert sim.receive_json() == {"cmd": "reset"}
        assert hub.snapshot(clock[0])["noise"] is True


def test_new_ingest_socket_is_told_the_noise_state(client, app):
    assert control(client, action="noise", on=False).status_code == 200   # no socket open: the command is lost
    with client.websocket_connect("/ws/positions/ingest") as sim:
        assert sim.receive_json() == {"cmd": "noise", "on": False}
    assert control(client, action="noise", on=True).status_code == 200
    with client.websocket_connect("/ws/positions/ingest") as sim:      # and back On, so a simulator left exact heals
        assert sim.receive_json() == {"cmd": "noise", "on": True}


def test_demo_venue(client):
    r = client.get("/api/demo/venue")
    assert r.status_code == 200
    v = r.json()
    assert v["name"] == "Classroom Tech Expo"
    assert (v["room"]["width"], v["room"]["depth"]) == (9.0, 7.0)
    assert v["door"] == [7.5, 8.5] and len(v["anchors"]) == 4 and v["obstacles"]
    b = next(b for b in v["booths"] if b["id"] == BOOTH)
    assert b["name"] and b["description"] and b["table"] == [0.0, 2.0, 0.8, 3.6] and b["area"] == [0.8, 1.7, 1.8, 3.9]
    assert v["presence"] == {"enter_s": 4.0, "leave_s": 3.0, "leave_margin_m": 0.5}


def test_existing_routes_untouched(client):
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/state").status_code == 200


def test_producer_survives_a_failing_frame(client, app, caplog):
    hub = app.state.attendee
    real_tick, calls = hub.tick, []

    def tick_once_broken(now):
        calls.append(now)
        if len(calls) == 1:
            raise OSError("visits.jsonl is locked")
        return real_tick(now)

    with caplog.at_level("ERROR", logger="backend.app"):
        hub.tick = tick_once_broken
        deadline = time.monotonic() + 3.0
        while len(calls) < 3 and time.monotonic() < deadline:  # bounded: a dead producer must not hang the test
            time.sleep(0.05)
        assert len(calls) >= 3, "the 10 Hz producer stopped after a failing frame"
        with client.websocket_connect("/ws/demo") as ws:
            assert set(ws.receive_json()) >= SNAPSHOT_KEYS  # later frames are still broadcast
    assert any("visits.jsonl is locked" in r.getMessage() or (r.exc_info and "locked" in str(r.exc_info[1]))
               for r in caplog.records)


# ---------------------------------------------------------------- /api/demo/lan (phone link on the monitor)

def test_lan_default_is_local_only(client, monkeypatch):
    monkeypatch.delenv("LOCUSCONNECT_HOST", raising=False)
    monkeypatch.delenv("LOCUSCONNECT_PORT", raising=False)
    r = client.get("/api/demo/lan")
    assert r.status_code == 200
    assert r.json() == {"host": "127.0.0.1", "port": 8000, "lan": False}


def test_lan_localhost_is_not_lan(client, monkeypatch):
    monkeypatch.setenv("LOCUSCONNECT_HOST", "localhost")
    monkeypatch.setenv("LOCUSCONNECT_PORT", "8013")
    assert client.get("/api/demo/lan").json() == {"host": "localhost", "port": 8013, "lan": False}


def test_lan_bound_lists_ipv4_addresses(client, monkeypatch):
    import socket

    import backend.attendee_api as api
    monkeypatch.setenv("LOCUSCONNECT_HOST", "0.0.0.0")
    monkeypatch.setenv("LOCUSCONNECT_PORT", "8013")
    monkeypatch.setattr(api.socket, "gethostname", lambda: "demo-pc")
    infos = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.20", 0)),
             (socket.AF_INET, socket.SOCK_DGRAM, 17, "", ("192.168.1.20", 0)),   # duplicate address
             (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 0)),      # loopback dropped
             (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("fe80::1", 0, 0, 0)),  # IPv6 dropped
             (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", 0))]
    monkeypatch.setattr(api.socket, "getaddrinfo", lambda host, port: infos)
    body = client.get("/api/demo/lan").json()
    assert body == {"host": "0.0.0.0", "port": 8013, "lan": True, "ips": ["192.168.1.20", "10.0.0.5"]}


def test_lan_lookup_failure_gives_empty_ips(client, monkeypatch):
    import socket

    import backend.attendee_api as api
    monkeypatch.setenv("LOCUSCONNECT_HOST", "0.0.0.0")
    monkeypatch.delenv("LOCUSCONNECT_PORT", raising=False)

    def fail(host, port):
        raise socket.gaierror("no name")
    monkeypatch.setattr(api.socket, "getaddrinfo", fail)
    assert client.get("/api/demo/lan").json() == {"host": "0.0.0.0", "port": 8000, "lan": True, "ips": []}


def test_security_link_is_available_only_to_the_organizer(app):
    token = app.state.attendee.organizer_token
    staff = app.state.attendee.staff_token
    link = {"token": staff, "path": f"/security.html?token={staff}"}      # never the organizer's own token
    with TestClient(app, client=("127.0.0.1", 50000)) as local:
        response = local.get("/api/demo/security-link")
        assert response.status_code == 200
        assert response.json() == link
    with TestClient(app, client=("192.0.2.1", 50001)) as remote:
        assert remote.get("/api/demo/security-link").status_code == 403
        response = remote.get("/api/demo/security-link", params={"token": token})
        assert response.status_code == 200
        assert response.json() == link


def test_alignment_applied_through_the_api(app, client, clock):
    """room.json `alignment` shifts the positions of that source only, on the way in through POST /api/positions/ingest."""
    hub = app.state.attendee
    hub.venue = dataclasses.replace(hub.venue, alignment={"uwb-kit-1": Alignment(dx=1.0, dy=0.5)})
    ingest(client, "A", 3.0, 2.0, source="uwb-kit-1")
    ingest(client, "B", 3.0, 2.0, source="uwb-kit-2")
    snap = hub.snapshot(clock[0])
    a, b = tag_of(snap, "A"), tag_of(snap, "B")
    assert (a["x"], a["y"]) == pytest.approx((4.0, 2.5))
    assert (b["x"], b["y"]) == pytest.approx((3.0, 2.0))


def test_new_ingest_socket_is_told_the_people_count(client, app):
    """Max people or the crowd count changed while the simulator was (re)starting (a layout switch, Simulation just
    picked): the command had no socket to go to, so the next simulator socket is told the count."""
    assert control(client, action="people", n=40).status_code == 200      # no socket open: the command is lost
    with client.websocket_connect("/ws/positions/ingest") as sim:
        assert sim.receive_json() == {"cmd": "people", "n": 40}
