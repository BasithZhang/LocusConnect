"""scripts/send_positions.py: the walk, the CSV replay, the message shape and the error reports (no sleeping, no HTTP)."""
import importlib.util
import io
import math
import random
import sys
import urllib.error
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.attendee import DemoHub, IngestMessage
from backend.demo_venue import ROOT, load_venue

spec = importlib.util.spec_from_file_location("send_positions", ROOT / "scripts" / "send_positions.py")
sp = importlib.util.module_from_spec(spec)
sys.modules["send_positions"] = sp
spec.loader.exec_module(sp)

VENUE = load_venue()


class FakeClock:
    def __init__(self):
        self.now = 1000.0
        self.slept = 0.0

    def __call__(self):
        return self.now

    def sleep(self, s):
        self.slept += s
        self.now += s


def one_round():
    return list(sp.walk_samples(sp.load_layout(), 5.0, once=True))


def test_walk_visits_all_seven_booths_through_the_hub(tmp_path):
    hub = DemoHub(VENUE, tmp_path)
    hub.set_mode("realtime")
    t0 = 5000.0
    arrived = []
    for t, x, y in one_round():
        msg = IngestMessage.model_validate(sp.build_message("T01", "script", "actual", x, y))
        hub.ingest(msg, t0 + t)
        arrived += [e.booth_id for e in hub.tick(t0 + t) if e.kind == "arrive"]
    assert len(VENUE.booths) == 7
    assert sorted(arrived) == sorted(b.id for b in VENUE.booths)
    assert arrived == [b.id for b in VENUE.booths]            # in booths.json order, once each
    assert {v.booth_id for v in hub.store.visits()} == {b.id for b in VENUE.booths}


def test_walk_never_enters_a_table_and_stays_in_the_room():
    for t, x, y in one_round():
        assert 0 <= x <= VENUE.width and 0 <= y <= VENUE.depth
        for o in VENUE.obstacles:
            assert not (o.x0 < x < o.x1 and o.y0 < y < o.y1), (t, x, y, o)


def test_walk_goes_round_tables_and_stands_8_seconds():
    layout = sp.load_layout()
    assert sp.route(layout.door, layout.stops[0].point, layout)[:-1]    # the straight line would clip EdgeMind's table
    segs = sp.walk_timeline(layout)
    stands = [s for s in segs if s[2] == s[3]]
    assert len(stands) == 7 and all(s[1] - s[0] == pytest.approx(8.0) for s in stands)
    legs = [s for s in segs if s[2] != s[3]]
    assert all(math.dist(s[2], s[3]) / (s[1] - s[0]) == pytest.approx(1.2) for s in legs)
    t, x, y = one_round()[-1]
    assert (x, y) == pytest.approx(layout.door, abs=1e-6)                # ends back at the door


def test_walk_loops_without_once():
    it = sp.walk_samples(sp.load_layout(), 5.0)
    total = sp.walk_timeline(sp.load_layout())[-1][1]
    for _ in range(int(total * 5) + 50):
        t, x, y = next(it)
    assert t > total


def test_walk_has_a_stop_inside_every_presence_area_and_off_every_table():
    for stop, b in zip(sp.load_layout().stops, VENUE.booths):
        assert stop.id == b.id
        assert b.area.contains(*stop.point) and not b.table.contains(*stop.point)


def test_every_message_validates_as_ingest_message():
    rng = random.Random(1)
    sent = []
    sp.run(one_round()[:200], sent.append, tag="T01", rng=rng, clock=FakeClock(), sleep=lambda s: None)
    assert len(sent) == 200
    for m in sent:
        parsed = IngestMessage.model_validate(m)
        assert (parsed.source, parsed.kind, parsed.positions[0].tag) == ("script", "actual", "T01")
        assert "t" not in m["positions"][0]


def test_noise_zero_is_exact_and_default_is_about_10_cm():
    exact, noisy = [], []
    pts = [(i * 0.2, 4.0, 3.0) for i in range(2000)]
    sp.run(pts, exact.append, tag="T", noise=0, clock=FakeClock(), sleep=lambda s: None)
    sp.run(pts, noisy.append, tag="T", rng=random.Random(2), clock=FakeClock(), sleep=lambda s: None)
    assert {(m["positions"][0]["x"], m["positions"][0]["y"]) for m in exact} == {(4.0, 3.0)}
    xs = [m["positions"][0]["x"] - 4.0 for m in noisy]
    sd = (sum(v * v for v in xs) / len(xs)) ** 0.5
    assert 0.08 < sd < 0.12


def test_sends_on_the_clock_without_real_sleeping():
    clock = FakeClock()
    times = []
    sp.run([(0.0, 1, 1), (0.2, 1, 1), (0.4, 1, 1)], lambda m: times.append(clock.now), tag="T", noise=0,
           clock=clock, sleep=clock.sleep)
    assert [round(t - 1000.0, 3) for t in times] == [0.0, 0.2, 0.4]


CSV = "t,x,y\n100,1.0,1.0\n101,2.0,1.0\n102,2.0,3.0\n"


def test_csv_parses_in_any_column_order_and_replays_relative_to_first_t():
    rows = sp.parse_csv("y,t,x,note\n1.0,100,1.0,a\n3.0,102,2.0,b\n")
    assert rows == [(100.0, 1.0, 1.0), (102.0, 2.0, 3.0)]
    out = list(sp.csv_samples(sp.parse_csv(CSV), 5.0))
    assert out[0] == (0.0, 1.0, 1.0)
    assert out[-1][0] == pytest.approx(2.0) and out[-1][1:] == pytest.approx((2.0, 3.0))
    assert len(out) == 11
    assert out[5][1:] == pytest.approx((2.0, 1.0))                       # t = 1 s is the second row
    assert out[2][1:] == pytest.approx((1.4, 1.0))                       # interpolated between rows


@pytest.mark.parametrize("text, fragment", [
    ("", "empty"),
    ("a,b,c\n1,2,3\n", "columns t, x and y"),
    ("t,x,y\n", "no rows"),
    ("t,x,y\n0,1,1\n1,abc,1\n", "line 3"),
    ("t,x,y\n0,1,1\n1,2\n", "line 3"),
    ("t,x,y\n0,1,1\n1,nan,1\n", "finite"),
    ("t,x,y\n5,1,1\n4,1,1\n", "backwards"),
])
def test_csv_bad_input_names_the_problem(text, fragment):
    with pytest.raises(sp.CsvError, match=fragment):
        sp.parse_csv(text)


def test_main_csv_replay_sends_then_stops(tmp_path):
    f = tmp_path / "walk.csv"
    f.write_text(CSV, encoding="utf-8")
    sent, out = [], io.StringIO()
    clock = FakeClock()
    code = sp.main(["--csv", str(f), "--tag", "T9", "--noise", "0"], post=sent.append, clock=clock,
                   sleep=clock.sleep, out=out)
    assert code == 0 and len(sent) == 11
    assert sent[0]["positions"][0] == {"tag": "T9", "x": 1.0, "y": 1.0}
    assert clock.slept == pytest.approx(2.0)                             # real speed, relative to the first t


def test_main_bad_csv_row_exits_2_with_one_line(tmp_path):
    f = tmp_path / "bad.csv"
    f.write_text("t,x,y\n0,1,1\n1,oops,1\n", encoding="utf-8")
    err = io.StringIO()
    assert sp.main(["--csv", str(f)], post=lambda m: None, err=err, out=io.StringIO()) == 2
    assert err.getvalue().count("\n") == 1 and "line 3" in err.getvalue()


def test_main_missing_file_and_missing_mode():
    err = io.StringIO()
    assert sp.main(["--csv", "no-such-file.csv"], post=lambda m: None, err=err, out=io.StringIO()) == 2
    assert "no-such-file.csv" in err.getvalue()
    assert sp.main([], post=lambda m: None, err=io.StringIO(), out=io.StringIO()) != 0


def test_main_reports_a_422_cleanly_and_stops():
    calls = []

    def reject(m):
        calls.append(m)
        raise sp.SendError("the server rejected the message (HTTP 422): bad tag")

    err = io.StringIO()
    code = sp.main(["--walk", "--once"], post=reject, clock=FakeClock(), sleep=lambda s: None, out=io.StringIO(), err=err)
    assert code == 1 and len(calls) == 1                                  # no silent loop
    assert err.getvalue() == "error: the server rejected the message (HTTP 422): bad tag\n"


def test_post_http_turns_422_and_unreachable_into_send_errors(monkeypatch):
    import json

    def raiser(exc):
        def fake(req, timeout=None):
            raise exc
        return fake

    body = io.BytesIO(json.dumps({"detail": [{"msg": "Input should be a valid string"}]}).encode())
    http_err = urllib.error.HTTPError("http://x/api/positions/ingest", 422, "Unprocessable", {}, body)
    monkeypatch.setattr(sp.urllib.request, "urlopen", raiser(http_err))
    with pytest.raises(sp.SendError, match=r"HTTP 422.*valid string"):
        sp.post_http("http://x")({"source": "s"})
    monkeypatch.setattr(sp.urllib.request, "urlopen", raiser(urllib.error.URLError(ConnectionRefusedError("refused"))))
    with pytest.raises(sp.SendError, match="cannot reach http://x/api/positions/ingest"):
        sp.post_http("http://x")({"source": "s"})


def test_real_app_answers_422_for_a_bad_tag_and_the_script_reports_it(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCUSCONNECT_ATTENDEE_DIR", str(tmp_path))
    from backend.app import app
    with TestClient(app) as client:
        def post(message):
            r = client.post("/api/positions/ingest", json=message)
            if r.status_code != 200:
                raise sp.SendError(f"the server rejected the message (HTTP {r.status_code})")

        err = io.StringIO()
        code = sp.main(["--walk", "--once", "--tag", "x" * 40], post=post, clock=FakeClock(), sleep=lambda s: None,
                       out=io.StringIO(), err=err)
        assert code == 1 and "HTTP 422" in err.getvalue()
