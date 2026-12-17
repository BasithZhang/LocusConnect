"""Live crowd simulator: UWB error model (pure Python), JuPedSim crowd and the live_sim CLI."""
from __future__ import annotations

import dataclasses
import math
import statistics
import subprocess
import sys
from pathlib import Path

import pytest

from backend.attendee import IngestMessage
from backend.demo_venue import load_venue
from backend.uwb_model import Reading, UwbModel

ROOT = Path(__file__).resolve().parent.parent
ANCHORS = [(0.2, 0.2, 2.5), (8.8, 0.2, 2.5), (8.8, 6.8, 2.5), (0.2, 6.8, 2.5)]


def _readings(model: UwbModel, n: int, bodies: int = 0) -> list[Reading | None]:
    return [model.measure("T1", 4.5, 3.5, i * 0.2, bodies_between=bodies) for i in range(n)]


def test_uwb_noise_and_delay_statistics():
    model = UwbModel(ANCHORS, seed=1)
    got = [r for r in _readings(model, 5000) if r is not None]
    assert len(got) > 4500
    errors = [math.hypot(r.x - 4.5, r.y - 3.5) for r in got]
    expected = 0.15 * 1.1774
    assert abs(statistics.median(errors) - expected) < 0.2 * expected
    delays = [r.t_arrive - r.t_measured for r in got]
    assert min(delays) >= 0.05 and max(delays) <= 0.30
    assert all(r.tag == "T1" for r in got)


def test_uwb_bodies_increase_error():
    clear = [r for r in _readings(UwbModel(ANCHORS, seed=2), 3000, bodies=0) if r]
    crowded = [r for r in _readings(UwbModel(ANCHORS, seed=2), 3000, bodies=6) if r]
    rms = lambda rs: math.sqrt(statistics.fmean((r.x - 4.5) ** 2 + (r.y - 3.5) ** 2 for r in rs))
    assert rms(crowded) > 1.5 * rms(clear)


def test_uwb_dropout_rate():
    got = _readings(UwbModel(ANCHORS, seed=3), 10000)
    rate = sum(r is None for r in got) / len(got)
    assert 0.02 <= rate <= 0.04


def test_uwb_rate_limit_per_tag():
    model = UwbModel(ANCHORS, seed=4, dropout=0.0)
    assert model.measure("A", 1, 1, 10.0, bodies_between=0) is not None
    assert model.measure("A", 1, 1, 10.05, bodies_between=0) is None   # faster than 5 Hz
    assert model.measure("B", 1, 1, 10.05, bodies_between=0) is not None
    assert model.measure("A", 1, 1, 10.2, bodies_between=0) is not None


def test_uwb_exact_mode_is_exact_undropped_and_undelayed():
    model = UwbModel(ANCHORS, seed=5)
    model.exact = True
    got = _readings(model, 2000, bodies=8)
    assert all(r is not None for r in got)
    assert all((r.x, r.y) == (4.5, 3.5) and r.t_arrive == r.t_measured for r in got)
    assert model.measure("T1", 4.5, 3.5, 1999 * 0.2 + 0.05, bodies_between=0) is None   # still 5 Hz at most
    model.exact = False
    later = [model.measure("T1", 4.5, 3.5, 1000 + i * 0.2, bodies_between=0) for i in range(50)]
    assert any((r.x, r.y) != (4.5, 3.5) for r in later if r)


# ---------------------------------------------------------------- crowd (needs jupedsim)

def _crowd(people: int, seed: int):
    pytest.importorskip("jupedsim")
    from backend.live_crowd import LiveCrowd
    return LiveCrowd(load_venue(), people=people, seed=seed)


def test_crowd_stays_walkable():
    venue = load_venue()
    crowd = _crowd(25, seed=5)
    seen = set()
    for _ in range(300):  # 60 s at dt 0.2
        for tag, x, y in crowd.step(0.2):
            seen.add(tag)
            assert 0 < x < venue.width and 0 < y < venue.depth, (tag, x, y)
            assert not any(o.contains(x, y) for o in venue.obstacles), (tag, x, y)
    assert len(seen) >= 10
    assert all(t.startswith("S") and len(t) == 4 for t in seen)


def test_crowd_visits_booths():
    venue = load_venue()
    crowd = _crowd(12, seed=6)
    early: set[str] = set()
    dwell: dict[tuple[str, str], float] = {}
    best: dict[str, float] = {}
    dt = 0.2
    for i in range(1500):  # 300 s
        for tag, x, y in crowd.step(dt):
            if i * dt <= 60:
                early.add(tag)
            for b in venue.booths:
                inside = b.area.contains(x, y) and not b.table.contains(x, y)
                key = (tag, b.id)
                dwell[key] = dwell.get(key, 0.0) + dt if inside else 0.0
                best[tag] = max(best.get(tag, 0.0), dwell[key])
    assert early
    visited = [t for t in early if best.get(t, 0.0) >= 20.0]
    assert len(visited) >= 0.6 * len(early), (len(visited), len(early))


def test_place_moves_the_agent():
    crowd = _crowd(5, seed=7)
    positions = []
    for _ in range(50):
        positions = crowd.step(0.2)
    tag = positions[0][0]
    crowd.place(tag, 4.5, 2.5)
    after = {t: (x, y) for t, x, y in crowd.step(0.2)}
    assert tag in after
    assert math.hypot(after[tag][0] - 4.5, after[tag][1] - 2.5) < 0.5
    # inside the lecturer's desk -> snapped to the nearest walkable point
    crowd.place(tag, 4.5, 0.7)
    after = {t: (x, y) for t, x, y in crowd.step(0.2)}
    x, y = after[tag]
    assert not any(o.contains(x, y) for o in load_venue().obstacles)
    assert math.hypot(x - 4.5, y - 0.7) < 1.0


def test_set_people_and_reset():
    crowd = _crowd(3, seed=8)
    for _ in range(100):
        crowd.step(0.2)
    crowd.reset()
    tags = [t for t, _, _ in crowd.step(0.2)]
    assert tags and set(tags) <= {"S001", "S002", "S003"}  # room empty, counter restarted (a group of up to 3 may come first)
    for _ in range(150):
        tags = [t for t, _, _ in crowd.step(0.2)]
    assert 1 <= len(tags) <= 3
    crowd.set_people(1)
    for _ in range(600):
        crowd.step(0.2)
    # someone leaving is replaced at the door (the count is of people who are not leaving)
    assert len([a for a in crowd.agents() if a.phase != "leave"]) <= 1


def test_dry_run_cli_outputs_messages():
    pytest.importorskip("jupedsim")
    out = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "live_sim.py"), "--dry-run", "6", "--seed", "1", "--people", "5"],
        capture_output=True, text=True, timeout=60, cwd=ROOT,
    )
    assert out.returncode == 0, out.stderr
    lines = [ln for ln in out.stdout.splitlines() if ln.strip()]
    messages = [IngestMessage.model_validate_json(ln) for ln in lines]
    kinds = {m.kind for m in messages}
    assert kinds == {"simulated", "truth"}
    assert all(m.source == "live-sim" for m in messages)
    assert any(m.kind == "simulated" and m.positions for m in messages)
    assert all(p.t is not None for m in messages if m.kind == "simulated" for p in m.positions)


def _live_sim_module():
    pytest.importorskip("jupedsim")
    import importlib.util
    spec = importlib.util.spec_from_file_location("live_sim", ROOT / "scripts" / "live_sim.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_noise_command_makes_simulated_equal_truth():
    live_sim = _live_sim_module()
    sim = live_sim.LiveSim(load_venue(), people=6, seed=3)
    sim.command({"cmd": "noise", "on": False})
    sim.command({"cmd": "noise", "on": "no"})      # a bad value is ignored
    assert sim.uwb.exact is True
    base = 1000.0
    checked = 0
    for i in range(60):
        msgs = sim.advance(base + (i + 1) * live_sim.SEND_DT)
        truth = {p["tag"]: (p["x"], p["y"]) for m in msgs if m["kind"] == "truth" for p in m["positions"]}
        for m in msgs:
            if m["kind"] == "simulated":
                for p in m["positions"]:
                    assert (p["x"], p["y"]) == truth[p["tag"]]
                    checked += 1
    assert checked > 50
    sim.command({"cmd": "noise", "on": True})
    assert sim.uwb.exact is False


def test_no_noise_flag_starts_exact(capsys):
    live_sim = _live_sim_module()
    assert live_sim.main(["--dry-run", "3", "--seed", "1", "--people", "4", "--no-noise"]) == 0
    rows = [__import__("json").loads(ln) for ln in capsys.readouterr().out.splitlines() if ln.strip()]
    truth = {(p["tag"], p["t"]): (p["x"], p["y"]) for m in rows if m["kind"] == "truth" for p in m["positions"]}
    sims = [p for m in rows if m["kind"] == "simulated" for p in m["positions"]]
    assert sims and all(truth[(p["tag"], p["t"])] == (p["x"], p["y"]) for p in sims)


@pytest.mark.parametrize("hz", [10, 20])
def test_jittered_wall_clock_keeps_the_uwb_rate_per_tag(hz):
    """Live sends wake up with timer jitter; every tag must still get a reading on every UWB tick (each SEND_DT step
    at 20 Hz, every other one at 10 Hz). (Was: every 0.1 s step, when the simulator stepped at 10 Hz.)"""
    live_sim = _live_sim_module()
    sim = live_sim.LiveSim(load_venue(), people=8, seed=9)
    sim.uwb.set_rate(hz)
    sim.uwb.params = dataclasses.replace(sim.uwb.params, p_drop=0.0, burst_per_s=0.0)
    base = 1_000_000.0
    jitter = [0.03, -0.03, 0.02, -0.025, 0.0, 0.029, -0.01, -0.03]  # deterministic, +-30 ms
    truth, measured = [], set()
    for k in range(int(60 / live_sim.SEND_DT)):  # 60 s
        for m in sim.advance(base + (k + 1) * live_sim.SEND_DT + jitter[k % len(jitter)]):
            pairs = {(p.tag, p.t) for p in IngestMessage.model_validate(m).positions}
            (measured.update(pairs) if m["kind"] == "simulated" else truth.append(pairs))
    measured |= {(r.tag, round(r.t_measured, 3)) for r in sim.in_flight}
    every = round(1 / (hz * live_sim.SEND_DT))
    by_tag: dict = {}
    for tag, t in sorted(set().union(*truth), key=lambda p: p[1]):
        by_tag.setdefault(tag, []).append((tag, t))
    expected = {p for ts in by_tag.values() for p in ts[::every]}   # from each tag's first step, every UWB tick
    assert len(expected) > 200
    missing = expected - measured
    assert not missing, sorted(missing)[:5]


def test_grid_time_rebases_after_a_long_stall():
    live_sim = _live_sim_module()
    sim = live_sim.LiveSim(load_venue(), people=1, seed=10)
    dt = live_sim.SEND_DT
    assert sim.grid_time(100.0) == 100.0
    assert sim.grid_time(100.0 + dt + 0.03) == pytest.approx(100.0 + dt)
    assert sim.grid_time(105.0) == 105.0   # fell > 1 s behind: re-based on the wall clock
    assert sim.grid_time(105.0 + dt - 0.01) == pytest.approx(105.0 + dt)


def test_runs_with_different_prefixes_have_disjoint_tags():
    """I1: ids of two simulator runs never overlap, and still fit the ingest tag limit."""
    tags = []
    for prefix in ("Sabc-", "Sabd-"):
        crowd = _crowd_prefixed(prefix)
        seen = set()
        for _ in range(300):
            seen.update(t for t, _, _ in crowd.step(0.2))
        assert seen and all(t.startswith(prefix) for t in seen)
        tags.append(seen)
    assert not tags[0] & tags[1]
    IngestMessage.model_validate({"source": "s", "kind": "simulated", "positions": [
        {"tag": t, "x": 1.0, "y": 1.0} for t in tags[0]]})


def _crowd_prefixed(prefix):
    pytest.importorskip("jupedsim")
    from backend.live_crowd import LiveCrowd
    return LiveCrowd(load_venue(), people=8, seed=3, tag_prefix=prefix)


def test_run_live_survives_exceptions():
    """E6: an exception from advance() or a command is logged; the loop keeps stepping."""
    import asyncio

    import scripts.live_sim as live_sim

    class Boom:
        calls = 0

        def advance(self, now):
            Boom.calls += 1
            raise RuntimeError("jupedsim exploded")

        def take_reviews(self):
            return []

    async def go():
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(live_sim.run_live(Boom(), "ws://127.0.0.1:9/ws/positions/ingest"), timeout=1.3)

    asyncio.run(go())
    assert Boom.calls >= 3


def test_classic_crowd_still_runs():
    pytest.importorskip("jupedsim")
    from backend.live_crowd_classic import ClassicCrowd
    crowd = ClassicCrowd(load_venue(), people=6, seed=1)
    seen = set()
    for _ in range(150):
        seen.update(t for t, _, _ in crowd.step(0.2))
    assert len(seen) >= 4


# ---------------------------------------------------------------- departures (role apps, Task 6)

def test_crowd_reports_who_left_by_the_door():
    pytest.importorskip("jupedsim")
    from backend.live_crowd import LiveCrowd
    crowd = LiveCrowd(load_venue(), people=6, seed=3)
    seen, left = set(), []
    for i in range(int(120 / 0.2)):
        if i == int(30 / 0.2):
            crowd.set_people(0)
        seen |= {t for t, _, _ in crowd.step(0.2)}
        left += crowd.pop_left()
    # everyone who is no longer in the room left by the door (a group member whose leader already left can stay on:
    # existing crowd behaviour, untouched here); nobody is reported twice or while still inside
    gone = seen - set(crowd.people)
    assert gone and set(left) == gone and len(left) == len(set(left))
    assert crowd.pop_left() == []
    crowd.set_people(3)
    for _ in range(50):
        crowd.step(0.2)
    crowd.reset()
    assert crowd.pop_left() == []


def _run_until_left(sim, limit_s=240):
    import time as _t
    base = _t.time()
    msgs = []
    sim.crowd.set_people(4)
    dt = _live_sim_module().SEND_DT
    for i in range(int(limit_s / dt)):
        if i == int(40 / dt):
            sim.crowd.set_people(0)
        batch = sim.advance(base + (i + 1) * dt)
        msgs.append(batch)
        if any(m.get("left") for m in batch) and i > int(40 / dt) and not sim.crowd.people and not sim._pending_left:
            break
    return msgs


def test_left_sent_after_last_in_flight_reading():
    live_sim = _live_sim_module()
    sim = live_sim.LiveSim(load_venue(), people=4, seed=11)
    sends = _run_until_left(sim)
    left_at: dict[str, int] = {}
    for k, batch in enumerate(sends):
        for m in batch:
            IngestMessage.model_validate(m)
            for tag in m.get("left", []):
                assert m["kind"] == "simulated"
                left_at.setdefault(tag, k)
    assert left_at, "nobody was reported as left"
    for tag, k in left_at.items():
        last = max((j for j, batch in enumerate(sends) for m in batch
                    if m["kind"] == "simulated" and any(p["tag"] == tag for p in m["positions"])), default=-1)
        assert last <= k, (tag, last, k)
    assert all("left" not in m or m["kind"] == "simulated" for b in sends for m in b)


def test_reset_drops_pending_left():
    live_sim = _live_sim_module()
    sim = live_sim.LiveSim(load_venue(), people=4, seed=11)
    sim._pending_left = ["S001"]
    sim.command({"cmd": "reset"})
    assert sim._pending_left == []
