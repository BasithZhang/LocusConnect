"""The hub's per-frame logic runs on real time, not on a frame count: the same 5 Hz position stream gives the same
visits, dwell, crowding alerts, air and stats whether the snapshot loop runs at 4 Hz, 10 Hz or 20 Hz (the live rate)."""
import pytest

from backend.attendee import DemoHub, IngestMessage
from backend.attendee_api import FRAME_S
from backend.demo_venue import load_venue
from density_sets import RF6

BOOTH_SPOT = (1.3, 2.8)    # inside EdgeMind AI's presence strip
SEND_S = 0.2               # the simulator's UWB rate: 5 Hz per tag


def stream(t):
    """Positions at time t (seconds from 0): W1 walks in, stands at EdgeMind 12 s, walks away; the RF6 cluster
    stands together from 20 s to 26 s (a crowding alert), then disperses."""
    out = []
    if t < 3:
        out.append(("W1", 4.0, 1.0 + 0.5 * t))
    elif t < 15:
        out.append(("W1", *BOOTH_SPOT))
    else:
        out.append(("W1", min(8.0, 4.0 + 0.6 * (t - 15)), 4.0))
    if 20 <= t < 26:
        out += [(f"D{i}", x, y) for i, (x, y) in enumerate(RF6)]
    elif 26 <= t < 30:
        out += [(f"D{i}", 6.0 + i, 1.5) for i in range(len(RF6))]
    return out


def drive(frame_s, seconds=40.0, t0=1000.0):
    hub = DemoHub(load_venue(), _tmp())
    hub.set_mode("realtime")
    hub.set_density("grid", 2.0)      # RF6 is a group of six: the cell grid sees it, k-NN (k 7) by design does not
    hub.set_noise(False)              # exact positions: the RF6 group teleports 4 m at 26 s, which the tracker would glide
    alerts, n_send = [], 0
    k = 0
    while True:
        t = round(k * frame_s, 9)
        if t > seconds:
            break
        while n_send * SEND_S <= t + 1e-9:          # every 0.2 s reading that has arrived by now
            ts = n_send * SEND_S
            pos = stream(ts)
            if pos:
                hub.ingest(IngestMessage(source="s", kind="actual",
                                         positions=[{"tag": g, "x": x, "y": y} for g, x, y in pos]), t0 + ts)
            n_send += 1
        hub.tick(t0 + t)
        snap = hub.snapshot(t0 + t)
        alerts += [(e["kind"], e["t"] - t0) for e in snap["density"]["events"]]
        k += 1
    return hub, alerts


_dirs = []


def _tmp():
    import tempfile
    from pathlib import Path
    d = tempfile.TemporaryDirectory()
    _dirs.append(d)
    return Path(d.name)


@pytest.fixture(scope="module")
def runs():
    yield {hz: drive(1.0 / hz) for hz in (4, 10, 20)}
    for d in _dirs:
        d.cleanup()


def test_live_rate_is_twenty_hz():
    assert FRAME_S == pytest.approx(0.05)


@pytest.mark.parametrize("fast", [10, 20])
def test_visit_timing_same_at_4_and_10_or_20_hz(runs, fast):
    (h4, _), (h10, _) = runs[4], runs[fast]
    v4 = sorted((v.tag, v.booth_id, v.start - 1000, v.end - 1000) for v in h4.store.visits() if v.end is not None)
    v10 = sorted((v.tag, v.booth_id, v.start - 1000, v.end - 1000) for v in h10.store.visits() if v.end is not None)
    assert len(v4) == len(v10) == 7 and v4[-1][:2] == ("W1", "edgemind")   # W1 at EdgeMind, the cluster at RoboForge
    for a, b in zip(v4, v10):
        assert a[:2] == b[:2]
        assert abs(a[2] - b[2]) <= 0.25 and abs(a[3] - b[3]) <= 0.25   # within one 4 Hz frame
        assert abs((a[3] - a[2]) - (b[3] - b[2])) <= 0.25                # same dwell


@pytest.mark.parametrize("fast", [10, 20])
def test_alert_on_and_off_timing_same_at_4_and_10_or_20_hz(runs, fast):
    (_, a4), (_, a10) = runs[4], runs[fast]
    assert [k for k, _ in a4] == [k for k, _ in a10] == ["alert", "clear"]
    for (_, t4), (_, t10) in zip(a4, a10):
        assert abs(t4 - t10) <= 0.25
    on = a10[0][1] - 20.0
    assert 2.0 <= on <= 2.0 + 0.2 + 0.1 + 1e-6        # ALERT_ON_S after the cluster forms, give or take a frame


@pytest.mark.parametrize("fast", [10, 20])
def test_stats_air_and_dwell_heat_same_at_4_and_10_or_20_hz(runs, fast):
    (h4, _), (h10, _) = runs[4], runs[fast]
    e4, e10 = h4._st.event, h10._st.event
    assert e10.air.co2_ppm == pytest.approx(e4.air.co2_ppm, rel=1e-3)
    assert e10.air.temp_c == pytest.approx(e4.air.temp_c, abs=0.01)
    assert sum(map(sum, e10.occ)) == pytest.approx(sum(map(sum, e4.occ)), rel=0.03)
    assert e10.noise_on_s == pytest.approx(e4.noise_on_s, abs=0.3)
    assert e10.above2_s == pytest.approx(e4.above2_s, abs=0.3)
    g4, g10 = h4._st.heat.grid("W1"), h10._st.heat.grid("W1")
    assert sum(map(sum, g10)) == pytest.approx(sum(map(sum, g4)), rel=0.03)
    assert len(h10.trails()["W1"]) == pytest.approx(len(h4.trails()["W1"]), abs=2)   # thinned to 2 per second


@pytest.mark.parametrize("fast", [10, 20])
def test_dwell_memory_does_not_grow_with_the_rate(runs, fast):
    (h4, _), (h10, _) = runs[4], runs[fast]
    n4, n10 = len(h4._st.heat._dwell["W1"]), len(h10._st.heat._dwell["W1"])
    assert n10 <= n4 * 1.1, (n4, n10)
