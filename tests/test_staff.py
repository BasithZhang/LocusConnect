"""Security staff: alert levels by duration, staff answers, the log, and a link that opens nothing else."""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.app import create_app
from backend.staff import ACT_AFTER_S, StaffDesk, clean_who

KEY = ("simulation", "e1", 1)


def alert(aid=1, for_s=0.0, x=2.0, y=2.0, people=6, density=5.5, since=100.0):
    return {"id": aid, "x": x, "y": y, "people": people, "density": density, "where": "Door", "since": since,
            "for_s": for_s}


def test_look_becomes_act_after_thirty_seconds():
    d = StaffDesk()
    assert d.annotate(KEY, [alert(for_s=ACT_AFTER_S - 0.1)], 129.9)[0]["level"] == "look"
    (a,) = d.annotate(KEY, [alert(for_s=ACT_AFTER_S)], 130.0)
    assert a["level"] == "act" and a["staff"] is None


def test_answer_then_cleared_goes_to_the_log():
    d = StaffDesk()
    d.annotate(KEY, [alert()], 100.0)
    d.annotate(KEY, [alert(for_s=8.0, people=9, density=6.1)], 108.0)
    assert d.respond(1, "going", "  Team\nA ")
    assert d.respond(1, "there", "Team A")
    assert d.annotate(KEY, [alert(for_s=35.0)], 135.0)[0]["staff"] == {"who": "Team A", "state": "there"}
    d.annotate(KEY, [], 140.0)
    assert d.history() == [{"where": "Door", "started": 100.0, "ended": 140.0, "lasted_s": 40.0, "level": "act",
                            "people": 9, "density": 6.1, "who": "Team A", "answer_s": 8.0}]
    assert d.respond(1, "going", "B") is False          # already cleared


def test_answer_can_be_taken_back():
    d = StaffDesk()
    d.annotate(KEY, [alert()], 100.0)
    d.respond(1, "going", "A")
    assert d.respond(1, None, None)
    assert d.annotate(KEY, [alert()], 101.0)[0]["staff"] is None


def test_the_same_crowd_alerting_again_keeps_its_staff_but_another_spot_does_not():
    d = StaffDesk()
    d.annotate(KEY, [alert()], 100.0)
    d.respond(1, "going", "A")
    d.annotate(KEY, [], 105.0)
    near, far = d.annotate(KEY, [alert(2, x=2.5, since=109.0), alert(3, x=8.0, since=109.0)], 109.0)
    assert near["staff"] == {"who": "A", "state": "going"} and far["staff"] is None
    d.annotate(KEY, [], 110.0)
    assert d.annotate(KEY, [alert(4, since=130.0)], 130.0)[0]["staff"] is None     # much later: a new crowd


def test_a_new_event_mode_or_layout_starts_afresh():
    d = StaffDesk()
    d.annotate(KEY, [alert()], 100.0)
    d.respond(1, "going", "A")
    d.annotate(KEY, [], 101.0)
    (a,) = d.annotate(("simulation", "e2", 1), [alert()], 102.0)
    assert a["staff"] is None and d.history() == []


def test_names_are_one_short_line():
    assert clean_who("") == clean_who(None) == clean_who(" \n ") == "Staff"
    assert len(clean_who("x" * 80)) == 24


@pytest.fixture
def app(tmp_path):
    return create_app(evaluation_dir=tmp_path / "evaluation", attendee_dir=tmp_path / "attendee")


def test_staff_link_opens_the_staff_stream_and_nothing_of_the_organizer(app):
    hub = app.state.attendee
    staff = hub.staff_token
    assert staff != hub.organizer_token
    remote = TestClient(app, client=("192.0.2.1", 50000))
    with remote.websocket_connect(f"/ws/security?token={staff}"):
        pass
    with pytest.raises(WebSocketDisconnect):
        with remote.websocket_connect(f"/ws/demo?token={staff}") as ws:
            ws.receive_json()
    for url in ("/api/demo/links", "/api/demo/events", "/api/demo/security-link"):
        assert remote.get(url, params={"token": staff}).status_code == 403, url
    r = remote.post("/api/demo/control", params={"token": staff}, json={"action": "reset"})
    assert r.status_code == 403


def test_respond_needs_the_link_and_an_open_alert(app):
    hub = app.state.attendee
    remote = TestClient(app, client=("192.0.2.1", 50000))
    body = {"id": 1, "state": "going", "who": "Team A"}
    assert remote.post("/api/security/respond", json=body).status_code == 403
    q = {"token": hub.staff_token}
    assert remote.post("/api/security/respond", params=q, json=body).status_code == 409
    assert remote.post("/api/security/respond", params=q, json={**body, "state": "dance"}).status_code == 422
    hub.staff.annotate(KEY, [alert()], 100.0)
    assert remote.post("/api/security/respond", params=q, json=body).status_code == 200
    assert hub.staff._open[1]["staff"] == {"who": "Team A", "state": "going"}
