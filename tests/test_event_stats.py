import math
import random
from types import SimpleNamespace

import pytest

from backend import event_stats
from backend.demo_venue import load_venue
from backend.event_stats import EventStats
from backend.presence import PresenceEvent

STEP = 0.25


def F(kind, x, y):
    return SimpleNamespace(kind=kind, x=x, y=y)


def drive(stats, t0, seconds, where, at=lambda tag: None, events=lambda t: [], noise=True):
    """Call observe every STEP from t0 for `seconds`; where(t) -> {tag: (x, y)}. Returns (last t, left tags)."""
    left, t = [], t0
    for i in range(int(round(seconds / STEP))):
        t = t0 + i * STEP
        fixes = {k: F("actual", x, y) for k, (x, y) in where(t).items()}
        left += stats.observe(t, fixes, events(t), at, noise)
    return t, left


@pytest.fixture
def venue():
    return load_venue()


def test_attendance_now_so_far_peak(venue):
    s = EventStats(venue, 0.0)
    three = {"a": (3.0, 1.5), "b": (6.5, 1.5), "c": (5.0, 5.5)}
    t, _ = drive(s, 0.0, 20, lambda t: three)
    t, _ = drive(s, 20.0, 10, lambda t: {"a": (3.0, 1.5)})
    att = s.live(t)["attendance"]
    assert (att["now"], att["so_far"], att["peak"]) == (1, 3, 3)
    assert 0 <= att["peak_t"] < 20
    assert att["avg_visit_s"] > 0


def test_entries_and_exits_per_minute(venue):
    s = EventStats(venue, 0.0)
    t, _ = drive(s, 0.0, 58.25, lambda t: {"a": (5.0, 5.0), "b": (1.0, 0.6)})
    t, left = drive(s, 58.25, 12, lambda t: {"a": (5.0, 5.0)})
    assert left == ["b"]
    assert s.live(t)["flows"]["per_min"] == [[0, 2, 0], [1, 0, 1]]


def test_leave_near_door_after_five_quiet_seconds(venue):
    s = EventStats(venue, 0.0)
    t, _ = drive(s, 0.0, 10, lambda t: {"d": (1.0, 0.6)})
    assert t == 9.75
    assert s.observe(t + 4.9, {}, [], lambda tag: None, True) == []
    assert s.observe(t + 5.0, {}, [], lambda tag: None, True) == ["d"]
    assert s.people["d"].left_at == pytest.approx(t + 5.0)
    assert s.observe(t + 6.0, {}, [], lambda tag: None, True) == []


def test_quiet_far_from_door_never_leaves(venue):
    s = EventStats(venue, 0.0)
    t, _ = drive(s, 0.0, 5, lambda t: {"q": (6.0, 5.0)})
    _, left = drive(s, t + STEP, 60, lambda t: {})
    assert left == [] and s.people["q"].left_at is None


def test_mark_left_is_immediate_once(venue):
    s = EventStats(venue, 0.0)
    drive(s, 0.0, 2, lambda t: {"m": (4.0, 2.0)})
    assert s.mark_left("m", 3.0) is True
    assert s.mark_left("m", 3.5) is False
    assert s.mark_left("nobody", 3.5) is False
    assert s.people["m"].left_at == 3.0


def test_late_fix_after_left_does_not_bring_person_back(venue):
    s = EventStats(venue, 0.0)
    drive(s, 0.0, 2, lambda t: {"m": (4.0, 2.0)})
    s.mark_left("m", 2.0)
    # the last reading arrived before the left report: still fresh for a moment, but it is not a return
    s.observe(2.25, {"m": SimpleNamespace(kind="simulated", x=4.0, y=2.0, age=0.5)}, [], lambda tag: None, True)
    assert s.people["m"].left_at == 2.0
    s.observe(3.0, {"m": SimpleNamespace(kind="simulated", x=4.0, y=2.0, age=0.0)}, [], lambda tag: None, True)
    assert s.people["m"].left_at is None


def test_stoppers_and_passers(venue):
    s = EventStats(venue, 0.0)

    def where(t):
        ax = 2.8 if t < 20 else 2.8 + 0.2 * (t - 20)
        ay = 1.0 + 0.1 * min(t, 20)
        return {"A": (ax, ay), "B": (1.3, 2.8)}

    at = lambda tag: "edgemind" if tag == "B" else None  # noqa: E731
    events = lambda t: [PresenceEvent("arrive", "B", "edgemind", t)] if t == 4.0 else []  # noqa: E731
    t, _ = drive(s, 0.0, 36, where, at=at, events=events)
    b = s.booths["edgemind"]
    assert (b.stoppers, b.passers) == (1, 1)
    row = next(r for r in s.live(t)["booths"] if r["id"] == "edgemind")
    assert row["conversion"] == pytest.approx(0.5) and row["visits"] == 1 and row["now"] == 1


def test_avg_dwell_and_bins(venue):
    s = EventStats(venue, 0.0)
    none = lambda tag: None  # noqa: E731
    s.observe(0.0, {}, [PresenceEvent("arrive", k, "edgemind", 0.0) for k in "XYZ"], none, True)
    s.observe(20.0, {}, [PresenceEvent("leave", "X", "edgemind", 20.0)], none, True)
    s.observe(50.0, {}, [PresenceEvent("leave", "Y", "edgemind", 50.0)], none, True)
    s.observe(300.0, {}, [PresenceEvent("leave", "Z", "edgemind", 300.0)], none, True)
    row = s.booth_live("edgemind", 300.0)
    assert row["avg_dwell_s"] == pytest.approx(123.3, abs=0.05)
    assert [n for _, n in s.booths["edgemind"].bins()] == [1, 1, 0, 0, 1]
    assert [label for label, _ in s.booths["edgemind"].bins()][-1] == "240 s +"


def test_queue_only_beside_a_full_booth(venue, monkeypatch):
    at = lambda tag: "edgemind" if tag == "P" else None  # noqa: E731
    where = lambda t: {"P": (1.3, 2.8), "Q": (2.3, 2.8)}  # noqa: E731  Q is 0.5 m outside the strip
    monkeypatch.setattr(event_stats, "booth_capacity", lambda b: 1)
    s = EventStats(venue, 0.0)
    t, _ = drive(s, 0.0, 3, where, at=at)
    assert s.booth_live("edgemind", t)["queue"] == 1
    monkeypatch.setattr(event_stats, "booth_capacity", lambda b: 5)
    s = EventStats(venue, 0.0)
    t, _ = drive(s, 0.0, 3, where, at=at)
    assert s.booth_live("edgemind", t)["queue"] == 0


def test_walking_speed_from_one_second_windows(venue):
    s = EventStats(venue, 0.0)
    drive(s, 0.0, 10, lambda t: {"w": (0.5 + t, 1.5)})
    mode = max(s.speed_hist, key=s.speed_hist.get)
    assert mode in (4, 5)


def test_distance_ignores_jitter(venue):
    rng = random.Random(1)
    s = EventStats(venue, 0.0)
    drive(s, 0.0, 60, lambda t: {"j": (5.0 + rng.uniform(-0.1, 0.1), 5.0 + rng.uniform(-0.1, 0.1))})
    assert s.people["j"].distance_m == 0
    s = EventStats(venue, 0.0)
    drive(s, 0.0, 4.25, lambda t: {"w": (2.0 + t, 1.5)})
    assert 3.5 <= s.people["w"].distance_m <= 4.5


def test_groups_from_pairs(venue):
    s = EventStats(venue, 0.0)
    drive(s, 0.0, 30, lambda t: {"a": (1.0 + 0.4 * t, 1.5), "b": (1.0 + 0.4 * t, 2.1), "c": (8.0, 6.5 - 0.15 * t)})
    assert s.groups() == [["a", "b"]]


def test_person_time_at_booths(venue):
    s = EventStats(venue, 0.0)

    def events(t):
        if t == 10.0:
            return [PresenceEvent("arrive", "v", "edgemind", 10.0)]
        if t == 40.0:
            return [PresenceEvent("leave", "v", "edgemind", 40.0)]
        return []

    t, _ = drive(s, 0.0, 50, lambda t: {"v": (1.3, 2.8)}, events=events)
    assert s.people["v"].time_at(t)["edgemind"] == pytest.approx(30.0)


def test_frozen_ignores_updates(venue):
    s = EventStats(venue, 0.0)
    t, _ = drive(s, 0.0, 5, lambda t: {"a": (3.0, 1.5)})
    s.freeze(t, by="end")
    assert (s.ended, s.ended_by) == (t, "end")
    before = s.live(t)
    drive(s, t + STEP, 5, lambda t: {"a": (3.0, 1.5), "b": (5.0, 5.0)})
    after = s.live(t)
    assert before["attendance"] == after["attendance"] and s.so_far() == 1


def test_group_detection_matches_sim_groups(venue):
    pytest.importorskip("jupedsim")
    from backend.live_crowd import LiveCrowd
    crowd = LiveCrowd(load_venue(), people=30, seed=5)
    s = EventStats(venue, 0.0)
    together: dict[tuple[str, str], float] = {}
    t = 0.0
    for i in range(int(180 / STEP)):
        t = i * STEP
        pos = crowd.step(STEP)
        s.observe(t, {k: F("simulated", x, y) for k, x, y in pos}, [], lambda tag: None, False)
        here = {k for k, _, _ in pos}
        for leader, members in crowd.groups().items():
            for m in members:
                if leader in here and m in here:
                    key = tuple(sorted((leader, m)))
                    together[key] = together.get(key, 0.0) + STEP
    pairs = [p for p, sec in together.items() if sec >= 30]
    assert pairs, "the simulated crowd formed no lasting groups"
    found = s.groups()
    hit = sum(1 for a, b in pairs if any(a in g and b in g for g in found))
    assert hit / len(pairs) >= 0.6, (hit, len(pairs), found)
