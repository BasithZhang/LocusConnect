"""Security staff: crowding per zone, levels by duration, staff answers, the log, and a link that opens nothing else."""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.app import create_app
from backend.demo_venue import CrowdZone, crowd_zones, load_venue
from backend.staff import ACT_AFTER_S, StaffDesk, clean_who

KEY = ("simulation", "e1", 1)
ZONES = (CrowdZone("Left", "booth", (0, 0, 4, 4)), CrowdZone("Right", "booth", (4, 0, 8, 4)),
         CrowdZone("Door", "door", (10, 0, 12, 2)))


def spot(aid=1, x=2.0, y=2.0, people=6, density=5.5, since=100.0):
    return {"id": aid, "x": x, "y": y, "people": people, "density": density, "since": since, "outline": [], "near": "B1"}


def test_many_groups_in_one_zone_are_one_entry():
    d = StaffDesk()
    (a, b) = d.update(KEY, ZONES, [spot(1, x=1.0, people=6), spot(2, x=3.0, people=8, density=7.0), spot(3, x=11.0, y=1)], 100.0)
    assert (a["where"], a["groups"], a["people"], a["density"]) == ("Left", 2, 14, 7.0)
    assert (b["where"], b["groups"]) == ("Door", 1)
    assert [e["where"] for e in d.take_started()] == ["Left", "Door"] and d.take_started() == []


def test_groups_that_split_and_change_id_do_not_restart_the_zone():
    d = StaffDesk()
    (first,) = d.update(KEY, ZONES, [spot(1)], 100.0)
    d.update(KEY, ZONES, [spot(2, since=115.0), spot(3, x=1.0, since=115.0)], 115.0)
    assert d.update(KEY, ZONES, [spot(9, since=129.0)], 129.9)[0]["level"] == "look"
    (z,) = d.update(KEY, ZONES, [spot(9, since=129.0)], 130.0)
    assert z["level"] == "act" and z["id"] == first["id"] and z["for_s"] == ACT_AFTER_S


def test_a_group_on_the_border_stays_in_its_zone():
    d = StaffDesk()
    d.update(KEY, ZONES, [spot(1, x=3.8)], 100.0)
    assert [z["where"] for z in d.update(KEY, ZONES, [spot(1, x=4.4)], 101.0)] == ["Left"]
    assert "Right" in [z["where"] for z in d.update(KEY, ZONES, [spot(1, x=5.5)], 102.0)]


def test_a_short_dip_is_clearing_then_the_zone_goes_to_the_log():
    d = StaffDesk()
    (z,) = d.update(KEY, ZONES, [spot()], 100.0)
    d.update(KEY, ZONES, [spot(people=9, density=6.1)], 108.0)
    assert d.respond(z["id"], "going", "  Team\nA ") and d.respond(z["id"], "there", "Team A")
    d.update(KEY, ZONES, [spot()], 135.0)
    (c,) = d.update(KEY, ZONES, [], 138.0)
    assert c["clearing"] and c["for_s"] == 35.0 and c["staff"] == {"who": "Team A", "state": "there"}
    (back,) = d.update(KEY, ZONES, [spot(2, since=139.0)], 139.0)
    assert not back["clearing"] and back["id"] == z["id"] and back["staff"]
    assert d.update(KEY, ZONES, [], 144.0) == []
    assert d.history() == [{"where": "Left", "started": 100.0, "lasted_s": 39.0, "level": "act", "people": 9,
                            "density": 6.1, "who": "Team A", "answer_s": 8.0}]
    assert d.respond(z["id"], "going", "B") is False          # already cleared


def test_answer_can_be_taken_back():
    d = StaffDesk()
    (z,) = d.update(KEY, ZONES, [spot()], 100.0)
    d.respond(z["id"], "going", "A")
    assert d.respond(z["id"], None, None)
    assert d.update(KEY, ZONES, [spot()], 101.0)[0]["staff"] is None


def test_a_new_event_mode_or_layout_starts_afresh():
    d = StaffDesk()
    (z,) = d.update(KEY, ZONES, [spot()], 100.0)
    d.respond(z["id"], "going", "A")
    (a,) = d.update(("simulation", "e2", 1), ZONES, [spot()], 102.0)
    assert a["staff"] is None and a["id"] != z["id"] and d.history() == []


def test_zones_of_each_layout():
    room = crowd_zones(load_venue())
    assert {z.kind for z in room} == {"booth", "stage", "door"} and len(room) == 9
    expo = crowd_zones(load_venue("nycu_grid"))
    assert sum(z.kind == "block" for z in expo) == 9
    assert [z.name for z in expo if z.kind == "booth"] == ["Main stage"]      # every other booth is in a block
    assert len({z.name for z in expo}) == len(expo)
    festival = crowd_zones(load_venue("nycu_festival"))
    assert len({z.name for z in festival}) == len(festival)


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
    hub.staff.update(KEY, ZONES, [spot()], 100.0)
    assert remote.post("/api/security/respond", params=q, json=body).status_code == 200
    assert hub.staff._open["Left"]["staff"] == {"who": "Team A", "state": "going"}
