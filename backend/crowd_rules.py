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
RADIUS_RANGE = (0.17, 0.21)   # body radius: two people touch shoulders at 0.34-0.42 m (lively crowd §1)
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


# ---------------------------------------------------------------- intentions (lively crowd §2)
# Each arrival (a solo person or a whole group) gets one intention. Shares are defaults, editable here.
# booths: (min, max) planned booths; dwell: (median s, lo, hi) of a lognormal stay (sigma DWELL_SIGMA);
# pace: walking speed factor; wander: chance of a short wander between booths;
# look: look-around pauses per minute of walking; chat: weight for stopping to chat in the aisle.
INTENTIONS: dict[str, dict] = {
    "pitch":   {"label": "Pitch listener",   "share": 0.20, "booths": (0, 1), "dwell": (30.0, 10.0, 90.0),
                "pace": 1.0, "wander": 0.10, "look": 0.3, "chat": 0.5},
    "talker":  {"label": "Exhibitor talker", "share": 0.25, "booths": (1, 3), "dwell": (90.0, 30.0, 240.0),
                "pace": 1.0, "wander": 0.15, "look": 0.4, "chat": 0.7},
    "browser": {"label": "Browser / looker", "share": 0.30, "booths": (3, 6), "dwell": (15.0, 5.0, 60.0),
                "pace": 0.9, "wander": 0.45, "look": 2.0, "chat": 0.7},
    "goal":    {"label": "Goal-directed",    "share": 0.15, "booths": (1, 2), "dwell": (45.0, 15.0, 120.0),
                "pace": 1.15, "wander": 0.0, "look": 0.1, "chat": 0.2},
    "social":  {"label": "Social",           "share": 0.10, "booths": (1, 3), "dwell": (30.0, 10.0, 120.0),
                "pace": 0.85, "wander": 0.30, "look": 0.8, "chat": 4.0},
}
PITCH_BOOTH = "startup"        # pitch listeners go here first and stay for the talk
PITCH_EXTRA_PROB = 0.5         # ... then visit one more booth this often
# Startup Alley talk timetable in sim seconds: talks run [k*CYCLE, k*CYCLE + TALK) for k = 0, 1, ...
# This is the fallback only: with a booths.json "schedule" the live crowd follows backend/talks.py (same rhythm at 4x).
PITCH_CYCLE_S = 300.0
PITCH_TALK_S = 240.0
PITCH_MIN_LEFT_S = 45.0        # arriving with less of the talk left: stay for the next one

# ---------------------------------------------------------------- lively behaviours (lively crowd §3)
PACE_DRIFT = (0.7, 1.3)        # hurry / dawdle factor range
PACE_DRIFT_SD = 0.05           # per-second random step of that factor ...
PACE_DRIFT_PULL = 0.03         # ... and its per-second pull back to 1.0
LOOK_S = (2.0, 6.0)            # a look-around pause
CHAT_S = (20.0, 90.0)          # an aisle chat
CHAT_M = 2.0                   # two walkers this close may stop to chat
CHAT_RATE = 0.06               # per second, per eligible pair, times both people's chat weights' mean
TURN_BACK_PROB = 0.10          # after passing a booth without stopping, go back to it
TURN_BACK_AFTER_S = (2.0, 5.0)
DRIFT_RATE = 1 / 45            # per second: a group member standing with its group wanders off ...
DRIFT_S = (10.0, 40.0)         # ... for this long ...
DRIFT_M = 3.0                  # ... to somewhere within this of where it stood, then regroups

# ---------------------------------------------------------------- crowd level (booths-privacy-crowd-level §3)
LEVEL_SHARES = {"quiet": 0.10, "easy": 0.25, "busy": 0.50, "crowded": 0.75}   # of the Live demo's Max people
RAMP_PER_S = 1.8               # a raised target fills at about this many arrivals a second (Quiet -> Crowded at a cap of
RAMP_MIN_S = 10.0              # 150, +98 people: about 55 s), streaming in at the door, never as one wave
LOWER_S = 22.0                 # a lowered target sends people home over about this long ...
LEAVE_GAP_S = (0.4, 2.5)       # ... one unit (a group or a solo person) every this many seconds (no instant removals)


def level_counts(cap: int) -> dict[str, int]:
    """People per crowd level for a Max people setting: shares of it, rounded up."""
    return {name: max(1, math.ceil(share * cap - 1e-9)) for name, share in LEVEL_SHARES.items()}


def ramp_s(deficit: int) -> float:
    """How long a raise by `deficit` people takes."""
    return max(RAMP_MIN_S, deficit / RAMP_PER_S)


def leave_gap(excess_units: int) -> float:
    """Gap between two units sent home while the room is above its target: the excess spread over LOWER_S."""
    return _clip(LOWER_S / max(1, excess_units), *LEAVE_GAP_S)


def intention(rng: random.Random, pitch: bool = True) -> str:
    """One arrival's intention. pitch=False (a layout without Startup Alley): nobody comes for the talks."""
    names = [n for n in INTENTIONS if pitch or n != "pitch"]
    return rng.choices(names, weights=[INTENTIONS[n]["share"] for n in names])[0]


def intent_dwell(rng: random.Random, intent: str) -> float:
    median, lo, hi = INTENTIONS[intent]["dwell"]
    return _clip(rng.lognormvariate(math.log(median), DWELL_SIGMA), lo, hi)


def talk_end(now: float) -> float:
    """End of the Startup Alley talk a listener arriving at `now` stays for."""
    k = math.floor(now / PITCH_CYCLE_S)
    end = k * PITCH_CYCLE_S + PITCH_TALK_S
    if end - now < PITCH_MIN_LEFT_S:
        end += PITCH_CYCLE_S
    return end


def talk_on(now: float) -> bool:
    return now % PITCH_CYCLE_S < PITCH_TALK_S


def drift_pace(rng: random.Random, f: float, dt: float = 1.0) -> float:
    f += PACE_DRIFT_PULL * (1.0 - f) * dt + rng.gauss(0.0, PACE_DRIFT_SD) * math.sqrt(dt)
    return _clip(f, *PACE_DRIFT)


def ramp_gap(rng: random.Random, deficit: int, left_s: float) -> float:
    """Arrival gap while filling up: on average the deficit spread over the ramp time left, in the 0.3-8 s clip."""
    mean = max(GAP_MIN, left_s / max(1, deficit))
    return _clip(rng.expovariate(1 / mean), GAP_MIN, GAP_MAX)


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
