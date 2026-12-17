"""Fast-forward (Simulation only): the simulator steps faster than real time and the fog node's clock follows the
simulator's own time, so visits, dwell, alerts, air, stats and the talk clock all run on simulated time."""
import pytest

from backend.attendee import DemoHub, IngestMessage
from backend.demo_venue import load_venue
from backend.sim_clock import SPEEDS, SimClock
from backend.talks import SIM_CLOCK_SPEED
from scripts.live_sim import SEND_DT, LiveSim, run_headless
from test_rate_independence import stream

FRAME_S = 0.1          # the hub's 10 Hz frame loop (wall seconds)


class Wall:
    def __init__(self, t=5000.0):
        self.t = t

    def __call__(self):
        return self.t


# ------------------------------------------------------------------ the clock

def test_speeds():
    assert SPEEDS == (1, 2, 5, 10)


def test_clock_runs_with_the_wall_at_x1():
    w = Wall()
    c = SimClock(wall=w)
    t0 = c.now()
    w.t += 3.0
    assert c.now() == pytest.approx(t0 + 3.0)


def test_clock_follows_the_simulator_when_fast():
    """x5 requested, the simulator manages x5: the clock advances 5 simulated seconds per wall second."""
    w = Wall()
    c = SimClock(wall=w)
    c.set_speed(5)
    t0, sim = c.now(), 100.0
    for _ in range(25):                       # 1 wall second: a 0.2 s step every 0.04 s
        w.t += 0.04
        sim += 0.2
        c.observe(sim)
        c.now()
    assert c.now() - t0 == pytest.approx(5.0, abs=0.25)
    assert c.achieved() == pytest.approx(5.0, rel=0.1)


def test_clock_never_runs_ahead_of_a_slow_simulator():
    """x10 requested but the simulator only manages x4: the clock (and so every stat) runs at x4, not x10."""
    w = Wall()
    c = SimClock(wall=w)
    c.set_speed(10)
    t0, sim = c.now(), 0.0
    for _ in range(40):                       # 2 wall seconds, a step every 0.05 s
        w.t += 0.05
        sim += 0.2
        c.observe(sim)
        c.now()
    assert c.now() - t0 == pytest.approx(8.0, abs=0.3)
    assert c.achieved() == pytest.approx(4.0, rel=0.1)
    st = c.status()
    assert st["requested"] == 10 and st["achieved"] == pytest.approx(4.0, rel=0.1)


def test_clock_is_monotonic_across_speed_changes_and_a_restarted_simulator():
    w = Wall()
    c = SimClock(wall=w)
    c.set_speed(10)
    seen, sim = [c.now()], 50.0
    for i in range(60):
        w.t += 0.02
        sim += 0.2
        if i == 30:
            sim = 0.0                         # a restarted simulator starts its own clock again
        c.observe(sim)
        seen.append(c.now())
    c.set_speed(1)
    for _ in range(10):
        w.t += 0.1
        seen.append(c.now())
    assert all(b >= a for a, b in zip(seen, seen[1:]))


def test_clock_without_a_simulator_runs_at_x1():
    w = Wall()
    c = SimClock(wall=w)
    c.set_speed(10)
    t0 = c.now()
    w.t += 2.0
    assert c.now() - t0 == pytest.approx(2.0)
    assert c.achieved() is None


def test_bad_speed_is_refused():
    c = SimClock()
    for bad in (0, 3, 20, 2.5, True, "5"):
        with pytest.raises(ValueError):
            c.set_speed(bad)


# ------------------------------------------------------------------ the simulator

@pytest.mark.parametrize("speed", [1, 5])
def test_headless_simulator_advances_n_times_wall_time(speed):
    sim = LiveSim(load_venue(), people=4, seed=3)
    sim.set_speed(speed)
    out = run_headless(sim, wall_s=1.5)
    assert out["sim_s"] == pytest.approx(speed * out["wall_s"], rel=0.2)
    assert out["achieved"] == pytest.approx(speed, rel=0.2)


def test_simulator_messages_carry_its_clock_and_obey_the_speed_command():
    sim = LiveSim(load_venue(), people=3, seed=1)
    sim.command({"cmd": "speed", "n": 5})
    assert sim.speed == 5
    sim.command({"cmd": "speed", "n": 7})          # not a speed: ignored
    assert sim.speed == 5
    t0 = 1000.0
    a = sim.advance(t0)
    b = sim.advance(t0 + SEND_DT / 5)              # one step later on the wall clock at x5
    assert all("clock" in m for m in a + b)
    assert b[0]["clock"] - a[0]["clock"] == pytest.approx(SEND_DT)
    IngestMessage.model_validate(b[0])


def test_simulator_clock_continues_after_fast_forward():
    sim = LiveSim(load_venue(), people=2, seed=1)
    sim.set_speed(10)
    t = 1000.0
    for _ in range(50):                            # 10 simulated seconds in 1 wall second
        t += SEND_DT / 10
        last = sim.advance(t)[0]["clock"]
    sim.set_speed(1)
    nxt = sim.advance(t + SEND_DT)[0]["clock"]
    assert nxt - last == pytest.approx(SEND_DT, abs=0.05)     # back on the wall's pace, never jumping back


# ------------------------------------------------------------------ the hub on simulated time

def drive(speed, tmp_path, sim_seconds=40.0):
    """The rate-independence stream, played at `speed`: the simulator sends a 0.2 s step every 0.2/speed wall
    seconds with its clock; the hub frames every 0.1 wall seconds on its own (simulated) clock."""
    w = Wall(9000.0)
    hub = DemoHub(load_venue(), tmp_path)
    hub.set_density("grid", 2.0)      # RF6 is a group of six: the cell grid sees it, k-NN (k 7) by design does not
    hub.set_noise(False)              # exact positions: the RF6 group teleports 4 m at 26 s, which the tracker would glide
    hub.sim_clock = SimClock(wall=w)
    hub.set_speed(speed)
    sim0 = 100.0
    step_wall = SEND_DT / speed
    n_steps = int(round(sim_seconds / SEND_DT))
    alerts, k, next_frame = [], 0, w.t + FRAME_S
    t_start = hub.now()
    hub.tick(t_start)
    for k in range(n_steps + 1):
        w.t += step_wall
        ts = k * SEND_DT
        pos = stream(ts)
        msg = IngestMessage(source="live-sim", kind="simulated", clock=sim0 + ts,
                            positions=[{"tag": g, "x": x, "y": y, "t": sim0 + ts} for g, x, y in pos])
        hub.ingest(msg, hub.now())
        while w.t >= next_frame - 1e-9:
            now = hub.now()
            hub.tick(now)
            snap = hub.snapshot(now)
            alerts += [(e["kind"], e["t"] - t_start) for e in snap["density"]["events"]]
            next_frame += FRAME_S
    return hub, alerts, t_start


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    return {s: drive(s, tmp_path_factory.mktemp(f"x{s}")) for s in (1, 5, 10)}


def test_sim_time_elapsed_matches_at_every_speed(runs):
    for s, (hub, _, t0) in runs.items():
        assert hub.now() - t0 == pytest.approx(40.0, abs=0.6), s


def test_dwell_is_counted_once_in_simulated_seconds(runs):
    """W1 stands at EdgeMind for 12 simulated seconds at every speed (not 12 / N, not 12 x N)."""
    def visits(hub):
        return sorted((v.tag, v.booth_id, v.end - v.start) for v in hub.store.visits() if v.end is not None)

    base = visits(runs[1][0])
    w1 = [d for tag, b, d in base if tag == "W1" and b == "edgemind"]
    assert len(w1) == 1 and 8.0 <= w1[0] <= 16.0, base
    for s in (5, 10):
        vs = visits(runs[s][0])
        assert [v[:2] for v in vs] == [v[:2] for v in base], s
        for a, b in zip(vs, base):
            assert a[2] == pytest.approx(b[2], abs=1.2), (s, a, b)


def test_alert_timing_scales_with_simulated_time(runs):
    for s, (_, alerts, _) in runs.items():
        kinds = [k for k, _ in alerts]
        assert kinds == ["alert", "clear"], (s, alerts)
        on = alerts[0][1]
        assert on == pytest.approx(22.0, abs=1.3), s      # the cluster forms at 20 s, alerts 2 s later


def test_stats_and_air_scale_without_double_counting(runs):
    e1 = runs[1][0]._st.event
    for s in (5, 10):
        e = runs[s][0]._st.event
        assert sum(map(sum, e.occ)) == pytest.approx(sum(map(sum, e1.occ)), rel=0.08), s
        assert e.air.co2_ppm == pytest.approx(e1.air.co2_ppm, rel=0.01), s
        assert e.noise_on_s == pytest.approx(e1.noise_on_s, abs=1.2), s
        assert e.above2_s == pytest.approx(e1.above2_s, abs=1.2), s


def test_snapshot_reports_requested_and_achieved_speed(runs):
    hub = runs[5][0]
    snap = hub.snapshot(hub.now())
    assert snap["speed"]["requested"] == 5
    assert snap["speed"]["achieved"] == pytest.approx(5.0, rel=0.15)


def test_talk_clock_multiplies_with_the_fast_forward(runs):
    """The Startup Alley day clock runs SIM_CLOCK_SPEED event seconds per simulated second, so at x5 it runs
    4 x 5 = 20 event seconds per wall second; the frame says so for the panels that interpolate."""
    for s, (hub, _, t0) in runs.items():
        day = hub.day_clock(hub.now())
        tt = hub.timetable
        assert day["day_s"] == pytest.approx(tt.day_start_s + 40.0 * SIM_CLOCK_SPEED, abs=4.0), s
        assert day["speed"] == pytest.approx(SIM_CLOCK_SPEED * s, rel=0.15), s


def test_realtime_is_always_x1(tmp_path):
    hub = DemoHub(load_venue(), tmp_path)
    hub.set_speed(5)
    hub.set_mode("realtime")
    assert hub.speed == 1
    with pytest.raises(ValueError):
        hub.set_speed(5)
    assert {"cmd": "speed", "n": 1} in hub.commands
    hub.set_mode("simulation")
    assert hub.speed == 1


def test_role_frames_say_the_simulation_speed(tmp_path):
    from backend.roles import attendee_frame, exhibitor_frame
    hub = DemoHub(load_venue(), tmp_path)
    hub.set_speed(10)
    snap = hub.snapshot(hub.now())
    assert attendee_frame(snap, None, None)["speed"] == 10
    assert exhibitor_frame(snap, "edgemind", [], None)["speed"] == 10
    hub.set_speed(1)
    snap = hub.snapshot(hub.now())
    assert attendee_frame(snap, None, None)["speed"] == 1
