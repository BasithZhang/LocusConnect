"""A synthetic 10-minute event for the report tests (import as `from report_fixtures import ...`).

20 tags P01-P20 enter at the door one every 20 s, walk at 1 m/s to a booth, stand 40 s, walk back and leave by the
door. Presence comes from the real PresenceTracker. A ModeStore holds 3 reviews and 2 photos from P01.
"""
from types import SimpleNamespace

from backend.attendee_store import ModeStore
from backend.demo_venue import load_venue
from backend.event_stats import EventStats
from backend.presence import PresenceTracker

STEP = 0.25
DOOR = (8.0, 0.5)   # just inside the door (x 7.5-8.5, right of the desk)
TAGS = [f"P{i:02d}" for i in range(1, 21)]
JPEG = b"\xff\xd8\xff" + b"\x00" * 600


def spot(b):
    return (b.area.x0 + 0.3, (b.area.y0 + b.area.y1) / 2)


def _plan(venue):
    plans = {}
    for i, tag in enumerate(TAGS):
        b = venue.booths[i % len(venue.booths)]
        sx, sy = spot(b)
        dist = ((sx - DOOR[0]) ** 2 + (sy - DOOR[1]) ** 2) ** 0.5
        t0 = 5 + 20 * i
        plans[tag] = (t0, dist, (sx, sy), b.id)
    return plans


def _where(plan, t):
    t0, dist, (sx, sy), _ = plan
    walk = dist / 1.0
    if t < t0:
        return None
    u = t - t0
    if u < walk:
        f = u / walk
    elif u < walk + 40:
        f = 1.0
    elif u < 2 * walk + 40:
        f = 1.0 - (u - walk - 40) / walk
    else:
        return None
    return (DOOR[0] + f * (sx - DOOR[0]), DOOR[1] + f * (sy - DOOR[1]))


def run_event(n_tags=20, minutes=10, started=0.0):
    venue = load_venue()
    stats = EventStats(venue, started)
    tracker = PresenceTracker(venue)
    plans = {t: p for t, p in list(_plan(venue).items())[:n_tags]}
    t = started
    for i in range(int(minutes * 60 / STEP)):
        t = started + i * STEP
        fixes = {}
        for tag, plan in plans.items():
            xy = _where(plan, t - started)
            if xy is not None:
                fixes[tag] = SimpleNamespace(kind="actual", x=xy[0], y=xy[1])
        events = []
        for tag in set(plans) & (set(fixes) | {e for e in stats.people}):
            f = fixes.get(tag)
            events += tracker.update(tag, "actual", f.x if f else None, f.y if f else None, t)
        stats.observe(t, fixes, events, tracker.at_booth, True)
    return venue, stats, t


def make_store(tmp_path, started=0.0):
    store = ModeStore(tmp_path / "simulation")
    store.add_review("P01", "actual", "edgemind", 5, "Great demo", started + 60)
    store.add_review("P01", "actual", "edgemind", 4, "Second thought", started + 70)
    store.add_review("P01", "actual", "roboforge", 3, "<script>alert(1)</script>", started + 80)
    store.add_photo("P01", "actual", "edgemind", JPEG, started + 65)
    store.add_photo("P01", "actual", "edgemind", JPEG, started + 66)
    return store
