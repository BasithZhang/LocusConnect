"""Layout planner ("Edit layout" on the Live demo): server-side checks, named layouts and switching (design §4)."""
import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import layout_planner as lp
from backend.app import create_app
from backend.demo_venue import VENUES_DIR, load_venue

LOCAL = ("127.0.0.1", 50000)
REMOTE = ("192.168.1.50", 50000)


def classroom_plan() -> dict:
    """The read-only classroom as a planner payload (what the browser sends)."""
    room = json.loads((VENUES_DIR / "classroom_9x7" / "room.json").read_text(encoding="utf-8"))
    booths = json.loads((VENUES_DIR / "classroom_9x7" / "booths.json").read_text(encoding="utf-8"))["booths"]
    return {"base": "classroom_9x7", "door": room["door"], "stage": room["stage"],
            "booths": [{"id": k, "name": b["name"], "table": b["table"], "area": b["area"]} for k, b in booths.items()]}


def booth(plan, bid):
    return next(b for b in plan["booths"] if b["id"] == bid)


def check(plan):
    return lp.check(lp.Plan.from_payload(plan, width=9.0, depth=7.0))


# ------------------------------------------------------------------ pure checks

def test_classroom_passes_with_no_warnings():
    res = check(classroom_plan())
    assert res["errors"] == [] and res["warnings"] == [] and res["narrow"] == [] and res["unreachable"] == []


def test_overlap_refused():
    p = classroom_plan()
    booth(p, "roboforge")["table"] = [0.0, 3.0, 0.8, 4.6]       # into EdgeMind's table
    res = check(p)
    assert any("overlap" in e for e in res["errors"])


def test_area_overlapping_other_booth_refused():
    p = classroom_plan()
    booth(p, "edgemind")["area"] = [0.8, 1.7, 3.0, 3.9]          # reaches into Startup Alley's area
    assert any("overlap" in e for e in check(p)["errors"])


def test_stage_overlap_refused():
    p = classroom_plan()
    p["stage"] = [3.5, 3.0, 5.5, 3.8]                              # on Startup Alley's table
    assert any("overlap" in e for e in check(p)["errors"])


def test_door_blocked_refused():
    p = classroom_plan()
    p["stage"] = [7.0, 0.2, 9.0, 0.8]                              # right in front of the door
    res = check(p)
    assert any("door" in e.lower() and "blocked" in e.lower() for e in res["errors"])


def test_door_must_be_on_the_wall():
    p = classroom_plan()
    p["door"] = [8.5, 9.5]
    assert any("door" in e.lower() for e in check(p)["errors"])


def test_out_of_room_refused():
    p = classroom_plan()
    booth(p, "nestsense")["table"] = [8.2, 2.0, 9.4, 3.6]
    assert any("inside the room" in e for e in check(p)["errors"])


def test_narrow_aisle_warned_with_a_band():
    p = classroom_plan()
    p["booths"] = [b for b in p["booths"] if b["id"] != "startup"] + [   # two free-standing tables 0.6 m apart
        {"id": "a", "name": "A", "table": [3.0, 3.0, 4.0, 4.0], "area": [3.0, 2.0, 4.0, 3.0]},
        {"id": "b", "name": "B", "table": [4.6, 3.0, 5.6, 4.0], "area": [4.6, 4.0, 5.6, 5.0]},
    ]
    res = check(p)
    assert res["errors"] == []
    assert any("narrow" in w.lower() and "A and B" in w for w in res["warnings"])
    assert res["narrow"] == [[4.0, 3.0, 4.6, 4.0]]


def test_pocket_behind_a_table_is_not_an_aisle():
    # RoboForge's table ends 0.8 m from the back wall, in the corner: a dead end, not a walkway.
    assert check(classroom_plan())["narrow"] == []


def test_slit_too_thin_to_walk_is_not_an_aisle():
    # The stage stands 0.3 m off the wall: nobody walks there, so it is not warned as an aisle.
    assert check(classroom_plan())["narrow"] == []


def test_unreachable_booth_warned():
    p = classroom_plan()
    # "Boxed" has its visitor area closed in on all four sides by tables.
    p["booths"] = [b for b in p["booths"] if b["id"] != "startup"] + [
        {"id": "boxed", "name": "Boxed In", "table": [3.4, 3.0, 4.6, 3.4], "area": [3.4, 3.4, 4.6, 4.6]},
        {"id": "l", "name": "Left", "table": [3.0, 3.0, 3.4, 4.6], "area": [2.0, 3.0, 3.0, 4.0]},
        {"id": "r", "name": "Right", "table": [4.6, 3.0, 5.0, 4.6], "area": [5.0, 3.0, 6.0, 4.0]},
        {"id": "bt", "name": "Bottom", "table": [3.0, 4.6, 5.0, 5.0], "area": [5.0, 4.6, 5.6, 5.0]},
    ]
    res = check(p)
    assert res["errors"] == [], res["errors"]
    assert res["unreachable"] == ["boxed"]
    assert any("Boxed In" in w and "reach" in w for w in res["warnings"])


def test_payload_limits():
    p = classroom_plan()
    with pytest.raises(ValueError):
        lp.Plan.from_payload(dict(p, booths=[dict(booth(p, "edgemind"), id="../evil")]), width=9, depth=7)
    with pytest.raises(ValueError):
        lp.Plan.from_payload(dict(p, booths=p["booths"] * 4), width=9, depth=7)   # too many and duplicate ids
    with pytest.raises(ValueError):
        lp.Plan.from_payload(dict(p, door=[float("nan"), 1.0]), width=9, depth=7)


# ------------------------------------------------------------------ store

@pytest.fixture
def store(tmp_path):
    return lp.LayoutStore(tmp_path / "layouts")


def test_names_are_checked(store):
    for bad in ("../x", "..", "a/b", "A", "a b", "", "x" * 60, "classroom_9x7/..", "c:\\x"):
        with pytest.raises(ValueError):
            store.folder(bad)


def test_save_list_read_round_trip(store):
    p = classroom_plan()
    booth(p, "edgemind")["name"] = "EdgeMind Labs"
    p["booths"].append({"id": "booth-8", "name": "New booth", "table": [6.4, 3.0, 7.0, 4.0], "area": [6.3, 4.0, 7.0, 4.4]})
    res = store.save("my-plan", p, title="My plan")
    assert res["errors"] == []
    names = [x["name"] for x in store.list()]
    assert "classroom_9x7" in names and "my-plan" in names
    got = store.read("my-plan")
    assert booth(got, "edgemind")["name"] == "EdgeMind Labs"
    v = load_venue(folder=store.folder("my-plan"))
    assert [b.id for b in v.booths][-1] == "booth-8"
    new = next(b for b in v.booths if b.id == "booth-8")
    assert new.category_label and new.description                     # sensible defaults
    ed = next(b for b in v.booths if b.id == "edgemind")
    assert ed.team and ed.highlights                                    # content kept from the base layout
    assert next(b for b in v.booths if b.id == "startup").schedule      # Startup Alley keeps its talks


def legacy_layout(root: Path, name: str = "old-desk") -> Path:
    """A layout saved before the rename: its room.json has the "desk" key and no "stage"."""
    import shutil
    folder = root / name
    shutil.copytree(VENUES_DIR / "classroom_9x7", folder)
    room = json.loads((folder / "room.json").read_text(encoding="utf-8"))
    room["desk"] = room.pop("stage")
    (folder / "room.json").write_text(json.dumps(room), encoding="utf-8")
    return folder


def test_legacy_desk_layout_loads_as_the_stage(store):
    folder = legacy_layout(store.root)
    assert "desk" in json.loads((folder / "room.json").read_text(encoding="utf-8"))
    assert store.read("old-desk")["stage"] == [3.5, 0.3, 5.5, 1.1]      # read back as the stage
    v = load_venue(folder=folder)
    assert any((o.x0, o.y0, o.x1, o.y1) == (3.5, 0.3, 5.5, 1.1) for o in v.obstacles)   # and still an obstacle
    p = classroom_plan()
    p["desk"] = p.pop("stage")                                           # a browser payload with the old key
    assert lp.Plan.from_payload(p, 9.0, 7.0).stage == (3.5, 0.3, 5.5, 1.1)


def test_saving_a_legacy_layout_writes_the_stage_key(store):
    legacy_layout(store.root)
    p = store.read("old-desk")
    p["base"] = "old-desk"
    res = store.save("new-stage", p)
    assert res["errors"] == []
    room = json.loads((store.folder("new-stage") / "room.json").read_text(encoding="utf-8"))
    assert room["stage"] == [3.5, 0.3, 5.5, 1.1] and "desk" not in room


def test_original_is_read_only(store):
    with pytest.raises(lp.ReadOnly):
        store.save("classroom_9x7", classroom_plan())


def test_save_refuses_errors(store):
    p = classroom_plan()
    booth(p, "roboforge")["table"] = booth(p, "edgemind")["table"]
    res = store.save("bad", p)
    assert res["errors"] and not (store.root / "bad").exists()


# ------------------------------------------------------------------ API

class FakeSim:
    def __init__(self):
        self.venue_dir = None
        self.restarts = []

    def sync(self, hub):
        self.restarts.append(self.venue_dir)

    def stop(self):
        pass

    def status(self):
        return {"status": "running", "reason": "", "people": 0}


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCUSCONNECT_LAYOUTS_DIR", str(tmp_path / "layouts"))
    return create_app(evaluation_dir=tmp_path / "evaluation", attendee_dir=tmp_path / "attendee")


@pytest.fixture
def client(app):
    with TestClient(app, client=LOCAL) as c:
        yield c


def test_api_check_save_list_switch(client, app, tmp_path):
    p = classroom_plan()
    booth(p, "chipcraft")["table"] = [5.4, 6.2, 7.0, 7.0]
    booth(p, "chipcraft")["area"] = [5.1, 5.2, 7.2, 6.2]
    r = client.post("/api/layouts/check", json=p)
    assert r.status_code == 200 and r.json()["errors"] == []
    r = client.post("/api/layouts/save", json=dict(p, name="shifted", title="Shifted"))
    assert r.status_code == 200, r.text
    assert (tmp_path / "layouts" / "shifted" / "room.json").exists()
    assert not (VENUES_DIR / "shifted").exists()
    listed = client.get("/api/layouts").json()
    assert listed["active"] == "classroom_9x7"
    assert {x["name"] for x in listed["layouts"]} >= {"classroom_9x7", "shifted"}
    assert client.get("/api/layouts/shifted").json()["title"] == "Shifted"

    sim = FakeSim()
    app.state.demo_stream.sim = sim
    app.state.attendee_sim = sim
    r = client.post("/api/layouts/switch", json={"name": "shifted"})
    assert r.status_code == 200, r.text
    assert client.get("/api/layouts").json()["active"] == "shifted"
    v = client.get("/api/demo/venue").json()
    assert next(b for b in v["booths"] if b["id"] == "chipcraft")["table"] == [5.4, 6.2, 7.0, 7.0]
    assert sim.restarts and str(sim.restarts[-1]).endswith("shifted")
    assert set(client.get("/api/demo/links").json()["exhibitors"][0]) >= {"booth_id", "code"}
    for _ in range(3):   # the hub keeps streaming on the new room
        client.post("/api/positions/ingest", json={"source": "s", "kind": "simulated",
                                                   "positions": [{"tag": "S1", "x": 6.0, "y": 5.5}]})
        snap = client.portal.call(app.state.demo_stream.frame)
    assert snap["booth_names"]["chipcraft"] == "ChipCraft Labs"


def test_api_refusals(client):
    p = classroom_plan()
    booth(p, "roboforge")["table"] = booth(p, "edgemind")["table"]
    r = client.post("/api/layouts/save", json=dict(p, name="bad"))
    assert r.status_code == 422 and "overlap" in r.json()["detail"]
    ok = classroom_plan()
    assert client.post("/api/layouts/save", json=dict(ok, name="../evil")).status_code == 422
    assert client.post("/api/layouts/save", json=dict(ok, name="classroom_9x7")).status_code == 409
    assert client.post("/api/layouts/switch", json={"name": "..\\x"}).status_code == 422
    assert client.post("/api/layouts/switch", json={"name": "nope"}).status_code == 404
    assert client.get("/api/layouts/..%2F..%2Fbackend").status_code in (404, 422)
    blocked = classroom_plan()
    blocked["stage"] = [7.0, 0.2, 9.0, 0.8]
    r = client.post("/api/layouts/save", json=dict(blocked, name="blocked"))
    assert r.status_code == 422 and "door" in r.json()["detail"].lower()
    big = dict(ok, name="big", booths=ok["booths"] * 5)
    assert client.post("/api/layouts/save", json=big).status_code == 422


def test_gate_refuses_the_network(app):
    with TestClient(app, client=REMOTE) as c:
        assert c.get("/api/layouts").status_code == 403
        assert c.get("/api/layouts/classroom_9x7").status_code == 403
        assert c.post("/api/layouts/check", json=classroom_plan()).status_code == 403
        assert c.post("/api/layouts/save", json=dict(classroom_plan(), name="x")).status_code == 403
        assert c.post("/api/layouts/switch", json={"name": "classroom_9x7"}).status_code == 403
        token = app.state.attendee.organizer_token
        assert c.get(f"/api/layouts?token={token}").status_code == 200


def test_sim_command_carries_the_layout(tmp_path):
    from backend.sim_process import SimProcess
    s = SimProcess("ws://x")
    s.venue_dir = tmp_path / "plan"
    import os
    old = os.environ.pop("LOCUSCONNECT_SIM_CMD", None)
    try:
        cmd = s.command(10, "S1-")
    finally:
        if old is not None:
            os.environ["LOCUSCONNECT_SIM_CMD"] = old
    assert cmd[cmd.index("--venue-dir") + 1] == str(tmp_path / "plan")


# ------------------------------------------------------------------ the crowd on a new layout

def _inside(rect, x, y, pad=0.02):
    x0, y0, x1, y1 = rect
    return x0 + pad < x < x1 - pad and y0 + pad < y < y1 - pad


def test_switched_crowd_never_stands_in_a_new_table(tmp_path):
    pytest.importorskip("jupedsim")
    store = lp.LayoutStore(tmp_path / "layouts")
    p = classroom_plan()
    p["booths"] = [b for b in p["booths"] if b["id"] != "startup"]      # no Startup Alley: no pitch listeners
    p["booths"].append({"id": "booth-8", "name": "Middle", "table": [4.0, 3.0, 5.0, 4.4], "area": [3.0, 2.7, 4.0, 4.7]})
    assert store.save("middle", p)["errors"] == []
    folder = store.folder("middle")
    root = Path(__file__).resolve().parent.parent
    out = subprocess.run([sys.executable, str(root / "scripts" / "live_sim.py"), "--venue-dir", str(folder),
                          "--people", "20", "--seed", "3", "--dry-run", "60", "--no-noise"],
                         cwd=root, capture_output=True, text=True, timeout=300, check=True).stdout
    tables = [b.table for b in load_venue(folder=folder).booths]
    seen, intents = 0, set()
    for line in out.splitlines():
        m = json.loads(line)
        if m.get("kind") != "truth":
            continue
        for pos in m["positions"]:
            seen += 1
            intents.add(pos.get("intent"))
            for t in tables:
                assert not _inside((t.x0, t.y0, t.x1, t.y1), pos["x"], pos["y"]), (pos, t)
    assert seen > 100
    assert "pitch" not in intents
