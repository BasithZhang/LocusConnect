"""Exhibitor, report, link and lifecycle routes (TestClient, fake clock)."""
import json
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.app import create_app
from backend.reports import find_private

EDGE = (1.3, 2.8)


@pytest.fixture
def app(tmp_path):
    return create_app(evaluation_dir=tmp_path / "evaluation", attendee_dir=tmp_path / "attendee")


@pytest.fixture
def clock(app):
    now = [1_800_000_000.0]
    app.state.demo_stream.clock = lambda: now[0]
    return now


# Organizer routes accept a loopback client (127.0.0.1 or ::1) or the organizer token. Starlette's TestClient reports
# its client host as "testclient", which the gate deliberately does NOT treat as loopback; so this fixture, which plays
# the organizer's own computer, says it is 127.0.0.1, and `remote` below plays a phone on the network.
LOCAL = ("127.0.0.1", 50000)


@pytest.fixture
def client(app, clock):
    with TestClient(app, client=LOCAL) as c:
        c.post("/api/demo/control", json={"action": "mode", "mode": "realtime"})
        yield c


def control(client, token=None, **body):
    return client.post("/api/demo/control" + (f"?token={token}" if token else ""), json=body)


def step(client, app, clock, where: dict, seconds: float):
    for _ in range(int(seconds / 0.25)):
        for tag, (x, y) in where.items():
            r = client.post("/api/positions/ingest", json={"source": "s", "kind": "actual",
                                                           "positions": [{"tag": tag, "x": x, "y": y}]})
            assert r.status_code == 200
        client.portal.call(app.state.demo_stream.frame)
        clock[0] += 0.25


def ended_event(client, app, clock, tags=("P1", "P2"), token=None):
    step(client, app, clock, {t: (EDGE[0], EDGE[1] + 0.2 * i) for i, t in enumerate(tags)}, 6)
    r = control(client, token, action="end_event")
    assert r.status_code == 200, r.text
    return r.json()["event"]


def code_of(app, booth="edgemind"):
    return app.state.attendee.codes[booth]


def wrong(code):
    return "AAAAAA" if code != "AAAAAA" else "BBBBBB"


def test_exhibitor_page_needs_right_code(client, app):
    code = code_of(app)
    r = client.get(f"/exhibitor?booth=edgemind&code={code}")
    assert r.status_code == 200 and 'id="ex-app"' in r.text
    for url in (f"/exhibitor?booth=edgemind&code={wrong(code)}", "/exhibitor?booth=edgemind",
                f"/exhibitor?booth=nowhere&code={code}"):
        r = client.get(url)
        assert r.status_code == 403 and "not valid" in r.text, url


@pytest.mark.parametrize("which", ["live", "reports", "booth_report"])
def test_every_exhibitor_endpoint_checks_code(client, app, clock, which):
    ev = ended_event(client, app, clock)
    code = code_of(app)
    base = {"live": "/api/exhibitor/live?booth=edgemind",
            "reports": "/api/exhibitor/reports?booth=edgemind",
            "booth_report": f"/reports/booth/realtime/{ev['id']}/edgemind.html?booth=edgemind"}[which]
    assert client.get(f"{base}&code={wrong(code)}").status_code == 403
    other = next(b.id for b in app.state.attendee.venue.booths if b.id != "edgemind")
    assert client.get(f"{base}&code={code_of(app, other)}").status_code == 403   # another booth's real code
    r = client.get(f"{base}&code={code}")
    assert r.status_code == 200, r.text
    if which == "reports":
        assert r.json()[0]["url"].endswith(f"code={code}")
    if which == "live":
        assert r.json()["booth"]["id"] == "edgemind" and r.json()["event"]["report"]


def test_end_event_control_then_report_urls(client, app, clock):
    ev = ended_event(client, app, clock)
    assert ev["ended"] is not None and ev["report"] == f"/reports/event/realtime/{ev['id']}.html"
    assert client.get(ev["report"]).status_code == 200
    data = client.get(f"/reports/event/realtime/{ev['id']}.json").json()
    assert data["attendance"]["total_visitors"] == 2
    assert find_private(data, {"P1", "P2"}) == []


def test_download_headers_and_bare_html(client, app, clock):
    ev = ended_event(client, app, clock)
    r = client.get(f"/reports/event/realtime/{ev['id']}.html?download=1")
    assert "attachment" in r.headers["content-disposition"] and "<script" not in r.text
    assert f'locusconnect-event-{ev["id"]}.html' in r.headers["content-disposition"]
    r = client.get(f"/reports/event/realtime/{ev['id']}.json?download=1")
    assert "attachment" in r.headers["content-disposition"] and json.loads(r.text)["schema"] == 1
    view = client.get(f"/reports/event/realtime/{ev['id']}.html")
    assert 'id="dl-html"' in view.text and "download=1" in view.text


def test_report_paths_reject_bad_input(client, app, clock):
    ev = ended_event(client, app, clock)
    for url in ("/reports/event/realtime/..%2F..%2Fx.html", "/reports/event/realtime/abc.html",
                f"/reports/event/nomode/{ev['id']}.html", f"/reports/event/realtime/{ev['id']}.xml",
                f"/reports/event/realtime/{ev['id']}", f"/reports/me/realtime/{ev['id']}/..%2F..%2Fevent.json",
                f"/reports/booth/realtime/{ev['id']}/..html?code=X", "/reports/me/realtime/x/y.html"):
        assert client.get(url).status_code in (403, 404), url


def test_person_report_with_odd_tag(client, app, clock, tmp_path):
    tag = "A #/.. x"
    ev = ended_event(client, app, clock, tags=(tag,))
    r = client.get(f"/reports/me/realtime/{ev['id']}/{quote(tag, safe='')}.html")
    assert r.status_code == 200 and "Your event summary" in r.text
    folder = tmp_path / "attendee" / "realtime" / "events" / ev["id"]
    people = [p.name for p in folder.glob("person-*.json")]
    assert len(people) == 1 and len(people[0]) == len("person-") + 16 + len(".json")
    root = (tmp_path / "attendee").resolve()
    for p in root.rglob("*.json"):
        assert p.resolve().is_relative_to(root / "realtime" / "events"), p
    assert not (tmp_path / "attendee" / "realtime" / "events" / "x.json").exists()
    r = client.get(f"/reports/me/realtime/{ev['id']}/{quote(tag, safe='')}.json?download=1")
    assert "A #" not in r.headers["content-disposition"]
    assert r.headers["content-disposition"].endswith(f'locusconnect-me-{ev["id"]}.json"')


def test_end_event_twice_409(client, app, clock):
    ended_event(client, app, clock)
    r = control(client, action="end_event")
    assert r.status_code == 409 and "already ended" in r.json()["detail"]


def test_end_event_with_nobody_409(client):
    assert control(client, action="end_event").status_code == 409


def test_ventilation_control_validation(client):
    for ok in (3, 2.5):
        r = control(client, action="ventilation", ach=ok)
        assert r.status_code == 200 and r.json()["ach"] == ok and "event" in r.json()
    for bad in (0.4, 13, True, "3"):
        assert control(client, action="ventilation", ach=bad).status_code == 422, bad
    assert control(client, action="ventilation").status_code == 422


def test_attendee_people_lists_no_tags_in_realtime(client, app, clock):
    step(client, app, clock, {"A1": (3.0, 1.5), "B1": (6.0, 4.0)}, 1)
    step(client, app, clock, {"B1": (8.0, 0.5)}, 1)
    step(client, app, clock, {}, 6)                   # B1 left by the door: it has a summary now
    assert app.state.attendee.summary_url("B1") is not None
    data = client.get("/api/attendee/people").json()
    assert data == {"mode": "realtime", "listed": False, "present": [], "left": []}
    assert "A1" not in json.dumps(data) and "B1" not in json.dumps(data)


def test_attendee_people_lists_no_tags_in_simulation_either(client, app, clock):
    """Attendees never see each other: even in the Simulation the phone gets no list of people."""
    control(client, action="mode", mode="simulation")
    for _ in range(4):
        r = client.post("/api/positions/ingest", json={"source": "s", "kind": "simulated", "positions": [
            {"tag": "S1", "x": 3.0, "y": 1.5}, {"tag": "S2", "x": 6.0, "y": 4.0}]})
        assert r.status_code == 200
        client.portal.call(app.state.demo_stream.frame)
        clock[0] += 0.25
    data = client.get("/api/attendee/people").json()
    assert data == {"mode": "simulation", "listed": False, "present": [], "left": []}
    assert "S1" not in json.dumps(data) and "S2" not in json.dumps(data)


def test_events_list_current_and_past(client, app, clock):
    ev = ended_event(client, app, clock)
    data = client.get("/api/demo/events").json()
    assert data["mode"] == "realtime" and data["current"]["id"] == ev["id"]
    assert data["current"]["report"] and len(data["current"]["booths"]) == len(app.state.attendee.venue.booths)
    assert {p["tag"] for p in data["current"]["people_reports"]} == {"P1", "P2"}
    control(client, action="reset")
    step(client, app, clock, {}, 0.5)
    data = client.get("/api/demo/events?mode=realtime").json()
    assert [e["id"] for e in data["past"]] == [ev["id"]] and data["current"]["id"] != ev["id"]
    assert client.get("/api/demo/events?mode=bogus").status_code == 422


def test_links_give_one_path_per_booth(client, app):
    data = client.get("/api/demo/links").json()
    booths = app.state.attendee.venue.booths
    assert data["attendee"] == "/phone.html" and len(data["exhibitors"]) == len(booths)
    for e in data["exhibitors"]:
        assert e["code"] in e["path"] and e["path"] == f"/exhibitor?booth={e['booth_id']}&code={e['code']}"


# ---------------------------------------------------------------- organizer token (final review I-4)

@pytest.fixture
def remote(app, clock):
    """A client on the network. TestClient's default host "testclient" is not loopback, which is what we want here."""
    with TestClient(app) as c:
        assert c.get("/api/demo/links").status_code == 403    # proves "testclient" is not treated as loopback
        assert control(c, app.state.attendee.organizer_token, action="mode", mode="realtime").status_code == 200
        yield c


def organizer_urls(eid):
    return ["/api/demo/links", "/api/demo/events", f"/reports/event/realtime/{eid}.html",
            f"/reports/event/realtime/{eid}.json", f"/reports/event/realtime/{eid}.html?download=1",
            f"/reports/event/realtime/{eid}.json?download=1"]


def with_token(url, token):
    return url + ("&" if "?" in url else "?") + "token=" + quote(token, safe="")


def test_network_client_needs_organizer_token(remote, app, clock):
    token = app.state.attendee.organizer_token
    ev = ended_event(remote, app, clock, token=token)
    for url in organizer_urls(ev["id"]):
        assert remote.get(url).status_code == 403, url
        assert remote.get(with_token(url, "wrong-" + token)).status_code == 403, url
        assert remote.get(with_token(url, token)).status_code == 200, url


@pytest.mark.parametrize("host,ok", [("127.0.0.1", True), ("::1", True), ("192.168.1.20", False), ("10.0.0.5", False)])
def test_loopback_needs_no_token(client, app, clock, host, ok):
    ev = ended_event(client, app, clock)
    token = app.state.attendee.organizer_token
    c = TestClient(app, client=(host, 50000))      # no `with`: the app's lifespan already runs in `client`
    for url in organizer_urls(ev["id"]):
        assert c.get(url).status_code == (200 if ok else 403), (host, url)
        assert c.get(with_token(url, token)).status_code == 200, (host, url)


def test_token_is_random_per_start_and_printed(tmp_path, capsys):
    a = create_app(evaluation_dir=tmp_path / "e1", attendee_dir=tmp_path / "a1")
    b = create_app(evaluation_dir=tmp_path / "e2", attendee_dir=tmp_path / "a2")
    ta, tb = a.state.attendee.organizer_token, b.state.attendee.organizer_token
    assert ta != tb and len(ta) >= 16
    with TestClient(a):
        pass
    out = capsys.readouterr().out
    assert f"?token={ta}#demo" in out and "Organizer" in out


def test_event_report_download_links_keep_the_token(remote, app, clock):
    token = app.state.attendee.organizer_token
    ev = ended_event(remote, app, clock, token=token)
    view = remote.get(with_token(f"/reports/event/realtime/{ev['id']}.html", token))
    assert view.status_code == 200 and f"token={token}&amp;download=1" in view.text


# ---------------------------------------------------------------- shutdown (final review I-2)

def test_shutdown_ends_the_live_event(app, clock, tmp_path):
    with TestClient(app, client=LOCAL) as c:
        c.post("/api/demo/control", json={"action": "mode", "mode": "realtime"})
        step(c, app, clock, {"P1": EDGE}, 3)
        eid = app.state.attendee.event_info()["id"]
    folder = tmp_path / "attendee" / "realtime" / "events" / eid
    assert (folder / "event.json").exists()
    assert json.loads((folder / "event.json").read_text("utf-8"))["meta"]["ended_by"] == "shutdown"


# ---------------------------------------------------------------- privacy round (Ruling R-2)

def test_network_ws_demo_refused_without_token(remote):
    with pytest.raises(WebSocketDisconnect) as e:
        with remote.websocket_connect("/ws/demo") as ws:
            ws.receive_json()
    assert e.value.code == 1008
    with pytest.raises(WebSocketDisconnect):
        with remote.websocket_connect("/ws/demo?token=wrong") as ws:
            ws.receive_json()


def test_network_ws_demo_accepted_with_token(remote, app, clock):
    token = app.state.attendee.organizer_token
    with remote.websocket_connect(f"/ws/demo?token={token}") as ws:
        step(remote, app, clock, {"A": (3.0, 1.5)}, 0.5)
        snap = ws.receive_json()
    assert "tags" in snap


def test_loopback_ws_demo_needs_no_token(client, app, clock):
    with client.websocket_connect("/ws/demo") as ws:
        step(client, app, clock, {"A": (3.0, 1.5)}, 0.5)
        assert "tags" in ws.receive_json()


def test_network_control_refused_without_token(remote, app):
    token = app.state.attendee.organizer_token
    for body in ({"action": "mode", "mode": "simulation"}, {"action": "reset"}, {"action": "noise", "on": False}):
        assert control(remote, **body).status_code == 403, body
        assert control(remote, "wrong", **body).status_code == 403, body
    assert app.state.attendee.mode == "realtime" and app.state.attendee.noise is True
    assert control(remote, token, action="noise", on=True).status_code == 200


def summary_frame(client, app, clock, tag):
    with client.websocket_connect(f"/ws/attendee?tag={tag}") as ws:
        step(client, app, clock, {tag: EDGE}, 6)
        step(client, app, clock, {tag: (8.0, 0.5)}, 1)
        step(client, app, clock, {}, 6)
        for _ in range(80):
            f = ws.receive_json()
            if f["summary"]["ready"]:
                return f
    raise AssertionError("no summary frame")


def test_personal_summary_needs_key_from_own_stream(remote, app, clock):
    url = summary_frame(remote, app, clock, "K1")["summary"]["url"]
    assert "?key=" in url
    path, key = url.split("?key=")
    assert len(key) == 16
    for fmt in ("html", "json"):
        base = path[:-len(".html")] + "." + fmt
        assert remote.get(base).status_code == 403, base
        assert remote.get(base + "?key=" + "0" * 16).status_code == 403, base
        assert remote.get(base + "?key=" + key).status_code == 200, base
    other = path.replace("/K1.html", "/K2.html") + "?key=" + key     # the key is bound to the tag
    assert remote.get(other).status_code in (403, 404)
    token = app.state.attendee.organizer_token
    assert remote.get(path + "?token=" + token).status_code == 200    # the organizer, from the network
    page = remote.get(url).text
    assert f"key={key}&amp;download=1" in page                        # download links keep the key


def test_personal_summary_open_on_loopback(client, app, clock):
    url = summary_frame(client, app, clock, "K3")["summary"]["url"]
    assert client.get(url.split("?")[0]).status_code == 200


def test_summary_keys_survive_restart(tmp_path):
    a = create_app(evaluation_dir=tmp_path / "e", attendee_dir=tmp_path / "att")
    b = create_app(evaluation_dir=tmp_path / "e", attendee_dir=tmp_path / "att")
    k = a.state.attendee.summary_key("realtime", "20270101-120000", "A1")
    assert k == b.state.attendee.summary_key("realtime", "20270101-120000", "A1") and len(k) == 16
    assert k != a.state.attendee.summary_key("realtime", "20270101-120000", "A2")
    assert a.state.attendee.organizer_token != b.state.attendee.organizer_token


def test_end_live_events_one_mode_failing_does_not_skip_the_other(tmp_path):
    from backend.attendee import DemoHub, IngestMessage
    from backend.demo_venue import load_venue
    hub = DemoHub(load_venue(), tmp_path)
    t = 1_800_000_000.0
    for kind, mode in (("simulated", "simulation"), ("actual", "realtime")):
        hub.set_mode(mode)
        for i in range(8):
            hub.ingest(IngestMessage(source="t", kind=kind, positions=[{"tag": "X", "x": 1.3, "y": 2.8}]), t)
            hub.tick(t)
            t += 0.25
    real = hub._freeze_event               # end_live_events ends each mode through it (reports via its writer)

    def flaky(now=None, by="end"):
        if hub.mode == "simulation":
            raise OSError("disk full")
        return real(now, by)
    hub._freeze_event = flaky
    ids = hub.end_live_events(t, by="shutdown")
    assert len(ids) == 1 and hub.archive.events("realtime")[0]["ended_by"] == "shutdown"
    assert hub.mode == "realtime"


def test_venue_carries_booth_details_and_the_talk_schedule(client):
    booths = {b["id"]: b for b in client.get("/api/demo/venue").json()["booths"]}
    assert all(b["team"] and b["highlights"] and b["tags"] for b in booths.values())
    talks = booths["startup"]["schedule"]
    assert talks and set(talks[0]["captions"]) == {"en", "zh", "id"} and talks[0]["start"] == "10:00"
    assert booths["edgemind"]["schedule"] == []


def test_snapshot_clock_simulation_plays_the_day_from_the_first_talk(client, app, clock):
    control(client, action="mode", mode="simulation")
    step(client, app, clock, {"S1": (3.0, 1.5)}, 1)
    first = app.state.attendee.day_clock(clock[0])
    assert first["source"] == "sim" and first["speed"] == 4.0 and 36000 <= first["day_s"] < 36020
    step(client, app, clock, {"S1": (3.0, 1.5)}, 5)
    later = app.state.attendee.day_clock(clock[0])
    assert later["day_s"] - first["day_s"] == pytest.approx(5 * 4.0, abs=0.5)


def test_realtime_clock_is_the_wall_clock(client, app, clock):
    c = app.state.attendee.day_clock(clock[0])
    assert c["source"] == "wall" and c["speed"] == 1.0 and 0 <= c["day_s"] < 86400


def test_attendee_frame_has_clock_and_only_aggregate_booth_numbers(client, app, clock):
    from backend.roles import attendee_frame
    step(client, app, clock, {"A1": (3.0, 1.5), "B1": (6.0, 4.0)}, 1)
    snap = app.state.attendee.snapshot(clock[0])
    frame = attendee_frame(snap, "A1", None)
    assert frame["clock"] == snap["clock"]
    assert frame["me"]["tag"] == "A1" and "B1" not in json.dumps(frame)
    assert all(set(b) == {"id", "people", "visits", "stars_avg", "stars_n", "queue", "wait_min"} for b in frame["booths"])
