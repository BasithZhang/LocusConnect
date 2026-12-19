"""The NYCU Daxue Rd expo (venues/nycu_grid, scripts/make_nycu_grid.py): 79 booths in lettered blocks, 5 entrances and
5 exits, the festival's ground minus the booths; it loads, plans, simulates and switches like the festival."""
import json
import os
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.demo_venue import door_name, in_walkable, load_venue, place_name
from backend.layout_planner import LayoutStore

ROOT = Path(__file__).resolve().parent.parent
GRID = "nycu_grid"
VENUE_SIM = Path(os.environ.get("LOCUSCONNECT_VENUE_SIM") or ROOT.parent / "Simulation" / "venue-sim")


def _booths(v):
    return [b for b in v.booths if b.id != "main_stage"]


def test_grid_has_79_booths_in_lettered_blocks():
    v = load_venue(GRID)
    booths = _booths(v)
    assert len(booths) == 79 and v.pitch_booth == "main_stage"
    assert {b.id for b in booths} == {f"booth_{n:02d}" for n in range(1, 80)}      # venue-sim's numbers
    blocks = {}
    for b in booths:
        letter, rest = b.name[0], b.name[1:]
        assert rest.startswith(b.id.split("_")[1].lstrip("0") + " · "), b.name    # "C41 · Robotics Lab"
        blocks.setdefault(letter, []).append(b)
    assert sorted(blocks) == list("ABCDEFGHI")
    assert [len(blocks[k]) for k in "ABCDEFGHI"] == [4, 6, 8, 12, 12, 15, 7, 7, 8]
    assert len({b.name for b in booths}) == 79
    for k, bs in blocks.items():                                   # a block is one theme
        assert len({b.category for b in bs}) == 1 and f"block-{k.lower()}" in bs[0].tags
    zones = [n for n, _ in v.areas if n.startswith("Block ")]
    assert [z.split(" ")[1] for z in zones] == list("ABCDEFGHI")
    assert [n for n, _ in v.zones] == zones and load_venue().zones == ()    # labelled on the organizer's map


def test_doors_are_the_five_entrances_and_five_exits_on_the_outline():
    v = load_venue(GRID)
    assert [d.role for d in v.doors] == ["entrance"] * 5 + ["exit"] * 5
    assert [door_name(v, i) for i in range(10)] == [f"Entrance {i}" for i in range(1, 6)] + \
        [f"Exit {i}" for i in range(1, 6)]
    assert sum(d.at is not None for d in v.doors) == 3                 # three gates on inner edges of the outline
    for d in v.doors:
        assert in_walkable(v, *d.point((d.a + d.b) / 2, 0.5)), d


def test_walkable_area_is_the_ground_minus_the_booths():
    v, fest = load_venue(GRID), load_venue("nycu_festival")
    assert v.walkable == fest.walkable and (v.width, v.depth) == (fest.width, fest.depth)   # one ground
    for b in v.booths:
        assert b.table in v.obstacles                                  # solid for the crowd, density and analysis
        cx, cy = (b.area.x0 + b.area.x1) / 2, (b.area.y0 + b.area.y1) / 2
        assert in_walkable(v, cx, cy) and not any(o.x0 < cx < o.x1 and o.y0 < cy < o.y1 for o in v.obstacles
                                                  if o is not b.table), b.id
    tables = [b.table for b in _booths(v)]
    stage = next(b.table for b in v.booths if b.id == "main_stage")
    for i, a in enumerate(tables):                                     # lined up: touching, never overlapping
        for c in tables[i + 1:]:
            assert min(a.x1, c.x1) - max(a.x0, c.x0) <= 1e-6 or min(a.y1, c.y1) - max(a.y0, c.y0) <= 1e-6
    ground = v.width * v.depth - sum((r.x1 - r.x0) * (r.y1 - r.y0) for r in v.outside)
    free = ground - sum((t.x1 - t.x0) * (t.y1 - t.y0) for t in tables) - \
        (stage.x1 - stage.x0) * (stage.y1 - stage.y0)
    assert free == pytest.approx(10864 - 79 * 6.1 * 6.1 - 96, rel=0.01)


def test_alerts_and_reports_name_the_block():
    v = load_venue(GRID)
    c = next(b for b in v.booths if b.id == "booth_41")
    assert place_name(v, (c.area.x0 + c.area.x1) / 2, (c.area.y0 + c.area.y1) / 2) == (c.name, "booth")
    assert c.name.startswith("C41 · ")
    f = dict(v.areas)["Block F · Food court"]
    # in the aisle between blocks E and F but away from every booth strip
    name, kind = place_name(v, 118.0, 90.0)
    assert kind in ("area", "booth") and ("Block F" in name or name.startswith("F"))
    assert f.x0 < 118.0 < f.x1


def test_planner_passes_and_booths_can_move():
    store = LayoutStore()
    d = store.read(GRID)
    assert d["readonly"] and len(d["booths"]) == 80
    t = time.perf_counter()
    assert store.check(dict(d, base=GRID))["ok"]
    assert time.perf_counter() - t < 5.0
    b = next(x for x in d["booths"] if x["id"] == "booth_07")         # F7 stands alone at the block's west end
    b["table"] = [b["table"][0] - 2, b["table"][1], b["table"][2] - 2, b["table"][3]]
    b["area"] = [b["area"][0] - 2, b["area"][1], b["area"][2] - 2, b["area"][3]]
    r = store.check(dict(d, base=GRID))
    assert r["ok"], r


@pytest.mark.skipif(not (VENUE_SIM / "layouts" / "nycu-daxue-rd__midterm_nycu_uwb.json").is_file(),
                    reason="venue-sim not beside this repo")
def test_generator_writes_what_is_committed(tmp_path):
    sys.path.insert(0, str(ROOT / "scripts"))
    import make_nycu_grid
    make_nycu_grid.main(["--venue-sim", str(VENUE_SIM), "--out", str(tmp_path)])
    for f in ("room.json", "booths.json"):
        assert json.loads((tmp_path / f).read_text(encoding="utf-8")) == \
            json.loads((ROOT / "venues" / GRID / f).read_text(encoding="utf-8")), f


def test_switch_classroom_festival_grid_classroom(tmp_path):
    app = create_app(evaluation_dir=tmp_path / "evaluation", attendee_dir=tmp_path / "attendee")
    with TestClient(app, client=("127.0.0.1", 50000)) as c:
        names = [x["name"] for x in c.get("/api/layouts").json()["layouts"]]
        assert GRID in names
        for name, booths, max_people in (("nycu_festival", 25, 200), (GRID, 80, 200), ("classroom_9x7", None, 100)):
            r = c.post("/api/layouts/switch", json={"name": name})
            assert r.status_code == 200, r.text
            venue = c.get("/api/demo/venue").json()
            hub = app.state.attendee
            assert hub.layout == name and hub.max_people == max_people
            if booths:
                assert len(venue["booths"]) == booths
        for t in getattr(app.state.attendee, "report_threads", ()):
            t.join(30)


def test_booth_index_finds_every_booth_in_reach():
    """Presence and booth stats look only at the booths near a person (RectIndex): the same answers as checking all
    80 booths."""
    import random

    from backend.demo_venue import RectIndex
    from backend.presence import PresenceTracker, _depth, _inside
    v = load_venue(GRID)
    rng = random.Random(1)
    idx = RectIndex([(b.id, b.area) for b in v.booths], 2.0)
    tracker = PresenceTracker(v)
    for _ in range(4000):
        x, y = rng.uniform(-1, v.width + 1), rng.uniform(-1, v.depth + 1)
        near = set(idx.near(x, y))
        assert {b.id for b in v.booths if b.area.distance_outside(x, y) <= 2.0} <= near
        inside = [b for b in v.booths if _inside(b, x, y)]
        best = max(inside, key=lambda b: _depth(b, x, y)).id if inside else None
        got = tracker._best(x, y)
        assert got == best or (inside and _depth(next(b for b in v.booths if b.id == got), x, y) ==
                               _depth(next(b for b in v.booths if b.id == best), x, y))


def _blocker_every_rect(venue, x, y):
    """analysis._blocker checking every rectangle (the reference for the indexed one)."""
    from backend.analysis import _edge
    if not (0.0 <= x <= venue.width and 0.0 <= y <= venue.depth):
        return _edge(venue)
    inside = lambda o: o.x0 < x < o.x1 and o.y0 < y < o.y1  # noqa: E731
    if any(inside(o) for o in venue.outside):
        return _edge(venue)
    for b in venue.booths:
        if inside(b.table):
            return b.name
    if any(inside(o) for o in venue.closed):
        return "a closed area"
    if any(inside(o) for o in venue.blocks):
        return "an obstacle"
    if any(inside(o) for o in venue.obstacles):
        return "the stage"
    for b in venue.booths:
        if b.area.contains(x, y):
            return b.name
    return None


@pytest.mark.parametrize("layout", ["classroom_9x7", "nycu_festival", GRID])
def test_analysis_blocker_index_matches_every_rect(layout):
    import random

    from backend.analysis import _blocker
    v = load_venue(layout)
    rng = random.Random(2)
    for _ in range(6000):
        x, y = rng.uniform(-0.5, v.width + 0.5), rng.uniform(-0.5, v.depth + 0.5)
        assert _blocker(v, x, y) == _blocker_every_rect(v, x, y), (x, y)
    assert _blocker(v, -1, 1) == ("the ground's edge" if v.outdoor else "the wall")
