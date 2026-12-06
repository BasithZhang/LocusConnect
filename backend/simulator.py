"""Deterministic 2 Hz source and its in-memory, single-session fog processor."""

import json
import os
import subprocess
import sys
import threading
import time
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from functools import lru_cache
from math import cos, pi, sin
from random import Random
from pathlib import Path
from uuid import uuid4

from .model import (CELL_SIZE_RANGE, CELL_SIZES, DEFAULT_THRESHOLD, IDS, THRESHOLD_RANGE, analyze, default_threshold,
                    exceeded_ids, people_needed, valid_cell_size,
                    finite_number, ids_for)


# Built-in scripted presets, plus the same three scenarios played by venue-sim (JuPedSim pedestrian model + UWB
# measurement model) and exported with venue-sim/export_locusconnect.py into data/jupedsim/<name>.json.
OPEN_PRESETS = ("dispersed", "convergence", "narrow")
CORRIDOR_PRESETS = ("corridor_dispersed", "corridor_convergence", "corridor_narrow")
PRESETS = OPEN_PRESETS + CORRIDOR_PRESETS
REPLAYS = {"jps_dispersed": "dispersed", "jps_convergence": "convergence", "jps_narrow": "narrow",
           "jps_corridor_dispersed": "corridor_dispersed", "jps_corridor_convergence": "corridor_convergence",
           "jps_corridor_narrow": "corridor_narrow",
           # JuPedSim only: an entrance in the north long wall and an exit in the south one; people stand around,
           # browse, come in and linger, or pass straight through (venue-sim/make_lab_run.py "mixed")
           "jps_mixed": "mixed", "jps_corridor_mixed": "corridor_mixed"}
REPLAY_DIR = Path(__file__).resolve().parent.parent / "data" / "jupedsim"
SCENARIOS = PRESETS + tuple(REPLAYS)
FRAME_INTERVAL = 0.5
LAB_SPEEDS = (1, 2, 5, 10)
PEOPLE_CHOICES = (5, 10, 15, 20)     # sizes compared on the Experiments page
PEOPLE_RANGE = (1, 99)               # any number of participants can be typed on the Live Monitor
# venue-sim checkout used to simulate a JuPedSim run for a crowd size that has not been exported yet
VENUE_SIM = Path(os.environ.get("LOCUSCONNECT_VENUE_SIM",
                                Path(__file__).resolve().parents[2] / "Simulation" / "venue-sim"))
START = ((1.3, 2.1), (2.8, 4.1), (5.6, 1.8), (8.0, 4.2), (11.1, 2.8))
# Gathering spots: the five people stand 0.2-0.3 m from the centre of one 1 m x 1 m cell, so that cell holds 5.
TARGETS = {
    "dispersed": START,
    # all five walk into cell (3, 2) (x 3-4 m, y 2-3 m)
    "convergence": ((3.3, 2.3), (3.3, 2.7), (3.7, 2.3), (3.7, 2.7), (3.5, 2.5)),
    # all five queue into cell (11, 2) against the east wall
    "narrow": ((11.3, 2.3), (11.3, 2.7), (11.7, 2.3), (11.7, 2.7), (11.5, 2.5)),
}

# Corridor + intersection room (dashboard coordinates, top-left origin, y down): 2 m partitions leave a 2 m east-west
# corridor (y 2-4) crossed by a 2 m north-south corridor (x 6-8). Cells under a partition can never hold anyone.
CORRIDOR_WALLS = ({"x0": 0, "y0": 0, "x1": 6, "y1": 2}, {"x0": 0, "y0": 4, "x1": 6, "y1": 6},
                  {"x0": 8, "y0": 0, "x1": 12, "y1": 2}, {"x0": 8, "y0": 4, "x1": 12, "y1": 6})
# Scripted corridor paths: waypoints that stay inside the corridors (turns happen in the intersection, x 7, y 3).
CORRIDOR_START = ((1.5, 3.0), (7.0, 0.9), (7.0, 5.1), (9.0, 3.0), (11.0, 3.0))
CORRIDOR_PATHS = {
    "corridor_dispersed": tuple((p,) for p in CORRIDOR_START),
    # everyone meets in the intersection: cell (7, 3) holds 5
    "corridor_convergence": (((1.5, 3.0), (7.3, 3.3)), ((7.0, 0.9), (7.0, 2.6), (7.7, 3.3)), ((7.0, 5.1), (7.5, 3.5)),
                             ((9.0, 3.0), (7.3, 3.7)), ((11.0, 3.0), (7.7, 3.7))),
    # everyone walks into the dead end of the east corridor: cell (11, 2) holds 5
    "corridor_narrow": (((1.5, 3.0), (11.3, 2.7)), ((7.0, 0.9), (7.0, 2.6), (11.3, 2.3)),
                        ((7.0, 5.1), (7.0, 3.2), (11.5, 2.5)), ((9.0, 3.0), (11.7, 2.3)), ((11.0, 3.0), (11.7, 2.7))),
}


def _along(path, w):
    """The point a fraction w (0-1) of the way along a polyline."""
    if len(path) == 1:
        return path[0]
    legs = [((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5 for (x0, y0), (x1, y1) in zip(path, path[1:])]
    d = w * sum(legs)
    for i, leg in enumerate(legs):
        if d <= leg or i == len(legs) - 1:
            (ax, ay), (bx, by) = path[i], path[i + 1]
            f = 0.0 if leg == 0 else min(1.0, d / leg)
            return (ax + f * (bx - ax), ay + f * (by - ay))
        d -= leg
    return path[-1]


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def validate_threshold(value):
    """Density threshold in persons/m2: a whole number from 2 to 20 (default 5 = 5 people in a 1 m2 cell)."""
    low, high = THRESHOLD_RANGE
    if not finite_number(value) or not low <= value <= high:
        raise ValueError(f"Threshold must be a whole number of persons/m2 from {low} to {high}.")
    if Decimal(str(value)) % 1:
        raise ValueError("Threshold must be a whole number of persons/m2.")
    return int(value)


def _smooth(value):
    return value * value * (3 - 2 * value)


def _weight(elapsed):
    if elapsed < 6:
        return 0
    if elapsed < 18:
        return _smooth((elapsed - 6) / 12)
    if elapsed <= 28:
        return 1
    if elapsed < 42:
        return 1 - _smooth((elapsed - 28) / 14)
    return 0


# ------------------------------------------------------------------ scripted runs with more than 5 people
# Same movements, any crowd size: everyone starts in a different cell (spread over the walkable floor); in convergence
# and narrow passage they pack 5 to a cell (0.2 m apart) into the cells nearest the gathering spot, filling one cell
# after another. In the corridor room paths turn at the corridor centre line so nobody walks through a partition.
PACK = ((-0.2, -0.2), (-0.2, 0.2), (0.2, -0.2), (0.2, 0.2), (0.0, 0.0))
GATHER = {"convergence": (3, 2), "narrow": (11, 2), "corridor_convergence": (7, 3), "corridor_narrow": (11, 2)}


def _walkable_cells(corridor):
    cells = [(x, y) for y in range(6) for x in range(12)]
    if corridor:
        cells = [(x, y) for x, y in cells if 2 <= y < 4 or 6 <= x < 8]
    return cells


@lru_cache(maxsize=None)
def _crowd_paths(scenario, people, seed):
    corridor = scenario.startswith("corridor_")
    move = scenario.removeprefix("corridor_")
    cells = _walkable_cells(corridor)
    rng = Random(seed * 1000 + people + (500 if corridor else 0))
    pool = cells * -(-people // len(cells))                 # one person per cell, more only when the room is full
    starts = rng.sample(pool, people)
    starts = [(x + 0.5 + rng.uniform(-0.15, 0.15), y + 0.5 + rng.uniform(-0.15, 0.15)) for x, y in starts]
    if move == "dispersed":
        return tuple((p,) for p in starts)
    gx, gy = GATHER[scenario]
    # fill compact squares aligned to the grid: first the 2 x 2 m square holding the gathering cell, then the 4 x 4 m
    # square around it, then outwards; so 20 people fill exactly one 2 m cell (and four 1 m cells), whatever grid is set
    sq = lambda c, k: (c[0] // k, c[1] // k)                       # noqa: E731
    cx, cy = (gx // 2) * 2 + 1, (gy // 2) * 2 + 1                  # centre of that 2 x 2 m square
    block = lambda c: abs(sq(c, 2)[0] * 2 + 1 - cx) + abs(sq(c, 2)[1] * 2 + 1 - cy)   # noqa: E731  2 x 2 m squares
    near = sorted(cells, key=lambda c: (sq(c, 2) != sq((gx, gy), 2), block(c), sq(c, 2),     # one square at a time
                                        abs(c[0] + 0.5 - gx - 0.5) + abs(c[1] + 0.5 - gy - 0.5), c))
    slots = [(cx + 0.5 + dx, cy + 0.5 + dy) for cx, cy in near[:(people + 4) // 5] for dx, dy in PACK][:people]
    # nearest people take the slots of the gathering cell first
    order = sorted(range(people), key=lambda i: abs(starts[i][0] - (gx + 0.5)) + abs(starts[i][1] - (gy + 0.5)))
    paths = [None] * people
    for slot, i in zip(slots, order):
        (sx, sy), (tx, ty) = starts[i], slot
        path = [(sx, sy)]
        if corridor and not 2 <= sy < 4 and not 6 <= tx < 8:  # from the north / south arm into the east-west corridor
            path.append((sx, min(3.7, max(2.3, ty))))
        elif corridor and not 2 <= ty < 4 and not 6 <= sx < 8:
            path.append((min(7.7, max(6.3, tx)), sy))
        path.append((tx, ty))
        paths[i] = tuple(path)
    return tuple(paths)


def positions(scenario, elapsed, seed=9, people=5):
    """Match the Phase 1 continuous 48-second paths without browser computation (5 people); larger crowds follow the
    same movement with generated paths."""
    if scenario not in SCENARIOS:
        raise ValueError("Unknown scenario.")
    if not finite_number(elapsed):
        raise ValueError("Elapsed time must be finite.")
    t = elapsed % 48
    weight = 0 if scenario in ("dispersed", "corridor_dispersed") else _weight(t)
    if people != 5 and scenario in PRESETS:
        sway = 1 - 0.75 * weight
        tags = []
        for index, (identity, path) in enumerate(zip(ids_for(people), _crowd_paths(scenario, people, seed))):
            phase = (index + 1) * (seed + 1) * 0.37
            x, y = _along(path, weight)
            tags.append({"id": identity, "x": x + 0.08 * sway * (sin(t * pi / 24 + phase) - sin(phase)),
                         "y": y + 0.08 * sway * (cos(t * pi / 24 + phase) - cos(phase))})
        return tags
    tags = []
    sway = 1 - 0.75 * weight                       # people standing packed together sway less
    for index, identity in enumerate(IDS):
        phase = (index + 1) * (seed + 1) * 0.37
        dx = 0.11 * sway * (sin(t * pi / 24 + phase) - sin(phase))
        dy = 0.14 * sway * (cos(t * pi / 24 + phase) - cos(phase))
        if scenario in CORRIDOR_PATHS:                  # along the corridors, never through a wall
            x, y = _along(CORRIDOR_PATHS[scenario][index], weight)
            tags.append({"id": identity, "x": x + dx * 0.6, "y": y + dy * 0.6})
            continue
        start, target = START[index], TARGETS[scenario][index]
        tags.append({"id": identity, "x": start[0] + weight * (target[0] - start[0]) + dx,
                     "y": start[1] + weight * (target[1] - start[1]) + dy})
    return tags


@dataclass
class SourceFrame:
    frame_id: int
    elapsed: float
    event_time: str
    ground_truth: list
    observed: list


def replay_path(scenario, people=5):
    """data/jupedsim/<name>.json (5 people) or <name>_n<people>.json (made by venue-sim/make_lab_people.py)."""
    return REPLAY_DIR / (f"{REPLAYS[scenario]}.json" if people == 5 else f"{REPLAYS[scenario]}_n{people}.json")


def people_available(scenario):
    """Crowd sizes ready to play now: scripted presets generate any size (the common ones are listed); JuPedSim runs
    list every exported file (<name>.json = 5 people, <name>_n<N>.json); other sizes are simulated on request."""
    if scenario not in REPLAYS:
        return PEOPLE_CHOICES
    found = {5} if replay_path(scenario, 5).exists() else set()
    for f in REPLAY_DIR.glob(f"{REPLAYS[scenario]}_n*.json"):
        tail = f.stem[len(REPLAYS[scenario]) + 2:]
        if tail.isdigit():
            found.add(int(tail))
    return tuple(sorted(found))


def valid_people(value):
    if isinstance(value, bool) or not isinstance(value, int) or not PEOPLE_RANGE[0] <= value <= PEOPLE_RANGE[1]:
        raise ValueError(f"People must be a whole number from {PEOPLE_RANGE[0]} to {PEOPLE_RANGE[1]}.")
    return value


_JOBS = {}                           # (scenario, people) -> {"status": "running" | "failed", "error", "started"}
_JOBS_LOCK = threading.Lock()


def generation_status(scenario, people):
    """'ready', 'running', 'failed' or 'none' for a JuPedSim run of this size."""
    if scenario not in REPLAYS or replay_path(scenario, people).exists():
        return {"status": "ready"}
    with _JOBS_LOCK:
        job = _JOBS.get((scenario, people))
        return dict(job) if job else {"status": "none"}


def generate_replay(scenario, people):
    """Simulate a missing JuPedSim run in the background with venue-sim (make_lab_run.py). Returns its status."""
    state = generation_status(scenario, people)
    if state["status"] in ("ready", "running"):
        return state
    name = REPLAYS[scenario]
    room = "corridor" if name.startswith("corridor_") else "open"
    move = name.removeprefix("corridor_")
    py = VENUE_SIM / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not (VENUE_SIM / "make_lab_run.py").exists() or not py.exists():
        job = {"status": "failed", "error": f"venue-sim not found at {VENUE_SIM} (set LOCUSCONNECT_VENUE_SIM)."}
        with _JOBS_LOCK:
            _JOBS[(scenario, people)] = job
        return dict(job)
    out = replay_path(scenario, people)
    job = {"status": "running", "started": time.time(), "error": None}
    with _JOBS_LOCK:
        _JOBS[(scenario, people)] = job

    def run():
        try:
            tmp = out.with_suffix(".part.json")
            done = subprocess.run([str(py), "make_lab_run.py", move, room, str(people), str(tmp)], cwd=VENUE_SIM,
                                  capture_output=True, text=True, timeout=900, encoding="utf-8", errors="replace",
                                  env={**os.environ, "PYTHONUTF8": "1"})
            if done.returncode != 0 or not tmp.exists():
                raise RuntimeError((done.stderr or done.stdout or "simulation failed").strip().splitlines()[-1][:300])
            os.replace(tmp, out)
            replay_walls.cache_clear()
            with _JOBS_LOCK:
                _JOBS.pop((scenario, people), None)
        except Exception as error:                        # reported on the dashboard; the old run keeps playing
            with _JOBS_LOCK:
                _JOBS[(scenario, people)] = {"status": "failed", "error": str(error)}

    threading.Thread(target=run, name=f"jupedsim-{scenario}-{people}", daemon=True).start()
    return dict(job)


@lru_cache(maxsize=None)
def replay_anchors(scenario):
    """UWB anchors of a venue-sim replay ({id, x, y, h, range}, dashboard coordinates); [] for scripted presets."""
    if scenario not in REPLAYS:
        return ()
    path = REPLAY_DIR / f"{REPLAYS[scenario]}.json"
    if not path.exists():
        return ()
    return tuple(json.loads(path.read_text(encoding="utf-8")).get("anchors") or ())


@lru_cache(maxsize=None)
def replay_walls(scenario, people=5):
    """Partition walls of the room ({x0, y0, x1, y1}, dashboard coordinates); () for the open lab."""
    if scenario in CORRIDOR_PRESETS:
        return CORRIDOR_WALLS
    if scenario not in REPLAYS:
        return ()
    path = replay_path(scenario, people)
    if not path.exists():
        return ()
    return tuple(json.loads(path.read_text(encoding="utf-8")).get("walls") or ())


def replay_doors(scenario, people=5):
    """Door openings of a JuPedSim room with doors ([{kind, x0, x1, y}], dashboard coordinates); [] otherwise."""
    if scenario not in REPLAYS or not replay_path(scenario, people).exists():
        return []
    return _doors_of(str(replay_path(scenario, people)))


@lru_cache(maxsize=None)
def _doors_of(path):
    return json.loads(Path(path).read_text(encoding="utf-8")).get("doors") or []


@lru_cache(maxsize=None)
def replay_frames(scenario, people=5):
    """Frames of a venue-sim replay: [{ground_truth:[...], observed:[...]}], N tags, 12 x 6 m, top-left origin.
    Observed coordinates may be null (no UWB reading had arrived); the fog reports those tags as invalid."""
    path = replay_path(scenario, people)
    if not path.exists():
        raise ValueError(f"Replay data missing: {path.name}. Export it with venue-sim/export_locusconnect.py.")
    data = json.loads(path.read_text(encoding="utf-8"))
    frames = data.get("frames") or []
    for frame in frames:
        for key in ("ground_truth", "observed"):
            if sorted(tag.get("id") for tag in frame[key]) != list(ids_for(people)):
                raise ValueError(f"{path.name}: every frame needs exactly {people} tags (tag_01..).")
    if not frames:
        raise ValueError(f"{path.name} has no frames.")
    return tuple(frames)


def source_frame(scenario, frame_id, seed=9, clock=utc_now, people=5):
    elapsed = frame_id * FRAME_INTERVAL
    if scenario in REPLAYS:
        frames = replay_frames(scenario, people)
        frame = frames[min(frame_id, len(frames) - 1)]
        return SourceFrame(frame_id, elapsed, clock(), deepcopy(frame["ground_truth"]), deepcopy(frame["observed"]))
    clean = positions(scenario, elapsed, seed, people)
    # Noise-free now, but separate objects allow a later adapter to alter observed
    # data without corrupting the clean reference or feeding truth into the fog.
    return SourceFrame(frame_id, elapsed, clock(), deepcopy(clean), deepcopy(clean))


class Session:
    """Controls never create motion events; only processed source frames can."""

    def __init__(self, clock=utc_now):
        self.clock = clock
        self.instance_id = str(uuid4())
        self.scenario = "dispersed"
        self.cell_m = 1                      # cell side (m); the controlled evaluation always uses 1 m
        self.threshold = DEFAULT_THRESHOLD   # people per cell
        self.seed = 9
        self.speed = 1
        self.people = 5                      # chosen crowd size (JuPedSim runs)
        self._playing = 5                    # crowd size actually playing (5 while a larger JuPedSim run is simulated)
        self.fog_input = "uwb"               # JuPedSim runs: "uwb" readings, or "truth" = exact positions (no UWB error)
        self.revision = 0
        self.reset()

    def reset(self):
        self.running = False
        self.playback = "ready"
        self.session_id = str(uuid4())
        self.events = []
        self._event_sequence = 0
        self._process(source_frame(self.scenario, 0, self.seed, self.clock, self._effective()), baseline=True)

    def configure(self, threshold):
        self.threshold = validate_threshold(threshold)
        self.reset()

    def set_scenario(self, scenario):
        if scenario not in SCENARIOS:
            raise ValueError("Unknown scenario.")
        if scenario in REPLAYS:
            generate_replay(scenario, self.people)                # this size is simulated if it is missing
            replay_frames(scenario, self._effective(scenario))   # fail before changing state if data is missing
        self.scenario = scenario
        self._playing = self._effective(scenario)
        self.reset()

    def _effective(self, scenario=None):
        """People actually playing: the chosen size, or 5 while a JuPedSim run of that size is still being simulated."""
        scenario = scenario or self.scenario
        if scenario not in REPLAYS or replay_path(scenario, self.people).exists():
            return self.people
        return 5

    def set_people(self, people):
        self.people = valid_people(people)
        if self.scenario in REPLAYS:
            generate_replay(self.scenario, self.people)   # no-op if it exists; otherwise plays 5 until it is ready
        self.set_scenario(self.scenario)     # reload the run with this crowd size

    def poll_generation(self):
        """Switch to the chosen crowd size as soon as its JuPedSim run has been simulated."""
        if self.scenario in REPLAYS and self._playing != self.people and replay_path(self.scenario, self.people).exists():
            self.set_scenario(self.scenario)
            return True
        return False

    def set_cell_size(self, cell_m):
        """Change the grid. The density threshold stays; the people a cell needs scale with its area."""
        self.cell_m = valid_cell_size(cell_m)
        self.reset()

    def set_fog_input(self, source):
        if source not in ("uwb", "truth"):
            raise ValueError("Fog input must be 'uwb' or 'truth'.")
        self.fog_input = source
        self.reset()

    def set_speed(self, speed):
        if speed not in LAB_SPEEDS:
            raise ValueError(f"Speed must be one of {LAB_SPEEDS}.")
        self.speed = speed
        self.revision += 1

    def start(self):
        if not self.running:
            self.running = True
            self.playback = "running"
            self.revision += 1

    def pause(self):
        if self.playback != "paused":
            self.running = False
            self.playback = "paused"
            self.revision += 1

    def tick(self):
        if self.running:
            if self.scenario in REPLAYS and self.frame_id + 1 >= len(replay_frames(self.scenario, self._effective())):
                self.pause()                 # a recorded run plays once; Reset replays it
                return
            self._process(source_frame(self.scenario, self.frame_id + 1, self.seed, self.clock, self._effective()))

    def begin_evaluation(self, frame, threshold):
        """Start a separate source session using the same authoritative fog path."""
        self.speed = 1                       # the controlled evaluation always runs at real time
        self.cell_m = 1                      # and on the 1 m grid of its fixtures
        self.fog_input = "uwb"               # with its own declared observations
        self.threshold = validate_threshold(threshold)
        self.session_id = str(uuid4())
        self.events = []
        self._event_sequence = 0
        self.running = True
        self.playback = "running"
        self._process(frame, baseline=True)

    def process_evaluation(self, frame):
        self._process(frame)

    def _process(self, frame, baseline=False):
        received_at = self.clock()
        used = frame.ground_truth if self.fog_input == "truth" else frame.observed   # truth: UWB error removed
        state = analyze(used, self.threshold, ids_for(len(used)), self.cell_m)
        processed_at = self.clock()
        if not baseline:
            # one EXCEEDED / CLEARED event per cell-state transition
            before, now = exceeded_ids(self.state), exceeded_ids(state)
            counts = {cell["id"]: cell["occupancy"] for cell in state["cells"]}
            for cell in sorted(before ^ now, key=lambda c: tuple(int(v) for v in c.split(",")[::-1])):
                self._event_sequence += 1
                occupancy = counts.get(cell, 0)
                self.events.append({
                    "id": f"{self.session_id}:{self._event_sequence}",
                    "session_id": self.session_id,
                    "elapsed": frame.elapsed,
                    "frame_id": frame.frame_id,
                    "event_time": frame.event_time,
                    "received_at": received_at,
                    "processed_at": processed_at,
                    "cell": cell,
                    "kind": "EXCEEDED" if cell in now else "CLEARED",
                    "occupancy": occupancy,
                    "density": float(occupancy),
                })
            self.events = self.events[-100:]
        self.frame_id = frame.frame_id
        self.elapsed = frame.elapsed
        self.event_time = frame.event_time
        self.received_at = received_at
        self.processed_at = processed_at
        self.ground_truth = deepcopy(frame.ground_truth)
        self.state = state
        self.revision += 1

    def snapshot(self):
        return deepcopy({
            "type": "state",
            "instance_id": self.instance_id,
            "session_id": self.session_id,
            "revision": self.revision,
            "frame_id": self.frame_id,
            "elapsed": self.elapsed,
            "scenario": self.scenario,
            "threshold": self.threshold,
            "seed": self.seed,
            "speed": self.speed,
            "running": self.running,
            "playback": self.playback,
            "event_time": self.event_time,
            "received_at": self.received_at,
            "processed_at": self.processed_at,
            "emitted_at": self.clock(),
            "ground_truth": self.ground_truth,
            "anchors": list(replay_anchors(self.scenario)),
            "walls": list(replay_walls(self.scenario, self._effective())),
            "doors": replay_doors(self.scenario, self._effective()), "fog_input": self.fog_input,
            "cell_m": self.cell_m, "cell_need": people_needed(self.threshold, self.cell_m * self.cell_m),
            "cell_sizes": list(CELL_SIZES), "cell_size_range": list(CELL_SIZE_RANGE), "room": {"width": 12, "height": 6},
            "people": self._effective(), "people_choice": self.people, "people_range": list(PEOPLE_RANGE),
            "people_available": list(people_available(self.scenario)),
            "generation": generation_status(self.scenario, self.people),
            "events": self.events,
            **self.state,
        })
