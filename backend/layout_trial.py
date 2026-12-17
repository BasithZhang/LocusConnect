"""Headless layout trial: simulate a layout for N seconds at a crowd level and return the Stop & analyse metrics.

The entry point for suggested layouts (design 2026-12-18, Part 2) and for measuring a layout change, e.g. one door
against two:

    trial(venue, seconds=240, people=75, seed=1, warmup_s=60) -> dict

It runs the live crowd (backend/live_crowd.LiveCrowd, JuPedSim) in-process as fast as it can (no network, no UWB
noise: exact positions, which is what Stop & analyse sees in the Simulation with noise Off), feeds the same
presence tracker, event statistics and density method as the fog node (backend/attendee.DemoHub), and returns:

  * "held": the people in the room (not leaving) over the measured part (after `warmup_s`): mean, min, max, and the
    target; "short_mean": how far below the target on average (people who could not get in);
  * "doors": analysis.doors (per door in / out / queue / jammed seconds);
  * "metrics": the numbers a layout is scored on: bottleneck_s (busy seconds of the worst aisle bottleneck), door_jam_s
    (all doors), door_queue_avg (all doors), stuck, near_stuck, crowded_s, above2_s, max_density;
  * "analysis": the whole analysis.analyse() dict (suggestions included);
  * "wall_s": how long the trial took on this computer, "sim_s": simulated seconds.

Imports JuPedSim (through live_crowd), so the fog node only calls it in a child process (one at a time on a weak
computer): see scripts/layout_trial.py for the command line.
"""
from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace

from backend.analysis import analyse
from backend.crowd_rules import level_counts
from backend.demo_venue import DemoVenue, load_venue
from backend.density import DEFAULT_METHOD, DEFAULT_THRESHOLD, make_method
from backend.density_alerts import AlertTracker
from backend.density_geom import Room
from backend.event_stats import EventStats
from backend.presence import PresenceTracker

STEP_S = 0.1          # the crowd steps like the live simulator under fast-forward (2 x SEND_DT)
DENSITY_EVERY_S = 0.2  # as the hub
T0 = 1_000_000.0       # the trial's clock starts here (any epoch-like number works)


def metrics_of(a: dict) -> dict:
    """The numbers a layout is scored on, from an analysis (backend/analysis.analyse): the busy seconds of the worst
    aisle bottleneck, door jam seconds and queue (all doors), stuck counts, crowded time and the peak density."""
    aisles = [b for b in a["bottlenecks"] if b.get("kind", "aisle") == "aisle"]
    doors = a.get("doors") or []
    return {
        "bottleneck_s": round(max((b["busy_share"] for b in aisles), default=0.0) * a["duration_s"], 1),
        "bottlenecks": len(aisles),
        "door_jam_s": round(sum(d["jam_s"] for d in doors), 1),
        "door_queue_avg": round(sum(d["queue_avg"] for d in doors), 2),
        "door_queue_max": max((d["queue_max"] for d in doors), default=0),
        "stuck": a["stuck"]["stuck"], "near_stuck": a["stuck"]["near_stuck"],
        "crowded_s": a["crowded"]["crowded_s"], "above2_s": a["crowded"]["above2_s"],
        "max_density": a["crowded"]["peak_density"],
    }


def people_for(level: str, max_people: int) -> int:
    """People at a crowd level (quiet / easy / busy / crowded) for a Max people setting, as the Live demo counts."""
    return level_counts(max_people)[level]


def trial(venue: DemoVenue, *, seconds: float = 240.0, people: int = 75, seed: int = 1, warmup_s: float = 60.0,
          density_method: str = DEFAULT_METHOD, threshold: float = DEFAULT_THRESHOLD, model: str | None = None,
          progress=None, density_every_s: float = DENSITY_EVERY_S) -> dict:
    """Simulate `venue` for `seconds` (simulated) with a crowd target of `people`; see the module doc for the result.
    `progress(done_share)` is called about once per simulated 10 s. `density_every_s`: how often the density method
    runs (the hub: 0.2 s; suggested layouts use 0.5 s to save time)."""
    from backend.live_crowd import DEFAULT_MODEL, LiveCrowd   # JuPedSim: only here
    wall0 = time.perf_counter()
    crowd = LiveCrowd(venue, people=people, seed=seed, model=model or DEFAULT_MODEL)
    tracker = PresenceTracker(venue)
    stats = EventStats(venue, T0)
    stats.dt_max = 1.0
    method = make_method(density_method, Room.from_venue(venue))
    alerts = AlertTracker()
    known: set[str] = set()
    held: list[int] = []
    short: list[int] = []
    next_density = T0
    next_progress = 10.0
    steps = int(round(seconds / STEP_S))
    now = T0
    for k in range(1, steps + 1):
        exact = crowd.step(STEP_S)
        now = T0 + k * STEP_S
        fixes = {tag: SimpleNamespace(kind="truth", x=x, y=y, age=0.0) for tag, x, y in exact}
        events = []
        for tag in known | set(fixes):
            f = fixes.get(tag)
            events += tracker.update(tag, "truth", f.x if f else None, f.y if f else None, now)
        known = set(fixes) | {t for t in known if tracker.at_booth(t) is not None}
        for tag, intent in crowd.intents().items():
            stats.intents.setdefault(tag, intent)
        stats.observe(now, fixes, events, tracker.at_booth, False)
        if now >= next_density - 1e-9:
            next_density = now + density_every_s
            res = method.analyze([(f.x, f.y) for f in fixes.values()], threshold)
            stats.on_density(now, res, alerts.update(now, res.hotspots), density_method, threshold)
        for tag in crowd.pop_left():
            stats.mark_left(tag, now)
        crowd.pop_finished()
        if k * STEP_S >= warmup_s:
            n = crowd.level()
            held.append(n)
            short.append(max(0, crowd.target - n))
        if progress is not None and k * STEP_S >= next_progress:
            next_progress += 10.0
            progress(k / steps)
    stats.freeze(now, "stop")
    a = analyse(stats, now=now)
    sim_s = steps * STEP_S
    doors = a["doors"]
    metrics = metrics_of(a)
    n = len(held)
    return {
        "people": people, "seed": seed, "sim_s": round(sim_s, 1), "warmup_s": warmup_s,
        "held": {"target": crowd.target, "mean": round(sum(held) / n, 1) if n else 0.0,
                 "min": min(held, default=0), "max": max(held, default=0)},
        "short_mean": round(sum(short) / n, 1) if n else 0.0,
        "doors": doors, "metrics": metrics, "analysis": a,
        "wall_s": round(time.perf_counter() - wall0, 1),
    }


def trial_folder(folder: Path | str, **kw) -> dict:
    """trial() on a layout folder (room.json + booths.json, e.g. one saved by Edit layout)."""
    return trial(load_venue(folder=Path(folder)), **kw)
