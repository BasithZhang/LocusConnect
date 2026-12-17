import math

import pytest

from backend.density_alerts import Episode
from backend.density_score import (TimeScore, mean_sd, reference_density, reference_hotspots, robustness, score_run,
                                   time_f1)
from density_sets import CLUSTER6, LAT_A, ONE, TWO


def test_reference_density_hand_sets():
    assert reference_density(ONE) == [pytest.approx(1 / math.pi)]
    assert reference_density(CLUSTER6) == [pytest.approx(6 / math.pi)] * 6
    d = dict(zip(TWO, reference_density(TWO)))
    corner, inner = TWO[0], LAT_A[5]          # lattice A's corner; the point at offset (0.4, 0.4) from it
    assert inner == (round(corner[0] + 0.4, 6), round(corner[1] + 0.4, 6))
    assert d[corner] == pytest.approx(8 / math.pi) and d[inner] == pytest.approx(15 / math.pi)


def test_reference_boundary_is_inclusive():
    assert reference_density([(1.0, 1.0), (2.0, 1.0)]) == [pytest.approx(2 / math.pi)] * 2


def test_reference_hotspots():
    assert reference_hotspots(CLUSTER6, 2.0) == []                   # 6 / pi = 1.91 < 2
    (h,) = reference_hotspots(CLUSTER6, 1.5)
    assert h.people == 6
    hs = reference_hotspots(TWO, 2.0)
    assert sorted(h.people for h in hs) == [16, 16]


def ep(i, onset, start, end, xy, dt=0.2):
    n = int(round((end - onset) / dt)) + 1
    return Episode(i, onset, start, end, [(round(onset + k * dt, 3), *xy) for k in range(n)])


def test_score_run_known_timeline():
    refs = [ep(1, 10.0, 12.0, 20.0, (5, 5)), ep(2, 30.0, 32.0, 35.0, (1, 1))]
    alerts = [ep(1, 10.4, 12.4, 22.0, (5.5, 5)),   # matches ref 1, delay 2.4
              ep(2, 38.0, 40.0, 45.0, (8, 6)),     # no reference at that time
              ep(3, 29.0, 31.0, 33.0, (3, 1))]     # overlaps ref 2 but 2.0 m away
    s = score_run(alerts, refs, minutes=1.0, changes=6)
    assert s["precision"] == pytest.approx(1 / 3) and s["recall"] == pytest.approx(0.5)
    assert s["f1"] == pytest.approx(0.4) and s["false_alarms_per_min"] == pytest.approx(2.0)
    assert s["delay_median_s"] == pytest.approx(2.4) and s["delay_p95_s"] == pytest.approx(2.4)
    assert s["flicker_per_min"] == pytest.approx(6.0)


def test_alert_before_reference_onset_counts_zero_delay():
    refs = [ep(1, 10.0, 12.0, 20.0, (5, 5))]
    alerts = [ep(1, 7.0, 9.0, 15.0, (5, 5))]
    s = score_run(alerts, refs, minutes=1.0, changes=2)
    assert s["recall"] == 1.0 and s["delay_median_s"] == 0.0


def test_undefined_scores():
    assert score_run([], [], 1.0, 0)["f1"] is None
    s = score_run([], [ep(1, 0, 2, 4, (1, 1))], 1.0, 0)
    assert s["precision"] is None and s["recall"] == 0.0 and s["f1"] == 0.0
    s = score_run([ep(1, 0, 2, 4, (1, 1))], [], 1.0, 2)
    assert s["precision"] == 0.0 and s["recall"] is None and s["f1"] == 0.0
    assert s["delay_median_s"] is None


def test_robustness_and_mean_sd():
    assert robustness(0.6, 0.8) == pytest.approx(0.75)
    assert robustness(0.6, 0.0) is None and robustness(None, 0.5) is None
    assert mean_sd([1.0, 2.0, 3.0]) == {"mean": 2.0, "sd": 1.0, "n": 3}
    assert mean_sd([None, 1.0]) == {"mean": 1.0, "sd": 0.0, "n": 1}
    assert mean_sd([None]) == {"mean": None, "sd": None, "n": 0}


# ---------------------------------------------------------------- time-based scores (Ruling D-1)

def test_time_score_precision_is_share_of_alert_time_near_reference():
    ts = TimeScore()
    ts.add([(5.0, 5.0)], [(5.5, 5.0)])                # near: hit
    ts.add([(5.0, 5.0), (9.0, 9.0)], [(5.0, 6.4)])    # one near (1.4 m), one far
    ts.add([(9.0, 9.0)], [])                          # alert with no reference crowding
    ts.add([], [(1.0, 1.0)])                          # reference with no alert: not alert time
    s = ts.scores()
    assert s["time_precision"] == pytest.approx(2 / 4)
    assert s["alert_frames"] == 4


def test_time_score_recall_is_share_of_reference_time_covered():
    ts = TimeScore()
    ts.add([(5.0, 5.0)], [(5.0, 5.0), (5.0, 8.0)])    # first covered, second 3 m away
    ts.add([], [(5.0, 5.0)])                          # not covered
    ts.add([(2.0, 2.0)], [(2.0, 3.5)])                # 1.5 m exactly: covered (inclusive)
    s = ts.scores()
    assert s["time_recall"] == pytest.approx(2 / 4)
    assert s["reference_frames"] == 4


def test_time_score_f1_from_precision_and_recall():
    ts = TimeScore()
    ts.add([(0.0, 0.0), (9.0, 9.0)], [(0.0, 0.0)])    # P 1/2, R 1/1
    ts.add([], [(4.0, 4.0)])                          # R 1/2
    s = ts.scores()
    assert s["time_precision"] == pytest.approx(0.5) and s["time_recall"] == pytest.approx(0.5)
    assert s["time_f1"] == pytest.approx(0.5)
    assert time_f1(1.0, 0.5) == pytest.approx(2 / 3)
    assert time_f1(0.0, 0.0) == 0.0


def test_time_score_undefined_cases():
    assert TimeScore().scores()["time_f1"] is None
    ts = TimeScore()
    ts.add([], [(1.0, 1.0)])
    s = ts.scores()
    assert s["time_precision"] is None and s["time_recall"] == 0.0 and s["time_f1"] == 0.0
    ts = TimeScore()
    ts.add([(1.0, 1.0)], [])
    s = ts.scores()
    assert s["time_precision"] == 0.0 and s["time_recall"] is None and s["time_f1"] == 0.0


def test_time_score_sprawling_alerts_score_low_precision():
    """Many outlines that sit near crowding only part of the time: per-alert matching would call each correct."""
    ts = TimeScore()
    for k in range(10):
        ts.add([(0.0, 0.0), (6.0, 0.0), (12.0, 0.0), (18.0, 0.0)], [(0.0, 0.0)])
    s = ts.scores()
    assert s["time_precision"] == pytest.approx(0.25) and s["time_recall"] == 1.0
    assert s["time_f1"] == pytest.approx(0.4)


def test_time_score_matches_the_reference_outline_not_only_its_centre():
    big = ((0.0, 0.0), (6.0, 0.0), (6.0, 4.0), (0.0, 4.0))   # a crowd filling a 6 x 4 m corner; centre (3, 2)
    ts = TimeScore()
    ts.add([(5.5, 3.5)], [big])                          # inside the crowd, 2.9 m from its centre: right
    ts.add([(7.4, 2.0)], [big])                          # 1.4 m outside its edge: still near
    ts.add([(8.0, 2.0)], [big])                          # 2 m outside: wrong, and the crowd has no alert
    s = ts.scores()
    assert (s["time_precision"], s["time_recall"]) == (pytest.approx(2 / 3), pytest.approx(2 / 3))
