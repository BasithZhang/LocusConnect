"""DBSCAN + Grid: the midterm's 20 controlled cases, and the squares next to DBSCAN's groups."""
import json
from pathlib import Path

import pytest

from backend.density import DEFAULT_METHOD, make_method
from backend.density_alerts import AlertTracker
from backend.density_geom import Room
from backend.fixtures import observations

ROOT = Path(__file__).resolve().parent.parent
CASES = json.loads((ROOT / "evaluation" / "fixtures.json").read_text(encoding="utf8"))["cases"]
LAB = Room(12.0, 6.0, ())


def points(frame):
    return [(p["x"], p["y"]) for p in frame["observed"]]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["case_id"])
def test_midterm_case(case):
    frame = next(f for f in observations(case) if f["frame_id"] == case["observation_frame_id"])
    crowded = bool(make_method("combined", LAB).analyze(points(frame), 5.0).hotspots)
    assert crowded == (case["reference_class"] == "Congested")


@pytest.mark.parametrize("case", [c for c in CASES if c["reference_class"] == "Congested"], ids=lambda c: c["case_id"])
def test_alert_within_2_s_of_the_crossing(case):
    """Through the live alert timer, at the hub's 5 updates a second (each 0.5 s frame held; the last one for 2 s more)."""
    start = next(f["elapsed"] for f in case["frames"] if max(f["reference_cells"].values(), default=0) >= 5)
    frames = [(g["elapsed"], points(o)) for g, o in zip(case["frames"], observations(case))]
    m, tracker, alert = make_method("combined", LAB), AlertTracker(), None
    for i in range(31):
        t = round(i * 0.2, 3)
        now = [p for at, p in frames if at <= t + 1e-9][-1]
        for e in tracker.update(t, m.analyze(now, 5.0).hotspots):
            if e.kind == "alert" and alert is None:
                alert = e.t
    assert alert is not None and start <= alert <= start + 2.0 + 1e-9


def test_default_and_no_double_alert():
    assert DEFAULT_METHOD == "combined"
    tight = [(5.3 + 0.2 * (i % 3), 3.3 + 0.2 * (i // 3)) for i in range(8)]      # DBSCAN and the square both see it
    assert len(make_method("combined", LAB).analyze(tight, 5.0).hotspots) == 1


def test_far_wall_is_in_no_square():
    wall = [(12.0, 1.1), (11.1, 1.1), (11.1, 1.9), (11.5, 1.5), (11.5, 1.1)]     # 4 people in the square, 1 on the wall
    m = make_method("combined", LAB)
    assert not m.squares.analyze([p for p in wall if p[0] < 12.0], 5.0).hotspots
    corners = [(5.02, 3.02), (5.97, 3.02), (5.02, 3.97), (5.97, 3.97), (5.5, 3.5)]   # spread out: only the square counts
    (h,) = m.analyze(corners, 5.0).hotspots
    assert h.people == 5 and not m.dbscan.analyze(corners, 5.0).hotspots
    assert m.analyze(corners, 5.0).density_at(5.5, 3.5) == pytest.approx(5.0)
