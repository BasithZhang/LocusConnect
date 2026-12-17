"""Live demo recordings (backend/recordings.py, backend/recordings_api.py): record the Live demo in Simulation or
Real-time, save it under a name in the git-ignored recordings/ folder in the Venue replay's run format, and replay
and analyse it in Venue replay. Never under data/."""
import json
import struct
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import recordings as rec_mod
from backend import venue as venue_mod
from backend.app import create_app
from backend.attendee import DemoHub, IngestMessage
from backend.attendee_api import DemoStream
from backend.demo_venue import load_venue
from backend.sim_clock import SimClock

LOCAL = ("127.0.0.1", 50000)
ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def rec_dir(tmp_path, monkeypatch):
    d = tmp_path / "recordings"
    monkeypatch.setenv("LOCUSCONNECT_RECORDINGS_DIR", str(d))
    venue_mod._CACHE.clear()
    yield d
    venue_mod._CACHE.clear()


@pytest.fixture
def app(tmp_path, rec_dir, monkeypatch):
    monkeypatch.setattr(venue_mod, "VENUE_DIR", tmp_path / "no-venues")     # no data/ runs: recordings only
    return create_app(evaluation_dir=tmp_path / "evaluation", attendee_dir=tmp_path / "attendee")


@pytest.fixture
def clock(app):
    now = [1_800_000_000.0]
    app.state.demo_stream.clock = lambda: now[0]
    return now


@pytest.fixture
def client(app, clock):
    with TestClient(app, client=LOCAL) as c:
        yield c


def frame(client, app):
    client.portal.call(app.state.demo_stream.frame)


def ingest(client, kind, positions, source="sim"):
    r = client.post("/api/positions/ingest", json={"source": source, "kind": kind, "positions": positions})
    assert r.status_code == 200, r.text


PEOPLE = [("S1", "browser", "S1"), ("S2", "browser", "S1"), ("S3", "goal", None)]


def play_sim(client, app, clock, frames=12, dt=0.25):
    for i in range(frames):
        est = [{"tag": t, "x": 1.0 + 0.1 * i + k, "y": 2.0 + k * 0.5, "t": clock[0]} for k, (t, _, _) in enumerate(PEOPLE)]
        tru = [{"tag": t, "x": 1.0 + 0.1 * i + k, "y": 2.0 + k * 0.5, "t": clock[0], "intent": it,
                **({"group": g} if g else {})} for k, (t, it, g) in enumerate(PEOPLE)]
        ingest(client, "simulated", est)
        ingest(client, "truth", tru)
        frame(client, app)
        clock[0] += dt


def record(client, app, clock, name="demo_one", frames=12, mode="simulation"):
    if mode != "simulation":
        assert client.post("/api/demo/control", json={"action": "mode", "mode": mode}).status_code == 200
    r = client.post("/api/recordings/start")
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "recording"
    if mode == "simulation":
        play_sim(client, app, clock, frames)
    else:
        for i in range(frames):
            ingest(client, "actual", [{"tag": "LEAPS-7", "x": 3.0 + 0.05 * i, "y": 4.0}], source="leaps")
            frame(client, app)
            clock[0] += 0.25
    r = client.post("/api/recordings/stop", json={"name": name})
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ round trip

def test_simulation_round_trip_has_truth_and_intent(client, app, clock, rec_dir):
    out = record(client, app, clock)
    assert out["id"] == "rec-demo_one"
    d = rec_dir / "demo_one"
    for f in ("meta.json", "map.json", "readings.bin", "truth.bin", "truth_zones.bin", "coverage.bin", "booths.json"):
        assert (d / f).exists(), f
    assert not any(p.name.startswith("demo_one") for p in (ROOT / "data").glob("**/*")) if (ROOT / "data").exists() else True
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    assert meta["has_truth"] is True
    assert meta["location"] == "Live demo recording"
    assert meta["recording"]["mode"] == "simulation"
    assert meta["recording"]["layout"] == "classroom_9x7"
    assert meta["recording"]["noise"][0][1] is True
    tags = meta["tag_ids"]
    assert sorted(tags) == ["S1", "S2", "S3"]
    assert [meta["personas"][tags.index(t)] for t in ("S1", "S2", "S3")] == ["browser", "browser", "goal"]
    assert [meta["groups"][tags.index(t)] for t in ("S1", "S2", "S3")] == ["S1", "S1", None]
    assert 11 * 0.25 - 0.01 <= meta["duration_s"] <= 12 * 0.25 + 0.01      # the app's own frame loop may add one
    assert meta["readings"] > 0

    run = venue_mod.VenueRun.get("rec-demo_one")
    depth = load_venue().depth
    xs, ys = run.truth[run.n_times - 1]
    assert len(xs) == 3
    k = list(run.truth_tags[run.n_times - 1]).index(tags.index("S1"))
    assert ys[k] == pytest.approx(depth - 2.0, abs=1e-4)           # y flipped: the replay looks like the Live demo
    assert len(run.fixes(run.duration)) == 3
    zones = run.map["zones"]
    assert zones and all(z["rings"][0]["outer"] for z in zones)
    assert any(f["type"] == "booth" and f["part"] == "footprint" for f in run.map["layout"])


def test_realtime_recording_has_no_truth(client, app, clock, rec_dir):
    record(client, app, clock, name="rt-1", mode="realtime")
    meta = json.loads((rec_dir / "rt-1" / "meta.json").read_text(encoding="utf-8"))
    assert meta["has_truth"] is False
    assert meta["recording"]["mode"] == "realtime"
    assert "personas" not in meta
    run = venue_mod.VenueRun.get("rec-rt-1")
    assert all(len(run.truth[i][0]) == 0 for i in range(run.n_times))
    assert run.fixes(run.duration) and run.tag_name(0) == "LEAPS-7"
    s = venue_mod.VenueSession()
    s.load("rec-rt-1")
    s.seek(run.duration)
    assert s.snapshot()["people"] == 1          # measured positions only


def test_sim_time_stamps_at_x5(tmp_path, rec_dir):
    """Under x5 the hub's clock is simulated time: one wall second records five event seconds."""
    class Wall:
        t = 5000.0

        def __call__(self):
            return self.t

    w = Wall()
    hub = DemoHub(load_venue(), tmp_path / "attendee")
    hub.sim_clock = SimClock(wall=w)
    hub.set_speed(5)
    stream = DemoStream(hub)
    recorder = rec_mod.Recorder(hub)
    stream.recorder = recorder
    recorder.start(hub.now())
    sim = 100.0
    for i in range(21):                               # 2 wall seconds at 10 Hz
        w.t += 0.1
        sim += 0.5
        hub.ingest(IngestMessage(source="sim", kind="truth", clock=sim,
                                 positions=[{"tag": "S1", "x": 2.0, "y": 2.0, "t": sim, "intent": "goal"}]), hub.now())
        hub.ingest(IngestMessage(source="sim", kind="simulated", clock=sim,
                                 positions=[{"tag": "S1", "x": 2.0, "y": 2.0, "t": sim}]), hub.now())
        stream.frame()
    st = recorder.status()
    assert st["elapsed"] == pytest.approx(10.0, abs=1.0)
    out = recorder.stop("ffwd")
    meta = json.loads((rec_dir / "ffwd" / "meta.json").read_text(encoding="utf-8"))
    assert meta["duration_s"] == pytest.approx(10.0, abs=1.0)
    assert meta["recording"]["speed"] == [[0.0, 5]]
    assert out["id"] == "rec-ffwd"


# ------------------------------------------------------------------ names, paths and the gate

@pytest.mark.parametrize("bad", ["Bad Name", "../x", "a/b", "", "x" * 65, "CAPS", "a.b", "..", "a\\b"])
def test_stop_rejects_bad_names(client, app, clock, bad):
    client.post("/api/recordings/start")
    play_sim(client, app, clock, 2)
    r = client.post("/api/recordings/stop", json={"name": bad})
    assert r.status_code == 422
    assert client.get("/api/recordings/status").json()["state"] == "recording"     # still recording: ask again


def test_name_taken_and_nothing_to_stop(client, app, clock):
    assert client.post("/api/recordings/stop", json={"name": "x"}).status_code == 409
    record(client, app, clock, name="same")
    client.post("/api/recordings/start")
    play_sim(client, app, clock, 2)
    assert client.post("/api/recordings/stop", json={"name": "same"}).status_code == 409
    assert client.post("/api/recordings/start").status_code == 409                # already recording
    assert client.post("/api/recordings/discard").status_code == 200
    assert client.get("/api/recordings/status").json()["state"] == "idle"


def test_path_traversal_is_refused(client, app, clock, rec_dir):
    record(client, app, clock, name="keep")
    for bad in ("..", "..%2F..%2Fdata", "%2E%2E", "KEEP", "keep%00"):
        assert client.delete(f"/api/recordings/{bad}").status_code in (404, 405, 422)
        assert client.get(f"/api/recordings/{bad}/download").status_code in (404, 422)
    assert (rec_dir / "keep" / "meta.json").exists()
    assert venue_mod.run_dir("rec-keep") == rec_dir / "keep"
    with pytest.raises(ValueError):
        venue_mod.run_dir("rec-../x")


def test_organizer_gate(app, clock):
    """A phone on the network (TestClient's host is not loopback) needs the organizer token for every recording
    route and never sees a recording in Venue replay without it. One client only: the app's locks live on its loop."""
    token = app.state.attendee.organizer_token
    q = f"?token={token}"
    with TestClient(app) as remote:
        assert remote.post("/api/recordings/start").status_code == 403
        assert remote.post("/api/recordings/start" + q).status_code == 200
        play_sim(remote, app, clock, 6)
        assert remote.post("/api/recordings/stop", json={"name": "x"}).status_code == 403
        assert remote.post("/api/recordings/stop" + q, json={"name": "private"}).status_code == 200
        assert remote.post("/api/recordings/discard").status_code == 403
        assert remote.get("/api/recordings").status_code == 403
        assert remote.get("/api/recordings/status").status_code == 403
        assert remote.delete("/api/recordings/private").status_code == 403
        assert remote.get("/api/recordings/private/download").status_code == 403
        assert all(r["id"] != "rec-private" for r in remote.get("/api/venue/runs").json())
        assert remote.post("/api/venue/control", json={"action": "load", "run": "rec-private"}).status_code == 403
        assert remote.get("/api/venue/analysis?run=rec-private").status_code == 403
        assert remote.get("/reports/venue/rec-private.html").status_code == 403
        # with the organizer token it works
        assert remote.get("/api/recordings" + q).status_code == 200
        assert any(r["id"] == "rec-private" for r in remote.get("/api/venue/runs" + q).json())
        r = remote.post("/api/venue/control" + q, json={"action": "load", "run": "rec-private"})
        assert r.status_code == 200
        assert remote.get("/api/venue/map").status_code == 403            # the loaded recording's map: organizer only
        assert remote.get("/api/venue/positions").status_code == 403
        assert remote.get("/api/venue/map" + q).status_code == 200
        an = remote.get("/api/venue/analysis?run=rec-private&token=" + token)
        assert an.status_code == 200 and "token=" in an.json()["report"]["html"]
        z = remote.get("/api/recordings/private/download" + q)
        assert z.status_code == 200 and z.content[:2] == b"PK"
        assert remote.delete("/api/recordings/private" + q).status_code == 200


# ------------------------------------------------------------------ caps

def test_time_cap_stops_and_says_so(client, app, clock, monkeypatch, rec_dir):
    monkeypatch.setattr(rec_mod, "MAX_EVENT_S", 1.0)
    client.post("/api/recordings/start")
    play_sim(client, app, clock, 10)
    st = client.get("/api/recordings/status").json()
    assert st["state"] == "full"
    assert "limit" in st["reason"]
    snap = app.state.demo_stream.last
    assert snap["recording"]["state"] == "full"
    assert client.post("/api/recordings/stop", json={"name": "capped"}).status_code == 200
    meta = json.loads((rec_dir / "capped" / "meta.json").read_text(encoding="utf-8"))
    assert meta["duration_s"] <= 1.0 + 1e-6


def test_size_cap(client, app, clock, monkeypatch):
    monkeypatch.setattr(rec_mod, "MAX_BYTES", 200)
    client.post("/api/recordings/start")
    play_sim(client, app, clock, 6)
    st = client.get("/api/recordings/status").json()
    assert st["state"] == "full" and "MB" in st["reason"]


def test_mode_change_stops_recording(client, app, clock):
    client.post("/api/recordings/start")
    play_sim(client, app, clock, 3)
    client.post("/api/demo/control", json={"action": "mode", "mode": "realtime"})
    frame(client, app)
    st = client.get("/api/recordings/status").json()
    assert st["state"] == "full" and "mode" in st["reason"]


# ------------------------------------------------------------------ Venue replay and analysis

def test_venue_lists_and_analyses_a_recording(client, app, clock):
    record(client, app, clock, name="for_venue", frames=40)
    assert "rec-for_venue" in venue_mod.run_ids()
    runs = client.get("/api/venue/runs").json()
    r = next(r for r in runs if r["id"] == "rec-for_venue")
    assert r["location"] == "Live demo recording" and r["recording"] is True
    assert client.post("/api/venue/control", json={"action": "load", "run": "rec-for_venue"}).status_code == 200
    assert client.post("/api/venue/control", json={"action": "start"}).status_code == 200
    an = client.get("/api/venue/analysis?run=rec-for_venue")
    assert an.status_code == 200, an.text
    rows = an.json()["analysis"]["intentions"]
    assert rows["available"] is True
    labels = {r["persona"]: r for r in rows["rows"]}
    assert labels["browser"]["people"] == 2 and labels["goal"]["people"] == 1
    assert labels["browser"]["label"] == "Browser / looker"
    assert client.get("/reports/venue/rec-for_venue.html").status_code == 200


def test_realtime_recording_analyses_measured_positions(client, app, clock):
    record(client, app, clock, name="rt", mode="realtime", frames=20)
    an = client.get("/api/venue/analysis?run=rec-rt").json()["analysis"]
    assert an["intentions"]["available"] is False
    assert "measured" in an["source"]
    assert an["crowded"]["peak"] == 1


def test_delete(client, app, clock, rec_dir):
    record(client, app, clock, name="gone")
    client.post("/api/venue/control", json={"action": "load", "run": "rec-gone"})
    assert client.get("/api/recordings").json()[0]["name"] == "gone"
    r = client.delete("/api/recordings/gone")
    assert r.status_code == 200
    assert not (rec_dir / "gone").exists()
    assert "rec-gone" not in venue_mod.run_ids()
    assert client.get("/api/venue/state").json()["run"] is None             # the deleted recording was unloaded
    assert client.delete("/api/recordings/gone").status_code == 404


def test_discard_leaves_nothing(client, app, clock, rec_dir):
    client.post("/api/recordings/start")
    play_sim(client, app, clock, 3)
    client.post("/api/recordings/discard")
    assert not [p for p in rec_dir.glob("*") if not p.name.startswith(".")]
    assert not list((rec_dir / ".partial").glob("*")) if (rec_dir / ".partial").exists() else True


def test_default_dir_is_git_ignored_recordings(monkeypatch):
    monkeypatch.delenv("LOCUSCONNECT_RECORDINGS_DIR", raising=False)
    assert venue_mod.recordings_dir() == ROOT / "recordings"
    assert "/recordings/" in (ROOT / ".gitignore").read_text(encoding="utf-8").split()


def test_truth_file_layout(client, app, clock, rec_dir):
    record(client, app, clock, name="layout", frames=8)
    meta = json.loads((rec_dir / "layout" / "meta.json").read_text(encoding="utf-8"))
    raw = (rec_dir / "layout" / "truth.bin").read_bytes()
    off = 0
    for _ in range(meta["times"]):
        (n,) = struct.unpack_from("<I", raw, off)
        off += 4 + 12 * n
    assert off == len(raw)
    assert len((rec_dir / "layout" / "readings.bin").read_bytes()) == 20 * meta["readings"]
    assert len((rec_dir / "layout" / "truth_zones.bin").read_bytes()) == 2 * meta["times"] * meta["zones"]


def test_live_simulator_sends_each_persons_group():
    from scripts.live_sim import LiveSim
    sim = LiveSim(load_venue(), people=20, seed=3)
    t, truth = 1000.0, []
    for i in range(200):
        msgs = sim.advance(t + i * 0.1)
        truth += [p for m in msgs if m["kind"] == "truth" for p in m["positions"]]
    assert truth and all("intent" in p for p in truth)
    assert any(p.get("group") for p in truth)                 # group members carry their leader's tag
    for m in msgs:
        IngestMessage.model_validate(m)                       # the hub accepts the field
