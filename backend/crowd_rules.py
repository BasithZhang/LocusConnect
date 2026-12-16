"""Pure Python; never imports numpy or jupedsim.

Spec constants and the per-person random draws for the natural-crowd simulator.
Every draw takes the caller's ``random.Random`` so runs are reproducible.
"""
from __future__ import annotations

import math
import random

WALK_MEAN = 1.25
WALK_SD = 0.20
WALK_MIN = 0.6
WALK_MAX = 1.8
BROWSE_FACTOR = 0.55
LEAVE_FACTOR = 1.1
RADIUS_RANGE = (0.18, 0.25)
PATIENCE_S = (5.0, 30.0)
PARAM_SPREAD = 0.2
GROUP_PROB = 0.4
GROUP_SIZES = ((2, 0.6), (3, 0.3), (4, 0.1))
FOLLOW_M = 1.2
MEMBER_STUCK_S = 10.0
DWELL_MEDIAN = 45.0
DWELL_SIGMA = 0.6
DWELL_MIN = 10.0
DWELL_MAX = 240.0
BROWSE_ZONE_M = 1.5
STOP_PROB = 0.2
STOP_S = (5.0, 20.0)
SHUFFLE_EVERY_S = (5.0, 15.0)
SHUFFLE_M = 0.3
WAVE_S = 60.0
GAP_MEAN = 2.0
GAP_MIN = 0.3
GAP_MAX = 8.0
WAYPOINT_JITTER_M = 0.3
ACCEL = 1.0        # m/s^2, speed controller
DECEL = 1.0        # m/s^2
BRAKE_FLOOR = 0.2  # m/s


def _clip(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def walk_speed(rng: random.Random) -> float:
    return _clip(rng.gauss(WALK_MEAN, WALK_SD), WALK_MIN, WALK_MAX)


def radius(rng: random.Random) -> float:
    return rng.uniform(*RADIUS_RANGE)


def patience(rng: random.Random) -> float:
    return rng.uniform(*PATIENCE_S)


def stop_duration(rng: random.Random) -> float:
    return rng.uniform(*STOP_S)


def shuffle_gap(rng: random.Random) -> float:
    return rng.uniform(*SHUFFLE_EVERY_S)


def dwell(rng: random.Random) -> float:
    return _clip(rng.lognormvariate(math.log(DWELL_MEDIAN), DWELL_SIGMA), DWELL_MIN, DWELL_MAX)


def vary(default: float, rng: random.Random) -> float:
    return default * rng.uniform(1 - PARAM_SPREAD, 1 + PARAM_SPREAD)


def group_size(rng: random.Random) -> int:
    if rng.random() >= GROUP_PROB:
        return 1
    sizes, weights = zip(*GROUP_SIZES)
    return rng.choices(sizes, weights=weights)[0]


def arrival_gap(rng: random.Random) -> float:
    return _clip(rng.expovariate(1 / GAP_MEAN), GAP_MIN, GAP_MAX)


def wave_gap(rng: random.Random, now: float, wave_end: float, remaining: int) -> float:
    """Each gap is at most a fair share of the time left, so the whole wave fits in WAVE_S."""
    return rng.uniform(0.5, 1.0) * max(0.0, wave_end - now) / max(1, remaining)


def jitter_offset(rng: random.Random) -> tuple[float, float]:
    j = WAYPOINT_JITTER_M
    return rng.uniform(-j, j), rng.uniform(-j, j)


def situation_speed(walk: float, phase: str, near_planned_booth: bool) -> float:
    if phase == "leave":
        return walk * LEAVE_FACTOR
    if phase in ("walk", "follow") and near_planned_booth:
        return walk * BROWSE_FACTOR
    return walk
