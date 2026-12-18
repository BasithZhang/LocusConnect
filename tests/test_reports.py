import json

import pytest

from backend.event_stats import EventStats
from backend.reports import (PRIVATE_KEYS, REPORT_SCHEMA, booth_report, event_report, find_private, person_report,
                             photo_uris, rank_band)
from report_fixtures import JPEG, TAGS, make_store, run_event

EVENT_KEYS = {"schema", "meta", "attendance", "crowd", "booths", "safety", "layout", "environment", "assumptions",
              "analysis", "venue_map"}


@pytest.fixture(scope="module")
def event_run():
    return run_event()


@pytest.fixture
def built(event_run, tmp_path):
    venue, stats, now = event_run
    store = make_store(tmp_path)
    ev = event_report(stats, now, venue=venue, event_id="20261217-100000", mode="simulation",
                      reviews=store.reviews(), photos=store.photos())
    return venue, stats, now, store, ev


def test_event_report_sections(built):
    venue, stats, now, store, ev = built
    assert set(ev) == EVENT_KEYS and ev["schema"] == REPORT_SCHEMA
    assert ev["attendance"]["total_visitors"] == 20
    assert [r["id"] for r in ev["booths"]] == [b.id for b in venue.booths]
    assert set(ev["meta"]) >= {"event_id", "mode", "venue", "started", "ended", "ended_by", "duration_s",
                               "noise_on_share", "density_method", "threshold"}
    assert set(ev["layout"]) == {"cell", "grid", "busiest_aisles", "bottlenecks", "unused_share", "blocking"}
    assert set(ev["environment"]) == {"curve", "above_1000_min", "above_1400_min", "peak_co2", "peak_temp",
                                      "assumptions"}
    edge = next(r for r in ev["booths"] if r["id"] == "edgemind")
    assert edge["visits"] >= 1 and edge["reviews_n"] == 2 and edge["photos_n"] == 2
    assert ev["layout"]["busiest_aisles"] and all(a["near"].startswith("aisle near ") for a in ev["layout"]["busiest_aisles"])
    assert 0 <= ev["layout"]["unused_share"] <= 1


def test_event_and_booth_reports_hold_no_tags_or_paths(built):
    venue, stats, now, store, ev = built
    tags = set(TAGS)
    assert find_private(ev, tags) == []
    text = json.dumps(ev)
    assert not any(t in text for t in TAGS)
    for b in venue.booths:
        br = booth_report(ev, b.id, reviews=store.reviews(), photos=store.photos(),
                          photo_uris=photo_uris(store, [p for p in store.photos() if p["booth_id"] == b.id]))
        assert find_private(br, tags) == []
        assert not any(t in json.dumps(br) for t in TAGS)


def test_find_private_finds_keys_and_tags():
    assert find_private({"a": [{"tag": "x"}]}, set()) == ["$.a[0].tag"]
    assert find_private({"a": ["P01"]}, {"P01"}) == ["$.a[0]"]
    assert "positions" in PRIVATE_KEYS


def test_rank_bands_for_eight_booths():
    rows = [{"id": f"b{i}", "visits": v} for i, v in enumerate([9, 8, 7, 6, 5, 4, 3, 2])]
    assert [rank_band(rows, r["id"]) for r in rows] == ["top third"] * 3 + ["middle"] * 3 + ["bottom third"] * 2
    rows = [{"id": f"b{i}", "visits": v} for i, v in enumerate([9, 8, 7, 7, 5, 4, 3, 2])]
    assert rank_band(rows, "b2") == rank_band(rows, "b3") == "top third"


def test_booth_report_compares_with_average(built):
    venue, stats, now, store, ev = built
    br = booth_report(ev, "edgemind", reviews=store.reviews(), photos=store.photos(), photo_uris=[])
    assert br["compare"]["avg_booth"]["visits"] == pytest.approx(sum(r["visits"] for r in ev["booths"]) / len(ev["booths"]))
    assert br["compare"]["rank_band"] in ("top third", "middle", "bottom third")
    assert br["booth"] == {"id": "edgemind", "name": "EdgeMind AI"}
    assert br["rating"]["n"] == 2 and len(br["reviews"]) == 2 and br["photos_n"] == 2
    assert all(set(r) == {"stars", "text", "t"} for r in br["reviews"])


def test_person_report_contents(built):
    venue, stats, now, store, ev = built
    uris = photo_uris(store, [p for p in store.photos() if p["tag"] == "P01"])
    pr = person_report(stats, "P01", now, venue=venue, event_id="e", mode="simulation", reviews=store.reviews(),
                       photos=store.photos(), photo_uris=uris)
    assert pr["tag"] == "P01"
    secs = [b["seconds"] for b in pr["booths"]]
    assert secs == sorted(secs, reverse=True) and pr["booths"][0]["booth_id"] == "edgemind"
    p = stats.people["P01"]
    assert pr["total_s"] == pytest.approx(p.left_at - p.first_seen, abs=0.1)
    assert len(pr["reviews"]) == 3 and pr["photos_n"] == 2
    assert len(pr["photos"]) == 2 and all(u.startswith("data:image/jpeg;base64,") for u in pr["photos"])


def test_photo_uris_skip_large_and_cap_at_four(tmp_path):
    store = make_store(tmp_path)
    big = store.add_photo("P02", "actual", "edgemind", b"\xff\xd8\xff" + b"\x01" * (600 * 1024), 90)
    for i in range(3):
        store.add_photo("P02", "actual", "edgemind", JPEG, 91 + i)
    photos = store.photos()
    assert len(photos) == 6
    uris = photo_uris(store, photos)
    assert len(uris) == 4
    assert all(len(u) < 10_000 for u in uris) and big["id"]


def test_items_before_event_start_are_ignored(event_run, tmp_path):
    venue, stats, now = event_run
    store = make_store(tmp_path, started=-1000.0)   # every review and photo is from before the event
    ev = event_report(stats, now, venue=venue, event_id="e", mode="simulation", reviews=store.reviews(),
                      photos=store.photos())
    assert all(r["reviews_n"] == 0 and r["photos_n"] == 0 for r in ev["booths"])
    br = booth_report(ev, "edgemind", reviews=store.reviews(), photos=store.photos(), photo_uris=[])
    assert br["reviews"] == [] and br["rating"]["n"] == 0


def test_empty_event_report():
    from backend.demo_venue import load_venue
    venue = load_venue()
    stats = EventStats(venue, 0.0)
    stats.freeze(10.0)
    ev = event_report(stats, 10.0, venue=venue, event_id="e", mode="realtime", reviews=[], photos=[])
    assert ev["attendance"]["total_visitors"] == 0
    assert all(r["visits"] == 0 and r["stoppers"] == 0 and r["conversion"] is None for r in ev["booths"])
    assert ev["layout"]["busiest_aisles"] == [] and ev["safety"]["alerts"] == []
