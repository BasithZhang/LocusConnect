"""The Live demo's Max people setting: clamped to 10-300, kept across a restart, the crowd levels are shares of it, a
change ramps the crowd (never a sudden jump), and only the organizer may change it."""
import math

import pytest
from fastapi.testclient import TestClient

from backend import crowd_rules as cr
from backend.app import create_app
from backend.attendee import MAX_PEOPLE_DEFAULT, DemoHub
from backend.demo_venue import load_venue


def test_level_counts_are_shares_of_the_cap_rounded_up():
    assert cr.level_counts(150) == {"quiet": 15, "easy": 38, "busy": 75, "crowded": 113}
    assert cr.level_counts(100) == {"quiet": 10, "easy": 25, "busy": 50, "crowded": 75}
    assert cr.level_counts(10) == {"quiet": 1, "easy": 3, "busy": 5, "crowded": 8}


def test_cap_is_clamped_kept_and_levels_follow_it(tmp_path):
    hub = DemoHub(load_venue(), tmp_path)
    assert hub.max_people == MAX_PEOPLE_DEFAULT
    assert hub.set_max_people(9) == 10 and hub.set_max_people(301) == 300 and hub.set_max_people(150) == 150
    hub.set_level("crowded")
    assert hub.people == 113 and hub.commands[-1] == {"cmd": "people", "n": 113}
    hub.set_max_people(100)                              # the picked level follows the cap
    assert hub.people == 75 and hub.level == "crowded"
    with pytest.raises(ValueError):
        hub.set_people(101)                              # a custom count is checked against the cap
    hub.set_people(60)
    hub.set_max_people(40)                               # a custom count above a lowered cap comes down to it
    assert hub.people == 40 and hub.level is None
    assert DemoHub(load_venue(), tmp_path).max_people == 40   # kept across a restart
    snap = hub.snapshot(1.0)["crowd"]
    assert snap == {"max_people": 40, "levels": cr.level_counts(40), "level": None}
    for bad in (True, "50", float("nan")):
        with pytest.raises(ValueError):
            hub.set_max_people(bad)


def test_only_the_organizer_changes_the_cap(tmp_path):
    app = create_app(evaluation_dir=tmp_path / "evaluation", attendee_dir=tmp_path / "attendee")
    with TestClient(app, client=("192.168.1.50", 50000)) as phone:
        r = phone.post("/api/demo/control", json={"action": "max_people", "max_people": 200})
        assert r.status_code == 403
    with TestClient(app, client=("127.0.0.1", 50000)) as organizer:
        r = organizer.post("/api/demo/control", json={"action": "max_people", "max_people": 999})
        assert r.status_code == 200 and r.json()["max_people"] == 300                 # clamped, and said so
        r = organizer.post("/api/demo/control", json={"action": "level", "level": "busy"})
        assert r.json()["people"] == 150 and r.json()["levels"]["busy"] == 150
        r = organizer.post("/api/demo/control", json={"action": "people", "n": 301})
        assert r.status_code == 422


@pytest.mark.parametrize("seed", [3])
def test_a_lower_cap_empties_the_room_gradually(seed):
    """A picked level at a lowered cap: people go home a unit at a time (no instant removal, no teleport)."""
    jps = pytest.importorskip("jupedsim")  # noqa: F841
    from backend.live_crowd import LiveCrowd
    crowd = LiveCrowd(load_venue(), people=cr.level_counts(100)["busy"], seed=seed)
    crowd.step(70.0)
    before = crowd.level()
    crowd.set_people(cr.level_counts(40)["busy"])      # Max people 100 -> 40 at Busy: 50 -> 20
    prev = {t: (x, y) for t, x, y in crowd.positions()}
    levels, worst = [], 0.0
    for k in range(int(60 / 0.05)):
        cur = {t: (x, y) for t, x, y in crowd.step(0.05)}
        worst = max([worst] + [math.dist(p, prev[t]) for t, p in cur.items() if t in prev])
        prev = cur
        if k % 20 == 0:
            levels.append(crowd.level())
    assert before >= 40
    assert max(a - b for a, b in zip(levels, levels[1:])) <= 4, levels   # a unit (<= 4 people) at a time
    assert levels[-1] <= 21, levels
    assert worst <= 0.3                                                   # nobody jumps
