"""Crowding per zone, for the organizer and the security staff: which zones are crowded, for how long, who is going.

The density method finds groups of people. Groups split, merge and drift, so staff are not sent to a group but to a
zone (backend.demo_venue.crowd_zones): a block of booths where the layout names them, else a booth's visitor area, the
stage, a door or a named area. However many groups a zone holds, it is one entry.

Crowding is a process, not a snapshot, so the level comes from how long the zone has been crowded:
  * look: a new one. A short crowding can clear by itself, so staff only watch it;
  * act: the zone is still crowded ACT_AFTER_S later. Somebody should go there.
Staff answer a zone from their page ("I'm going", "I'm there") and the organizer sees who. Kept in memory only, per
mode, event and layout. No positions of people and no tag ids go out of here. Pure Python.
"""
from __future__ import annotations

import itertools

ACT_AFTER_S = 30.0
EASE_S = 5.0             # a zone stays listed ("clearing") this long after its last alert, so a brief dip does not end it
STICK_M = 1.0            # a group that drifts this little out of its zone still counts there
LOG_KEEP = 20            # cleared zones on the staff page; the event report gets them all
CASES_MAX = 2000
WHO_MAX = 24
STATES = ("going", "there")
_ids = itertools.count(1)                # never reused, so a late answer cannot hit another mode's or event's zone


def level_of(for_s: float) -> str:
    return "act" if for_s >= ACT_AFTER_S else "look"


def clean_who(who: str | None) -> str:
    """A staff name or team as typed, on one line; "Staff" when empty."""
    return " ".join("".join(c if c.isprintable() else " " for c in who or "").split())[:WHO_MAX].strip() or "Staff"


class StaffDesk:
    def __init__(self):
        self.cleared: list[dict] = []                       # this event's cleared zones, oldest first
        self._key = None
        self._open: dict[str, dict] = {}                    # zone name -> its case
        self._spot_zone: dict[int, object] = {}             # alert id -> the zone it was last counted in
        self._started: list[dict] = []
        self._now = 0.0

    def _zone(self, zones, a: dict):
        """The zone an alert belongs to: the nearest one, but it keeps the zone it had while it is still about there."""
        old = self._spot_zone.get(a["id"])
        z = old if old is not None and old.distance(a["x"], a["y"]) <= STICK_M \
            else min(zones, key=lambda z: z.distance(a["x"], a["y"]))
        self._spot_zone[a["id"]] = z
        return z

    def update(self, key, zones, alerts: list[dict], now: float) -> list[dict]:
        """The crowded zones now, from the steady alerts (one per group). `key` names the mode, event and layout: when
        it changes everything starts afresh."""
        if key != self._key:
            self._key, self._open, self._spot_zone, self._started = key, {}, {}, []
            self.cleared = []
        self._now = now
        live = {a["id"] for a in alerts}
        self._spot_zone = {i: z for i, z in self._spot_zone.items() if i in live}
        found: dict[str, tuple] = {}
        for a in alerts:
            z = self._zone(zones, a)
            found.setdefault(z.name, (z, []))[1].append(a)
        for name, (z, spots) in found.items():
            worst = max(spots, key=lambda a: a["density"])
            c = self._open.get(name)
            if c is None:
                since = min(a["since"] if a["since"] is not None else now for a in spots)
                c = self._open[name] = {"id": next(_ids), "zone": z, "since": since, "staff": None, "answer_s": None,
                                        "peak_people": 0, "peak_density": 0.0}
                self._started.append({"id": c["id"], "t": since, "where": name, "people": sum(a["people"] for a in spots),
                                      "density": worst["density"]})
            c.update(last=now, groups=len(spots), people=sum(a["people"] for a in spots), density=worst["density"],
                     near=worst.get("near"), x=worst["x"], y=worst["y"], outline=worst["outline"])
            c["peak_people"] = max(c["peak_people"], c["people"])
            c["peak_density"] = max(c["peak_density"], c["density"])
        for name in [n for n, c in self._open.items() if now - c["last"] >= EASE_S]:
            if len(self.cleared) < CASES_MAX:
                self.cleared.append(self._entry(name, self._open[name]))
            del self._open[name]
        out = []
        for name, c in self._open.items():
            z, for_s = c["zone"], max(0.0, c["last"] - c["since"])       # the clock stops while the zone is clearing
            out.append({"id": c["id"], "where": name, "where_kind": z.kind, "near": c["near"] if z.kind == "block" else None,
                        "rect": list(z.rect), "groups": c["groups"], "people": c["people"], "density": c["density"],
                        "since": c["since"], "for_s": round(for_s, 1), "level": level_of(for_s),
                        "clearing": c["last"] < now, "staff": dict(c["staff"]) if c["staff"] else None,
                        "x": c["x"], "y": c["y"], "outline": c["outline"]})       # the densest group: organizer only
        return out

    @staticmethod
    def _entry(name: str, c: dict) -> dict:
        lasted = max(0.0, c["last"] - c["since"])
        return {"where": name, "started": c["since"], "lasted_s": round(lasted, 1), "level": level_of(lasted),
                "people": c["peak_people"], "density": c["peak_density"],
                "who": c["staff"]["who"] if c["staff"] else None, "answer_s": c["answer_s"]}

    def take_started(self) -> list[dict]:
        """The zones that became crowded since the last call (the organizer's feed)."""
        out, self._started = self._started, []
        return out

    def respond(self, case_id: int, state: str | None, who: str | None) -> bool:
        """Staff answer a crowded zone; state None takes the answer back. False: that zone has already cleared."""
        c = next((c for c in self._open.values() if c["id"] == case_id), None)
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
        """The latest cleared zones, newest first (the staff page)."""
        return [dict(e) for e in self.cleared[:-LOG_KEEP - 1:-1]]

    def report(self, tags=()) -> list[dict]:
        """Every time a zone was crowded in this event, oldest first, for the event report; "open": it still was at the
        end. A staff name that is also a tag id is left out: reports never hold one."""
        rows = [{**e, "open": False} for e in self.cleared]
        rows += [{**self._entry(n, c), "open": True} for n, c in self._open.items()]
        for r in rows:
            if r["who"] in tags:
                r["who"] = "Staff"
        return sorted(rows, key=lambda r: r["started"])
