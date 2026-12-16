import random

from backend import crowd_metrics as cm
from backend.crowd_rules import dwell


def A(tag, x, y, **k):
    return cm.AgentInfo(tag, x, y, k.get("r", 0.2), k.get("phase", "walk"), k.get("group"),
                        None, k.get("gd", 5.0), 1.0, 1.0)


def line(tag, v, n, phase="walk"):  # straight walk at v m/s along x
    return [(i * 0.1, [A(tag, i * 0.1 * v, 1.0, phase=phase)]) for i in range(n)]


def test_straight_walk_has_no_accel_or_turns():
    f = line("a", 1.2, 100)
    assert cm.accel_stats(f)["p95"] < 1e-6 and cm.sharp_turns_per_min(f) == 0
    assert abs(cm.speed_stats(f)["mean"] - 1.2) < 1e-6


def test_u_turn_counts_one_sharp_turn():
    out = [(i * 0.1, [A("a", i * 0.1, 1)]) for i in range(20)]
    out += [((20 + i) * 0.1, [A("a", 1.9 - i * 0.1, 1)]) for i in range(20)]
    assert cm.sharp_turns_per_min(out) > 0
    assert round(cm.sharp_turns_per_min(out) * (39 * 0.1 / 60)) == 1


def test_overlap_uses_sum_of_radii():
    assert cm.overlaps([(0.0, [A("a", 0, 0, r=0.25), A("b", 0.4, 0, r=0.2)])]) == 1
    assert cm.overlaps([(0.0, [A("a", 0, 0, r=0.2), A("b", 0.4, 0, r=0.2)])]) == 0


def test_stuck_only_when_trying_to_move():
    still = [(i * 0.1, [A("a", 1, 1)]) for i in range(250)]
    assert cm.stuck_agents(still) == 1
    standing = [(i * 0.1, [A("a", 1, 1, phase="stay")]) for i in range(250)]
    assert cm.stuck_agents(standing) == 0


def test_group_share():
    f = [(0.0, [A("a", 0, 0, group="a"), A("b", 1, 0, group="a"), A("c", 2, 0), A("d", 3, 0)])]
    assert cm.group_share(f) == 0.5


def test_dwell_ks_small_for_true_lognormal():
    rng = random.Random(3)
    s = cm.dwell_stats([dwell(rng) for _ in range(2000)])
    assert s["ks"] < 0.04 and abs(s["median"] - 45) < 3


def test_percentile_matches_linear_interpolation():
    assert cm.percentile([1, 2, 3, 4], 50) == 2.5 and cm.percentile([5], 95) == 5
    assert cm.percentile([], 50) != cm.percentile([], 50)  # nan


def test_summarize_has_all_keys():
    s = cm.summarize(line("a", 1.2, 120), [40.0, 50.0], [3.0, 4.0])
    for k in ("speed_mean", "speed_sd", "speed_p5", "speed_p95", "accel_median", "accel_p95",
              "sharp_turns_per_min", "overlaps", "stuck", "group_share", "dwell_n", "dwell_median",
              "dwell_log_sd", "dwell_ks", "ms_per_step_mean", "ms_per_step_p95", "people_seen"):
        assert k in s
    assert s["people_seen"] == 1 and s["ms_per_step_mean"] == 3.5
