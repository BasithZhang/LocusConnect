"""Load a LEAPS recording and the alignment tool, through the API (backend/uwb_api.py): replay at the recorded timing
through the normal ingest, looping, the alignment applied, size and format checks, and the organizer gate."""
import shutil

import pytest
from fastapi.testclient import TestClient

from backend import uwb_api
from backend.app import create_app
from backend.demo_venue import VENUES_DIR
from backend.leaps_csv import parse

LOCAL = ("127.0.0.1", 50000)
REMOTE = ("203.0.113.9", 50000)
HEADER = "seq,received_at,network_id,tag_id,label,x,y,z,quality,hz,device_timestamp_us,topic\n"


def csv_text(n=10, dt_us=100_000, x0=-1.0, tag="dc17"):
    rows = [f"{i + 1},23:03:56.000,0fff,{tag},ID,{x0 + 0.1 * i},0.5,-1.0,11,10.0,{1_000_000 + i * dt_us},t\n"
            for i in range(n)]
    return HEADER + "".join(rows)


@pytest.fixture
def app(tmp_path):
    a = create_app(evaluation_dir=tmp_path / "evaluation", attendee_dir=tmp_path / "attendee")
    builtin = tmp_path / "venues"
    shutil.copytree(VENUES_DIR / "classroom_9x7", builtin / "classroom_9x7")
    a.state.layouts.builtin = builtin      # never write the repo's venues/
    a.state.layouts.root = builtin
    return a


@pytest.fixture
def clock(app):
    now = [1_000_000.0]
    app.state.demo_stream.clock = lambda: now[0]
    return now


@pytest.fixture
def client(app):
    with TestClient(app, client=LOCAL) as c:
        yield c


def load(client, text, loop=False):
    return client.post(f"/api/demo/leaps?loop={'true' if loop else 'false'}", content=text.encode(),
                       headers={"Content-Type": "text/csv"})


def frames(client, app, clock, seconds, step=0.1):
    stream = app.state.demo_stream
    seen = []
    for _ in range(int(round(seconds / step))):
        clock[0] += step
        snap = client.portal.call(stream.frame)
        seen.append([(t["tag"], t["x"], t["y"]) for t in snap["tags"] if t["x"] is not None])
    return seen


def test_replay_unit_timing_and_loop():
    fr = parse(csv_text(5))
    r = uwb_api.LeapsReplay(fr, loop=False)
    r.start(100.0)
    assert [f.x for f in r.due(100.0)] == pytest.approx([-1.0])
    assert [f.x for f in r.due(100.25)] == pytest.approx([-0.9, -0.8])
    assert len(r.due(101.0)) == 2 and r.finished
    looped = uwb_api.LeapsReplay(fr, loop=True)
    looped.start(0.0)
    assert len(looped.due(0.45)) == 5
    assert [f.x for f in looped.due(0.55)] == pytest.approx([-1.0])   # round again, one period after the end
    assert not looped.finished


def test_load_plays_through_ingest_in_realtime(client, app, clock):
    r = load(client, csv_text(10))
    assert r.status_code == 200, r.text
    info = r.json()
    assert info["tags"] == ["dc17"] and info["frames"] == 10 and info["duration_s"] == pytest.approx(0.9)
    assert app.state.attendee.mode == "realtime"
    seen = frames(client, app, clock, 1.2)
    xs = [x for f in seen for tag, x, _ in f if tag == "dc17"]
    assert xs[0] == pytest.approx(-1.0, abs=0.11) and max(xs) == pytest.approx(-0.1)    # recorded timing
    assert app.state.attendee._st.latest["dc17"].source == "leaps"
    st = client.get("/api/demo/leaps").json()
    assert st["playing"] is False and st["finished"] is True


def test_loop_replays_and_stop(client, app, clock):
    assert load(client, csv_text(5), loop=True).status_code == 200
    seen = frames(client, app, clock, 1.5)
    xs = [x for f in seen for tag, x, _ in f if tag == "dc17"]
    assert xs.count(pytest.approx(-1.0)) >= 2 or min(xs[6:]) == pytest.approx(-1.0)
    assert client.post("/api/demo/leaps/control", json={"action": "stop"}).json()["playing"] is False
    n = len(app.state.attendee._st.latest)
    frames(client, app, clock, 0.5)
    assert client.get("/api/demo/leaps").json()["playing"] is False and len(app.state.attendee._st.latest) == n


def test_alignment_applied_to_the_replay(client, app, clock):
    body = {"alignment": {"dx": 4.5, "dy": 3.5, "rotation_deg": 0, "flip_x": False, "flip_y": False, "scale": 1,
                          "preset": "centre"}}
    r = client.post("/api/demo/alignment", json=body)
    assert r.status_code == 200, r.text
    assert app.state.attendee.venue.alignment["uwb"].dx == 4.5
    load(client, csv_text(3))
    seen = frames(client, app, clock, 0.5)
    x, y = next((x, y) for f in seen for tag, x, y in f if tag == "dc17")
    assert (x, y) == pytest.approx((3.5, 4.0), abs=0.11)
    got = client.get("/api/demo/alignment").json()
    assert got["alignment"]["preset"] == "centre" and len(got["presets"]) == 5 and got["layout"] == "classroom_9x7"
    # saved into the layout's room.json, and identity again after a reset
    assert client.post("/api/demo/alignment", json={"alignment": None}).status_code == 200
    assert app.state.attendee.venue.alignment == {}


def test_auto_fit_on_the_loaded_recording(client, app, clock):
    assert client.post("/api/demo/alignment/autofit").status_code == 409        # nothing loaded yet
    load(client, csv_text(60, x0=-3.0))
    res = client.post("/api/demo/alignment/autofit").json()
    assert res["best"]["inside"] >= 0.99 and "candidates" in res
    pts = client.get("/api/demo/leaps").json()["points"]
    assert len(pts) == 60 and pts[0] == pytest.approx([-3.0, 0.5])


def test_test_tags_and_the_simulator_are_never_aligned(client, app, clock):
    client.post("/api/demo/alignment", json={"alignment": {"dx": 1.0, "dy": 1.0}})
    client.post("/api/demo/control", json={"action": "mode", "mode": "realtime"})
    client.post("/api/positions/ingest", json={"source": "test", "kind": "actual",
                                               "positions": [{"tag": "T1", "x": 2.0, "y": 2.0}]})
    client.post("/api/positions/ingest", json={"source": "leaps-kit", "kind": "actual",
                                               "positions": [{"tag": "K1", "x": 2.0, "y": 2.0}]})
    latest = app.state.attendee._st.latest
    assert (latest["T1"].x, latest["T1"].y) == (2.0, 2.0)
    assert (latest["K1"].x, latest["K1"].y) == (3.0, 3.0)


@pytest.mark.parametrize("text, code", [
    ("a,b\n1,2\n", 422),
    ("", 422),
    (HEADER + "1,0,0,dc17,ID,nan,1,0,11,10,5,t\n", 422),
])
def test_bad_files_refused(client, text, code):
    assert load(client, text).status_code == code


def test_size_cap(client, monkeypatch):
    monkeypatch.setattr(uwb_api, "MAX_UPLOAD", 200)
    r = load(client, csv_text(20))
    assert r.status_code == 413


def test_bad_alignment_refused(client):
    assert client.post("/api/demo/alignment", json={"alignment": {"scale": 9}}).status_code == 422
    assert client.post("/api/demo/alignment", json={"nope": 1}).status_code == 422


def test_gate_refuses_the_network(app):
    with TestClient(app, client=REMOTE) as c:
        assert load(c, csv_text(3)).status_code == 403
        assert c.get("/api/demo/leaps").status_code == 403
        assert c.post("/api/demo/leaps/control", json={"action": "stop"}).status_code == 403
        assert c.get("/api/demo/alignment").status_code == 403
        assert c.post("/api/demo/alignment", json={"alignment": None}).status_code == 403
        assert c.post("/api/demo/alignment/autofit").status_code == 403
        token = app.state.attendee.organizer_token
        assert c.get(f"/api/demo/alignment?token={token}").status_code == 200
