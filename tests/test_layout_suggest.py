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


# ------------------------------------------------------------------ the API, with a stand-in for the trial child

FAKE_CHILD = r'''
import json, sys
job = json.load(open(sys.argv[1], encoding="utf-8"))
n = len(job["runs"]) * len(job["seeds"])
i = 0
for r in job["runs"]:
    k = 0 if r["key"] == "base" else int(r["key"][1:])
    assert (__import__("pathlib").Path(r["folder"]) / "room.json").is_file()
    for s in job["seeds"]:
        print(json.dumps({"start": r["key"], "seed": s, "i": i, "n": n}), flush=True)
        print(json.dumps({"progress": (i + 0.5) / n}), flush=True)
        m = {"bottleneck_s": 100.0 - 10 * k, "bottlenecks": 2, "door_jam_s": 120.0 - 25 * k, "door_queue_avg": 6.0 - k,
             "door_queue_max": 14, "stuck": 50 - 5 * k, "near_stuck": 80, "crowded_s": 50.0, "above2_s": 110.0,
             "max_density": 4.0}
        print(json.dumps({"done": r["key"], "seed": s, "held": {"target": job["people"], "mean": 60.0 + k, "min": 50,
                          "max": 70}, "short_mean": 15.0 - k, "metrics": m, "wall_s": 0.1, "doors": []}), flush=True)
        i += 1
print(json.dumps({"end": True}), flush=True)
'''


@pytest.fixture
def app(tmp_path, monkeypatch):
    from backend.app import create_app
    monkeypatch.setenv("LOCUSCONNECT_LAYOUTS_DIR", str(tmp_path / "layouts"))
    application = create_app(evaluation_dir=tmp_path / "evaluation", attendee_dir=tmp_path / "attendee")
    fake = tmp_path / "fake_child.py"
    fake.write_text(FAKE_CHILD, encoding="utf-8")
    application.state.suggest.cmd = [sys.executable, str(fake), "{job}"]
    return application


@pytest.fixture
def clock(app):
    now = [1_800_000_000.0]
    app.state.demo_stream.clock = lambda: now[0]
    return now


def wait_done(c, token=""):
    deadline = time.time() + 30
    while time.time() < deadline:
        st = c.get("/api/layouts/suggestions/status" + token).json()
        if st["state"] not in ("starting", "running"):
            return st
        time.sleep(0.1)
    raise AssertionError("suggestions did not finish")


def test_suggestions_run_rank_and_use(app, clock):
    from test_analysis import crowd
    with TestClient(app, client=LOCAL) as c:
        assert c.post("/api/layouts/suggestions", json={}).status_code == 404       # nothing analysed yet
        crowd(c, app, clock)
        an = c.post("/api/demo/stop-analyse")
        assert an.status_code == 200 and set(an.json()["metrics"]) >= {"door_jam_s", "stuck", "max_density"}
        r = c.post("/api/layouts/suggestions", json={"event": an.json()["event_id"]})
        assert r.status_code == 200, r.text
        assert r.json()["state"] in ("starting", "running") and r.json()["event_id"] == an.json()["event_id"]
        st = wait_done(c)
        assert st["state"] == "done", st
        assert st["baseline"]["held"] == 60.0 and st["people"] > 0
        sugg = st["suggestions"]
        assert 1 <= len(sugg) <= 3 and [s["n"] for s in sugg] == list(range(1, len(sugg) + 1))
        assert sugg[0]["score"] <= sugg[-1]["score"] < 1.0
        s1 = sugg[0]
        assert s1["moves"] and s1["layout"]["doors"] and s1["after"]["held"] > s1["before"]["held"]
        assert set(s1["marks"]) >= {"moved", "new_doors", "new_barriers", "new_closed"}
        text = json.dumps(st)
        assert '"tag"' not in text and "S0" not in text                       # geometry and counts only
        # use it: saved under suggested-<date>-1, the live crowd switched to it
        r = c.post("/api/layouts/suggestions/use", json={"n": 1})
        assert r.status_code == 200, r.text
        name = r.json()["name"]
        assert name == f"suggested-{time.strftime('%Y-%m-%d')}-1" and r.json()["active"] == name
        assert app.state.attendee.layout == name
        saved = c.get(f"/api/layouts/{name}").json()
        assert saved["doors"] == s1["layout"]["doors"] and not saved["readonly"]
        st = c.get("/api/layouts/suggestions/status").json()
        assert st["applied"]["name"] == name and st["applied"]["from_event"] == an.json()["event_id"]
        assert st["applied"]["previous"]["door_jam_s"] is not None
        # a second use gets the next number
        r2 = c.post("/api/layouts/suggestions/use", json={"n": 1})
        assert r2.json()["name"].endswith("-2")
        assert c.post("/api/layouts/suggestions/use", json={"n": 9}).status_code == 404
        assert c.post("/api/layouts/suggestions/use", json={"n": "1"}).status_code == 422


def test_suggestions_are_organizer_only(app, clock):
    token = app.state.attendee.organizer_token
    with TestClient(app) as remote:                     # not loopback
        assert remote.post("/api/layouts/suggestions", json={}).status_code == 403
        assert remote.get("/api/layouts/suggestions/status").status_code == 403
        assert remote.post("/api/layouts/suggestions/cancel").status_code == 403
        assert remote.post("/api/layouts/suggestions/use", json={"n": 1}).status_code == 403
        assert remote.get(f"/api/layouts/suggestions/status?token={token}").json()["state"] == "idle"
        assert remote.get("/api/layouts/suggestions/status?token=wrong").status_code == 403


def test_one_job_at_a_time_and_cancel(app, clock, tmp_path):
    from test_analysis import crowd
    slow = tmp_path / "slow_child.py"
    slow.write_text("import time, json\nprint(json.dumps({'start': 'base', 'seed': 1, 'i': 0, 'n': 2}), flush=True)\n"
                    "time.sleep(60)\n", encoding="utf-8")
    app.state.suggest.cmd = [sys.executable, str(slow), "{job}"]
    with TestClient(app, client=LOCAL) as c:
        crowd(c, app, clock)
        c.post("/api/demo/stop-analyse")
        assert c.post("/api/layouts/suggestions", json={}).status_code == 200
        deadline = time.time() + 20
        while c.get("/api/layouts/suggestions/status").json()["state"] != "running" and time.time() < deadline:
            time.sleep(0.1)
        assert c.post("/api/layouts/suggestions", json={}).status_code == 409
        st = c.post("/api/layouts/suggestions/cancel").json()
        assert st["state"] == "cancelled"
        proc = app.state.suggest._proc
        assert proc is None or proc.poll() is not None or proc.wait(timeout=10) is not None
        assert c.post("/api/layouts/suggestions/use", json={"n": 1}).status_code == 404


def test_trial_child_runs_each_layout_and_seed(tmp_path):
    pytest.importorskip("jupedsim")
    import subprocess
    from backend.demo_venue import VENUES_DIR
    job = {"runs": [{"key": "base", "folder": str(VENUES_DIR / "classroom_9x7")}], "people": 8, "seconds": 12,
           "warmup": 4, "seeds": [1, 2], "density_every_s": 0.5}
    (tmp_path / "job.json").write_text(json.dumps(job), encoding="utf-8")
    script = Path(__file__).resolve().parent.parent / "scripts" / "layout_suggest.py"
    out = subprocess.run([sys.executable, str(script), str(tmp_path / "job.json")], capture_output=True, text=True,
                         timeout=180)
    assert out.returncode == 0, out.stderr[-2000:]
    lines = [json.loads(x) for x in out.stdout.splitlines() if x.strip()]
    done = [x for x in lines if "done" in x]
    assert [(x["done"], x["seed"]) for x in done] == [("base", 1), ("base", 2)]
    assert done[0]["held"]["target"] == 8 and "door_jam_s" in done[0]["metrics"]
    assert lines[-1] == {"end": True} and any("progress" in x for x in lines)


def test_trial_child_runs_as_the_fog_node_starts_it(tmp_path):
    """With a stdin pipe and --exit-on-stdin-eof (Windows: a pending stdin read must not block importing JuPedSim)."""
    pytest.importorskip("jupedsim")
    import subprocess
    from backend.demo_venue import VENUES_DIR
    job = {"runs": [{"key": "base", "folder": str(VENUES_DIR / "classroom_9x7")}], "people": 6, "seconds": 6,
           "warmup": 2, "seeds": [1], "density_every_s": 0.5}
    (tmp_path / "job.json").write_text(json.dumps(job), encoding="utf-8")
    script = Path(__file__).resolve().parent.parent / "scripts" / "layout_suggest.py"
    p = subprocess.Popen([sys.executable, str(script), str(tmp_path / "job.json"), "--exit-on-stdin-eof"],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    import threading
    killer = threading.Timer(90, p.kill)          # a deadlocked child is killed, and the test fails
    killer.start()
    lines = []
    try:
        for line in p.stdout:                     # stdin stays open, as the fog node keeps it
            lines.append(line)
            if '"end"' in line:
                break
    finally:
        killer.cancel()
        p.stdin.close()                           # the fog node goes away: the child exits
        p.wait(timeout=30)
    assert any('"done": "base"' in x for x in lines), "".join(lines) + p.stderr.read()


def test_a_stuck_child_is_stopped_and_reported(app, clock, tmp_path):
    from test_analysis import crowd
    stuck = tmp_path / "stuck_child.py"
    stuck.write_text("import time, json\nprint(json.dumps({'start': 'base', 'seed': 1, 'i': 0, 'n': 2}), flush=True)\n"
                     "time.sleep(60)\n", encoding="utf-8")
    app.state.suggest.cmd = [sys.executable, str(stuck), "{job}"]
    app.state.suggest.stall_s = 2.0
    with TestClient(app, client=LOCAL) as c:
        crowd(c, app, clock)
        c.post("/api/demo/stop-analyse")
        assert c.post("/api/layouts/suggestions", json={}).status_code == 200
        st = wait_done(c)
        assert st["state"] == "error" and "stopped answering" in st["error"]


def test_no_suggestions_for_a_run_on_another_layout(app, clock):
    from test_analysis import crowd
    from test_layout_planner import classroom_plan
    with TestClient(app, client=LOCAL) as c:
        crowd(c, app, clock)
        eid = c.post("/api/demo/stop-analyse").json()["event_id"]
        p = classroom_plan()
        assert c.post("/api/layouts/save", json=dict(p, name="other", title="Another room")).status_code == 200
        assert c.post("/api/layouts/switch", json={"name": "other"}).status_code == 200
        r = c.post("/api/layouts/suggestions", json={"event": eid})
        assert r.status_code == 409 and "layout" in r.json()["detail"]


def test_polygon_venue_running_plan_passes_the_check_and_gets_booth_candidates():
    """The NYCU expo's gates are 4-6 m wide and some sit on inner edges of its outline. The plan built from the running
    venue (Stop & analyse, suggestions) keeps them as fixed gates, so the check passes and booth moves are offered;
    door moves are not (saving a polygon layout keeps the venue's own gates)."""
    from backend.demo_venue import load_venue
    from backend.layout_planner import check, plan_of
    from backend.layout_suggest import DOOR_GROUP, candidates
    venue = load_venue("nycu_grid")
    plan = plan_of(venue)
    assert plan.fixed_doors and plan.outside and check(plan)["errors"] == []
    busy = max(venue.booths, key=lambda b: -b.area.y0)              # any booth: give it all the dwell
    c = 0.5
    grid = [[0.0] * int(venue.width / c) for _ in range(int(venue.depth / c))]
    grid[int((busy.area.y0 + busy.area.y1) / 2 / c)][int((busy.area.x0 + busy.area.x1) / 2 / c)] = 100.0
    analysis = {"dwell": {"grid": grid, "cell": c}, "doors": [], "blocking": [], "stuck": {"spots": []},
                "bottlenecks": [{"kind": "aisle", "near": "aisle",
                                 "at": [(busy.area.x0 + busy.area.x1) / 2, busy.area.y1 + 1.0]}]}
    picks = candidates(plan, analysis, base="nycu_grid")
    assert picks, "no candidate layout on the NYCU expo"
    assert all(k not in DOOR_GROUP for p in picks for k in p.kinds)
