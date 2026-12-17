"""Stop & analyse (backend/analysis.py): bottlenecks, dwell heatmap, blocking booths, stuck spots, crowded time,
per-intention outcomes and plain-words layout suggestions; the same analysis in the event report; the routes."""
import json
import math
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.analysis import SECTIONS, analyse
from backend.app import create_app
from backend.demo_venue import load_venue
from backend.event_stats import EventStats
from backend.layout_planner import check, plan_of
from backend.presence import PresenceEvent
from backend.reports import event_report, find_private
from backend.report_html import render

STEP = 0.25
JAM = [(2.15, 2.9), (2.35, 3.0), (2.2, 3.15), (2.4, 2.8)]   # in the 0.9 m aisle between EdgeMind AI and Startup Alley


def F(x, y):
    return SimpleNamespace(kind="simulated", x=x, y=y)


def walker(i, t):
    """Walkers loop along the open middle of the room (y = 1.4), about 1 m/s."""
    x = 0.5 + ((t * 1.0 + 2.0 * i) % 8.0)
    return (x, 1.45)


def jam_run(seconds=120.0, jam=True):
    venue = load_venue()
    s = EventStats(venue, 0.0)
    t = 0.0
    for k in range(int(seconds / STEP)):
        t = k * STEP
        fixes = {f"W{i}": F(*walker(i, t)) for i in range(4)}
        if jam:
            for j, (x, y) in enumerate(JAM):         # shuffle a few centimetres: barely moving
                fixes[f"J{j}"] = F(x + 0.03 * math.sin(t + j), y + 0.03 * math.cos(t * 0.7 + j))
        s.observe(t, fixes, [], lambda tag: None, True)
    s.freeze(t + STEP)
    return s


@pytest.fixture(scope="module")
def jammed():
    return jam_run()


def test_every_section_is_there(jammed):
    a = analyse(jammed)
    assert set(SECTIONS) <= set(a)
    assert SECTIONS == ("bottlenecks", "doors", "dwell", "blocking", "stuck", "crowded", "intentions", "planner",
                        "suggestions")


def test_bottleneck_found_at_a_synthetic_jam(jammed):
    a = analyse(jammed)
    assert a["bottlenecks"], a
    top = a["bottlenecks"][0]
    x, y = top["at"]
    assert 1.8 <= x <= 2.8 and 2.5 <= y <= 3.5, top
    assert top["speed_mps"] < 0.2 and top["density"] >= 1.0 and top["busy_share"] > 0.9
    assert set(top["sides"]) == {"EdgeMind AI", "Startup Alley"}
    assert top["width_m"] == pytest.approx(0.9, abs=0.11)


def test_no_bottleneck_when_everyone_keeps_moving():
    a = analyse(jam_run(jam=False))
    assert a["bottlenecks"] == []


def test_suggestion_names_the_aisle_in_plain_words(jammed):
    text = " ".join(analyse(jammed)["suggestions"])
    assert "aisle between EdgeMind AI and Startup Alley" in text
    assert "under 1 m" in text and "% of the time" in text


def test_stuck_spots_and_dwell_heatmap(jammed):
    a = analyse(jammed)
    st = a["stuck"]
    assert st["stuck"] >= 4                       # the four jammed people stood still 20 s or more
    spot = st["spots"][0]
    assert 1.5 <= spot["at"][0] <= 3.0 and 2.0 <= spot["at"][1] <= 3.5
    d = a["dwell"]
    assert d["cell"] == 0.5 and len(d["grid"]) == jammed.rows
    flat = [(v, iy, ix) for iy, row in enumerate(d["grid"]) for ix, v in enumerate(row)]
    v, iy, ix = max(flat)
    assert v > 0 and 1.5 <= (ix + 0.5) * 0.5 <= 3.0     # people stood longest at the jam, not on the walkway


def test_crowded_time(jammed):
    c = analyse(jammed)["crowded"]
    assert c["peak"] == 8 and c["periods"] and c["crowded_s"] > 60


def test_blocking_pairs():
    venue = load_venue()
    s = EventStats(venue, 0.0)
    s.block_s[("immersa", "chipcraft")] = 90.0
    s.ended = 600.0
    b = analyse(s)["blocking"]
    assert b == [{"a": "immersa", "b": "chipcraft", "a_name": "Immersa XR", "b_name": "ChipCraft Labs",
                  "seconds": 90.0, "share": 0.15}]
    assert any("Immersa XR and ChipCraft Labs" in x for x in analyse(s)["suggestions"])


def test_layout_planner_checks_the_running_layout():
    venue = load_venue()
    res = check(plan_of(venue))
    assert res["ok"]
    s = EventStats(venue, 0.0)
    s.ended = 10.0
    assert analyse(s)["planner"]["warnings"] == res["warnings"]


# ------------------------------------------------------------------ intentions

def intention_run():
    """Synthetic run on simulated time with each intention: who stood where, and for how long."""
    venue = load_venue()
    s = EventStats(venue, 0.0)
    plan = {   # tag: (intent, [(booth, start, end)])
        "P1": ("pitch", [("startup", 10, 200)]),           # through the whole talk at 0-240
        "P2": ("pitch", [("startup", 220, 260)]),          # only the end of it
        "T1": ("talker", [("edgemind", 5, 100), ("nestsense", 120, 215)]),
        "T2": ("talker", [("roboforge", 5, 15)]),          # a short stop only: did not get to talk
        "B1": ("browser", [("edgemind", 5, 20), ("roboforge", 30, 45), ("immersa", 60, 75), ("chipcraft", 90, 100)]),
        "B2": ("browser", [("nestsense", 5, 20), ("greencompute", 30, 45)]),
        "G1": ("goal", [("chipcraft", 5, 60)]),
        "S1": ("social", []),
    }
    spot = {b.id: ((b.area.x0 + b.area.x1) / 2, (b.area.y0 + b.area.y1) / 2) for b in venue.booths}
    spot["startup"] = (3.0, 2.5)                             # in the strip, beside the table
    events = []
    for tag, (_, visits) in plan.items():
        for booth, a, b in visits:
            events.append((a, PresenceEvent("arrive", tag, booth, float(a))))
            events.append((b, PresenceEvent("leave", tag, booth, float(b))))
    t = 0.0
    for k in range(int(300 / STEP)):
        t = k * STEP
        fixes = {}
        for tag, (_, visits) in plan.items():
            where = (4.5, 1.6)
            for booth, a, b in visits:
                if a <= t < b:
                    where = spot[booth]
            fixes[tag] = F(*where)
        evs = [e for when, e in events if t - STEP < when <= t]
        s.observe(t, fixes, evs, lambda tag: None, True)
    for tag, (intent, _) in plan.items():
        s.intents[tag] = intent
    s.freeze(t)
    return s


def test_per_intention_outcomes():
    a = analyse(intention_run(), talks=[(0.0, 240.0), (300.0, 540.0)])
    rows = {r["intent"]: r for r in a["intentions"]}
    assert set(rows) == {"pitch", "talker", "browser", "goal", "social"}
    assert rows["pitch"]["people"] == 2 and rows["pitch"]["outcome"]["share"] == pytest.approx(0.5)
    assert "heard a talk" in rows["pitch"]["outcome"]["label"]
    assert rows["talker"]["outcome"]["share"] == pytest.approx(0.5)         # T1 talked, T2 did not
    assert rows["browser"]["booths_per_visit"] == pytest.approx(3.0)       # 4 and 2 booths
    assert rows["goal"]["outcome"]["share"] == pytest.approx(1.0)
    assert rows["social"]["people"] == 1
    for r in a["intentions"]:
        assert r["label"] and r["outcome"]["text"]


def test_intentions_without_a_simulated_crowd_say_so(jammed):
    a = analyse(jammed)
    assert a["intentions"] == []


def test_analysis_holds_no_tags():
    s = intention_run()
    a = analyse(s, talks=[(0.0, 240.0)])
    assert find_private(a, set(s.people)) == []


# ------------------------------------------------------------------ the report

def test_event_report_holds_the_analysis_in_json_and_html(jammed):
    venue = load_venue()
    rep = event_report(jammed, jammed.ended, venue=venue, event_id="20260101-120000", mode="simulation",
                       reviews=[], photos=[])
    assert set(SECTIONS) <= set(rep["analysis"])
    html = render(rep, "event", tools=False, venue=venue)
    assert "Analysis" in html and "aisle between EdgeMind AI and Startup Alley" in html
    assert "Dwell heatmap" in html and "Bottlenecks" in html and "What each kind of visitor got" in html


# ------------------------------------------------------------------ the routes

LOCAL = ("127.0.0.1", 50000)


@pytest.fixture
def app(tmp_path):
    return create_app(evaluation_dir=tmp_path / "evaluation", attendee_dir=tmp_path / "attendee")


@pytest.fixture
def clock(app):
    now = [1_800_000_000.0]
    app.state.demo_stream.clock = lambda: now[0]
    return now


def crowd(client, app, clock, seconds=12):
    for _ in range(int(seconds / STEP)):
        r = client.post("/api/positions/ingest", json={"source": "live-sim", "kind": "truth", "positions": [
            {"tag": f"S{i}", "x": x, "y": y, "intent": "browser"} for i, (x, y) in enumerate(JAM)]})
        assert r.status_code == 200
        r = client.post("/api/positions/ingest", json={"source": "live-sim", "kind": "simulated", "positions": [
            {"tag": f"S{i}", "x": x, "y": y} for i, (x, y) in enumerate(JAM)]})
        assert r.status_code == 200
        client.portal.call(app.state.demo_stream.frame)
        clock[0] += STEP


def test_stop_and_analyse_ends_the_run_and_returns_every_section(app, clock):
    with TestClient(app, client=LOCAL) as c:
        assert c.post("/api/demo/control", json={"action": "speed", "speed": 5}).status_code == 200
        crowd(c, app, clock)
        r = c.post("/api/demo/stop-analyse")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["event"]["ended"] is not None and body["event"]["ended_by"] == "stop"
        assert set(SECTIONS) <= set(body["analysis"])
        assert body["report"].endswith(".html") and body["speed"]["requested"] == 1     # back to x1
        rep = c.get(body["report"].replace(".html", ".json")).json()
        assert rep["analysis"] == body["analysis"]
        again = c.get("/api/demo/analysis")
        assert again.status_code == 200 and again.json()["analysis"] == body["analysis"]
        # pressing it again shows the same analysis rather than failing
        assert c.post("/api/demo/stop-analyse").json()["analysis"] == body["analysis"]


def test_stop_and_analyse_is_for_the_simulation(app, clock):
    with TestClient(app, client=LOCAL) as c:
        c.post("/api/demo/control", json={"action": "mode", "mode": "realtime"})
        r = c.post("/api/demo/stop-analyse")
        assert r.status_code == 409 and "Simulation" in r.json()["detail"]
        r = c.post("/api/demo/control", json={"action": "speed", "speed": 5})
        assert r.status_code == 422


def test_stop_and_analyse_with_nobody_is_refused(app, clock):
    with TestClient(app, client=LOCAL) as c:
        c.portal.call(app.state.demo_stream.frame)
        r = c.post("/api/demo/stop-analyse")
        assert r.status_code == 409


def test_analysis_and_speed_are_organizer_only(app, clock):
    token = app.state.attendee.organizer_token
    with TestClient(app) as remote:        # host "testclient": not loopback
        assert remote.post("/api/demo/stop-analyse").status_code == 403
        assert remote.get("/api/demo/analysis").status_code == 403
        assert remote.post("/api/demo/control", json={"action": "speed", "speed": 2}).status_code == 403
        assert remote.post(f"/api/demo/control?token={token}", json={"action": "speed", "speed": 2}).status_code == 200
        assert remote.get(f"/api/demo/analysis?token={token}").status_code == 404     # nothing analysed yet
        crowd(remote, app, clock)
        r = remote.post(f"/api/demo/stop-analyse?token={token}")
        assert r.status_code == 200
        assert remote.get(f"/api/demo/analysis?token={token}").status_code == 200
        assert remote.get(f"/api/demo/analysis?token=wrong").status_code == 403


def test_bad_speed_is_refused(app, clock):
    with TestClient(app, client=LOCAL) as c:
        for bad in (3, 0, "5", 2.5, True):
            assert c.post("/api/demo/control", json={"action": "speed", "speed": bad}).status_code == 422
