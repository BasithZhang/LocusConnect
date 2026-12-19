"""Booth presence tracking with hysteresis. Pure: no I/O, time comes in as `t`."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal

from backend.demo_venue import Booth, DemoVenue, Rect, RectIndex


@dataclass(frozen=True)
class PresenceEvent:
    kind: Literal["arrive", "leave"]
    tag: str
    booth_id: str
    t: float


@dataclass
class Visit:
    tag: str
    kind: str
    booth_id: str
    start: float
    end: float | None = None


@dataclass
class _TagState:
    kind: str = "actual"
    cand: str | None = None
    cand_since: float = 0.0
    current: str | None = None
    outside_since: float | None = None


def _edge_distance(r: Rect, x: float, y: float) -> float:
    """Distance from a point inside r to its nearest edge."""
    return min(x - r.x0, r.x1 - x, y - r.y0, r.y1 - y)


def _inside(b: Booth, x: float, y: float) -> bool:
    return b.area.contains(x, y) and not b.table.contains(x, y)


def _depth(b: Booth, x: float, y: float) -> float:
    """Depth inside the area: nearest edge of the area, or of the table (island)."""
    return min(_edge_distance(b.area, x, y), b.table.distance_outside(x, y))


def _outside_dist(b: Booth, x: float | None, y: float | None) -> float:
    """How far outside the booth's area a point is; inf with no fix."""
    if x is None or y is None:
        return float("inf")
    d = b.area.distance_outside(x, y)
    if d == 0.0 and b.table.contains(x, y):
        d = max(_edge_distance(b.table, x, y), 0.0)  # on the table: outside the area
    return d


class PresenceTracker:
    def __init__(self, venue: DemoVenue):
        self._booths = {b.id: b for b in venue.booths}
        self._index = RectIndex([(b, b.area) for b in venue.booths])   # the booths whose area may hold a point
        self._rules = venue.presence
        self._state: dict[str, _TagState] = {}
        self._visits: list[Visit] = []
        self._open: dict[str, Visit] = {}

    def reset(self) -> None:
        self._state.clear()
        self._visits.clear()
        self._open.clear()

    def at_booth(self, tag: str) -> str | None:
        st = self._state.get(tag)
        return st.current if st else None

    def visits(self) -> list[Visit]:
        return [replace(v) for v in self._visits]

    def has_visited(self, tag: str, booth_id: str) -> bool:
        return any(v.tag == tag and v.booth_id == booth_id for v in self._visits)

    def _best(self, x: float, y: float) -> str | None:
        best, best_d = None, -1.0
        for b in self._index.near(x, y):
            if _inside(b, x, y):
                d = _depth(b, x, y)
                if d > best_d:
                    best, best_d = b.id, d
        return best

    def update(self, tag: str, kind: str, x: float | None, y: float | None, t: float) -> list[PresenceEvent]:
        st = self._state.setdefault(tag, _TagState())
        st.kind = kind
        fix = x is not None and y is not None
        events: list[PresenceEvent] = []

        if st.current is not None:
            if _outside_dist(self._booths[st.current], x, y) > self._rules.leave_margin_m:
                if st.outside_since is None:
                    st.outside_since = t
                if t - st.outside_since >= self._rules.leave_s:
                    bid = st.current
                    visit = self._open.pop(tag)
                    visit.end = t
                    st.current, st.outside_since, st.cand = None, None, None
                    events.append(PresenceEvent("leave", tag, bid, t))
            else:
                st.outside_since = None
            if st.current is not None:
                return events

        # Not at a booth: track a candidate. It survives noise within the leave margin.
        if st.cand is not None and _outside_dist(self._booths[st.cand], x, y) > self._rules.leave_margin_m:
            st.cand = None
        best = self._best(x, y) if fix else None
        if best is not None and st.cand is None:  # a candidate within the margin is sticky
            st.cand, st.cand_since = best, t
        if st.cand is not None and t - st.cand_since >= self._rules.enter_s:
            st.current, st.outside_since = st.cand, None
            visit = Visit(tag, kind, st.cand, t)
            self._visits.append(visit)
            self._open[tag] = visit
            events.append(PresenceEvent("arrive", tag, st.cand, t))
        return events
