"""Getting crowded: about 4 people in a square metre, a quiet step of its own before the 5 people per m2 alert."""
import json

from backend.attendee import DemoHub, IngestMessage
from backend.demo_venue import CrowdZone, load_venue
from backend.early_warning import EASE_S, EarlyZones, early_spots
from backend.roles import security_frame
from density_sets import RF6

ZONES = (CrowdZone("Left", "booth", (0, 0, 4, 4)), CrowdZone("Right", "booth", (4, 0, 8, 4)))
FIVE = [(2.0, 2.0), (2.3, 2.0), (1.7, 2.0), (2.0, 2.3), (2.0, 1.7)]

# four people together and a fifth just out of reach
NEARLY = [(1.2, 5.3), (1.25, 5.3), (1.2, 5.4), (1.25, 5.4), (1.22, 4.72)]


def test_three_people_do_not_warn_five_do():
    assert early_spots(FIVE[:3]) == [] and early_spots([]) == []
    (h,) = early_spots(FIVE)
    assert abs(h.x - 2) < 0.05 and abs(h.y - 2) < 0.05
    assert early_spots([(x * 3, y * 3) for x, y in FIVE]) == []          # the same five, spread out


def test_a_zone_is_listed_until_it_is_crowded_or_calm():
    e = EarlyZones()
    (z,) = e.update("k", ZONES, [(1, 1), (2, 2)], set(), 10.0)
    assert (z["where"], z["for_s"]) == ("Left", 0.0)
    assert e.update("k", ZONES, [], set(), 11.0)[0]["where"] == "Left"     # a short dip stays
    assert e.update("k", ZONES, [], set(), 10.0 + EASE_S) == []
    e.update("k", ZONES, [(1, 1), (5, 1)], set(), 20.0)
    assert [z["where"] for z in e.update("k", ZONES, [(1, 1), (5, 1)], {"Left"}, 21.0)] == ["Right"]
    assert e.update("other event", ZONES, [], set(), 21.5) == []


def _run(hub, pts, seconds, t=1000.0):
    frames = []
    for k in range(int(seconds * 5)):
        now = t + k / 5
        pos = [{"tag": f"T{i}", "x": x, "y": y} for i, (x, y) in enumerate(pts)]
        hub.ingest(IngestMessage(source="s", kind="actual", positions=pos), now)
        hub.tick(now)
        frames.append(hub._density(now))
    return frames


def test_the_hub_warns_then_alerts_and_other_levels_have_no_early_step(tmp_path):
    hub = DemoHub(load_venue(), tmp_path)
    hub.set_mode("realtime")
    frames = _run(hub, RF6, 3)
    assert frames[-1]["zones"] and not frames[-1]["early"]                 # crowded: only the alert is shown
    hub2 = DemoHub(load_venue(), tmp_path / "b")
    hub2.set_mode("realtime")
    last = _run(hub2, NEARLY, 3)[-1]
    assert last["early"] and not last["zones"] and hub2.staff.report() == []
    hub2.set_density(hub2.density_method, 4.5)
    assert _run(hub2, NEARLY, 3, 1010.0)[-1]["early"] == []


def test_staff_get_the_zone_name_only():
    frame = security_frame({"density": {"zones": [], "early": [{"where": "Left", "rect": [0, 0, 4, 4], "for_s": 2.0}]}})
    assert frame["early"] == [{"where": "Left", "for_s": 2.0}] and "rect" not in json.dumps(frame["early"])
