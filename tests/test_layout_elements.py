"""Layout elements (2026-12-18 layout elements design, Part 1): doors on any wall with a role, barriers, closed
areas and obstacles -- the venue model, the planner checks, saving, the live crowd, per-door analysis and the headless
trial."""
import json
import math
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend import layout_planner as lp
from backend.analysis import analyse
from backend.demo_venue import VENUES_DIR, Door, door_distance, door_width, load_venue, nearest_door
from backend.event_stats import EventStats

CLASSROOM = VENUES_DIR / "classroom_9x7"
TWO_DOORS = [{"wall": "top", "span": [7.5, 8.5], "role": "entrance"}, {"wall": "bottom", "span": [7.0, 8.0], "role": "exit"}]


def payload(**extra) -> dict:
    room = json.loads((CLASSROOM / "room.json").read_text(encoding="utf-8"))
    booths = json.loads((CLASSROOM / "booths.json").read_text(encoding="utf-8"))["booths"]
    p = {"base": "classroom_9x7", "doors": [dict(d) for d in TWO_DOORS], "stage": room["stage"],
         "booths": [{"id": k, "name": b["name"], "table": b["table"], "area": b["area"]} for k, b in booths.items()]}
    p.update(extra)
    return p


def check(p):
    return lp.check(lp.Plan.from_payload(p, width=9.0, depth=7.0))


def layout_folder(tmp_path: Path, name="two", **room_extra) -> Path:
    folder = tmp_path / name
    shutil.copytree(CLASSROOM, folder)
    room = json.loads((folder / "room.json").read_text(encoding="utf-8"))
    room.pop("door")
    room["doors"] = [dict(d) for d in TWO_DOORS]
    room.update(room_extra)
    (folder / "room.json").write_text(json.dumps(room), encoding="utf-8")
    return folder


# ------------------------------------------------------------------ the venue model

def test_legacy_single_door_reads_as_one_top_door_both_ways():
    v = load_venue()
    assert len(v.doors) == 1
    d = v.doors[0]
    assert (d.wall, d.a, d.b, d.role) == ("top", 7.5, 8.5, "both") and d.entrance and d.exit
    assert v.door == (7.5, 8.5) and door_width(v) == 1.0
    assert v.stage is not None and (v.stage.x0, v.stage.y0) == (3.5, 0.3)


def test_door_frame_on_every_wall():
    for wall, s, dep, xy in (("top", 2.0, 0.5, (2.0, 0.5)), ("bottom", 2.0, 0.5, (2.0, 6.5)),
                             ("left", 3.0, 0.5, (0.5, 3.0)), ("right", 3.0, 0.5, (8.5, 3.0))):
        d = Door(wall, 1.5, 2.5 if wall in ("top", "bottom") else 3.5, "both", 9.0, 7.0)
        assert d.point(s, dep) == pytest.approx(xy)
        assert d.local(*xy) == pytest.approx((s, dep))
        assert d.distance(*d.point((d.a + d.b) / 2, 0.0)) == pytest.approx(0.0)
        nx, ny = d.normal
        mx, my = d.mid
        assert 0 <= mx + nx * 0.5 <= 9 and 0 <= my + ny * 0.5 <= 7          # the normal points into the room


def test_elements_load_into_the_venue(tmp_path):
    folder = layout_folder(tmp_path, barriers=[{"points": [[5.0, 1.5], [6.0, 1.5], [6.0, 2.0]]}],
                           closed=[[6.0, 0.0, 7.0, 0.8]], obstacles=[[2.4, 1.6, 2.6, 1.8]])
    v = load_venue(folder=folder)
    assert [d.role for d in v.doors] == ["entrance", "exit"] and v.doors[1].wall == "bottom"
    assert v.barriers == (((5.0, 1.5), (6.0, 1.5), (6.0, 2.0)),)
    rects = {(o.x0, o.y0, o.x1, o.y1) for o in v.obstacles}
    assert (6.0, 0.0, 7.0, 0.8) in rects and (2.4, 1.6, 2.6, 1.8) in rects      # solid: density and walking skip them
    assert door_width(v) == 1.0                                                  # only exits count for clearing
    assert nearest_door(v, 7.5, 6.8) == 1 and nearest_door(v, 7.5, 6.8, "entrance") == 0
    assert door_distance(v, 7.5, 6.5) == pytest.approx(0.5)
    assert lp.plan_of(v).stage == (3.5, 0.3, 5.5, 1.1)                          # not mistaken for a closed area


# ------------------------------------------------------------------ planner checks

def test_two_doors_entrance_and_exit_pass():
    res = check(payload())
    assert res["errors"] == [] and res["warnings"] == [] and res["unreachable"] == []


def test_legacy_door_payload_still_checks():
    p = payload()
    p.pop("doors")
    p["door"] = [7.5, 8.5]
    assert check(p)["errors"] == []


def test_needs_an_entrance_and_an_exit():
    p = payload(doors=[dict(TWO_DOORS[0]), dict(TWO_DOORS[1], role="entrance")])
    assert any("let people out" in e for e in check(p)["errors"])
    p = payload(doors=[dict(TWO_DOORS[0], role="exit"), dict(TWO_DOORS[1])])
    assert any("let people in" in e for e in check(p)["errors"])


def test_door_rules():
    p = payload(doors=TWO_DOORS + [{"wall": "bottom", "span": [7.5, 8.5], "role": "both"}])
    assert any("overlap" in e for e in check(p)["errors"])
    p = payload(doors=[dict(TWO_DOORS[0]), {"wall": "left", "span": [6.5, 7.5], "role": "exit"}])     # off the 7 m wall
    assert any("left wall" in e for e in check(p)["errors"])
    p = payload(doors=[dict(TWO_DOORS[0]), {"wall": "left", "span": [3.6, 4.4], "role": "exit"}])     # 0.8 m: too narrow
    assert any("0.9 to 3 m" in e for e in check(p)["errors"])
    with pytest.raises(ValueError):
        lp.Plan.from_payload(payload(doors=TWO_DOORS * 3), 9, 7)                                     # 6 doors
    with pytest.raises(ValueError):
        lp.Plan.from_payload(payload(doors=[{"wall": "roof", "span": [1, 2]}]), 9, 7)
    with pytest.raises(ValueError):
        lp.Plan.from_payload(payload(doors=[dict(TWO_DOORS[0], role="sometimes")]), 9, 7)


def test_left_wall_door_between_booths_passes():
    p = payload(doors=[dict(TWO_DOORS[0]), {"wall": "left", "span": [3.6, 4.6], "role": "exit"}])
    assert check(p)["errors"] == []


def test_door_blocked_by_obstacle_closed_area_or_barrier():
    assert any("Door 2 is blocked by obstacle 1" in e for e in check(payload(obstacles=[[6.9, 6.6, 7.15, 6.9]]))["errors"])
    assert any("Door 1 is blocked by closed area 1" in e for e in check(payload(closed=[[7.0, 0.0, 8.0, 0.6]]))["errors"])
    res = check(payload(barriers=[{"points": [[7.0, 0.5], [9.0, 0.5]]}]))
    assert any("Door 1 is blocked by barrier 1" in e for e in res["errors"])


def test_elements_must_not_overlap_booths_or_run_through_them():
    res = check(payload(closed=[[1.0, 4.5, 2.0, 5.5]]))                                  # on RoboForge's visitor area
    assert any("RoboForge" in e and "closed area 1" in e.lower() and "overlap" in e for e in res["errors"])
    res = check(payload(barriers=[{"points": [[0.5, 1.0], [2.5, 3.0]]}]))                # through EdgeMind AI
    assert any("Barrier 1 runs through EdgeMind AI" in e for e in res["errors"])
    res = check(payload(obstacles=[[3.0, 0.0, 9.5, 0.5]]))
    assert any("Obstacle 1 must stay inside the room" in e for e in res["errors"])


def test_barrier_sealing_a_booth_is_refused():
    # RoboForge's corner closed by a barrier from the left wall along y = 4.2, then down to the bottom wall at x = 1.85
    res = check(payload(barriers=[{"points": [[0.0, 4.2], [1.85, 4.2], [1.85, 7.0]]}]))
    assert any("RoboForge is sealed off" in e for e in res["errors"]), res
    assert "roboforge" in res["unreachable"]


def test_entrance_cut_off_from_every_exit_is_refused():
    plan = lp.Plan(9.0, 7.0, (lp.PlanDoor("top", 1.0, 2.0, "entrance"), lp.PlanDoor("bottom", 1.0, 2.0, "exit")), None,
                   (lp.PlanBooth("a", "A", (7.0, 0.0, 9.0, 0.6), (7.0, 0.6, 9.0, 1.6)),),
                   barriers=(((0.0, 3.5), (9.0, 3.5)),))
    res = lp.check(plan)
    assert any("cannot reach any exit" in e for e in res["errors"]), res


def test_good_queue_line_and_closed_corner_pass():
    res = check(payload(barriers=[{"points": [[5.6, 1.5], [6.6, 1.5]]}], closed=[[0.0, 0.0, 1.0, 1.0]],
                        obstacles=[[2.2, 1.4, 2.5, 1.7]]))
    assert res["errors"] == [], res


def test_save_and_read_round_trip(tmp_path):
    store = lp.LayoutStore(tmp_path / "layouts")
    p = payload(barriers=[{"points": [[5.6, 1.5], [6.6, 1.5]]}], closed=[[0.0, 0.0, 1.0, 1.0]],
                obstacles=[[2.2, 1.4, 2.5, 1.7]])
    res = store.save("two-door", p)
    assert res["errors"] == []
    room = json.loads((tmp_path / "layouts" / "two-door" / "room.json").read_text(encoding="utf-8"))
    assert room["doors"] == TWO_DOORS and room["door"] == [7.5, 8.5]           # the legacy key for older readers
    assert room["barriers"] == [{"points": [[5.6, 1.5], [6.6, 1.5]]}] and room["closed"] == [[0.0, 0.0, 1.0, 1.0]]
    back = store.read("two-door")
    assert back["doors"] == TWO_DOORS and back["obstacles"] == [[2.2, 1.4, 2.5, 1.7]]
    v = load_venue(folder=store.folder("two-door"))
    assert len(v.doors) == 2 and len(v.barriers) == 1 and len(v.closed) == 1 and len(v.blocks) == 1
    # back to a single door on a side wall: the legacy key goes
    p = payload(doors=[{"wall": "left", "span": [3.6, 4.6], "role": "both"}])
    assert store.save("side", p)["errors"] == []
    room = json.loads((tmp_path / "layouts" / "side" / "room.json").read_text(encoding="utf-8"))
    assert "door" not in room and "barriers" not in room
    assert lp.check(lp.plan_of(load_venue(folder=store.folder("side"))))["errors"] == []


def test_old_layouts_read_unchanged():
    room = json.loads((CLASSROOM / "room.json").read_text(encoding="utf-8"))
    assert "doors" not in room                              # the read-only original keeps its legacy door
    store = lp.LayoutStore(VENUES_DIR)
    got = store.read("classroom_9x7")
    assert got["door"] == [7.5, 8.5] and got["doors"] == [{"wall": "top", "span": [7.5, 8.5], "role": "both"}]
    assert got["barriers"] == [] and got["closed"] == [] and got["obstacles"] == []


# ------------------------------------------------------------------ per-door statistics and analysis

def F(x, y):
    return SimpleNamespace(kind="simulated", x=x, y=y)


def test_event_stats_count_per_door_and_queue(tmp_path):
    v = load_venue(folder=layout_folder(tmp_path))
    s = EventStats(v, 0.0)
    t = 0.0
    for k in range(200):                      # 50 s: 5 people stand in the entrance, one walks in and out by the exit
        t = k * 0.25
        fixes = {f"Q{i}": F(7.6 + 0.2 * i, 0.5) for i in range(5)}
        if t < 20:
            fixes["W"] = F(8.0, 0.6 + t * 0.2)
        elif t < 30:
            fixes["W"] = F(7.5, 6.4)
        s.observe(t, fixes, [], lambda tag: None, False)
        if 30 <= t < 30.25:
            s.mark_left("W", t)
    assert s.doors[0]["in"] == 6 and s.doors[1]["out"] == 1 and s.doors[1]["in"] == 0
    assert s.doors[0]["queue_max"] >= 5 and s.doors[0]["jam_s"] > 40
    s.freeze(t, "stop")
    a = analyse(s, now=t)
    d0, d1 = a["doors"]
    assert (d0["name"], d0["role"], d0["in"]) == ("Door 1", "entrance", 6) and d1["out"] == 1
    jam = [b for b in a["bottlenecks"] if b.get("kind") == "door"]
    assert jam and jam[0]["near"] == "Door 1 (entrance)" and jam[0]["queue_max"] >= 5
    assert any("Door 1 (entrance) was jammed" in x for x in a["suggestions"])


def test_one_door_jam_suggests_a_second_door():
    v = load_venue()
    s = EventStats(v, 0.0)
    for k in range(200):
        s.observe(k * 0.25, {f"Q{i}": F(7.6 + 0.2 * i, 0.5) for i in range(5)}, [], lambda tag: None, False)
    s.freeze(50.0, "stop")
    a = analyse(s, now=50.0)
    assert a["doors"][0]["name"] == "Door" and a["doors"][0]["role_text"] == "in and out"
    assert any("Add a second door" in x for x in a["suggestions"])


# ------------------------------------------------------------------ the live crowd

jps = pytest.importorskip("jupedsim")


def test_crowd_comes_in_at_the_entrance_and_leaves_by_the_exit(tmp_path):
    from backend.live_crowd import LiveCrowd
    closed = (6.0, 0.0, 7.0, 0.8)
    v = load_venue(folder=layout_folder(tmp_path, closed=[list(closed)],
                                        barriers=[{"points": [[5.6, 1.5], [6.6, 1.5]]}]))
    crowd = LiveCrowd(v, people=20, seed=4)
    first, last, left = {}, {}, []
    for k in range(int(150 / 0.2)):
        if k == int(70 / 0.2):
            crowd.set_people(3)                                  # send most home
        crowd.step(0.2)
        for tag, x, y in crowd.positions():
            first.setdefault(tag, (x, y))
            last[tag] = (x, y)
            assert not (closed[0] + 0.05 < x < closed[2] - 0.05 and y < closed[3] - 0.05), (tag, x, y)
        for tag in crowd.pop_left():
            left.append(tag)
            assert v.doors[1].distance(*last[tag]) <= 0.35 + 0.8 + 0.3, (tag, last[tag])
    assert len(first) >= 20 and len(left) >= 10
    assert all(v.doors[0].distance(*xy) <= 1.7 for xy in first.values())


def test_exit_is_the_nearest_along_the_floor(tmp_path):
    from backend.live_crowd import LiveCrowd
    v = load_venue(folder=layout_folder(tmp_path, doors=[{"wall": "top", "span": [7.5, 8.5], "role": "both"},
                                                         {"wall": "left", "span": [3.6, 4.6], "role": "exit"}]))
    crowd = LiveCrowd(v, people=6, seed=2)
    for _ in range(50):
        crowd.step(0.2)
    p = next(iter(crowd.people.values()))
    crowd.place(p.tag, 1.5, 4.1)
    for _ in range(10):
        crowd.step(0.2)
    assert crowd._choose_exit(p) == 1                    # by the left wall: the left exit
    crowd.place(p.tag, 7.0, 1.4)
    for _ in range(10):
        crowd.step(0.2)
    assert crowd._choose_exit(p) == 0


def test_headless_trial_returns_the_metrics(tmp_path):
    from backend.layout_trial import people_for, trial
    assert people_for("crowded", 100) == 75
    r = trial(load_venue(folder=layout_folder(tmp_path)), seconds=40, people=15, seed=3, warmup_s=10)
    assert r["held"]["target"] == 15 and r["held"]["max"] > 0 and r["sim_s"] == 40.0
    assert [d["role"] for d in r["doors"]] == ["entrance", "exit"] and r["doors"][0]["in"] > 0
    assert set(r["metrics"]) >= {"bottleneck_s", "door_jam_s", "door_queue_avg", "stuck", "crowded_s", "above2_s",
                                 "max_density"}
    assert "suggestions" in r["analysis"]
