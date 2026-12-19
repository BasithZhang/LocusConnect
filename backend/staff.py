"""Security staff and the crowding alerts: the level of each alert, who is dealing with it, and what has cleared.

Crowding is a process, not a snapshot, so the level comes from how long a spot has been crowded:
  * look: a new alert. One short crowding can clear by itself, so staff only watch it;
  * act: still crowded ACT_AFTER_S later. Somebody should go there.
Staff answer an alert from their page ("I'm going", "I'm there") and the organizer sees who. Kept in memory only, per
mode, event and layout. No positions of people and no tag ids come in here. Pure Python.
"""
from __future__ import annotations

import math
from collections import deque

ACT_AFTER_S = 30.0
RESUME_S = 10.0          # a spot that alerts again this soon, this near, is the same crowd: its staff answer is kept
RESUME_M = 2.0
LOG_KEEP = 20
WHO_MAX = 24
STATES = ("going", "there")


def level_of(for_s) -> str:
    return "act" if isinstance(for_s, (int, float)) and for_s >= ACT_AFTER_S else "look"


def clean_who(who: str | None) -> str:
    """A staff name or team as typed, on one line; "Staff" when empty."""
    return " ".join("".join(c if c.isprintable() else " " for c in who or "").split())[:WHO_MAX].strip() or "Staff"


class StaffDesk:
    def __init__(self):
        self.log: deque[dict] = deque(maxlen=LOG_KEEP)      # cleared alerts, newest first
        self._key = None
        self._open: dict[int, dict] = {}
        self._now = 0.0

    def annotate(self, key, alerts: list[dict], now: float) -> list[dict]:
        """Add "level" and "staff" ({who, state} or None) to each alert, and log the ones that are gone. `key` names
        the mode, event and layout: when it changes everything starts afresh."""
        if key != self._key:
            self._key, self._open = key, {}
            self.log.clear()
        self._now = now
        live = {a["id"] for a in alerts}
        for aid in [i for i in self._open if i not in live]:
            c = self._open.pop(aid)
            self.log.appendleft({"where": c["where"], "started": c["since"], "ended": now,
                                 "lasted_s": round(max(0.0, now - c["since"]), 1), "level": c["level"],
                                 "people": c["people"], "density": c["density"],
                                 "who": c["staff"]["who"] if c["staff"] else None, "answer_s": c["answer_s"],
                                 "_x": c["x"], "_y": c["y"], "_staff": c["staff"]})
        for a in alerts:
            c = self._open.get(a["id"])
            if c is None:
                c = self._open[a["id"]] = {"since": a["since"] if a["since"] is not None else now, "people": 0,
                                           "density": 0.0, "staff": self._resumed(a, now), "answer_s": None}
            c.update(where=a["where"], x=a["x"], y=a["y"], level=level_of(a["for_s"]),
                     people=max(c["people"], a["people"]), density=max(c["density"], a["density"]))
            a["level"] = c["level"]
            a["staff"] = dict(c["staff"]) if c["staff"] else None
        return alerts

    def _resumed(self, a: dict, now: float) -> dict | None:
        for e in self.log:
            if e["_staff"] and now - e["ended"] <= RESUME_S and math.hypot(a["x"] - e["_x"], a["y"] - e["_y"]) <= RESUME_M:
                return dict(e["_staff"])
        return None

    def respond(self, alert_id: int, state: str | None, who: str | None) -> bool:
        """Staff answer an alert; state None takes the answer back. False: that alert has already cleared."""
        c = self._open.get(alert_id)
        if c is None:
            return False
        if state is None:
            c["staff"], c["answer_s"] = None, None
            return True
        if state not in STATES:
            raise ValueError(f"unknown state {state!r}")
        c["staff"] = {"who": clean_who(who), "state": state}
        if c["answer_s"] is None:
            c["answer_s"] = round(max(0.0, self._now - c["since"]), 1)
        return True

    def history(self) -> list[dict]:
        return [{k: v for k, v in e.items() if not k.startswith("_")} for e in self.log]
