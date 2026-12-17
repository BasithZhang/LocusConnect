"""Exhibitor, report, link and lifecycle routes (TestClient, fake clock)."""
import json
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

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


@pytest.fixture
def client(app, clock):
    with TestClient(app) as c:
        c.post("/api/demo/control", json={"action": "mode", "mode": "realtime"})
        yield c


def control(client, **body):
    return client.post("/api/demo/control", json=body)


def step(client, app, clock, where: dict, seconds: float):
    for _ in range(int(seconds / 0.25)):
        for tag, (x, y) in where.items():
            r = client.post("/api/positions/ingest", json={"source": "s", "kind": "actual",
                                                           "positions": [{"tag": tag, "x": x, "y": y}]})
            assert r.status_code == 200
        client.portal.call(app.state.demo_stream.frame)
        clock[0] += 0.25


def ended_event(client, app, clock, tags=("P1", "P2")):
    step(client, app, clock, {t: (EDGE[0], EDGE[1] + 0.2 * i) for i, t in enumerate(tags)}, 6)
    r = control(client, action="end_event")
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


def test_attendee_people_lists_ids_without_positions(client, app, clock):
    step(client, app, clock, {"A1": (3.0, 1.5), "B1": (6.0, 4.0)}, 1)
    data = client.get("/api/attendee/people").json()
    assert data["present"] == ["A1", "B1"] and data["left"] == []
    assert '"x"' not in json.dumps(data) and '"y"' not in json.dumps(data)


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
