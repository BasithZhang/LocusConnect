"""Venue session: the fog node's processing of a whole-venue run from venue-sim (Jorich's part).

A run is exported by venue-sim/export_venue.py into data/venues/<run>/ (see that script for the file formats). The
session replays it in simulated time at 1x/5x/10x, and at every tick does what a fog node at the venue would do:

  1. take the UWB readings that have ARRIVED by now (arrival_t <= t) and keep each tag's newest one, at most
     STALE_S old; a tag without one has no fix and is not counted (never guessed);
  2. assign each fix to a zone (point in polygon, through a coarse grid index);
  3. per zone: people, density = people / area, strict `density > threshold`, one EXCEEDED / CLEARED event per
     transition (zones smaller than the run's minimum alert area are shown but never alert);
  4. publish a compact snapshot: zone values, top zones, events, the fixes as dots, and optionally the exact
     positions and the live coverage grid for comparison.

Ground truth (exact positions and per-zone counts) is carried alongside for display and comparison only; it never
enters steps 1-3. Pure standard library, like the rest of the backend.
"""

import bisect
import json
import os
import re
import random
import struct
from array import array
from copy import deepcopy
from math import floor
from pathlib import Path
from uuid import uuid4

from .model import finite_number
from .simulator import utc_now

VENUE_DIR = Path(__file__).resolve().parent.parent / "data" / "venues"
STALE_S = 1.0                     # a tag's newest reading counts for this long
TICK_S = 0.25                     # wall-clock seconds between processed frames (4 Hz)
SPEEDS = (1, 5, 10)
GRID_M = 5.0                      # grid index cell for zone lookup
TOP_N = 8
MAX_EVENTS = 100
COVERAGE_CLASSES = ("good", "fair", "poor", "none")


CACHE_RUNS = 4
LOOP_MODES = ("off", "repeat", "continuous")
ALERT_MODES = ("zones", "grid")          # alert on named zones (density) or on 1 m x 1 m cells (people per cell)
CELL_N_RANGE = (2, 20)                   # grid mode: a cell alerts when it holds at least this many people
from .model import people_needed, valid_cell_size   # noqa: E402  same cell rule as the lab
VENUE_CELL_RANGE = (0.25, 20.0)          # a venue can use coarser cells than the 12 x 6 m lab
CELL_TOP_N = 10


# Live demo recordings (backend/recordings.py) are runs in the same format, in a separate git-ignored folder:
# recordings/<name>/ (LOCUSCONNECT_RECORDINGS_DIR overrides it). Their run id is "rec-<name>". Never under data/.
REC_PREFIX = "rec-"
REC_NAME_RE = re.compile(r"^[a-z0-9_-]{1,64}$")


def recordings_dir():
    env = os.environ.get("LOCUSCONNECT_RECORDINGS_DIR")
    return Path(env) if env else Path(__file__).resolve().parent.parent / "recordings"


def is_recording(run_id):
    return isinstance(run_id, str) and run_id.startswith(REC_PREFIX)


def _complete(p):
    return (p / "meta.json").exists() and (p / "map.json").exists()


def recording_names():
    d = recordings_dir()
    if not d.exists():
        return []
    return sorted(p.name for p in d.iterdir() if p.is_dir() and REC_NAME_RE.match(p.name) and _complete(p))


def data_run_ids():
    if not VENUE_DIR.exists():
        return []
    return sorted(p.name for p in VENUE_DIR.iterdir() if not p.name.startswith(REC_PREFIX) and _complete(p))


def run_ids():
    """The large-scale runs (data/venues), then the Live demo recordings."""
    return data_run_ids() + [REC_PREFIX + n for n in recording_names()]


def run_dir(run_id):
    """The folder of a run: data/venues/<run>, or recordings/<name> for a recording ("rec-<name>")."""
    if is_recording(run_id):
        name = run_id[len(REC_PREFIX):]
        if not REC_NAME_RE.match(name):
            raise ValueError("Recording names use a-z, 0-9, _ and - only.")
        return recordings_dir() / name
    return VENUE_DIR / run_id


def forget_run(run_id):
    """Drop a run from the in-memory cache (a deleted recording)."""
    _CACHE.pop(run_id, None)


def _point_in_ring(x, y, ring):
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _in_polygons(x, y, polys):
    for p in polys:
        if _point_in_ring(x, y, p["outer"]) and not any(_point_in_ring(x, y, h) for h in p["holes"]):
            return True
    return False


_CACHE = {}


class VenueRun:
    """One exported run, loaded into memory (once per process: VenueRun.get)."""

    @staticmethod
    def get(run_id):
        if run_id not in _CACHE:
            while len(_CACHE) >= CACHE_RUNS:          # keep memory bounded: the oldest loaded run is dropped
                _CACHE.pop(next(iter(_CACHE)))
            _CACHE[run_id] = VenueRun(run_id)
        else:
            _CACHE[run_id] = _CACHE.pop(run_id)       # most recently used last
        return _CACHE[run_id]

    @staticmethod
    def meta_of(run_id):
        return json.loads((run_dir(run_id) / "meta.json").read_text(encoding="utf-8"))

    def __init__(self, run_id):
        if run_id not in run_ids():
            raise ValueError(f"Unknown venue run: {run_id}")
        d = run_dir(run_id)
        # organizer zones (stage, stall rows, gates, numbered blocks): org_zones.json, made by
        # venue-sim/make_org_zones.py or edited by hand / by the planning tool. Optional.
        # key moments (venue-sim/make_moments.py): scripted events and measured crowding, for "jump to" buttons
        self.moments = json.loads((d / "moments.json").read_text(encoding="utf-8")) if (d / "moments.json").exists() else []
        self.org = []
        if (d / "org_zones.json").exists():
            for z in json.loads((d / "org_zones.json").read_text(encoding="utf-8")).get("zones", []):
                rings = [([tuple(p) for p in r["outer"]], [[tuple(p) for p in h] for h in r.get("holes") or []])
                         for r in z.get("rings") or []]
                pts = [p for outer, _ in rings for p in outer]
                if pts:
                    self.org.append({"id": z["id"], "name": z.get("name") or z["id"], "kind": z.get("kind", "block"),
                                     "area": float(z.get("area_m2") or 0), "rings": rings, "raw": z.get("rings"),
                                     "bbox": (min(p[0] for p in pts), min(p[1] for p in pts),
                                              max(p[0] for p in pts), max(p[1] for p in pts))})
        self.id = run_id
        self.meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        self.map = json.loads((d / "map.json").read_text(encoding="utf-8"))
        self.zones = self.map["zones"]
        self.areas = [z["area_m2"] for z in self.zones]
        self.alerting = [a >= self.meta.get("min_alert_area_m2", 0) for a in self.areas]
        # readings: arrival_t, t, tag, x, y (sorted by arrival)
        raw = (d / "readings.bin").read_bytes()
        # unpack in one pass (struct.iter_unpack is fast enough for ~1M rows)
        a_, t_, k_, x_, y_ = array("f"), array("f"), array("I"), array("f"), array("f")
        for a, t, k, x, y in struct.iter_unpack("<ffIff", raw):
            a_.append(a); t_.append(t); k_.append(k); x_.append(x); y_.append(y)
        self.r_arrival, self.r_t, self.r_tag, self.r_x, self.r_y = a_, t_, k_, x_, y_
        # truth per sample time
        self.dt = self.meta["sample_interval_s"]
        self.n_times = self.meta["times"]
        self.truth, self.truth_tags = [], []
        raw = (d / "truth.bin").read_bytes()
        off = 0
        for _ in range(self.n_times):
            (cnt,) = struct.unpack_from("<I", raw, off); off += 4
            ks, xs, ys = array("I"), array("f"), array("f")
            for k, x, y in struct.iter_unpack("<Iff", raw[off:off + 12 * cnt]):
                ks.append(k); xs.append(x); ys.append(y)
            off += 12 * cnt
            self.truth.append((xs, ys))
            self.truth_tags.append(ks)
        tz = array("H"); tz.frombytes((d / "truth_zones.bin").read_bytes())
        nz = len(self.zones)
        self.truth_zones = [tz[i * nz:(i + 1) * nz] for i in range(self.n_times)]
        cov = (d / "coverage.bin").read_bytes()
        nc = len(self.map["coverage"]["xs"])
        self.coverage = [cov[i * nc:(i + 1) * nc] for i in range(len(cov) // nc)] if nc else []
        self.duration = self.meta["duration_s"]
        # a Real-time recording has measured positions only: no exact positions (its truth frames are empty)
        self.has_truth = self.meta.get("has_truth", True) is not False
        self.recording = is_recording(run_id)
        self._grid = self._build_grid()

    def samples(self, i):
        """(tags, xs, ys) at sample i for analysis: the exact positions, or for a run without them (a Real-time
        recording) the measured fixes at that time."""
        if self.has_truth:
            return self.truth_tags[i], self.truth[i][0], self.truth[i][1]
        fx = self.fixes(i * self.dt)
        ks = sorted(fx)
        return ks, [fx[k][0] for k in ks], [fx[k][1] for k in ks]

    def _build_grid(self):
        x0, y0, _, _ = self.map["bounds"]
        self.gx0, self.gy0 = x0, y0
        grid = {}
        for k, z in enumerate(self.zones):
            pts = [p for poly in z["rings"] for p in poly["outer"]]
            if not pts:
                continue
            bx0, by0 = min(p[0] for p in pts), min(p[1] for p in pts)
            bx1, by1 = max(p[0] for p in pts), max(p[1] for p in pts)
            for i in range(floor((bx0 - x0) / GRID_M), floor((bx1 - x0) / GRID_M) + 1):
                for j in range(floor((by0 - y0) / GRID_M), floor((by1 - y0) / GRID_M) + 1):
                    grid.setdefault((i, j), []).append(k)
        return grid

    def zone_of(self, x, y):
        """Index of the zone containing (x, y), or -1. Zones earlier in the list win on shared edges."""
        cand = self._grid.get((floor((x - self.gx0) / GRID_M), floor((y - self.gy0) / GRID_M)), ())
        for k in cand:
            if _in_polygons(x, y, self.zones[k]["rings"]):
                return k
        return -1

    def tag_name(self, k):
        names = self.meta.get("tag_ids")
        return names[k] if names and k < len(names) else f"T{k + 1:04d}"

    def fixes(self, t):
        """Each tag's newest reading that has arrived by t and is at most STALE_S old: {tag: (x, y)}."""
        return {k: (v[1], v[2]) for k, v in self.fixes_detail(t).items()}

    def fixes_detail(self, t):
        """As fixes(), with the measurement time: {tag: (t_measured, x, y)}."""
        hi = bisect.bisect_right(self.r_arrival, t + 1e-6)
        lo = bisect.bisect_left(self.r_arrival, t - STALE_S - 2.0)       # arrivals lag measurement by < 2 s
        newest = {}
        for i in range(lo, hi):
            mt = self.r_t[i]
            if mt < t - STALE_S - 1e-6:
                continue
            k = self.r_tag[i]
            if k not in newest or mt >= newest[k][0]:
                newest[k] = (mt, self.r_x[i], self.r_y[i])
        return newest


class VenueSession:
    def __init__(self, clock=utc_now):
        self.clock = clock
        self.instance_id = str(uuid4())
        self.run = None
        self.revision = 0
        self.speed = 10
        self.threshold = None
        self.layers = {"truth": False, "coverage": False}
        # at the end of a run: "off" stops, "repeat" restarts the same run from 0:00,
        # "continuous" goes on with another crowd behaviour / crowd size at the same location
        self.loop = "off"
        self.loops = 0
        self.alert_mode = "grid"              # same rule as the Live Monitor: a 1 m2 cell alerts at cell_n people
        self.cell_n = 5                       # density threshold, persons/m2 (5 people in a 1 m2 cell)
        self.cell_m = 1                       # cell side (m)
        self.fog_input = "uwb"                # "uwb": UWB fixes (the real system) | "truth": exact positions (no UWB error)
        self._cells_on, self._cell_zone = set(), {}
        self._rng = random.Random(7)
        self.running = False
        self.playback = "ready"
        self.locked = False                       # True while the lab evaluation runs
        ids = data_run_ids()                      # never start on a recording (organizer only)
        if ids:
            self.load(ids[0])

    def unload(self):
        """No run loaded (the loaded recording was deleted)."""
        self.run = None
        self.running, self.playback = False, "ready"
        self.events, self._seq = [], 0
        self.t = 0.0
        self.revision += 1

    # --- controls
    def load(self, run_id):
        self.run = VenueRun.get(run_id)
        self._cell_zone = {}                      # cell -> zone index belongs to this venue's geometry
        self._cell_org = {}                       # (cell, size) -> organizer zone index (-1: none)
        self.threshold = float(self.run.meta.get("default_threshold", 1.5))
        self.reset()

    def reset(self):
        self.running, self.playback = False, "ready"
        self.session_id = str(uuid4())
        self.events, self._seq = [], 0
        self.loops = 0
        self.t = 0.0
        self._process(baseline=True)

    def start(self):
        if self.run is None:
            raise ValueError("No venue run loaded.")
        if self.t >= self.run.duration:
            self.reset()
        self.running, self.playback = True, "running"
        self.revision += 1

    def pause(self):
        self.running, self.playback = False, "paused"
        self.revision += 1

    def set_speed(self, speed):
        if speed not in SPEEDS:
            raise ValueError(f"Speed must be one of {SPEEDS}.")
        self.speed = speed
        self.revision += 1

    def seek(self, t):
        if not finite_number(t) or not 0 <= t <= self.run.duration:
            raise ValueError("Time out of range.")
        self.t = float(t)
        self._process(baseline=True)               # a jump is not crowd movement: no events

    def configure(self, threshold):
        if not finite_number(threshold) or not 0.1 <= threshold <= 10:
            raise ValueError("Venue threshold must be 0.1-10 persons/m2.")
        self.threshold = round(float(threshold), 2)
        self.events, self._seq = [], 0
        self._process(baseline=True)

    def set_layers(self, layers):
        for k, v in layers.items():
            if k not in self.layers or not isinstance(v, bool):
                raise ValueError("Layers: truth, coverage (true/false).")
            self.layers[k] = v
        self.revision += 1

    def set_loop(self, mode):
        if isinstance(mode, bool):                   # older clients: checkbox on/off
            mode = "repeat" if mode else "off"
        if mode not in LOOP_MODES:
            raise ValueError(f"loop must be one of {LOOP_MODES}.")
        self.loop = mode
        self.revision += 1

    def set_alert_mode(self, mode):
        if mode not in ALERT_MODES:
            raise ValueError(f"Alert mode must be one of {ALERT_MODES}.")
        self.alert_mode = mode
        self._restart_alerts()

    def set_fog_input(self, source):
        """What the fog node counts: the UWB fixes, or the exact simulated positions (UWB error removed)."""
        if source not in ("uwb", "truth"):
            raise ValueError("Fog input must be 'uwb' or 'truth'.")
        self.fog_input = source
        self._restart_alerts()

    def set_cell_size(self, cell_m):
        """Grid cell side. The density threshold (cell_n persons/m2) stays; the people a cell needs scale with area."""
        self.cell_m = valid_cell_size(cell_m, *VENUE_CELL_RANGE)
        self._cell_zone = {}
        self._restart_alerts()

    def set_cell_n(self, n):
        if isinstance(n, bool) or not isinstance(n, int) or not CELL_N_RANGE[0] <= n <= CELL_N_RANGE[1]:
            raise ValueError(f"People per cell must be a whole number {CELL_N_RANGE[0]}-{CELL_N_RANGE[1]}.")
        self.cell_n = n
        self._restart_alerts()

    def _restart_alerts(self):
        """A new alert rule starts a new event log; the current state becomes the baseline (no events)."""
        self.events, self._seq = [], 0
        self._cells_on = set()
        if self.run is not None:
            self._process(baseline=True)
        self.revision += 1

    def next_run_id(self):
        """Another run at the same location (random, never the current one); the current one if it is the only one."""
        loc = self.run.meta.get("location")
        others = [i for i in run_ids() if i != self.run.id and VenueRun.meta_of(i).get("location") == loc]
        return self._rng.choice(others) if others else self.run.id

    def tick(self):
        if not self.running or self.run is None:
            return
        if self.loop != "off" and self.t >= self.run.duration:
            # wrap around: the jump to 0:00 (or to the next run) is not crowd movement, so it raises no events
            self.loops += 1
            self._seq += 1
            ev = {"id": f"{self.session_id}:{self._seq}", "t": 0.0, "zone": None, "kind": "LOOP",
                  "count": 0, "density": 0.0, "received_at": self.clock()}
            if self.loop == "continuous":
                nxt = self.next_run_id()
                if nxt != self.run.id:
                    self.run = VenueRun.get(nxt)        # same location: same zones; the threshold is kept
                    self.revision += 1
                ev.update(kind="NEXT", run=self.run.id, behaviour=self.run.meta.get("behaviour"),
                          people=self.run.meta.get("people"))
            self.events.append(ev)
            self.events = self.events[-MAX_EVENTS:]
            self.t = 0.0
            self._process(baseline=True)
            return
        self.t = min(self.run.duration, self.t + self.speed * TICK_S)
        self._process()
        if self.t >= self.run.duration and self.loop == "off":
            self.pause()

    # --- fog processing
    def _process(self, baseline=False):
        r = self.run
        received = self.clock()
        i = min(int(round(self.t / r.dt)), r.n_times - 1)
        tx, ty = r.truth[i]
        if self.fog_input == "truth":         # UWB error removed: the fog node counts the exact positions
            fixes = {k: (x, y) for k, (x, y) in enumerate(zip(tx, ty))}
        else:
            fixes = r.fixes(self.t)
        counts = [0] * len(r.zones)
        dots = []
        grid = self.alert_mode == "grid"
        cu = {}                                   # grid mode: UWB fixes per 1 m x 1 m cell (walkable fixes only)
        for x, y in fixes.values():
            k = r.zone_of(x, y)
            if k >= 0:
                counts[k] += 1
                if grid:
                    c = (floor(x / self.cell_m), floor(y / self.cell_m))
                    cu[c] = cu.get(c, 0) + 1
                    self._cell_zone.setdefault(c, k)
            dots.append((x, y))
        truth = r.truth_zones[i]
        zones = []
        for k, z in enumerate(r.zones):
            d = counts[k] / z["area_m2"] if z["area_m2"] > 0 else 0.0
            zones.append({"id": z["id"], "area": z["area_m2"], "count": counts[k], "density": d,
                          "truth_count": int(truth[k]), "truth_density": truth[k] / z["area_m2"] if z["area_m2"] else 0.0,
                          "alerting": r.alerting[k], "exceeded": r.alerting[k] and d > self.threshold,
                          "truth_exceeded": r.alerting[k] and truth[k] / z["area_m2"] > self.threshold})
        if not baseline and not grid:
            before = {z["id"]: z["exceeded"] for z in self.state["zones"]}
            for z in zones:
                if z["exceeded"] != before[z["id"]]:
                    self._seq += 1
                    self.events.append({"id": f"{self.session_id}:{self._seq}", "t": round(self.t, 2),
                                        "zone": z["id"], "kind": "EXCEEDED" if z["exceeded"] else "CLEARED",
                                        "count": z["count"], "density": z["density"], "received_at": received})
            self.events = self.events[-MAX_EVENTS:]
        ranked = sorted((z for z in zones if z["alerting"]), key=lambda z: (-z["density"], z["id"]))
        cells = {}
        if grid:
            cells = self._grid_cells(r, cu, tx, ty, baseline, received)
        self.state = {
            "zones": zones,
            "top": [z["id"] for z in ranked[:TOP_N]],
            "people": len(tx) if r.has_truth else len(fixes), "fixes": len(fixes), "tags": r.meta["tags"],
            "assigned": sum(counts),
            "peak": ranked[0]["density"] if ranked else 0.0, "peak_zone": ranked[0]["id"] if ranked else None,
            "peak_truth": max((z["truth_density"] for z in zones if z["alerting"]), default=0.0),
            "exceeded": sum(z["exceeded"] for z in zones),
            "truth_exceeded": sum(z["truth_exceeded"] for z in zones),
            "missed": sum(z["truth_exceeded"] and not z["exceeded"] for z in zones),
            "dots": [round(v, 1) for p in dots for v in p],
            "_truth_xy": (tx, ty),
            **cells,
            "received_at": received,
        }
        self.revision += 1

    def _org_of_cell(self, r, c):
        """Organizer zone holding the cell's centre (first match), cached per cell size; -1 if none."""
        key = (c, self.cell_m)
        k = self._cell_org.get(key)
        if k is None:
            x, y = (c[0] + 0.5) * self.cell_m, (c[1] + 0.5) * self.cell_m
            k = next((i for i, z in enumerate(r.org) if _in_zone(z, x, y)), -1)
            self._cell_org[key] = k
        return k

    def _grid_cells(self, r, cu, tx, ty, baseline, received):
        """Square cells of side cell_m (cell = index pair): UWB and true people per cell, alerts when a cell holds
        >= cell_n people (UWB)."""
        ct = {}
        for x, y in zip(tx, ty):
            c = (floor(x / self.cell_m), floor(y / self.cell_m))
            ct[c] = ct.get(c, 0) + 1
        need = people_needed(self.cell_n, self.cell_m * self.cell_m)
        on = {c for c, n in cu.items() if n >= need}
        truth_on = {c for c, n in ct.items() if n >= need}
        if not baseline:
            changes = [(c, "EXCEEDED") for c in sorted(on - self._cells_on)] + \
                      [(c, "CLEARED") for c in sorted(self._cells_on - on)]
            for c, kind in changes:
                self._seq += 1
                k = self._cell_zone.get(c, -1)
                o = self._org_of_cell(r, c)
                self.events.append({"id": f"{self.session_id}:{self._seq}", "t": round(self.t, 2),
                                    "zone": f"cell:{c[0]},{c[1]}", "cell": list(c),
                                    "in_zone": r.zones[k]["id"] if k >= 0 else None,
                                    "org": r.org[o]["id"] if o >= 0 else None, "kind": kind,
                                    "count": cu.get(c, 0), "density": float(cu.get(c, 0)), "received_at": received})
            self.events = self.events[-MAX_EVENTS:]
        self._cells_on = on
        keys = set(cu) | set(ct)
        top = sorted(keys, key=lambda c: (-cu.get(c, 0), -ct.get(c, 0), c))[:CELL_TOP_N]
        zid = lambda c: r.zones[self._cell_zone[c]]["id"] if c in self._cell_zone else None   # noqa: E731
        # organizer zones: people (UWB and true) and the alerting cells inside each, so a red cell is found by zone
        org = [{"id": z["id"], "name": z["name"], "kind": z["kind"], "area": z["area"], "count": 0, "truth": 0,
                "hot": 0, "missed": 0} for z in r.org]
        for c in keys:
            o = self._org_of_cell(r, c)
            if o < 0:
                continue
            org[o]["count"] += cu.get(c, 0)
            org[o]["truth"] += ct.get(c, 0)
            org[o]["hot"] += c in on
            org[o]["missed"] += c in truth_on and c not in on
        for z in org:
            z["density"] = round(z["count"] / z["area"], 3) if z["area"] else None
        return {
            "org_zones": org,
            "cells": [v for c in keys for v in (c[0], c[1], cu.get(c, 0), ct.get(c, 0))],
            "cell_top": [{"cell": list(c), "count": cu.get(c, 0), "truth": ct.get(c, 0), "zone": zid(c),
                          "org": (r.org[self._org_of_cell(r, c)]["id"] if self._org_of_cell(r, c) >= 0 else None),
                          "exceeded": c in on, "truth_exceeded": c in truth_on} for c in top],
            "cells_exceeded": len(on), "cells_truth_exceeded": len(truth_on), "cells_missed": len(truth_on - on),
            "peak_cell": max(cu.values(), default=0), "peak_cell_truth": max(ct.values(), default=0),
        }

    def positions(self, source, t):
        """Positions for analysis modules (e.g. clustering), in local metres (x east, y north) with the fog node's
        zone for each. fixes = what the fog node counts; readings = raw UWB readings that arrived in (t - 1 s, t];
        truth = exact simulated positions (for evaluation, never for the fog calculation)."""
        r = self.run
        if not finite_number(t) or not 0 <= t <= r.duration:
            raise ValueError("t out of range.")
        zone = lambda x, y: (r.zones[k]["id"] if (k := r.zone_of(x, y)) >= 0 else None)   # noqa: E731
        out = []
        if source == "fixes":
            for k, (mt, x, y) in sorted(r.fixes_detail(t).items()):
                out.append({"tag": r.tag_name(k), "t_measured": round(mt, 3), "age_s": round(t - mt, 3),
                            "x": round(x, 3), "y": round(y, 3), "zone": zone(x, y)})
        elif source == "readings":
            lo = bisect.bisect_right(r.r_arrival, t - STALE_S + 1e-6)
            hi = bisect.bisect_right(r.r_arrival, t + 1e-6)
            for i in range(lo, hi):
                x, y = r.r_x[i], r.r_y[i]
                out.append({"tag": r.tag_name(r.r_tag[i]), "t_measured": round(r.r_t[i], 3),
                            "arrival_t": round(r.r_arrival[i], 3), "x": round(x, 3), "y": round(y, 3), "zone": zone(x, y)})
        elif source == "truth":
            i = min(int(round(t / r.dt)), r.n_times - 1)
            xs, ys = r.truth[i]
            for k, x, y in zip(r.truth_tags[i], xs, ys):
                out.append({"tag": r.tag_name(k) if k != 0xFFFFFFFF else None, "x": round(x, 3), "y": round(y, 3),
                            "zone": zone(x, y)})
            t = i * r.dt
        else:
            raise ValueError("source must be fixes, readings or truth.")
        return {"run": r.id, "source": source, "t": round(t, 3), "count": len(out),
                "coords": "local metres, x east, y north (map.json bounds)", "positions": out}

    def snapshot(self):
        if self.run is None:
            return {"type": "venue_state", "instance_id": self.instance_id, "runs": data_run_ids(), "run": None,
                    "playback": "unavailable", "revision": self.revision, "emitted_at": self.clock()}
        r = self.run
        st = {k: v for k, v in self.state.items() if not k.startswith("_")}
        out = deepcopy({
            "type": "venue_state", "instance_id": self.instance_id, "session_id": self.session_id,
            "revision": self.revision, "run": r.id, "title": r.meta["title"], "venue": r.meta["venue"],
            "t": round(self.t, 2), "duration": r.duration, "speed": self.speed, "running": self.running,
            "playback": self.playback, "threshold": self.threshold, "layers": dict(self.layers),
            "loop": self.loop, "loops": self.loops, "alert_mode": self.alert_mode, "cell_n": self.cell_n, "cell_m": self.cell_m, "fog_input": self.fog_input,
            "cell_need": people_needed(self.cell_n, self.cell_m * self.cell_m), "behaviour": r.meta.get("behaviour"), "moments": r.moments,
            "crowd_size": r.meta.get("crowd_size") or "Normal", "people": r.meta.get("people"),
            "locked": self.locked, "events": self.events, **st, "emitted_at": self.clock(),
            "recording": r.recording, "has_truth": r.has_truth,
        })
        if self.layers["truth"]:
            tx, ty = self.state["_truth_xy"]
            out["truth_dots"] = [round(v, 1) for p in zip(tx, ty) for v in p]
        if self.layers["coverage"] and r.coverage:
            j = min(int(self.t // 1.0), len(r.coverage) - 1)
            row = r.coverage[j]
            out["coverage"] = list(row)
            out["coverage_share"] = {c: round(100 * row.count(k) / len(row), 1) for k, c in enumerate(COVERAGE_CLASSES)}
        return out


def _in_ring(ring, x, y):
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _in_zone(z, x, y):
    """Point in an organizer zone (bounding box first, then even-odd ray casting with holes)."""
    x0, y0, x1, y1 = z["bbox"]
    if not (x0 <= x <= x1 and y0 <= y <= y1):
        return False
    return any(_in_ring(outer, x, y) and not any(_in_ring(h, x, y) for h in holes) for outer, holes in z["rings"])


# ----------------------------------------------------------------------------- custom crowd sizes (simulated on request)
# The Venue page can ask for any crowd size of a behaviour. venue-sim simulates it (make_venue_size.py: scales every group
# of the behaviour's scenario, simulates, exports with crowd size "Custom", adds organizer zones) into
# data/venues/<run>__n<PEOPLE>; it then appears in the Crowd size menu. One simulation at a time (memory).
import os as _os
import re as _re
import subprocess as _subprocess
import threading as _threading
import time as _time

SIZE_RANGE = (100, 5000)
SECONDS_PER_PERSON = 0.2                # simulation; measured: 2,500 people take about 9 minutes on the lab PC
EXPORT_S = 180                          # export (map tiles, UWB coverage, readings) and organizer zones
_SIZE_JOB = {"status": "idle"}
_SIZE_LOCK = _threading.Lock()
_SIZE_SUFFIX = _re.compile(r"__(light|packed|n\d+)$")


def size_job():
    with _SIZE_LOCK:
        job = dict(_SIZE_JOB)
    if job.get("status") == "running":
        job["elapsed_s"] = round(_time.time() - job["started"], 1)
    return job


def start_size_job(run_id, people):
    from .simulator import VENUE_SIM
    if isinstance(people, bool) or not isinstance(people, int) or not SIZE_RANGE[0] <= people <= SIZE_RANGE[1]:
        raise ValueError(f"Crowd size must be a whole number of people from {SIZE_RANGE[0]:,} to {SIZE_RANGE[1]:,}.")
    if run_id not in run_ids():
        raise ValueError(f"Unknown venue run: {run_id}")
    meta = VenueRun.meta_of(run_id)
    scenario = _SIZE_SUFFIX.sub("", meta.get("run") or "")
    out_id = f"{_SIZE_SUFFIX.sub('', run_id)}__n{people}"
    with _SIZE_LOCK:
        if _SIZE_JOB.get("status") == "running":
            raise ValueError(f"A crowd simulation is already running ({_SIZE_JOB['people']:,} people). Wait for it to finish.")
        if out_id in run_ids():
            _SIZE_JOB.clear()
            _SIZE_JOB.update(status="done", run=out_id, people=people)
            return dict(_SIZE_JOB)
        py = VENUE_SIM / ".venv" / ("Scripts/python.exe" if _os.name == "nt" else "bin/python")
        if not (VENUE_SIM / "scenarios" / f"{scenario}.json").exists() or not py.exists():
            raise ValueError(f"venue-sim scenario '{scenario}' not found at {VENUE_SIM}.")
        title = _re.sub(r" \((Light|Packed|Normal)\)$", "", meta.get("title") or meta.get("behaviour") or scenario)
        _SIZE_JOB.clear()
        _SIZE_JOB.update(status="running", run=out_id, people=people, started=_time.time(),
                         estimate_s=round(EXPORT_S + people * SECONDS_PER_PERSON), behaviour=meta.get("behaviour"))
    cmd = [str(py), "make_venue_size.py", scenario, str(people), str(VENUE_DIR / out_id),
           "--title", f"{title} ({people:,} people)", "--location", meta.get("location") or "",
           "--behaviour", meta.get("behaviour") or title]

    def run():
        try:
            done = _subprocess.run(cmd, cwd=VENUE_SIM, capture_output=True, text=True, timeout=4 * 3600,
                                   env={**_os.environ, "PYTHONUTF8": "1"}, encoding="utf-8", errors="replace")
            ok = done.returncode == 0 and out_id in run_ids()
            err = None if ok else ((done.stderr or done.stdout or "simulation failed").strip().splitlines() or ["failed"])[-1][:300]
            if ok:                             # booth / gate / zone insights for the Insights page (best effort)
                for script in ("venue_insights.py", "venue_live.py"):
                    _subprocess.run([str(py), str(VENUE_DIR.parent.parent / "scripts" / script), out_id],
                                    capture_output=True, text=True, timeout=1800, env={**_os.environ, "PYTHONUTF8": "1"},
                                    encoding="utf-8", errors="replace")
        except Exception as error:             # reported on the page
            ok, err = False, str(error)
        with _SIZE_LOCK:
            _SIZE_JOB.update(status="done" if ok else "failed", error=err, finished=_time.time())

    _threading.Thread(target=run, name=f"venue-size-{out_id}", daemon=True).start()
    return size_job()
