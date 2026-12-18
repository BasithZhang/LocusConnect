"""Layout name and version in the attendee and exhibitor streams; an event report draws the layout it ran on."""
import json
import shutil

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.demo_venue import load_venue, venue_from_snapshot, venue_snapshot
from backend.role_api import event_venue

EDGE = (1.3, 2.8)
LOCAL = ("127.0.0.1", 50000)


@pytest.fixture
def app(tmp_path):
    return create_app(evaluation_dir=tmp_path / "evaluation", attendee_dir=tmp_path / "attendee")


@pytest.fixture
def clock(app):
    now = [1_800_000_000.0]
    app.state.demo_stream.clock = lambda: now[0]
    return now


@pytest.fixture
def client(app, clock):
    with TestClient(app, client=LOCAL) as c:
        c.post("/api/demo/control", json={"action": "mode", "mode": "realtime"})
        yield c


def step(client, app, clock, where, seconds):
    for _ in range(int(seconds / 0.25)):
        for tag, (x, y) in where.items():
            client.post("/api/positions/ingest", json={"source": "s", "kind": "actual",
                                                       "positions": [{"tag": tag, "x": x, "y": y}]})
        client.portal.call(app.state.demo_stream.frame)
        clock[0] += 0.25


def test_streams_carry_layout_name_and_version_only(client, app, clock, tmp_path):
    store = app.state.layouts
    store.root = tmp_path / "layouts"                 # a copy of the classroom (same booth ids), never in data/
    shutil.copytree(store.builtin / "classroom_9x7", store.root / "class-copy")
    code = app.state.attendee.codes["edgemind"]
    with client.websocket_connect("/ws/attendee?tag=A") as wa, \
            client.websocket_connect(f"/ws/exhibitor?booth=edgemind&code={code}") as we:
        step(client, app, clock, {"A": EDGE, "B": (6.0, 4.0)}, 0.5)
        fa, fe = wa.receive_json(), we.receive_json()
        rev0 = fa["layout"]["rev"]
        for f in (fa, fe):
            assert f["layout"] == {"name": "classroom_9x7", "rev": rev0}
        assert client.post("/api/layouts/switch", json={"name": "class-copy"}).status_code == 200
        client.portal.call(app.state.demo_stream.frame)
        got = []
        for ws in (wa, we):
            for _ in range(40):
                f = ws.receive_json()
                if f["layout"]["name"] == "class-copy":
                    got.append(f)
                    break
        assert len(got) == 2 and all(f["layout"]["rev"] > rev0 for f in got)
        for f in got:        # R-1: a name and a number, no one else's position or tag
            assert set(f["layout"]) == {"name", "rev"} and '"B"' not in json.dumps(f)
    assert client.get("/api/demo/venue").json()["rev"] == got[0]["layout"]["rev"]   # the venue says which it is


def test_snapshot_roundtrip_draws_the_same_venue():
    v = load_venue("nycu_festival")
    back = venue_from_snapshot(json.loads(json.dumps(venue_snapshot(v))))
    assert (back.width, back.depth) == (v.width, v.depth)
    assert [b.name for b in back.booths] == [b.name for b in v.booths]
    assert [(d.wall, d.at, d.a, d.b) for d in back.doors] == [(d.wall, d.at, d.a, d.b) for d in v.doors]
    assert len(back.obstacles) == len(v.obstacles) and back.attribution == v.attribution
    with pytest.raises(ValueError):
        venue_from_snapshot({"width": 1})


def ended(client, app, clock):
    step(client, app, clock, {t: (EDGE[0], EDGE[1] + 0.2 * i) for i, t in enumerate(("P1", "P2"))}, 6)
    r = client.post("/api/demo/control", json={"action": "end_event"})
    assert r.status_code == 200, r.text
    return r.json()["event"]["id"]


def test_old_report_keeps_its_own_layout_after_a_switch(client, app, clock):
    eid = ended(client, app, clock)
    saved = client.get(f"/reports/event/realtime/{eid}.json").json()
    assert saved["meta"]["layout"] == "classroom_9x7" and saved["venue_map"]["width"] == 9.0
    assert client.post("/api/layouts/switch", json={"name": "nycu_festival"}).status_code == 200
    fest = {b.name for b in load_venue("nycu_festival").booths} - {b.name for b in load_venue().booths}
    html = client.get(f"/reports/event/realtime/{eid}.html").text
    assert "layout not recorded" not in html and "Floor map" in html
    assert not any(name in html for name in fest)
    venue, note = event_venue(saved, app.state.attendee.venue, app.state.layouts)
    assert note is None and venue.width == 9.0


def test_event_without_geometry_falls_back_to_layout_name_then_to_now(client, app, clock):
    eid = ended(client, app, clock)
    p = app.state.attendee.archive.root / "realtime" / "events" / eid / "event.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    del data["venue_map"]
    p.write_text(json.dumps(data), encoding="utf-8")
    client.post("/api/layouts/switch", json={"name": "nycu_festival"})
    now_venue = app.state.attendee.venue
    venue, note = event_venue(data, now_venue, app.state.layouts)       # layout name recorded
    assert note is None and venue.width == 9.0
    del data["meta"]["layout"]
    p.write_text(json.dumps(data), encoding="utf-8")
    venue, note = event_venue(data, now_venue, app.state.layouts)       # nothing recorded
    assert venue is now_venue and note == "layout not recorded for this event"
    html = client.get(f"/reports/event/realtime/{eid}.html").text
    assert "layout not recorded for this event" in html
