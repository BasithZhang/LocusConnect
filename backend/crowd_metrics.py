"""Pure Python; never imports numpy or jupedsim.

Realism metrics over recorded crowd frames. A frame is ``(t, agents)``; the same
tag in consecutive frames is one person's track.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass

NAN = float("nan")
MOVING = ("walk", "follow", "leave")


@dataclass(frozen=True)
class AgentInfo:
    tag: str
    x: float
    y: float
    radius: float
    phase: str  # walk | follow | stay | wait | stop | look | chat | drift | gather | leave
    group: str | None  # leader's tag (also set on the leader); None when solo
    booth: str | None
    goal_dist: float
    walk_speed: float
    cmd_speed: float
    intent: str | None = None  # the person's intention (crowd_rules.INTENTIONS); None for the old crowd


Frame = tuple[float, list[AgentInfo]]


def percentile(values: list[float], q: float) -> float:
    """Linear-interpolation percentile, q in 0-100; nan for an empty list."""
    if not values:
        return NAN
    s = sorted(values)
    pos = (len(s) - 1) * q / 100.0
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def _segments(frames: list[Frame]) -> list[list[tuple[float, AgentInfo]]]:
    """Per-tag runs of samples (t, agent) taken in consecutive frames."""
    open_runs: dict[str, list[tuple[float, AgentInfo]]] = {}
    done: list[list[tuple[float, AgentInfo]]] = []
    for t, agents in frames:
        seen = set()
        for a in agents:
            seen.add(a.tag)
            open_runs.setdefault(a.tag, []).append((t, a))
        for tag in [k for k in open_runs if k not in seen]:
            done.append(open_runs.pop(tag))
    done.extend(open_runs.values())
    return done


def _velocities(seg):
    """Finite-difference velocity at each sample k >= 1: (t_k, vx, vy, dt, agent_k)."""
    out = []
    for k in range(1, len(seg)):
        dt = seg[k][0] - seg[k - 1][0]
        if dt <= 0:
            out.append(None)
            continue
        a0, a1 = seg[k - 1][1], seg[k][1]
        out.append((seg[k][0], (a1.x - a0.x) / dt, (a1.y - a0.y) / dt, dt, a1))
    return out


def speed_stats(frames: list[Frame]) -> dict:
    medians = []
    for seg in _segments(frames):
        speeds = []
        for v in _velocities(seg):
            if v is None:
                continue
            a = v[4]
            if a.phase in MOVING and a.cmd_speed >= 0.95 * a.walk_speed and a.goal_dist >= 1.0:
                speeds.append(math.hypot(v[1], v[2]))
        if len(speeds) >= 10:
            medians.append(statistics.median(speeds))
    if not medians:
        return {"mean": NAN, "sd": NAN, "p5": NAN, "p95": NAN}
    return {"mean": statistics.fmean(medians),
            "sd": statistics.pstdev(medians) if len(medians) > 1 else 0.0,
            "p5": percentile(medians, 5), "p95": percentile(medians, 95)}


def accel_stats(frames: list[Frame]) -> dict:
    acc = []
    for seg in _segments(frames):
        vel = _velocities(seg)
        for k in range(1, len(vel)):
            v0, v1 = vel[k - 1], vel[k]
            if v0 is None or v1 is None:
                continue
            if max(math.hypot(v0[1], v0[2]), math.hypot(v1[1], v1[2])) < 0.1:
                continue
            acc.append(math.hypot(v1[1] - v0[1], v1[2] - v0[2]) / v1[3])
    return {"median": statistics.median(acc) if acc else NAN, "p95": percentile(acc, 95)}


def sharp_turns_per_min(frames: list[Frame], window_s: float = 0.5) -> float:
    turns = 0
    moving_s = 0.0
    for seg in _segments(frames):
        vel = _velocities(seg)
        for v in vel:
            if v is not None and v[4].phase in MOVING:
                moving_s += v[3]
        k = 0
        while k < len(vel):
            v0 = vel[k]
            j = next((i for i in range(k + 1, len(vel))
                      if vel[i] is not None and vel[i][0] - v0[0] >= window_s - 1e-9), None) if v0 else None
            if j is None:
                k += 1
                continue
            v1 = vel[j]
            s0, s1 = math.hypot(v0[1], v0[2]), math.hypot(v1[1], v1[2])
            if s0 >= 0.3 and s1 >= 0.3:
                cos = (v0[1] * v1[1] + v0[2] * v1[2]) / (s0 * s1)
                if math.degrees(math.acos(max(-1.0, min(1.0, cos)))) > 90.0:
                    turns += 1
                    k = j  # not counted again within the window
                    continue
            k += 1
    return turns / (moving_s / 60.0) if moving_s > 0 else 0.0


def overlaps(frames: list[Frame], tol: float = 0.01) -> int:
    n = 0
    for _, agents in frames:
        for i in range(len(agents)):
            a = agents[i]
            for j in range(i + 1, len(agents)):
                b = agents[j]
                if math.hypot(a.x - b.x, a.y - b.y) < a.radius + b.radius - tol:
                    n += 1
    return n


def stuck_agents(frames: list[Frame], window_s: float = 20.0) -> int:
    stuck = set()
    for seg in _segments(frames):
        tag = seg[0][1].tag
        run: list[tuple[float, AgentInfo]] = []
        for s in seg + [None]:
            if s is not None and s[1].phase in MOVING and s[1].goal_dist >= 0.5:
                run.append(s)
                continue
            j = 0
            for i in range(len(run)):
                j = max(j, i)
                while j < len(run) and run[j][0] - run[i][0] < window_s - 1e-9:
                    j += 1
                if j >= len(run):
                    break
                if math.hypot(run[j][1].x - run[i][1].x, run[j][1].y - run[i][1].y) < 0.3:
                    stuck.add(tag)
                    break
            run = []
    return len(stuck)


def group_share(frames: list[Frame]) -> float:
    seen, grouped = set(), set()
    for _, agents in frames:
        for a in agents:
            seen.add(a.tag)
            if a.group is not None:
                grouped.add(a.tag)
    return len(grouped) / len(seen) if seen else 0.0


def lognormal_cdf(x: float, median: float = 45.0, sigma: float = 0.6,
                  lo: float = 10.0, hi: float = 240.0) -> float:
    """CDF of the lognormal clipped to [lo, hi] (point masses sit at lo and hi)."""
    if x < lo:
        return 0.0
    if x >= hi:
        return 1.0
    z = (math.log(x) - math.log(median)) / sigma
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def dwell_stats(stays: list[float]) -> dict:
    n = len(stays)
    if n == 0:
        return {"n": 0, "median": NAN, "log_sd": NAN, "ks": NAN}
    s = sorted(stays)
    logs = [math.log(v) for v in s if v > 0]
    d = 0.0
    for i, v in enumerate(s):
        f = lognormal_cdf(v)
        d = max(d, (i + 1) / n - f, f - i / n)
    return {"n": n, "median": statistics.median(s),
            "log_sd": statistics.stdev(logs) if len(logs) > 1 else NAN, "ks": d}


def summarize(frames: list[Frame], stays: list[float], ms_per_step: list[float]) -> dict:
    sp, ac, dw = speed_stats(frames), accel_stats(frames), dwell_stats(stays)
    return {
        "speed_mean": sp["mean"], "speed_sd": sp["sd"], "speed_p5": sp["p5"], "speed_p95": sp["p95"],
        "accel_median": ac["median"], "accel_p95": ac["p95"],
        "sharp_turns_per_min": sharp_turns_per_min(frames),
        "overlaps": overlaps(frames), "stuck": stuck_agents(frames),
        "group_share": group_share(frames),
        "dwell_n": dw["n"], "dwell_median": dw["median"], "dwell_log_sd": dw["log_sd"], "dwell_ks": dw["ks"],
        "ms_per_step_mean": statistics.fmean(ms_per_step) if ms_per_step else NAN,
        "ms_per_step_p95": percentile(ms_per_step, 95),
        "people_seen": len({a.tag for _, ag in frames for a in ag}),
    }
