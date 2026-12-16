from backend.demo_venue import Booth, DemoVenue, PresenceRules, Rect, load_venue
from backend.presence import PresenceTracker

HZ = 0.2  # 5 Hz


def run(tr, tag, pts_fn, t0, t1, kind="actual"):
    """Feed updates at 5 Hz; pts_fn(t) -> (x, y) or (None, None). Returns all events."""
    events = []
    n = int(round((t1 - t0) / HZ))
    for i in range(n + 1):
        t = t0 + i * HZ
        x, y = pts_fn(t)
        events += tr.update(tag, kind, x, y, t)
    return events


def test_arrives_after_4_s_inside_the_strip():
    tr = PresenceTracker(load_venue())
    ev = run(tr, "a", lambda t: (1.3, 2.8), 100.0, 103.8)
    assert ev == [] and tr.at_booth("a") is None
    ev = run(tr, "a", lambda t: (1.3, 2.8), 104.0, 106.0)
    assert [(e.kind, e.booth_id) for e in ev] == [("arrive", "edgemind")]
    assert ev[0].t >= 104.0 - 1e-9 and ev[0].tag == "a"
    assert tr.at_booth("a") == "edgemind"


def test_leaves_only_after_3_s_more_than_0_5_m_outside():
    tr = PresenceTracker(load_venue())
    run(tr, "a", lambda t: (1.3, 2.8), 0.0, 5.0)
    assert tr.at_booth("a") == "edgemind"
    # 0.3 m outside (x = 1.8 + 0.3) for 10 s: still there
    ev = run(tr, "a", lambda t: (2.1, 2.8), 5.2, 15.0)
    assert ev == [] and tr.at_booth("a") == "edgemind"
    # 1.0 m outside: leave at the first update >= 3 s later
    ev = run(tr, "a", lambda t: (2.8, 2.8), 15.2, 20.0)
    assert [e.kind for e in ev] == ["leave"]
    assert ev[0].t >= 15.2 + 3.0 - 1e-9 and ev[0].t < 15.2 + 3.0 + HZ + 1e-9
    assert ev[0].booth_id == "edgemind" and tr.at_booth("a") is None


def test_noise_between_two_booths_does_not_flicker():
    tr = PresenceTracker(load_venue())
    flip = lambda t: (1.3, 5.4) if int(round(t / HZ)) % 2 == 0 else (2.2, 5.4)  # in / 0.4 m out
    ev = run(tr, "a", flip, 0.0, 60.0)
    assert [e.kind for e in ev] == ["arrive"]
    assert ev[0].booth_id == "roboforge"


def _two_area_venue():
    mk = lambda i, area: Booth(i, i, "c", "C", "", [], "", Rect(0, 0, 0.1, 0.1), area)
    return DemoVenue(
        "t", 9, 7, (0, 0), [], [mk("a", Rect(0, 0, 4, 4)), mk("b", Rect(3, 0, 8, 4))], [],
        presence=PresenceRules(),
    )


def test_deepest_area_wins_when_in_two():
    tr = PresenceTracker(_two_area_venue())
    # x=3.8 is inside both; depth in a = 0.2, in b = 0.8
    ev = run(tr, "t", lambda t: (3.8, 2.0), 0.0, 5.0)
    assert [(e.kind, e.booth_id) for e in ev] == [("arrive", "b")]


def test_no_fix_counts_as_outside_for_leaving():
    tr = PresenceTracker(load_venue())
    run(tr, "a", lambda t: (1.3, 2.8), 0.0, 5.0)
    ev = run(tr, "a", lambda t: (None, None), 5.2, 7.8)
    assert ev == [] and tr.at_booth("a") == "edgemind"
    ev = run(tr, "a", lambda t: (None, None), 8.0, 9.0)
    assert [e.kind for e in ev] == ["leave"]


def test_has_visited_includes_visit_in_progress_and_after_leaving():
    tr = PresenceTracker(load_venue())
    assert not tr.has_visited("a", "edgemind")
    run(tr, "a", lambda t: (1.3, 2.8), 0.0, 5.0)
    assert tr.has_visited("a", "edgemind")
    vs = tr.visits()
    assert len(vs) == 1 and vs[0].end is None and vs[0].kind == "actual"
    run(tr, "a", lambda t: (4.0, 1.0), 5.2, 10.0)
    assert tr.has_visited("a", "edgemind") and not tr.has_visited("b", "edgemind")
    assert not tr.has_visited("a", "roboforge")
    vs = tr.visits()
    assert len(vs) == 1 and vs[0].end is not None and vs[0].end > vs[0].start
    tr.reset()
    assert tr.visits() == [] and tr.at_booth("a") is None


def test_can_arrive_at_another_booth_after_leaving():
    tr = PresenceTracker(load_venue())
    run(tr, "a", lambda t: (1.3, 2.8), 0.0, 5.0)
    run(tr, "a", lambda t: (1.3, 5.4), 5.2, 14.0)
    assert tr.at_booth("a") == "roboforge"
    assert [v.booth_id for v in tr.visits()] == ["edgemind", "roboforge"]


def test_point_on_island_table_is_not_in_the_island_area():
    tr = PresenceTracker(load_venue())
    ev = run(tr, "a", lambda t: (4.5, 3.6), 0.0, 10.0)  # on the table
    assert ev == [] and tr.at_booth("a") is None
    ev = run(tr, "a", lambda t: (4.5, 2.7), 10.2, 15.0)  # strip above the table
    assert [(e.kind, e.booth_id) for e in ev] == [("arrive", "startup")]
