"""The fog node's display tracker (backend/uwb_tracker.py): outliers gated, Kalman-smoothed, dropouts bridged for at
most BRIDGE_S, kept out of walls and tables. With noise On the dots and the crowd density use it; presence, stats and
recordings use the raw fixes."""
import math
import random

import pytest

from backend import uwb_tracker as ut
from backend.attendee import DemoHub, IngestMessage
from backend.demo_venue import load_venue
from backend.uwb_tracker import DisplayTracker


def walker(t):
    return 2.0 + 1.0 * t, 3.5      # 1 m/s along the aisle


def test_single_outliers_are_dropped_and_the_track_stays_on_the_walker():
    tr, rng = DisplayTracker(9.0, 7.0), random.Random(1)
    worst = 0.0
    for k in range(40):
        t = k * 0.1
        x, y = walker(t)
        if k % 7 == 3:                                   # a 0.6-0.9 m UWB outlier every 0.7 s (smaller ones may pass, down-weighted)
            a, m = rng.uniform(0, 2 * math.pi), rng.uniform(0.6, 0.9)
            assert not tr.add("A", x + m * math.cos(a), y + m * math.sin(a), t)
        else:
            assert tr.add("A", x + rng.gauss(0, 0.03), y + rng.gauss(0, 0.03), t)
        if k >= 5:
            e = tr.estimate("A", t)
            worst = max(worst, math.dist(e[:2], (x, y)))
    assert worst < 0.2, worst


def test_a_dropout_is_bridged_for_at_most_bridge_s_then_the_dot_stands():
    tr = DisplayTracker(9.0, 7.0)
    for k in range(30):
        tr.add("A", *walker(k * 0.1), k * 0.1)
    last = 2.9
    xs = [tr.estimate("A", last + h)[0] for h in (0.1, 0.3, ut.BRIDGE_S, 1.0, 2.0)]
    assert xs[0] < xs[1] < xs[2]                                   # carries on while bridging ...
    assert xs[2] == pytest.approx(xs[3]) == pytest.approx(xs[4])    # ... then stands still
    assert xs[2] - walker(last)[0] <= 1.0 * (ut.PREDICT_S + ut.FADE_S) + 0.05   # never flung far
    assert tr.estimate("A", last + 1.0)[2:] == (0.0, 0.0)


def test_a_step_input_is_followed_without_overshoot_and_bounded_speed():
    """A person standing at x=2 who then stands at x=3 (a jump in the fixes): the estimate moves over, never past."""
    tr = DisplayTracker(9.0, 7.0)
    for k in range(20):
        tr.add("A", 2.0, 3.5, k * 0.1)
    xs = []
    for k in range(20, 60):
        tr.add("A", 3.0, 3.5, k * 0.1)
        xs.append(tr.estimate("A", k * 0.1)[0])
    assert max(xs) <= 3.0 + 0.02                                   # no overshoot
    assert xs[-1] == pytest.approx(3.0, abs=0.05)                  # gets there (re-initialised on agreeing fixes)


def test_the_estimate_never_goes_through_a_wall_or_a_table():
    v = load_venue()
    tr = DisplayTracker(v.width, v.depth, v.obstacles)
    for k in range(20):                                            # walks at the right wall at 1.5 m/s, then lost
        tr.add("A", 7.5 + 1.5 * k * 0.05, 3.5, k * 0.05)
    x, y, *_ = tr.estimate("A", 0.95 + ut.BRIDGE_S)
    assert x <= v.width - ut.EDGE_M + 1e-9
    o = v.obstacles[0]
    for px, py in [((o.x0 + o.x1) / 2, (o.y0 + o.y1) / 2), (o.x0 + 0.01, o.y0 + 0.01)]:
        cx, cy = tr.clamp(px, py)
        assert not (o.x0 - ut.EDGE_M < cx < o.x1 + ut.EDGE_M and o.y0 - ut.EDGE_M < cy < o.y1 + ut.EDGE_M)


def test_reentry_far_away_restarts_the_track_after_agreeing_fixes():
    tr = DisplayTracker(9.0, 7.0)
    for k in range(10):
        tr.add("A", 2.0, 2.0, k * 0.1)
    ok = [tr.add("A", 6.0, 5.0, 1.0 + k * 0.1) for k in range(1, 5)]
    assert ok[0] is False                                          # one far fix is an outlier ...
    assert math.dist(tr.estimate("A", 1.4)[:2], (6.0, 5.0)) < 0.05  # ... agreeing ones mean the person is there


def _hub(tmp_path):
    hub = DemoHub(load_venue(), tmp_path)
    hub.set_mode("realtime")
    hub.set_sources(True, True)
    return hub


def _send(hub, kind, tag, x, y, t):
    hub.ingest(IngestMessage(source="trk", kind=kind, positions=[{"tag": tag, "x": x, "y": y, "t": t}]), t)


def test_hub_sends_the_estimate_with_noise_on_and_density_uses_it_too(tmp_path):
    # Changed on purpose: density used the raw fix, so one outlier could make or break a crowd and keep restarting
    # an alert's 2 s timer. With noise On it now uses the tracked estimate; presence and stats keep the raw fix.
    hub = _hub(tmp_path)
    for k in range(10):
        _send(hub, "simulated", "S1", 3.0, 3.0, 100 + k * 0.1)
    _send(hub, "simulated", "S1", 3.8, 3.0, 101.0)                 # an outlier: the newest raw fix
    hub.tick(101.0)
    tag = next(t for t in hub.snapshot(101.0)["tags"] if t["tag"] == "S1")
    assert tag["x"] == 3.8                                         # the raw reading is still shown (faint dot) ...
    assert abs(tag["ex"] - 3.0) < 0.05                             # ... the dot is the tracked estimate
    assert hub.fixes(101.0)["S1"].x == 3.8                         # presence and stats get the raw fix
    (x, y), = hub._density_points(hub.fixes(101.0))
    assert abs(x - 3.0) < 0.05                                     # density gets the estimate


def test_hub_density_uses_exact_positions_with_noise_off(tmp_path):
    hub = _hub(tmp_path)
    hub.set_noise(False)
    _send(hub, "simulated", "S1", 3.8, 3.0, 100.0)
    hub.tick(100.0)
    assert hub._density_points(hub.fixes(100.0)) == [(3.8, 3.0)]


def test_hub_noise_off_draws_every_tag_exactly(tmp_path):
    hub = _hub(tmp_path)
    hub.set_noise(False)
    for k in range(5):
        _send(hub, "simulated", "S1", 3.0 + 0.1 * k, 3.0, 100 + k * 0.05)
        _send(hub, "actual", "K1", 5.0, 3.0, 100 + k * 0.05)
    hub.tick(100.2)
    tags = {t["tag"]: t for t in hub.snapshot(100.2)["tags"]}
    assert "ex" not in tags["S1"] and tags["S1"]["x"] == pytest.approx(3.4)   # exact truth, as sent
    assert "ex" not in tags["K1"]                                  # test tags are "actual" too: exact with noise Off


def test_followed_trail_has_a_smooth_version_from_the_tracker(tmp_path):
    hub = _hub(tmp_path)
    hub.set_follow("S1")
    for k in range(40):
        t = 100 + k * 0.1
        _send(hub, "simulated", "S1", 2.0 + 0.5 * k * 0.1, 3.0, t)
        hub.tick(t)
    hub._grid_sent = None
    f = hub.snapshot(104.0)["heat"]["followed"]
    assert len(f["path_smooth"]) >= 6 and len(f["path"]) >= 6


def test_hub_uwb_rate_setting(tmp_path):
    hub = _hub(tmp_path)
    assert hub.snapshot(1.0)["uwb_rate"] == 10
    hub.set_uwb_rate(20)
    assert hub.commands[-1] == {"cmd": "uwb_rate", "hz": 20} and hub.snapshot(1.0)["uwb_rate"] == 20
    for bad in (5, 15, True):
        with pytest.raises(ValueError):
            hub.set_uwb_rate(bad)


def test_live_sim_obeys_the_uwb_rate_command():
    import importlib
    ls = importlib.import_module("scripts.live_sim")
    sim = ls.LiveSim(load_venue(), people=3, seed=4)
    sim.command({"cmd": "uwb_rate", "hz": 20})
    assert sim.uwb.period == pytest.approx(0.05)
    sim.command({"cmd": "uwb_rate", "hz": 7})          # ignored
    assert sim.uwb.period == pytest.approx(0.05)
