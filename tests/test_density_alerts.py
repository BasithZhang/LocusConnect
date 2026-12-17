import pytest

from backend.density import Hotspot
from backend.density_alerts import AlertTracker

DT = 0.25


def H(x, y):
    return Hotspot(x, y, 3, 3.0, ((x - 0.5, y - 0.5), (x + 0.5, y - 0.5), (x + 0.5, y + 0.5), (x - 0.5, y + 0.5)))


def frames(t0, t1):
    n = int(round((t1 - t0) / DT))
    return [round(t0 + i * DT, 3) for i in range(n + 1)]


def run(tr, times, spots):
    out = []
    for t in times:
        out += tr.update(t, spots(t) if callable(spots) else spots)
    return out


def test_alerts_after_two_seconds():
    tr = AlertTracker()
    ev = run(tr, frames(0, 4.0), [H(5, 5)])
    assert [e.kind for e in ev] == ["alert"] and ev[0].t == 2.0
    assert len(tr.alerting()) == 1


def test_clears_after_three_seconds():
    tr = AlertTracker()
    run(tr, frames(0, 4.75), [H(5, 5)])
    ev = run(tr, frames(5.0, 9.0), [])
    assert [(e.kind, e.t) for e in ev] == [("clear", 7.75)]
    assert tr.episodes[0].end == 4.75 and tr.alerting() == []


def test_short_gap_keeps_alert():
    tr = AlertTracker()
    ev = run(tr, frames(0, 3.0), [H(5, 5)])
    ev += run(tr, frames(3.25, 5.0), [])                # 2.0 s without the hotspot
    ev += run(tr, frames(5.25, 6.0), [H(5, 5)])
    assert [e.kind for e in ev] == ["alert"]
    assert [t.id for t in tr.alerting()] == [ev[0].id]


def test_pending_survives_a_short_gap():
    # UWB noise can dip a real crowd under the threshold for a frame: the 2 s on-timer does not start again
    tr = AlertTracker()
    ev = run(tr, frames(0, 1.5), [H(5, 5)])
    ev += tr.update(1.75, [])
    ev += run(tr, frames(2.0, 5.0), [H(5, 5)])
    assert [(e.kind, e.t) for e in ev] == [("alert", 2.0)]


def test_pending_drops_on_gap():
    tr = AlertTracker()
    ev = run(tr, frames(0, 1.5), [H(5, 5)])
    ev += run(tr, frames(1.75, 2.25), [])               # 0.75 s without it: longer than GAP_S
    ev += run(tr, frames(2.5, 5.0), [H(5, 5)])
    assert [(e.kind, e.t) for e in ev] == [("alert", 4.5)]


def test_reference_tracker_has_no_grace():
    from backend.density_score import reference_tracker
    tr = reference_tracker()
    ev = run(tr, frames(0, 1.5), [H(5, 5)])
    ev += tr.update(1.75, [])
    ev += run(tr, frames(2.0, 5.0), [H(5, 5)])
    assert [(e.kind, e.t) for e in ev] == [("alert", 4.0)]


def test_split_crowd_raises_one_alert():
    tr = AlertTracker()
    ev = run(tr, frames(0, 4.0), lambda t: [H(5, 5)] + ([H(5.8, 5)] if int(t * 4) % 2 else []))
    assert [e.kind for e in ev] == ["alert"]


def test_drift_matches_jump_does_not():
    tr = AlertTracker()
    ev = run(tr, frames(0, 3.0), lambda t: [H(0.5 + 4 * t, 3)])   # 1.0 m per 0.25 s frame
    assert [e.kind for e in ev] == ["alert"] and len({e.id for e in ev}) == 1
    first = ev[0].id
    x_last = 0.5 + 4 * 3.0
    ev2 = run(tr, frames(3.25, 7.0), [H(x_last + 2.0, 3)])          # a 2.0 m jump: a new track
    alerts = [e for e in ev2 if e.kind == "alert"]
    clears = [e for e in ev2 if e.kind == "clear"]
    assert alerts and alerts[0].id != first
    assert [(c.id, c.t) for c in clears] == [(first, 6.0)]


def test_two_hotspots_two_tracks():
    tr = AlertTracker()
    ev = run(tr, frames(0, 2.5), [H(2, 2), H(6, 2)])
    alerts = [e for e in ev if e.kind == "alert"]
    assert len(alerts) == 2 and alerts[0].id != alerts[1].id


def test_reference_mode():
    tr = AlertTracker(on_s=2.0, off_s=0.0)
    ev = run(tr, frames(0, 3.0), [H(5, 5)])
    ev += tr.update(3.25, [])
    assert [(e.kind, e.t) for e in ev] == [("alert", 2.0), ("clear", 3.25)]
    (e,) = tr.episodes
    assert (e.onset, e.start, e.end, len(e.samples)) == (0.0, 2.0, 3.0, 13)


def test_reset_is_silent():
    tr = AlertTracker()
    run(tr, frames(0, 3.0), [H(5, 5)])
    tr.reset()
    assert tr.update(3.25, []) == [] and tr.alerting() == [] and tr.episodes == []


def test_finish_closes_open_episodes():
    tr = AlertTracker()
    run(tr, frames(0, 3.0), [H(5, 5)])
    tr.finish(3.0)
    assert tr.episodes[0].end == pytest.approx(3.0)
