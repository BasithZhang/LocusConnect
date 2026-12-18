import dataclasses
import math

import pytest
from pydantic import ValidationError

from backend.attendee import DemoHub, Fix, IngestMessage, attendee_root
from backend.attendee_store import ModeStore
from backend.demo_venue import ROOT, Alignment, load_venue
from backend.presence import Visit

BOOTH_SPOT = (1.3, 2.8)  # inside EdgeMind AI's presence strip


@pytest.fixture
def hub(tmp_path):
    return DemoHub(load_venue(), tmp_path)


@pytest.fixture
def hub_with_alignment(tmp_path):
    venue = dataclasses.replace(load_venue(), alignment={"kit": Alignment(dx=1.0, dy=2.0)})
    return DemoHub(venue, tmp_path)


def msg(kind, positions, source="src"):
    return IngestMessage(source=source, kind=kind,
                         positions=[{"tag": tag, "x": x, "y": y, "t": t} for tag, x, y, t in positions])


def send(hub, kind, tag, x, y, arrival, t=None, source="src"):
    hub.ingest(msg(kind, [(tag, x, y, t)], source=source), arrival)


def walk(hub, kind, tag, xy, t0, t1, source="src"):
    """Send at 5 Hz from t0 to t1 (inclusive), ticking after each; returns all events."""
    events = []
    n = int(round((t1 - t0) / 0.2))
    for i in range(n + 1):
        t = t0 + i * 0.2
        send(hub, kind, tag, xy[0], xy[1], t, t=t, source=source)
        events += hub.tick(t)
    return events


def test_only_fresh_positions_count(hub):
    send(hub, "simulated", "P1", 2.0, 3.0, 100.0)
    f = hub.fixes(100.9)
    assert set(f) == {"P1"}
    assert isinstance(f["P1"], Fix)
    assert (f["P1"].kind, f["P1"].x, f["P1"].y) == ("simulated", 2.0, 3.0)
    assert f["P1"].age == pytest.approx(0.9)
    assert hub.fixes(101.1) == {}


def test_newest_position_wins_over_late_older_one(hub):
    send(hub, "simulated", "P1", 2.0, 3.0, 100.0, t=100.0)
    send(hub, "simulated", "P1", 9.0, 9.0, 100.1, t=99.8)  # delayed, older
    assert (hub.fixes(100.2)["P1"].x, hub.fixes(100.2)["P1"].y) == (2.0, 3.0)


def test_bad_sender_clock_uses_arrival(hub):
    send(hub, "simulated", "P1", 2.0, 3.0, 100.0, t=100.0 - 7200)
    f = hub.fixes(100.5)
    assert "P1" in f and f["P1"].age == pytest.approx(0.5)
    send(hub, "simulated", "P2", 2.0, 3.0, 100.0, t=100.0 + 7200)
    f = hub.fixes(100.5)
    assert "P2" in f and f["P2"].age == pytest.approx(0.5)
    # a small sender offset (within 5 s) does not change freshness: age counts from arrival
    send(hub, "simulated", "P3", 2.0, 3.0, 100.0, t=99.5)
    assert hub.fixes(100.5)["P3"].age == pytest.approx(0.5)
    assert "P3" not in hub.fixes(101.1)


def test_sender_clock_ahead_does_not_extend_freshness(hub):
    send(hub, "simulated", "P1", 2.0, 3.0, 100.0, t=104.0)  # clock 4 s ahead
    assert hub.fixes(100.5)["P1"].age == pytest.approx(0.5)
    assert "P1" not in hub.fixes(101.1)


def test_sender_clock_behind_still_gets_a_fix(hub):
    send(hub, "simulated", "P1", 2.0, 3.0, 100.0, t=97.0)  # clock 3 s behind
    f = hub.fixes(100.5)
    assert "P1" in f and f["P1"].age == pytest.approx(0.5)
    assert "P1" not in hub.fixes(101.1)


def test_sender_t_orders_positions(hub):
    send(hub, "simulated", "P1", 2.0, 3.0, 100.0, t=99.0)
    send(hub, "simulated", "P1", 4.0, 3.0, 100.1, t=98.5)  # arrived later but older: ignored
    assert hub.fixes(100.2)["P1"].x == 2.0
    send(hub, "simulated", "P1", 5.0, 3.0, 100.2, t=103.0)  # ahead of arrival: stamped at arrival
    assert hub.fixes(100.3)["P1"].x == 5.0
    hub.tick(100.3)  # trail points come from fixes at tick time (Task 5)
    assert hub.trails()["P1"] == [(100.3, 5.0, 3.0)]
    send(hub, "simulated", "P1", 6.0, 3.0, 100.4, t=101.0)  # t between arrival 100.2 and the future 103.0
    assert hub.fixes(100.5)["P1"].x == 6.0  # clamped to arrival, so the later arrival wins


def test_simulation_mode_ignores_actual(hub):
    assert hub.mode == "simulation"
    send(hub, "actual", "T01", 2.0, 3.0, 100.0, source="uwb-kit-1")
    assert hub.fixes(100.1) == {}
    assert hub.snapshot(100.1)["tags"] == []
    st = hub.source_status(100.5)
    assert st == [{"source": "uwb-kit-1", "kind": "actual", "last_age": pytest.approx(0.5), "used": False}]


def test_realtime_sources_toggle(hub):
    hub.set_mode("realtime")
    assert hub.sources == {"actual": True, "simulated": False}
    send(hub, "actual", "T01", 2.0, 3.0, 100.0, source="kit")
    send(hub, "simulated", "P1", 4.0, 3.0, 100.0, source="sim")
    assert set(hub.fixes(100.1)) == {"T01"}
    used = {(s["source"], s["kind"]): s["used"] for s in hub.source_status(100.1)}
    assert used == {("kit", "actual"): True, ("sim", "simulated"): False}

    hub.set_sources(actual=True, simulated=True)
    send(hub, "actual", "T01", 2.0, 3.0, 100.2, source="kit")
    send(hub, "simulated", "P1", 4.0, 3.0, 100.2, source="sim")
    f = hub.fixes(100.3)
    assert {t: fx.kind for t, fx in f.items()} == {"T01": "actual", "P1": "simulated"}
    kinds = {t["tag"]: t["kind"] for t in hub.snapshot(100.3)["tags"]}
    assert kinds == {"T01": "actual", "P1": "simulated"}

    hub.set_sources(actual=False, simulated=True)
    assert set(hub.fixes(100.3)) == {"P1"}  # actual fix hidden once its source is turned off


def test_both_sources_off_is_rejected(hub):
    with pytest.raises(ValueError):
        hub.set_sources(actual=False, simulated=False)
    assert hub.sources == {"actual": True, "simulated": False}


def test_unknown_mode_is_rejected(hub):
    with pytest.raises(ValueError):
        hub.set_mode("replay")
    assert hub.mode == "simulation"


def test_alignment_applied_per_source(hub_with_alignment):
    hub = hub_with_alignment
    send(hub, "simulated", "A", 1.0, 1.0, 100.0, source="kit")
    send(hub, "simulated", "B", 1.0, 1.0, 100.0, source="other")
    f = hub.fixes(100.1)
    assert (f["A"].x, f["A"].y) == pytest.approx((2.0, 3.0))
    assert (f["B"].x, f["B"].y) == pytest.approx((1.0, 1.0))


def test_truth_is_kept_apart_from_presence(hub):
    send(hub, "truth", "P1", 2.0, 3.0, 100.0)
    assert hub.fixes(100.1) == {}
    snap = hub.snapshot(100.1)
    assert snap["truth"] == [{"tag": "P1", "x": 2.0, "y": 3.0}]
    assert snap["tags"] == []


def test_visit_is_stored_with_start_and_end(hub, tmp_path):
    ev = walk(hub, "simulated", "P1", BOOTH_SPOT, 100.0, 105.0)
    assert [(e.kind, e.booth_id) for e in ev] == [("arrive", "edgemind")]
    snap = hub.snapshot(105.0)
    assert [(e["kind"], e["tag"], e["booth_id"]) for e in snap["events"]] == [("arrive", "P1", "edgemind")]
    assert hub.snapshot(105.0)["events"] == []  # events are only sent once
    booth = next(b for b in snap["booths"] if b["id"] == "edgemind")
    assert (booth["people"], booth["visits"]) == (1, 1)
    assert next(t for t in snap["tags"] if t["tag"] == "P1")["booth"] == "edgemind"

    store = ModeStore(tmp_path / "simulation")  # re-read from disk
    [v] = store.visits()
    assert (v.tag, v.kind, v.booth_id, v.end) == ("P1", "simulated", "edgemind", None)

    ev = walk(hub, "simulated", "P1", (4.0, 1.5), 105.2, 109.0)  # walk away
    assert [e.kind for e in ev] == ["leave"]
    [v] = ModeStore(tmp_path / "simulation").visits()
    assert v.end is not None and v.end >= v.start


def test_no_fix_feeds_presence_as_none(hub):
    walk(hub, "simulated", "P1", BOOTH_SPOT, 100.0, 105.0)
    ev = []
    for i in range(30):  # silence: no fix for 6 s -> the visit ends
        ev += hub.tick(105.2 + i * 0.2)
    assert [e.kind for e in ev] == ["leave"]


def test_modes_keep_separate_files(hub, tmp_path):
    walk(hub, "simulated", "P1", BOOTH_SPOT, 100.0, 105.0)
    assert len(hub.store.visits()) == 1
    hub.set_mode("realtime")
    assert hub.store.visits() == []
    assert hub.fixes(105.1) == {}
    hub.set_mode("simulation")
    assert len(hub.store.visits()) == 1
    assert (tmp_path / "simulation" / "visits.jsonl").exists()
    assert not (tmp_path / "realtime" / "visits.jsonl").exists()


def test_reset_clears_only_current_mode(hub, tmp_path):
    # realtime: a test tag visits a booth and posts a review and a photo
    hub.set_mode("realtime")
    walk(hub, "actual", "TEST1", BOOTH_SPOT, 100.0, 105.0, source="test")
    hub.store.add_review("TEST1", "actual", "edgemind", 5, "great", 105.0)
    hub.store.add_photo("TEST1", "actual", "edgemind", b"\xff\xd8jpeg", 105.0)
    # simulation: someone visits too
    hub.set_mode("simulation")
    walk(hub, "simulated", "P1", BOOTH_SPOT, 200.0, 205.0)
    hub.store.add_review("P1", "simulated", "edgemind", 4, "ok", 205.0)

    hub.set_mode("realtime")
    hub.reset()
    assert hub.store.visits() == [] and hub.store.reviews() == [] and hub.store.photos() == []
    assert not (tmp_path / "realtime" / "photos").exists()
    assert not (tmp_path / "realtime" / "visits.jsonl").exists()
    assert hub.fixes(105.1) == {} and hub.trails() == {}
    snap = hub.snapshot(105.1)
    assert snap["tags"] == [] and snap["feed"] == []
    assert all(b["visits"] == 0 and b["people"] == 0 for b in snap["booths"])

    hub.set_mode("simulation")
    assert len(hub.store.visits()) == 1 and len(hub.store.reviews()) == 1
    assert "P1" in hub.fixes(205.1) and "P1" in hub.trails()
    assert (tmp_path / "simulation" / "reviews.jsonl").exists()


def test_switching_mode_clears_nothing(hub):
    walk(hub, "simulated", "P1", BOOTH_SPOT, 100.0, 105.0)
    hub.set_mode("realtime")
    hub.set_mode("simulation")
    assert len(hub.store.visits()) == 1 and "P1" in hub.trails()


def test_auto_reset_on_switch(hub):
    hub.set_mode("realtime")
    walk(hub, "actual", "T01", BOOTH_SPOT, 100.0, 105.0)
    hub.set_mode("simulation")
    walk(hub, "simulated", "P1", BOOTH_SPOT, 100.0, 105.0)
    hub.auto_reset = True
    hub.set_mode("realtime")
    assert hub.store.visits() == [] and hub.fixes(105.1) == {} and hub.trails() == {}
    hub.auto_reset = False
    hub.set_mode("simulation")
    assert len(hub.store.visits()) == 1  # auto-reset was off for this switch


def test_trails_keep_used_positions_only(hub):
    send(hub, "simulated", "P1", 2.0, 3.0, 100.0)
    send(hub, "actual", "T01", 2.0, 3.0, 100.0)  # not used in simulation
    send(hub, "truth", "P1", 2.5, 3.5, 100.0)    # truth never trails
    hub.tick(100.0)
    assert hub.trails() == {"P1": [(100.0, 2.0, 3.0)]}


def test_snapshot_has_every_key(hub):
    snap = hub.snapshot(100.0)
    assert set(snap) >= {"mode", "sources", "auto_reset", "follow", "tags", "truth", "booths",
                         "events", "feed", "sources_status", "sim"}
    assert snap["mode"] == "simulation" and snap["auto_reset"] is False and snap["follow"] is None
    assert snap["sim"] == {"status": "stopped", "reason": "", "people": 0}
    assert {b["id"] for b in snap["booths"]} == {b.id for b in load_venue().booths}
    assert all(b["stars_avg"] is None and b["stars_n"] == 0 for b in snap["booths"])


def test_feed_and_stars_exclude_hidden(hub):
    r1 = hub.store.add_review("P1", "simulated", "edgemind", 5, "a", 1.0)
    hub.store.add_review("P2", "simulated", "edgemind", 3, "b", 2.0)
    p = hub.store.add_photo("P1", "simulated", "edgemind", b"\xff\xd8x", 3.0)
    snap = hub.snapshot(10.0)
    assert [i["id"] for i in snap["feed"]][0] == p["id"]  # newest first
    b = next(b for b in snap["booths"] if b["id"] == "edgemind")
    assert (b["stars_avg"], b["stars_n"]) == (4.0, 2)
    hub.store.hide(r1["id"])
    snap = hub.snapshot(10.0)
    assert r1["id"] not in [i["id"] for i in snap["feed"]] and len(snap["feed"]) == 2
    b = next(b for b in snap["booths"] if b["id"] == "edgemind")
    assert (b["stars_avg"], b["stars_n"]) == (3.0, 1)


def test_feed_is_capped_at_30(hub):
    for i in range(35):
        hub.store.add_review("P1", "simulated", "edgemind", 4, str(i), float(i))
    feed = hub.snapshot(100.0)["feed"]
    assert len(feed) == 30 and feed[0]["text"] == "34"


def test_store_survives_restart_and_photo_files(tmp_path):
    s = ModeStore(tmp_path / "realtime")
    s.add_visit(Visit("T1", "actual", "edgemind", 1.0))
    s.add_visit(Visit("T1", "actual", "edgemind", 1.0, 9.0))  # the same visit, ended
    p = s.add_photo("T1", "actual", "edgemind", b"\xff\xd8data", 2.0)
    r = s.add_review("T1", "actual", "edgemind", 4, "nice", 3.0)
    s.hide(r["id"])
    s2 = ModeStore(tmp_path / "realtime")
    assert [(v.start, v.end) for v in s2.visits()] == [(1.0, 9.0)]
    assert s2.reviews() == [] and len(s2.reviews(include_hidden=True)) == 1
    assert s2.photo_path(p["id"]).read_bytes() == b"\xff\xd8data"
    assert s2.photo_path("../../etc/passwd") is None
    assert s2.photo_path("0" * 32) is None
    # a torn last line (crash mid-write) is skipped
    with open(tmp_path / "realtime" / "reviews.jsonl", "a", encoding="utf-8") as f:
        f.write('{"id": "broken')
    assert len(ModeStore(tmp_path / "realtime").reviews(include_hidden=True)) == 1


def test_invalid_message_rejected():
    ok = {"tag": "T1", "x": 1.0, "y": 1.0}
    bad = [
        {"source": "s", "kind": "actual", "positions": [{**ok, "x": math.nan}]},
        {"source": "s", "kind": "actual", "positions": [{**ok, "y": math.inf}]},
        {"source": "s", "kind": "actual", "positions": [{**ok, "x": "1.0"}]},
        {"source": "s", "kind": "actual", "positions": [{**ok, "x": 501.0}]},
        {"source": "s", "kind": "actual", "positions": [ok] * 501},
        {"source": "s", "kind": "ghost", "positions": [ok]},
        {"source": "", "kind": "actual", "positions": [ok]},
        {"source": "s", "kind": "actual", "positions": [{**ok, "tag": ""}]},
        {"source": "s", "kind": "actual", "positions": [{**ok, "tag": "x" * 33}]},
        {"source": "s", "kind": "actual", "positions": [{**ok, "quality": 1.5}]},
        {"source": "s", "kind": "actual", "positions": [{**ok, "t": math.nan}]},
        {"source": "s", "kind": "actual", "positions": [ok], "extra": 1},
        {"source": "s", "kind": "actual", "positions": [{**ok, "z": 1.0}]},
    ]
    for b in bad:
        with pytest.raises(ValidationError):
            IngestMessage.model_validate(b)
    m = IngestMessage.model_validate({"source": "s", "kind": "actual", "positions": [ok] * 500})
    assert len(m.positions) == 500
    IngestMessage.model_validate({"source": "s", "kind": "actual", "positions": [{**ok, "x": 1}]})  # int ok


def test_attendee_root_env(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCUSCONNECT_ATTENDEE_DIR", str(tmp_path))
    assert attendee_root() == tmp_path
    monkeypatch.delenv("LOCUSCONNECT_ATTENDEE_DIR")
    assert attendee_root() == ROOT / "data" / "attendee"


def test_place_while_dragging_overrides_input_then_release_queues_command(hub):
    send(hub, "simulated", "P1", 2.0, 3.0, 100.0)
    hub.place("P1", 5.0, 5.0, dragging=True, now=100.1)
    send(hub, "simulated", "P1", 2.0, 3.0, 100.2)  # the simulator still sends the old spot
    f = hub.fixes(100.3)["P1"]
    assert (f.kind, f.x, f.y) == ("simulated", 5.0, 5.0)
    assert f.age == pytest.approx(0.2)
    assert hub.commands == []
    hub.place("P1", 6.0, 4.0, dragging=False, now=100.4)
    assert hub.commands == [{"cmd": "place", "tag": "P1", "x": 6.0, "y": 4.0}]
    assert (hub.fixes(100.5)["P1"].x, hub.fixes(100.5)["P1"].y) == (6.0, 4.0)
    send(hub, "simulated", "P1", 6.1, 4.1, 100.6)  # after release the input wins again
    assert hub.fixes(100.7)["P1"].x == 6.1


def test_place_unknown_tag_is_actual_and_stale_drag_expires(hub):
    hub.set_mode("realtime")
    hub.place("T9", 2.0, 2.0, dragging=True, now=100.0)
    assert hub.fixes(100.1)["T9"].kind == "actual"
    send(hub, "actual", "T9", 3.0, 3.0, 102.0)  # the drag was abandoned (no place for > 1 s): input wins
    assert hub.fixes(102.1)["T9"].x == 3.0
    with pytest.raises(ValueError):
        hub.place("T9", math.nan, 1.0, dragging=True, now=103.0)


def test_people_and_reset_queue_commands(hub):
    assert hub.people == 25
    hub.set_people(40)
    assert hub.people == 40
    for bad in (0, hub.max_people + 1, 2.5, True):   # above Max people (was 61, the old limit)
        with pytest.raises(ValueError):
            hub.set_people(bad)
    hub.reset()
    assert hub.commands == [{"cmd": "people", "n": 40}, {"cmd": "reset"}]


def test_noise_switch_and_reset(hub):
    assert hub.noise is True and hub.snapshot(100.0)["noise"] is True
    hub.set_noise(False)
    assert hub.noise is False and hub.snapshot(100.0)["noise"] is False
    for bad in (1, "off", None):
        with pytest.raises(ValueError):
            hub.set_noise(bad)
    hub.reset()
    assert hub.noise is True
    assert hub.commands == [{"cmd": "noise", "on": False}, {"cmd": "noise", "on": True}, {"cmd": "reset"}]


def test_store_skips_records_missing_keys(tmp_path):
    """E4: a valid-JSON line without the keys the snapshot reads is skipped, like a torn line."""
    d = tmp_path / "realtime"
    s = ModeStore(d)
    good = s.add_review("T1", "actual", "edgemind", 4, "nice", 100.0)
    (d / "reviews.jsonl").open("a", encoding="utf-8").write('{"id": "x1", "tag": "T1"}\n{"id": "x2"}\n')
    (d / "photos.jsonl").open("a", encoding="utf-8").write('{"id": "p1"}\n')
    s2 = ModeStore(d)
    assert [r["id"] for r in s2.reviews()] == [good["id"]]
    assert s2.photos() == []


def test_sources_are_pruned_and_capped(hub):
    """E5: the source list forgets sources silent for 30 s and remembers at most 32."""
    hub.ingest(msg("actual", [("T1", 1.0, 1.0, None)], source="old"), 1000.0)
    hub.ingest(msg("actual", [("T1", 1.0, 1.0, None)], source="new"), 1100.0)
    assert list(hub._seen) == [("new", "actual")]
    for i in range(100):
        hub.ingest(msg("actual", [("T1", 1.0, 1.0, None)], source=f"s{i}"), 1100.0 + i * 0.1)
    assert len(hub._seen) == 32
    assert ("s99", "actual") in hub._seen and ("s0", "actual") not in hub._seen
    assert len(hub.source_status(1110.0)) == 32


def test_ingest_left_is_queued_for_used_kind_only(hub):
    hub.ingest(IngestMessage(source="live-sim", kind="simulated", positions=[], left=["S001"]), 5.0)
    assert hub._states["simulation"].left_reports == [("S001", 5.0)]
    hub.set_mode("realtime")
    hub.set_sources(True, False)
    hub.ingest(IngestMessage(source="live-sim", kind="simulated", positions=[], left=["S002"]), 6.0)
    assert hub._states["realtime"].left_reports == []
    with pytest.raises(ValidationError):
        IngestMessage(source="s", kind="simulated", positions=[], left=["x" * 33])


def test_store_keeps_visit_counts_and_kinds_without_copying_every_visit(tmp_path):
    # the full frame counts visits per booth twice a second; a long-used demo holds tens of thousands of visits,
    # so the store keeps the counts (and each tag's visit kind per booth) as visits are added and on load
    s = ModeStore(tmp_path / "simulation")
    s.add_visit(Visit("T1", "simulated", "b1", 10.0, None))
    s.add_visit(Visit("T1", "simulated", "b1", 10.0, 20.0))      # the same visit ending: still one visit
    s.add_visit(Visit("T2", "actual", "b1", 12.0, None))
    s.add_visit(Visit("T1", "actual", "b2", 30.0, None))
    assert s.visit_counts() == {"b1": 2, "b2": 1}
    assert s.visit_kind("T1", "b1") == "simulated" and s.visit_kind("T1", "b2") == "actual"
    assert s.visit_kind("T9", "b1") is None
    s.visit_counts()["b1"] = 99                                   # a copy: callers cannot change the store
    again = ModeStore(tmp_path / "simulation")                    # rebuilt from the file
    assert again.visit_counts() == {"b1": 2, "b2": 1} and again.visit_kind("T2", "b1") == "actual"


def test_full_snapshot_stays_fast_with_many_stored_visits(tmp_path):
    import time
    hub = DemoHub(load_venue(), tmp_path)
    booth = hub.venue.booths[0].id
    import json
    hub.store.dir.mkdir(parents=True, exist_ok=True)
    (hub.store.dir / "visits.jsonl").write_text("".join(
        json.dumps({"tag": f"T{i % 300}", "kind": "simulated", "booth_id": booth, "start": float(i),
                    "end": float(i) + 1}) + "\n" for i in range(50_000)), encoding="utf-8")
    hub.store._load()                                             # as at startup
    hub.snapshot(1.0)
    t = time.perf_counter()
    for k in range(5):
        snap = hub.snapshot(2.0 + k)
    assert (time.perf_counter() - t) / 5 < 0.02
    assert next(b for b in snap["booths"] if b["id"] == booth)["visits"] == 50_000


def test_store_lists_one_tags_visits_oldest_first(tmp_path):
    s = ModeStore(tmp_path / "simulation")
    s.add_visit(Visit("T1", "simulated", "b2", 50.0, None))
    s.add_visit(Visit("T2", "simulated", "b1", 20.0, 25.0))
    s.add_visit(Visit("T1", "simulated", "b1", 10.0, 30.0))
    s.add_visit(Visit("T1", "simulated", "b2", 50.0, 70.0))        # the same visit ending
    assert s.visits_of("T1") == [{"booth_id": "b1", "start": 10.0, "end": 30.0},
                                 {"booth_id": "b2", "start": 50.0, "end": 70.0}]
    assert s.visits_of("T1", since=40.0) == [{"booth_id": "b2", "start": 50.0, "end": 70.0}]
    assert s.visits_of("nobody") == []
    assert ModeStore(tmp_path / "simulation").visits_of("T1")[1]["end"] == 70.0      # rebuilt from the file
