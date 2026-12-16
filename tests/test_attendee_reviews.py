import pytest

from backend.attendee import DemoHub, IngestMessage, NotVisited, PhotoTooLarge
from backend.demo_venue import load_venue

BOOTH_SPOT = (1.3, 2.8)  # inside EdgeMind AI's presence strip
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 100


@pytest.fixture
def hub(tmp_path):
    return DemoHub(load_venue(), tmp_path)


def walk(hub, kind, tag, xy, t0, t1):
    for i in range(int(round((t1 - t0) / 0.2)) + 1):
        t = t0 + i * 0.2
        hub.ingest(IngestMessage(source="s", kind=kind,
                                 positions=[{"tag": tag, "x": xy[0], "y": xy[1], "t": t}]), t)
        hub.tick(t)


def visited(hub, kind="simulated", tag="P1", t0=100.0, t1=106.0):
    walk(hub, kind, tag, BOOTH_SPOT, t0, t1)
    return hub.store.visits()[0].booth_id


def test_review_requires_a_visit_in_this_mode(hub):
    booth = hub.venue.booths[0].id
    with pytest.raises(NotVisited, match="^Visit this booth first$"):
        hub.review("P1", booth, 5, "hi")
    b = visited(hub)
    r = hub.review("P1", b, 5, "hi", now=200.0)
    assert (r["kind"], r["t"], r["type"]) == ("simulated", 200.0, "review")
    other = next(x.id for x in hub.venue.booths if x.id != b)
    with pytest.raises(NotVisited):
        hub.review("P1", other, 5, "x")
    with pytest.raises(NotVisited):
        hub.review("P2", b, 5, "x")
    hub.set_mode("realtime")
    with pytest.raises(NotVisited):
        hub.review("P1", b, 5, "x")
    assert hub.store.reviews() == []


def test_review_during_visit_in_progress_is_accepted(hub):
    b = visited(hub)
    assert hub.store.visits()[0].end is None
    assert hub.review("P1", b, 4, "ok")["stars"] == 4


def test_review_limits(hub):
    b = visited(hub)
    for bad in (0, 6, True, 4.0, "5"):
        with pytest.raises(ValueError):
            hub.review("P1", b, bad, "x")
    with pytest.raises(ValueError):
        hub.review("P1", b, 3, "x" * 281)
    with pytest.raises(ValueError):
        hub.review("P1", b, 3, 5)
    with pytest.raises(ValueError):
        hub.review("P1", "nope", 3, "x")
    hub.review("P1", b, 3, "x" * 280)
    hub.review("P1", b, 3, "")
    assert len(hub.store.reviews()) == 2


def test_photo_must_be_jpeg_under_2_mb(hub):
    b = visited(hub)
    with pytest.raises(ValueError):
        hub.photo("P1", b, b"\x89PNG" + b"0" * 50)
    with pytest.raises(ValueError):
        hub.photo("P1", b, "text")
    with pytest.raises(PhotoTooLarge):
        hub.photo("P1", b, b"\xff\xd8\xff" + b"0" * (2 * 1024 * 1024))
    with pytest.raises(NotVisited):
        hub.photo("P9", b, JPEG)
    p = hub.photo("P1", b, JPEG, now=300.0)
    assert p["type"] == "photo" and p["kind"] == "simulated"
    assert hub.store.photo_path(p["id"]).read_bytes() == JPEG
    assert len(hub.store.photos()) == 1
    big = b"\xff\xd8\xff" + b"0" * (2 * 1024 * 1024 - 3)
    hub.photo("P1", b, big)


def test_feed_item_shape(hub):
    hub.set_mode("realtime")
    b = visited(hub, kind="actual")
    r = hub.review("P1", b, 5, "great", now=1.0)
    p = hub.photo("P1", b, JPEG, now=2.0)
    feed = hub.snapshot(3.0)["feed"]
    assert [f["id"] for f in feed] == [p["id"], r["id"]]
    assert feed[0]["url"] == f"/api/demo/photo/{p['id']}" and feed[0]["kind"] == "actual"
    assert feed[1]["stars"] == 5 and feed[1]["text"] == "great"


def test_hidden_items_leave_feed_and_averages(hub):
    b = visited(hub)
    r1 = hub.review("P1", b, 4, "a", now=1.0)
    r2 = hub.review("P1", b, 2, "b", now=2.0)
    p = hub.photo("P1", b, JPEG, now=3.0)
    hub.hide(r2["id"])
    hub.hide(p["id"])
    snap = hub.snapshot(5.0)
    assert [f["id"] for f in snap["feed"]] == [r1["id"]]
    bo = next(x for x in snap["booths"] if x["id"] == b)
    assert (bo["stars_avg"], bo["stars_n"]) == (4.0, 1)


def test_booth_average_stars(hub):
    b = visited(hub)
    hub.review("P1", b, 4, "")
    hub.review("P1", b, 5, "")
    bo = next(x for x in hub.snapshot(200.0)["booths"] if x["id"] == b)
    assert (bo["stars_avg"], bo["stars_n"]) == (4.5, 2)


def test_visit_gate_survives_restart(hub, tmp_path):
    b = visited(hub)
    hub2 = DemoHub(load_venue(), tmp_path)
    assert hub2.review("P1", b, 3, "x")["booth_id"] == b
