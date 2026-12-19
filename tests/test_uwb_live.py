"""The real kit over Wi-Fi (backend/uwb_live.py): the packets, the fit onto the 9 x 7 m room, and Real-time."""
import json
import math
import socket
import time

import pytest
from fastapi.testclient import TestClient

from backend import uwb_live as ul
from backend.app import create_app

ROOM = [(0.2, 0.2), (8.8, 0.2), (8.8, 6.8), (0.2, 6.8)]
IDS = ["5c2f", "0132", "47a5", "1a2b"]


def kit(x, y, turn=0.0, sx=1.0, sy=1.0):
    """A room point in the kit's own frame: y up, turned, moved, and measured a little too long or short."""
    u, v = (x - 4) * sx, -(y - 3) * sy
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    return c * u - s * v - 3.0, s * u + c * v + 1.0


def anchors(turn=0.0, sx=1.0, sy=1.0):
    return {i: kit(*p, turn, sx, sy) for i, p in zip(IDS, ROOM)}


@pytest.mark.parametrize("turn", [0, 33, 90, 180, 270])
def test_fit_turns_mirrors_and_scales(turn):
    f = ul.fit(anchors(turn, 1.08, 0.95), ROOM, {"5c2f": "top-left"})
    assert f["miss"] < 1e-6 and not f["ambiguous"] and not f["off"]
    assert f["scale"] == pytest.approx((1 / 1.08, 1 / 0.95))
    assert ul.apply(f["t"], *kit(3.0, 5.0, turn, 1.08, 0.95)) == pytest.approx((3.0, 5.0))


def test_half_turn_needs_one_named_corner():
    f = ul.fit(anchors(), ROOM)
    assert f["ambiguous"] and f["corner"]["5c2f"] == "top-left"
    assert ul.fit(anchors(), ROOM, {"5c2f": "bottom-right"})["corner"]["0132"] == "bottom-left"


def test_an_old_anchor_entry_is_left_out_and_bad_sets_are_refused():
    a = {**anchors(), "dead": (40.0, -3.0)}
    assert set(ul.fit(a, ROOM, {"5c2f": "top-left"})["corner"]) == set(IDS)
    for bad in ({}, {"a": (0, 0), "b": (1, 0)}, {"a": (0, 0), "b": (1, 0), "c": (2, 0)}):
        with pytest.raises(ValueError):
            ul.fit(bad, ROOM)
    assert ul.fit(anchors(0, 1.5), ROOM, {"5c2f": "top-left"})["off"]


def test_placed_anchors_land_exactly_and_a_swap_is_noticed():
    real = {"47a5": (3.106, 5.813), "59b9": (3.403, -3.896), "5c2f": (-0.43, 2.154), "191f": (8.15, 1.13)}   # our kit
    for places in ({"47a5": (0.2, 0.2), "191f": (8.8, 0.2), "59b9": (8.8, 6.8), "5c2f": (0.2, 6.8)},
                   {"47a5": (1.0, 0.5), "191f": (7.0, 0.0), "59b9": (8.0, 6.0), "5c2f": (2.0, 7.0)}):
        f = ul.fit_placed(real, places)
        assert not f["swapped"]
        for i, p in places.items():
            assert ul.apply(f["t"], *real[i]) == pytest.approx(p, abs=1e-6)
    swap = {**places, "47a5": places["191f"], "191f": places["47a5"]}
    assert ul.fit_placed(real, {k: swap[k] for k in ("47a5", "191f", "59b9")})["swapped"]
    for bad in ({"47a5": (0, 0), "191f": (1, 0)}, {"47a5": (0, 0), "191f": (1, 0), "59b9": (2, 0)}):
        with pytest.raises(ValueError):
            ul.fit_placed(real, bad)


def test_packets_old_and_new():
    cfg = {"type": "config", "node_id": "47a5", "label": "ID47A5",
           "payload": {"anchor": {"location": {"x": 3.106, "y": 5.813, "z": 0}}}}
    assert ul.read_packet(json.dumps(cfg).encode()) == ([("47a5", "ID47A5", 3.106, 5.813)], None)
    old = {"type": "anchors", "anchors": [{"id": "5c2f", "x": -7.674, "y": 4.832}]}
    assert ul.read_packet(json.dumps(old).encode())[0] == [("5c2f", "5c2f", -7.674, 4.832)]
    assert ul.read_packet(b'{"type":"tag","seq":1,"tag_id":"dc17","label":"IDDC17","x":1.5,"y":2,"config":{}}')[1] == ("IDDC17", 1.5, 2.0, 1)
    cfg["payload"]["anchor"]["location"]["x"] = "NaN"
    for junk in (json.dumps(cfg).encode(), b"\xff\x00", b"[]", b'{"type":"tag","label":"a","x":"NaN","y":1}',
                 b'{"type":"tag","label":"a","x":NaN,"y":1}', b'{"type":"config","payload":{"tag":{}}}'):
        assert ul.read_packet(junk) == ([], None)


def test_stream_lands_in_real_time(monkeypatch, tmp_path):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("", 0))
        port = s.getsockname()[1]
    monkeypatch.setenv("LOCUSCONNECT_UWB_PORT", str(port))
    monkeypatch.setenv("LOCUSCONNECT_ATTENDEE_DIR", str(tmp_path))
    app = create_app(evaluation_dir=tmp_path / "e")
    hub, live = app.state.attendee, app.state.uwb_live
    out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    say = lambda m: out.sendto(json.dumps(m).encode(), ("127.0.0.1", port))  # noqa: E731
    live.feed(0.0)
    assert not live.status()["listening"]                        # Simulation: the port stays closed
    hub.set_mode("realtime")
    live.feed(1.0)
    assert live.status()["listening"]
    for i, (x, y) in anchors(90).items():
        say({"type": "config", "node_id": i, "label": "ID" + i, "payload": {"anchor": {"location": {"x": x, "y": y}}}})
    x, y = kit(6.0, 2.5, 90)
    say({"type": "tag", "seq": 5, "label": "IDDC17", "x": x, "y": y})
    time.sleep(0.05)
    live.feed(1.1)
    live.set_corner("5c2f", "top-left")
    say({"type": "tag", "seq": 6, "label": "IDDC17", "x": x, "y": y})
    say({"type": "tag", "seq": 4, "label": "IDDC17", "x": 99, "y": 99})       # late: dropped
    time.sleep(0.05)
    live.feed(1.2)
    hub.tick(1.2)
    (tag,) = hub.snapshot(1.2)["tags"]
    assert tag["tag"] == "IDDC17" and tag["kind"] == "actual"
    assert (live.status()["tags"][0]["room"]) == pytest.approx([6.0, 2.5], abs=0.01)
    live.tags["IDDC17"]["at"] -= 4.0                              # a pause of 4 s: the tag stays where it is
    live.feed(5.2)
    hub.tick(5.2)
    assert hub.snapshot(5.2)["tags"][0]["x"] is not None
    live.tags["IDDC17"].update(zip("xy", kit(3.0, 2.5, 90)), at=time.monotonic())     # 3 m away: it glides there
    was = live.glide["IDDC17"]
    live.feed(5.3)
    assert 0 < math.dist(was, live.glide["IDDC17"]) <= ul.GLIDE_MPS * 0.5
    live.tags["IDDC17"]["at"] -= 6.0                              # gone for longer: no longer sent on
    live.feed(5.4)
    assert "IDDC17" not in live.glide
    assert ul.LiveKit(hub, live.file).known == {"5c2f": "top-left"}           # kept for the next start
    for bad in (("nope", "top-left"), ("0132", "top-left"), ("0132", "middle")):     # 0132 there would swap the walls
        with pytest.raises(ValueError):
            live.set_corner(*bad)
    assert not live.status()["fit"]["off"]
    put = {"5c2f": [1.0, 1.0], "0132": [8.0, 1.0], "47a5": [8.0, 6.0], "1a2b": [1.0, 6.0]}
    for bad in ({**put, "5c2f": [-1, 1]}, {**put, "5c2f": ["a", 1]}, {**put, "zz": [1, 1]}, {"5c2f": [1, 1]}):
        with pytest.raises(ValueError):
            live.set_places(bad)
    live.set_places(put)
    assert {a["id"]: a["room"] for a in live.status()["anchors"]} == put and live.status()["fit"]["placed"]
    again = ul.LiveKit(hub, live.file)
    assert {k: list(v) for k, v in again.places[hub.layout].items()} == put                  # kept
    live.set_places(None)
    assert not live.status()["fit"]["placed"]
    live.close()
    out.close()


def test_routes_are_for_the_organizer(tmp_path):
    with TestClient(create_app(evaluation_dir=tmp_path), client=("10.0.0.9", 1)) as c:
        assert c.get("/api/demo/uwb-live").status_code == 403
        assert c.post("/api/demo/uwb-live", json={"anchor": "a", "corner": "top-left"}).status_code == 403
