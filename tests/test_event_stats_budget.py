import random
import statistics
import time
from types import SimpleNamespace

from backend.demo_venue import load_venue
from backend.density import make_method
from backend.density_geom import Room
from backend.event_stats import EventStats

N = 75   # Crowded at the default Max people (100)


def test_stats_frame_within_budget_at_crowded_level():
    """10 ms per frame at 75 people (Crowded at the default Max people; was 60, the old people limit)."""
    venue = load_venue(); stats = EventStats(venue, 0.0)
    res = make_method("grid", Room.from_venue(venue))
    rng = random.Random(4); pos = {f"S{i:03d}": [rng.uniform(1, 8), rng.uniform(1, 6)] for i in range(N)}

    def frame(t):
        for p in pos.values():
            p[0] = min(8.5, max(0.5, p[0] + rng.uniform(-0.2, 0.2))); p[1] = min(6.5, max(0.5, p[1] + rng.uniform(-0.2, 0.2)))
        fixes = {k: SimpleNamespace(kind="simulated", x=x, y=y) for k, (x, y) in pos.items()}
        r = res.analyze([(f.x, f.y) for f in fixes.values()], 2.0)       # not timed: plan 3's own 20 ms budget
        t0 = time.perf_counter()
        stats.observe(t, fixes, [], lambda tag: None, True); stats.on_density(t, r, [], "grid", 2.0); stats.live(t)
        return (time.perf_counter() - t0) * 1000
    for i in range(40): frame(i * 0.25)
    ms = [frame(10 + i * 0.25) for i in range(50)]
    assert statistics.median(ms) <= 10.0, sorted(ms)


def test_stats_and_role_frames_within_budget_at_crowded_level(tmp_path):
    from backend.attendee import DemoHub, IngestMessage
    from backend.roles import attendee_frame, exhibitor_frame, room_view
    venue = load_venue(); stats = EventStats(venue, 0.0)
    room = Room.from_venue(venue)
    res = make_method("grid", room)
    rng = random.Random(4); pos = {f"S{i:03d}": [rng.uniform(1, 8), rng.uniform(1, 6)] for i in range(N)}
    hub = DemoHub(venue, tmp_path)
    hub.ingest(IngestMessage(source="s", kind="simulated",
                             positions=[{"tag": k, "x": x, "y": y} for k, (x, y) in pos.items()]), 1.0)
    hub.tick(1.0)
    snap = hub.snapshot(1.0)
    booths = [b.id for b in venue.booths]

    def frame(t):
        for p in pos.values():
            p[0] = min(8.5, max(0.5, p[0] + rng.uniform(-0.2, 0.2))); p[1] = min(6.5, max(0.5, p[1] + rng.uniform(-0.2, 0.2)))
        fixes = {k: SimpleNamespace(kind="simulated", x=x, y=y) for k, (x, y) in pos.items()}
        r = res.analyze([(f.x, f.y) for f in fixes.values()], 2.0)
        t0 = time.perf_counter()
        stats.observe(t, fixes, [], lambda tag: None, True); stats.on_density(t, r, [], "grid", 2.0)
        live = stats.live(t)
        room_view(venue, room, N, snap["density"], live["env"])
        for k in pos:
            attendee_frame(snap, k, None)
        for b in booths:
            exhibitor_frame(snap, b, [], None)
        return (time.perf_counter() - t0) * 1000
    for i in range(40): frame(i * 0.25)
    ms = [frame(10 + i * 0.25) for i in range(50)]
    assert statistics.median(ms) <= 10.0, sorted(ms)
