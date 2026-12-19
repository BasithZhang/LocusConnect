"""The organizer's crowding alert banner: what the hub sends for it (where, how long), and that it never reaches the
attendee or exhibitor frames."""
import pytest

from backend.attendee import DemoHub, IngestMessage
from backend.demo_venue import load_venue, place_name
from backend.roles import attendee_frame, exhibitor_frame
from density_sets import RF6

DT = 0.25


@pytest.fixture
def hub(tmp_path):
    h = DemoHub(load_venue(), tmp_path)
    h.set_mode("realtime")
    h.set_density("grid", 2.0)
    return h


def run(hub, t0, seconds):
    snaps = []
    for k in range(int(round(seconds / DT)) + 1):
        t = t0 + k * DT
        hub.ingest(IngestMessage(source="s", kind="actual",
                                 positions=[{"tag": f"D{i}", "x": x, "y": y} for i, (x, y) in enumerate(RF6)]), t)
        hub.tick(t)
        snaps.append((t, hub.snapshot(t), hub.fast_snapshot(t)))
    return snaps


def test_alert_names_the_place_and_counts_its_duration(hub):
    snaps = run(hub, 0.0, 6.0)
    t, full, fast = snaps[-1]
    (a,) = full["density"]["alerts"]
    (f,) = fast["density"]["alerts"]
    assert a["where"] == f["where"] == "RoboForge" and a["where_kind"] == "booth"
    assert a["since"] is not None and a["for_s"] == pytest.approx(t - a["since"], abs=0.05)
    assert a["for_s"] >= 3.0 and f["for_s"] == a["for_s"]
    assert a["density"] >= 2.0 and a["people"] == 6


def test_place_name_doors_stage_and_booths():
    v = load_venue()
    assert place_name(v, 8.0, 0.3) == ("Door", "door")              # beside the classroom's only door
    assert place_name(v, 4.5, 1.4) == ("Stage", "stage")            # just in front of the stage
    assert place_name(v, 1.2, 2.5) == ("EdgeMind AI", "booth")


def test_banner_fields_never_reach_attendee_or_exhibitor(hub):
    _, full, _ = run(hub, 0.0, 4.0)[-1]
    assert full["density"]["alerts"]
    att = attendee_frame(full, "D0", None)
    exh = exhibitor_frame(full, "roboforge", [], None)
    for h in att["room"]["hotspots"]:
        assert set(h) == {"outline", "density", "booth_id"}       # unchanged: no people count, place or duration
    flat = repr(exh)
    for key in ("where", "for_s", "outline", "'x'", "D1"):
        assert key not in flat
    assert "D1" not in repr(att)                                  # no other tag id
