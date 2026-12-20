"""Getting crowded: a quiet early step before the crowding alert (5 people per m2).

UWB positions are a few centimetres to half a metre off, so a system that warns early cannot tell 4 people in a square
metre from 5. Rather than call 4 people "crowded", such a spot gets its own level. A spot warns when about 4 people are
counted in a 1.2 m2 circle round a person (a neighbour on the edge counts as a part) for ON_S, and stops after OFF_S.
Tested on 110 simulated runs (evaluation/early_warning, "simple count 4"), against 5 people in 1 m2: with 40 to 600
people it covers 92-98 % of crowded time and is there within 2 s in 88-97 % of cases; in 2-11 % of its time 3 people or
fewer were in a square metre there. It is worse in a nearly empty room (25 people: 18 %). Scored per spot, not per zone.
Pure Python.
"""
from __future__ import annotations

import math

from backend.density import Hotspot
from backend.density_alerts import AlertTracker
from backend.density_geom import Buckets

LEVEL = 5.0              # tested for the 5 people per m2 alert only: at another alert level there is no early step
RADIUS_M, EDGE_M, COUNT = 0.62, 0.03, 4.1
LINK_M = 0.8             # crowded people this close are one spot
ON_S, OFF_S = 1.0, 1.0
EASE_S = 3.0             # a zone stays listed this long after its last warning, so the list does not flicker


def tracker() -> AlertTracker:
    return AlertTracker(on_s=ON_S, off_s=OFF_S)


def early_spots(points) -> list[Hotspot]:
    pts = [(float(x), float(y)) for x, y in points]
    reach = RADIUS_M + 10 * EDGE_M
    b = Buckets(pts, reach)
    count = [sum(1 / (1 + math.exp((math.hypot(pts[j][0] - x, pts[j][1] - y) - RADIUS_M) / EDGE_M))
                 for j in b.near(x, y, reach)) for x, y in pts]
    hot = [i for i, c in enumerate(count) if c >= COUNT]
    sub = Buckets([pts[i] for i in hot], LINK_M)
    seen, out = set(), []
    for s in range(len(hot)):
        if s in seen:
            continue
        seen.add(s)
        stack, group = [s], []
        while stack:
            i = stack.pop()
            group.append(i)
            for j in sub.near(*sub.points[i], LINK_M):
                if j not in seen:
                    seen.add(j)
                    stack.append(j)
        w = [count[hot[i]] for i in group]
        x, y = (sum(sub.points[i][k] * v for i, v in zip(group, w)) / sum(w) for k in (0, 1))
        out.append(Hotspot(x, y, len(group), sum(w) / len(w), ()))
    return out


class EarlyZones:
    """The zones that are getting crowded and are not crowded yet."""

    def __init__(self):
        self._key, self._open = None, {}          # zone name -> [zone, since, last]

    def update(self, key, zones, spots, crowded: set[str], now: float) -> list[dict]:
        if key != self._key:
            self._key, self._open = key, {}
        for x, y in spots:
            z = min(zones, key=lambda z: z.distance(x, y))
            self._open.setdefault(z.name, [z, now, now])[2] = now
        self._open = {n: c for n, c in self._open.items() if now - c[2] < EASE_S and n not in crowded}
        return [{"where": n, "rect": list(z.rect), "for_s": round(now - since, 1)}
                for n, (z, since, _last) in sorted(self._open.items(), key=lambda kv: kv[1][1])]
