"""Suggested layouts (design 2026-12-18, Part 2): candidate moves from the analysis, scoring, and the API."""
import json
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import layout_planner as lp
from backend import layout_suggest as ls
from backend.demo_venue import load_venue

LOCAL = ("127.0.0.1", 50000)
REMOTE = ("192.168.1.50", 50000)
CELL = 0.5


def classroom():
    return lp.plan_of(load_venue("classroom_9x7"))


def dwell_on(plan, loads: dict[str, float]) -> dict:
    """A dwell grid (person-minutes per 0.5 m cell) with `loads` spread over each booth's visitor area."""
    cols, rows = int(plan.width / CELL), int(plan.depth / CELL)
    grid = [[0.0] * cols for _ in range(rows)]
    for b in plan.booths:
        if b.id not in loads:
            continue
        cells = [(iy, ix) for iy in range(rows) for ix in range(cols)
                 if b.area[0] <= (ix + 0.5) * CELL <= b.area[2] and b.area[1] <= (iy + 0.5) * CELL <= b.area[3]]
        for iy, ix in cells:
            grid[iy][ix] = loads[b.id] / len(cells)
    return {"cell": CELL, "grid": grid, "top": []}


def jammed_analysis(plan) -> dict:
    """What Stop & analyse reports for the classroom at Crowded / Max people 100: the one door jams, NestSense IoT
    (beside the door) is the busiest booth and blocks Startup Alley, people get stuck in the aisle between them."""
    return {
        "duration_s": 300.0,
        "doors": [{"door": 0, "name": "Door", "role": "both", "role_text": "in and out", "wall": "top",
                   "width_m": 1.0, "at": [8.0, 0.0], "in": 177, "out": 116, "queue_avg": 8.0, "queue_max": 16,
                   "jam_s": 255.0, "jam_share": 0.85}],
        "bottlenecks": [
            {"kind": "door", "door": 0, "at": [8.0, 0.0], "near": "Door (in and out)", "sides": [], "width_m": 1.0,
             "busy_share": 0.85, "score": 3.0, "queue_max": 16, "jam_s": 255.0},
            {"kind": "aisle", "at": [6.8, 2.8], "near": "aisle between Startup Alley and NestSense IoT",
             "sides": ["Startup Alley", "NestSense IoT"], "width_m": 0.9, "busy_share": 0.8, "score": 2.0,
             "density": 2.5, "speed_mps": 0.2, "planner_narrow": False}],
        "blocking": [{"a": "nestsense", "b": "startup", "a_name": "NestSense IoT", "b_name": "Startup Alley",
                      "seconds": 198.0, "share": 0.66}],
        "stuck": {"stuck": 124, "near_stuck": 200, "spots": [
            {"at": [6.8, 2.6], "near": "aisle between Startup Alley and NestSense IoT", "stuck": 60,
             "near_stuck": 50, "seconds": 2000.0, "longest_s": 80.0},
            {"at": [0.4, 1.2], "near": "aisle beside EdgeMind AI", "stuck": 8, "near_stuck": 5, "seconds": 300.0,
             "longest_s": 40.0}]},
        "dwell": dwell_on(plan, {"nestsense": 40.0, "startup": 30.0, "greencompute": 10.0, "edgemind": 8.0,
                                 "roboforge": 5.0, "immersa": 6.0, "chipcraft": 7.0}),
        "crowded": {"crowded_s": 200.0, "above2_s": 280.0, "peak_density": 4.2},
    }


# ------------------------------------------------------------------ candidates

def test_candidates_act_on_the_findings_and_all_pass_the_checks():
    plan = classroom()
    cands = ls.candidates(plan, jammed_analysis(plan), base="classroom_9x7")
    assert 1 <= len(cands) <= ls.MAX_TRIED
    kinds = {k for c in cands for k in c.kinds}
    assert "exit" in kinds                              # a separate exit for the one jammed door
    assert kinds & {"booth_away", "booth_apart"}        # NestSense moved off the door / away from Startup Alley
    for c in cands:
        res = lp.check(c.plan)
        assert res["errors"] == [], (c.title, res["errors"])
        assert c.moves and all(isinstance(m, str) and m for m in c.moves)
        assert c.plan != plan
        # the payload is what Edit layout sends: it reads back to the same plan
        again = lp.Plan.from_payload(c.payload, plan.width, plan.depth)
        assert again == c.plan
        assert c.payload["base"] == "classroom_9x7"


def test_booths_keep_their_size_and_the_room_its_size():
    plan = classroom()
    size = lambda r: sorted((round(r[2] - r[0], 3), round(r[3] - r[1], 3)))   # noqa: E731
    before = {b.id: (size(b.table), size(b.area)) for b in plan.booths}
    for c in ls.candidates(plan, jammed_analysis(plan), base="classroom_9x7"):
        assert (c.plan.width, c.plan.depth) == (plan.width, plan.depth)
        assert {b.id: (size(b.table), size(b.area)) for b in c.plan.booths} == before
        assert len(c.plan.doors) <= lp.MAX_DOORS


def test_marks_show_what_moved_and_what_is_new():
    plan = classroom()
    cands = ls.candidates(plan, jammed_analysis(plan), base="classroom_9x7")
    exit_c = next(c for c in cands if "exit" in c.kinds)
    assert exit_c.marks["new_doors"], exit_c.marks
    assert any(d.role == "exit" for d in exit_c.plan.doors) and any(d.role == "entrance" for d in exit_c.plan.doors)
    moved = next(c for c in cands if c.marks["moved"])
    m = moved.marks["moved"][0]
    assert set(m) >= {"id", "name", "from", "to"} and m["from"] != m["to"]


def test_every_generator_yields_valid_plans():
    plan = classroom()
    an = jammed_analysis(plan)
    ctx = ls.Context(plan, an)
    seen = set()
    for kind, gen in ls.GENERATORS.items():
        for p, moves, _label in gen(plan, ctx):
            assert lp.check(p)["errors"] == [], (kind, moves)
            assert moves
            seen.add(kind)
    assert seen >= {"exit", "door_move", "door_widen", "booth_away", "queue_line", "close"}


def _moved(plan, bid, dx):
    from dataclasses import replace
    return replace(plan, booths=tuple(replace(b, table=ls.shift(b.table, dx, 0), area=ls.shift(b.area, dx, 0))
                                      if b.id == bid else b for b in plan.booths))


def test_aisle_move_evens_out_the_two_sides():
    plan = _moved(classroom(), "startup", 0.4)              # Startup Alley 0.5 m from NestSense's area, 1.3 m on the left
    assert lp.check(plan)["errors"] == []
    an = jammed_analysis(plan)
    out = ls.gen_aisle(plan, ls.Context(plan, an))
    assert out, "no aisle move"
    p, moves, _ = out[0]
    st = next(b for b in p.booths if b.id == "startup")
    assert st.area[0] == pytest.approx(2.7, abs=0.01)       # 0.4 m back to the left: both sides 0.9 m
    assert "Startup Alley 0.4 m left" in moves[0]


def test_blocking_pair_moves_apart():
    plan = classroom()
    an = jammed_analysis(plan)
    an["blocking"] = [{"a": "nestsense", "b": "greencompute", "a_name": "NestSense IoT", "b_name": "GreenCompute",
                       "seconds": 120.0, "share": 0.4}]
    out = ls.gen_booth_apart(plan, ls.Context(plan, an))
    assert out
    p = out[0][0]
    a = next(b for b in p.booths if b.id == "nestsense")
    b = next(b for b in p.booths if b.id == "greencompute")
    assert ls.rect_gap(a.area, b.area) > 2.0 and "apart" in out[0][1][0]


def test_no_findings_still_gives_safe_candidates():
    plan = classroom()
    quiet = {"duration_s": 300.0, "doors": [], "bottlenecks": [], "blocking": [], "stuck": {"spots": []},
             "dwell": {"cell": CELL, "grid": [], "top": []}, "crowded": {}}
    for c in ls.candidates(plan, quiet, base="classroom_9x7"):
        assert lp.check(c.plan)["errors"] == []


def test_two_door_layout_gets_no_fifth_door():
    plan = classroom()
    doors = tuple(lp.PlanDoor(w, a, a + 1.0, "entrance" if i == 0 else "exit")
                  for i, (w, a) in enumerate((("top", 7.5), ("bottom", 7.0), ("left", 0.5), ("top", 0.5))))
    full = lp.Plan(plan.width, plan.depth, doors, plan.stage, plan.booths)
    assert lp.check(full)["errors"] == []
    an = jammed_analysis(full)
    an["doors"] = []
    for c in ls.candidates(full, an, base="classroom_9x7"):
        assert len(c.plan.doors) <= 4


# ------------------------------------------------------------------ scoring

def _m(**kw):
    base = {"bottleneck_s": 100.0, "door_jam_s": 100.0, "door_queue_avg": 5.0, "door_queue_max": 10, "stuck": 50,
            "near_stuck": 80, "crowded_s": 60.0, "above2_s": 100.0, "max_density": 4.0}
    base.update(kw)
    return base


def test_score_is_one_for_the_baseline_and_lower_when_better():
    base = {"held": 60.0, "short": 15.0, "metrics": _m()}
    assert ls.score(base, base) == pytest.approx(1.0)
    better = {"held": 66.0, "short": 9.0, "metrics": _m(door_jam_s=40.0, stuck=30, door_queue_avg=2.0)}
    worse = {"held": 58.0, "short": 17.0, "metrics": _m(door_jam_s=150.0, bottleneck_s=140.0)}
    assert ls.score(better, base) < 1.0 < ls.score(worse, base)
    zero = {"held": 75.0, "short": 0.0, "metrics": _m(door_jam_s=0.0, stuck=0, bottleneck_s=0.0, above2_s=0.0,
                                                       door_queue_avg=0.0)}
    assert ls.score(zero, zero) == pytest.approx(1.0)       # no division by zero


def test_mean_over_seeds():
    a = {"held": {"mean": 60.0}, "short_mean": 15.0, "metrics": _m(stuck=40), "wall_s": 20.0}
    b = {"held": {"mean": 62.0}, "short_mean": 13.0, "metrics": _m(stuck=60, max_density=5.0), "wall_s": 22.0}
    m = ls.mean_runs([a, b])
    assert m["held"] == 61.0 and m["short"] == 14.0 and m["metrics"]["stuck"] == 50.0
    assert m["metrics"]["max_density"] == 4.5


def test_rank_keeps_up_to_three_that_beat_the_layout():
    base = {"held": 60.0, "short": 15.0, "metrics": _m()}
    res = [{"key": f"c{i}", "result": {"held": 60.0 + i, "short": 15.0 - i, "metrics": _m(door_jam_s=100.0 - 20 * i)}}
           for i in range(5)]
    top = ls.rank(res, base)
    assert [r["key"] for r in top] == ["c4", "c3", "c2"]
    assert all(r["score"] < 1.0 for r in top)
    assert ls.rank([res[0]], base) == []                  # equal to the baseline: not a suggestion
