"""Deterministic 2 Hz source and its in-memory, single-session fog processor."""

from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from math import cos, pi, sin
from uuid import uuid4

from .model import IDS, analyze, finite_number


SCENARIOS = ("dispersed", "convergence", "narrow")
FRAME_INTERVAL = 0.5
START = ((1.3, 2.1), (2.8, 4.1), (5.6, 1.8), (8.0, 4.2), (11.1, 2.8))
TARGETS = {
    "dispersed": START,
    "convergence": ((1.4, 2.2), (2.7, 4.2), (3.2, 1.5), (6.4, 3.3), (8.7, 4.6)),
    "narrow": ((2.0, 2.6), (7.4, 4.4), (10.45, 1.4), (11.3, 4.2), (10.9, 2.8)),
}


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def validate_threshold(value):
    if not finite_number(value) or not 0.01 <= value <= 0.50:
        raise ValueError("Threshold must be a finite number from 0.01 to 0.50.")
    if Decimal(str(value)) % Decimal("0.01"):
        raise ValueError("Threshold must use increments of 0.01.")
    return float(value)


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


def positions(scenario, elapsed, seed=9):
    """Match the Phase 1 continuous 48-second paths without browser computation."""
    if scenario not in SCENARIOS:
        raise ValueError("Unknown scenario.")
    if not finite_number(elapsed):
        raise ValueError("Elapsed time must be finite.")
    t = elapsed % 48
    weight = 0 if scenario == "dispersed" else _weight(t)
    tags = []
    for index, identity in enumerate(IDS):
        phase = (index + 1) * (seed + 1) * 0.37
        dx = 0.11 * (sin(t * pi / 24 + phase) - sin(phase))
        dy = 0.14 * (cos(t * pi / 24 + phase) - cos(phase))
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


def source_frame(scenario, frame_id, seed=9, clock=utc_now):
    elapsed = frame_id * FRAME_INTERVAL
    clean = positions(scenario, elapsed, seed)
    # Noise-free now, but separate objects allow a later adapter to alter observed
    # data without corrupting the clean reference or feeding truth into the fog.
    return SourceFrame(frame_id, elapsed, clock(), deepcopy(clean), deepcopy(clean))


class Session:
    """Controls never create motion events; only processed source frames can."""

    def __init__(self, clock=utc_now):
        self.clock = clock
        self.instance_id = str(uuid4())
        self.scenario = "dispersed"
        self.threshold = 0.10
        self.seed = 9
        self.revision = 0
        self.reset()

    def reset(self):
        self.running = False
        self.playback = "ready"
        self.session_id = str(uuid4())
        self.events = []
        self._event_sequence = 0
        self._process(source_frame(self.scenario, 0, self.seed, self.clock), baseline=True)

    def configure(self, threshold):
        self.threshold = validate_threshold(threshold)
        self.reset()

    def set_scenario(self, scenario):
        if scenario not in SCENARIOS:
            raise ValueError("Unknown scenario.")
        self.scenario = scenario
        self.reset()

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
            self._process(source_frame(self.scenario, self.frame_id + 1, self.seed, self.clock))

    def begin_evaluation(self, frame, threshold):
        """Start a separate source session using the same authoritative fog path."""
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
        state = analyze(frame.observed, self.threshold)
        processed_at = self.clock()
        if not baseline:
            previous = {zone["id"]: zone["exceeded"] for zone in self.state["zones"]}
            for zone in state["zones"]:
                if zone["exceeded"] != previous[zone["id"]]:
                    self._event_sequence += 1
                    self.events.append({
                        "id": f"{self.session_id}:{self._event_sequence}",
                        "session_id": self.session_id,
                        "elapsed": frame.elapsed,
                        "frame_id": frame.frame_id,
                        "event_time": frame.event_time,
                        "received_at": received_at,
                        "processed_at": processed_at,
                        "zone": zone["id"],
                        "kind": "EXCEEDED" if zone["exceeded"] else "CLEARED",
                        "occupancy": zone["occupancy"],
                        "density": zone["density"],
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
            "running": self.running,
            "playback": self.playback,
            "event_time": self.event_time,
            "received_at": self.received_at,
            "processed_at": self.processed_at,
            "emitted_at": self.clock(),
            "ground_truth": self.ground_truth,
            "events": self.events,
            **self.state,
        })
