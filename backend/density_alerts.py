"""Hotspot alerts: a hotspot alerts after ALERT_ON_S above the threshold and clears after ALERT_OFF_S without it.

Hotspots are matched frame to frame by centroid within MATCH_M (greedy, nearest pair first). The same tracker,
with on_s=2 and off_s=0, turns reference hotspots into reference episodes for the scorer. Pure Python.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Literal, Sequence

from backend.density import Hotspot

ALERT_ON_S = 2.0
ALERT_OFF_S = 3.0
MATCH_M = 1.5


@dataclass
class Episode:
    id: int
    onset: float                 # first frame of the track
    start: float | None          # alert time
    end: float                   # time last seen
    samples: list[tuple[float, float, float]] = field(default_factory=list)   # (t, x, y) per matched frame


@dataclass(frozen=True)
class AlertEvent:
    kind: Literal["alert", "clear"]
    id: int
    t: float
    x: float
    y: float
    people: int
    density: float


@dataclass
class Track:
    id: int
    hotspot: Hotspot
    onset: float
    last_seen: float
    alerting: bool
    episode: Episode


class AlertTracker:
    def __init__(self, on_s: float = ALERT_ON_S, off_s: float = ALERT_OFF_S, match_m: float = MATCH_M):
        self.on_s, self.off_s, self.match_m = on_s, off_s, match_m
        self.tracks: list[Track] = []
        self.episodes: list[Episode] = []
        self._next_id = 1

    @staticmethod
    def _event(kind, tr: Track, t: float) -> AlertEvent:
        h = tr.hotspot
        return AlertEvent(kind, tr.id, t, h.x, h.y, h.people, h.density)

    def update(self, t: float, hotspots: Sequence[Hotspot]) -> list[AlertEvent]:
        events: list[AlertEvent] = []
        pairs = sorted((math.hypot(tr.hotspot.x - h.x, tr.hotspot.y - h.y), ti, hi)
                       for ti, tr in enumerate(self.tracks) for hi, h in enumerate(hotspots))
        used_t, used_h = set(), set()
        for d, ti, hi in pairs:
            if d > self.match_m:
                break
            if ti in used_t or hi in used_h:
                continue
            used_t.add(ti)
            used_h.add(hi)
            tr, h = self.tracks[ti], hotspots[hi]
            tr.hotspot, tr.last_seen = h, t
            tr.episode.end = t
            tr.episode.samples.append((t, h.x, h.y))
        kept: list[Track] = []
        for ti, tr in enumerate(self.tracks):
            if ti in used_t:
                kept.append(tr)
            elif tr.alerting:
                if t - tr.last_seen >= self.off_s - 1e-9:
                    tr.episode.end = tr.last_seen
                    events.append(self._event("clear", tr, t))
                else:
                    kept.append(tr)
            # an unmatched pending track is dropped
        for hi, h in enumerate(hotspots):
            if hi not in used_h:
                tid = self._next_id
                self._next_id += 1
                kept.append(Track(tid, h, t, t, False, Episode(tid, t, None, t, [(t, h.x, h.y)])))
        for tr in kept:
            if not tr.alerting and t - tr.onset >= self.on_s - 1e-9:
                tr.alerting = True
                tr.episode.start = t
                self.episodes.append(tr.episode)
                events.append(self._event("alert", tr, t))
        self.tracks = kept
        return events

    def alerting(self) -> list[Track]:
        return [tr for tr in self.tracks if tr.alerting]

    def finish(self, t: float) -> None:
        """Close the open episodes at the end of a run (each ends when it was last seen). No event."""
        for tr in self.tracks:
            if tr.alerting:
                tr.episode.end = tr.last_seen
        self.tracks = []

    def reset(self) -> None:
        """Drop every track and episode, silently."""
        self.tracks = []
        self.episodes = []
