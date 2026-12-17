"""UWB alignment (backend/alignment.py): presets, 90-degree rotations and flips, auto-fit, and the room.json round trip."""
import json
import math
import random
import shutil

import pytest

from backend import alignment as al
from backend.demo_venue import VENUES_DIR, Alignment, load_venue
from backend.layout_planner import LayoutStore

VENUE = load_venue()


def test_identity_by_default():
    assert Alignment().apply(1.5, -2.0) == (1.5, -2.0)
    assert al.from_dict({}) == Alignment()
    assert VENUE.alignment == {}


def test_presets_put_the_kit_origin_on_the_centre_or_an_anchor():
    p = {x["id"]: x for x in al.presets(VENUE)}
    assert list(p) == ["centre", "anchor1", "anchor2", "anchor3", "anchor4"]
    assert al.preset_alignment(VENUE, "centre").apply(0, 0) == pytest.approx((4.5, 3.5))
    for i, a in enumerate(VENUE.anchors, start=1):
        assert al.preset_alignment(VENUE, f"anchor{i}").apply(0, 0) == pytest.approx(a[:2])


def test_rotations_and_flips():
    a = Alignment(rotation_deg=90)
    assert a.apply(1, 0) == pytest.approx((0, 1))
    assert Alignment(flip_x=True).apply(1, 2) == pytest.approx((-1, 2))
    assert Alignment(flip_y=True).apply(1, 2) == pytest.approx((1, -2))
    assert Alignment(scale=2, dx=1).apply(1, 1) == pytest.approx((3, 2))


def test_dict_round_trip_and_validation():
    a = Alignment(dx=1.25, dy=-0.5, rotation_deg=-90, flip_x=True, flip_y=False, scale=1.02)
    d = al.to_dict(a, preset="anchor2")
    assert d["preset"] == "anchor2"
    assert al.from_dict(json.loads(json.dumps(d))) == a
    for bad in ({"dx": "x"}, {"dx": math.inf}, {"scale": 0}, {"scale": 5}, {"rotation_deg": 999}, {"flip_x": 1},
                {"dx": 500}, {"nope": 1}):
        with pytest.raises(ValueError):
            al.from_dict(bad)


def _cloud(n=400, seed=1, box=(1.0, 8.0, 1.0, 6.0)):
    """Points of someone walking about the room (room frame): never in a table or the desk."""
    rng = random.Random(seed)
    out = []
    while len(out) < n:
        x, y = rng.uniform(box[0], box[1]), rng.uniform(box[2], box[3])
        if not any(r.contains(x, y) for r in VENUE.obstacles):
            out.append((x, y))
    return out


@pytest.mark.parametrize("truth", [
    Alignment(dx=4.5, dy=3.5),                                    # origin at the centre
    Alignment(dx=8.8, dy=6.8, rotation_deg=180),                  # origin at anchor 3, axes pointing back in
    Alignment(dx=0.2, dy=6.8, flip_y=True),                       # origin at anchor 4, y up (a usual kit frame)
    Alignment(dx=4.9, dy=3.2, rotation_deg=90),                   # centre, turned, a little off
])
def test_auto_fit_recovers_a_transform(truth):
    room_pts = _cloud()
    kit = [al.inverse(truth, x, y) for x, y in room_pts]
    res = al.auto_fit(kit, VENUE)
    best = res["best"]
    fit = al.from_dict(best["alignment"])
    assert best["inside"] >= 0.99
    assert fit.scale == 1.0
    moved = [fit.apply(x, y) for x, y in kit]
    assert max(math.dist(a, b) for a, b in zip(moved, room_pts)) < 0.8 or res["ambiguous"]


def test_auto_fit_prefers_scale_one_and_reports_ties():
    kit = [(x - 4.5, y - 3.5) for x, y in _cloud(200)]
    res = al.auto_fit(kit, VENUE)
    assert al.from_dict(res["best"]["alignment"]).scale == 1.0
    assert len(res["candidates"]) >= 2 and "ambiguous" in res


def test_auto_fit_tries_a_scale_only_when_nothing_fits():
    truth = Alignment(dx=4.5, dy=3.5, scale=0.87)    # the kit's metres read long: at scale 1 it overflows the room
    pts = _cloud(300, seed=4, box=(0.3, 8.7, 0.3, 6.7))
    kit = [al.inverse(truth, x, y) for x, y in pts]
    res = al.auto_fit(kit, VENUE)
    assert res["best"]["inside"] >= 0.95 and res["best"]["scale"] < 1.0


def test_auto_fit_needs_points():
    with pytest.raises(ValueError):
        al.auto_fit([], VENUE)


@pytest.fixture
def store(tmp_path):
    shutil.copytree(VENUES_DIR / "classroom_9x7", tmp_path / "builtin" / "classroom_9x7")
    return LayoutStore(root=tmp_path / "builtin", builtin=tmp_path / "builtin")


def test_save_alignment_into_room_json_round_trip(store):
    a = Alignment(dx=4.0, dy=3.0, rotation_deg=90, flip_y=True)
    store.save_alignment("classroom_9x7", al.to_dict(a, preset="centre"))
    room = json.loads((store.folder("classroom_9x7") / "room.json").read_text(encoding="utf-8"))
    assert room["alignment"]["uwb"]["preset"] == "centre"
    assert room["door"] == [7.5, 8.5] and room["anchors"]   # nothing else changed
    v = load_venue(folder=store.folder("classroom_9x7"))
    assert v.alignment["uwb"] == a
    store.save_alignment("classroom_9x7", None)                 # back to identity
    assert load_venue(folder=store.folder("classroom_9x7")).alignment == {}


def test_aligned_sources():
    assert al.applies_to("leaps") and al.applies_to("leaps-replay") and al.applies_to("uwb-kit")
    assert not al.applies_to("test") and not al.applies_to("live-sim") and not al.applies_to("script")
