import json
import random
import re

import pytest

from backend.attendee import DemoHub, IngestMessage
from backend.demo_venue import crowd_zones, load_venue
from backend.density_geom import Room
from backend.roles import coarse_outline, attendee_frame, check_code, exhibitor_frame, new_codes, room_view, security_frame
from density_sets import RF6

T0 = 1_800_000_000.0


def _pos(i):
    return round(1.031 + (i * 0.1171) % 7.0, 4), round(1.073 + (i * 0.0913) % 5.0, 4)


def _walk_numbers(obj, out):
    if isinstance(obj, dict):
        for v in obj.values():
            _walk_numbers(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _walk_numbers(v, out)
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        out.append(obj)
    return out


@pytest.fixture
def snap(tmp_path):
    hub = DemoHub(load_venue(), tmp_path)
    hub.set_mode("realtime")
    positions = [{"tag": f"S{i:03d}", "x": _pos(i)[0], "y": _pos(i)[1]} for i in range(60)]
    positions += [{"tag": f"R{i}", "x": x, "y": y} for i, (x, y) in enumerate(RF6)]
    t = T0
    for k in range(16):
        t = T0 + k * 0.25
        hub.ingest(IngestMessage(source="t", kind="actual", positions=positions), t)
        hub.tick(t)
    hub.store.add_review("S001", "actual", "edgemind", 4, "nice", t)
    hub.store.add_review("S000", "actual", "edgemind", 5, "mine", t)
    hub.store.add_review("S002", "actual", "roboforge", 2, "other booth", t)
    s = hub.snapshot(t)
    assert s["density"]["alerts"], "the RF6 cluster should alert"
    return s


def test_codes_are_six_unambiguous_chars_and_unique():
    ids = [f"b{i}" for i in range(8)]
    codes = new_codes(ids)
    assert len(codes) == 8 and len(set(codes.values())) == 8
    assert all(re.fullmatch("[A-HJ-NP-Z2-9]{6}", c) for c in codes.values())
    assert new_codes(ids, random.Random(1)) == new_codes(ids, random.Random(1))


def test_check_code():
    codes = {"a": "ABCDEF", "b": "GHJKMN"}
    assert check_code(codes, "a", "ABCDEF")
    for booth, code in [("a", "ABCDEG"), ("a", "abcdef"), ("a", None), ("zz", "ABCDEF"), ("b", "ABCDEF"),
                        ("a", "ABCDE"), (None, "ABCDEF")]:
        assert not check_code(codes, booth, code), (booth, code)


def test_attendee_frame_has_no_other_people(snap):
    frame = attendee_frame(snap, "S000", None)
    text = json.dumps(frame)
    assert frame["me"]["tag"] == "S000"
    for i in range(1, 60):
        assert f"S{i:03d}" not in text
    assert all(f"R{i}" not in text for i in range(6))
    numbers = {round(n, 3) for n in _walk_numbers(frame, [])}
    others = {round(v, 3) for i in range(1, 60) for v in _pos(i)} | {round(v, 3) for p in RF6 for v in p}
    me = {round(v, 3) for v in _pos(0)}
    assert not (numbers & (others - me)), sorted(numbers & (others - me))
    assert frame["room"]["hotspots"] and frame["room"]["exit"]["distance_m"] is not None


def test_attendee_frame_without_tag_has_no_me(snap):
    frame = attendee_frame(snap, None, None)
    assert frame["me"] is None and frame["events"] == [] and frame["summary"] == {"ready": False, "url": None}
    assert "S000" not in json.dumps(frame)


def test_attendee_feed_has_no_tags_but_marks_mine(snap):
    frame = attendee_frame(snap, "S000", None)
    assert frame["feed"] and all("tag" not in f for f in frame["feed"])
    assert [f["text"] for f in frame["feed"] if f["mine"]] == ["mine"]


def test_exhibitor_frame_has_no_positions_or_tags(snap, tmp_path):
    items = [{**r, "type": "review"} for r in snap["feed"]]
    frame = exhibitor_frame(snap, "edgemind", items, None)
    bad = {"x", "y", "tag", "tags", "outline", "truth", "heat"}

    def keys(o):
        if isinstance(o, dict):
            for k, v in o.items():
                yield k
                yield from keys(v)
        elif isinstance(o, list):
            for v in o:
                yield from keys(v)
    assert not (set(keys(frame)) & bad)
    text = json.dumps(frame)
    assert not any(f"S{i:03d}" in text for i in range(60))
    assert frame["booth"] == {"id": "edgemind", "name": "EdgeMind AI"}
    assert sorted(r["text"] for r in frame["reviews"]) == ["mine", "nice"] and frame["rating"]["n"] == 2


def test_security_frame_contains_only_aggregate_alert_data(snap):
    frame = security_frame(snap)
    assert frame["role"] == "security" and frame["zones"]
    assert set(frame) == {"role", "mode", "clock", "speed", "layout", "act_after_s", "threshold", "zones", "early",
                          "room", "air", "log"}
    assert all(set(alert) == {"id", "where", "where_kind", "near", "groups", "people", "density", "since", "for_s", "level",
                          "clearing", "rect", "staff", "exit"}
               for alert in frame["zones"])
    v = load_venue()                                        # the zone's own outline, not where the group stands
    assert frame["zones"][0]["rect"] in [list(z.rect) for z in crowd_zones(v)]
    text = json.dumps(frame)
    assert all(tag["tag"] not in text for tag in snap["tags"])


@pytest.mark.parametrize("n,band", [(10, "Quiet"), (25, "Busy"), (60, "Very busy")])
def test_busyness_bands(n, band):
    v = load_venue()
    view = room_view(v, Room.from_venue(v), n, {"alerts": []}, {"air": "OK", "co2_ppm": 420, "temp_c": 24.0})
    assert view["busyness"] == band and view["exit"] == {"x": 8.0, "y": 0.0} and view["air"]["estimated"] is True


def test_attendee_frame_carries_only_its_own_visits(snap):
    mine = [{"booth_id": "edgemind", "start": 10.0, "end": 30.0, "tag": "S000"}, {"booth_id": "roboforge", "start": 40.0, "end": None}]
    frame = attendee_frame(snap, "S000", None, mine)
    assert frame["visits"] == [{"booth_id": "edgemind", "start": 10.0, "end": 30.0},
                               {"booth_id": "roboforge", "start": 40.0, "end": None}]   # no tag field passes through
    assert attendee_frame(snap, None, None, mine)["visits"] == []                      # no tag: nobody's visits


@pytest.mark.parametrize("method", ["combined", "grid", "dbscan", "kde", "voronoi", "knn"])
def test_phone_outlines_do_not_give_positions_away(method):
    """R-1: whatever the method, an outline on a phone has only raster corners, never someone's exact x or y."""
    from backend.density import make_method
    from backend.density_geom import Room
    from backend.demo_venue import crowd_zones, load_venue
    pts = [(4.013 + 0.231 * i, 4.537 + 0.227 * j) for i in range(4) for j in range(4)]
    spots = make_method(method, Room.from_venue(load_venue())).analyze(pts, 3.0).hotspots
    assert spots, "a packed group is a hotspot"
    for h in spots:
        out = coarse_outline(h.outline)
        assert len(out) >= 3 and all(v * 4 == round(v * 4) for p in out for v in p)
