"""Live demo positions hub: one general input, freshness, modes, booth presence, snapshots.

Plain object; the FastAPI routes and the 4 Hz loop live in attendee_api.py and app.py. The loop is expected to call
`tick(now)` and then `snapshot(now)` once per frame and send that one snapshot to every client
(`events` in a snapshot are the events since the previous snapshot call).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import math
import os
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from backend.attendee_store import ModeStore
from backend.crowd_rules import LEVEL_SHARES, level_counts
from backend import alignment as uwb_alignment
from backend.demo_venue import crowd_zones, ROOT, DemoVenue, nearest_booth, place_name  # noqa: F401  (re-exported)
from backend.density import (FIELD_CELL, field_cell, DEFAULT_METHOD, DEFAULT_THRESHOLD, DEFAULTS, GRID_CELLS, LIVE_METHODS, LABELS,
                             THRESHOLD_RANGE, Result, build_method, grid_params, make_method)
from backend.density_alerts import AlertEvent, AlertTracker
from backend import early_warning
from backend.density_score import Agreement, LIVE_REF_RADIUS_M, reference_density, reference_hotspots, reference_tracker
from backend.density_geom import Room, buffered_hull
from backend.environment import ACH_DEFAULT, RoomAir
from backend.event_stats import DT_MAX as EVENT_DT_MAX, EventStats
from backend.heatmap import TrailMap, crowd_grid, map_cell, trail_lines
from backend.uwb_tracker import DisplayTracker
from backend.report_archive import ReportArchive, person_key
from backend.sim_clock import SimClock
from backend.talks import SIM_CLOCK_SPEED, timetable_of
from backend.roles import new_codes, room_view
from backend.staff import StaffDesk
from backend.reports import booth_report, event_report, find_private, person_report, photo_uris
from backend.presence import PresenceEvent, PresenceTracker, Visit

Mode = Literal["simulation", "realtime"]
MODES = ("simulation", "realtime")
SECRET_FILE = "report-secret.key"

FRESH_S = 1.0          # a position counts while at most this old
CLOCK_TOLERANCE_S = 5.0  # sender time further than this from arrival -> use arrival
TAG_SHOW_S = 10.0      # a tag with no fix is still listed (x/y None) this long
DENSITY_EVERY_S = 0.2   # density and its alerts run at 5 Hz (the alert timers use the hub's clock)
DENSITY_EVERY_BIG_S = 0.5   # ... at 2 Hz on a big venue (a coarser raster: k-NN takes ~40 ms there with 300 people)
TAG_FORGET_S = 60.0    # then forgotten (unless presence still holds it at a booth)
SOURCE_SHOW_S = 30.0   # source_status lists sources heard from within this window
MAX_SOURCES = 32       # distinct (source, kind) pairs remembered for that list; the oldest is dropped
TRAIL_KEEP_S = 30 * 60.0
DWELL_DT_MAX = 1.0     # longest time one tick may add to a dwell cell
FOLLOW_GRID_EVERY_S = 1.0
TRAILS_EVERY_S = 2.0          # the Crowd heatmap: everyone's trails
TRAIL_LINES_S = 120.0         # how far back each person's line goes (half that above TRAIL_MANY people)
TRAIL_MANY = 100
FEED_LEN = 30
PEOPLE_MIN, PEOPLE_MAX, PEOPLE_DEFAULT = 1, 300, 25   # PEOPLE_MAX: the hard ceiling of the Max people setting
MAX_PEOPLE_RANGE = (10, 300)   # the Live demo's "Max people" setting (the crowd levels are shares of it) ...
MAX_PEOPLE_DEFAULT = 100       # ... by default (this 9 x 7 m classroom holds about 60-75 people before the door jams)
SETTINGS_FILE = "demo-settings.json"   # settings kept across a restart (in the attendee folder)
UWB_RATES = (10, 20)   # the simulated UWB update rate with noise On (Hz): 10 = the LEAPS kit (the fitted model)
UWB_RATE_DEFAULT = 10
SIM_RATE_WINDOW_S = 2.0   # the live simulator's update rate is measured over this much wall time
MAX_STARS = 5
MAX_TEXT = 280
MAX_PHOTO_BYTES = 2 * 1024 * 1024
JPEG_MAGIC = b"\xff\xd8\xff"


log = logging.getLogger(__name__)


class EventEnded(Exception):
    """End event refused: the event has already ended, or nobody was seen (HTTP 409)."""


class NotVisited(Exception):
    """The tag has no visit to that booth in the current mode (HTTP 409)."""


class PhotoTooLarge(Exception):
    """Photo over 2 MB (HTTP 413)."""


def attendee_root() -> Path:
    env = os.environ.get("LOCUSCONNECT_ATTENDEE_DIR")
    return Path(env) if env else ROOT / "data" / "attendee"


# ---------------------------------------------------------------- input

class Pos(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tag: str = Field(min_length=1, max_length=32)
    x: float = Field(ge=-500, le=500, allow_inf_nan=False, strict=True)   # metres: up to a 500 m venue
    y: float = Field(ge=-500, le=500, allow_inf_nan=False, strict=True)
    t: float | None = Field(default=None, allow_inf_nan=False, strict=True)
    quality: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False, strict=True)
    intent: str | None = Field(default=None, max_length=16)  # truth only: the simulated person's intention
    group: str | None = Field(default=None, max_length=32)   # truth only: the group leader's tag (None: alone)


class IngestMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str = Field(min_length=1, max_length=64)
    kind: Literal["actual", "simulated", "truth"]
    positions: list[Pos] = Field(max_length=500)
    left: list[Annotated[str, StringConstraints(min_length=1, max_length=32)]] = Field(default_factory=list,
                                                                                       max_length=500)
    clock: float | None = Field(default=None, allow_inf_nan=False, strict=True)  # the live simulator's own time


# ---------------------------------------------------------------- state

@dataclass(frozen=True)
class Fix:
    tag: str
    kind: str
    x: float
    y: float
    age: float


@dataclass
class _Latest:
    kind: str
    source: str
    x: float
    y: float
    t: float        # position time: sender t (within 5 s, never after arrival) or arrival; orders and stamps trails
    arrival: float  # when it reached the hub; freshness and age are measured from this
    intent: str | None = None  # truth only: the simulated person's intention (live simulator)
    group: str | None = None   # truth only: the person's group leader's tag (recordings keep it)


@dataclass
class _ModeState:
    store: ModeStore
    tracker: PresenceTracker
    latest: dict[str, _Latest] = field(default_factory=dict)
    truth: dict[str, _Latest] = field(default_factory=dict)
    heat: TrailMap | None = None
    last_tick: float | None = None
    open: dict[str, Visit] = field(default_factory=dict)
    pending: list[PresenceEvent] = field(default_factory=list)
    dragging: dict[str, float] = field(default_factory=dict)  # tag -> time of its last `place(dragging=True)`
    alerts: AlertTracker = field(default_factory=AlertTracker)   # crowding alerts of this mode
    density: Result | None = None                                # the latest density result
    density_t: float | None = None                               # ... and when it was computed
    ref_alerts: AlertTracker = field(default_factory=reference_tracker)   # Simulation: the reference's crowding
    agreement: Agreement = field(default_factory=Agreement)       # ... and how well the method's alerts agree
    accuracy: dict | None = None                                  # the latest accuracy view (organizer only)
    density_events: list[AlertEvent] = field(default_factory=list)
    left_reports: list[tuple[str, float]] = field(default_factory=list)   # (tag, arrival): the simulator says they left
    event: EventStats | None = None          # this mode's current event (None until its first tick)
    event_id: str | None = None
    staff: StaffDesk = field(default_factory=StaffDesk)   # the crowded zones and who is dealing with each
    early: AlertTracker = field(default_factory=early_warning.tracker)   # getting crowded: about 4 people per m2
    early_zones: early_warning.EarlyZones = field(default_factory=early_warning.EarlyZones)
    summarised: set[str] = field(default_factory=set)   # tags whose personal summary is current
    display: DisplayTracker | None = None    # display-only track of each tag's fixes (backend/uwb_tracker.py)
    shown: dict[str, tuple] = field(default_factory=dict)   # tag -> (x, y, vx, vy) the last tick's display estimate


def buffered_outline(hull) -> list[tuple[float, float]]:
    """A reference hotspot's outline for the map: the hull of its people grown by half a body."""
    return buffered_hull(list(hull), 0.25, 8)


class DemoHub:
    def __init__(self, venue: DemoVenue, root: Path, layout: str = "classroom_9x7"):
        self.venue = venue
        self.layout = layout                    # the named layout (venues/<layout>/) the venue was loaded from
        self.timetable = timetable_of(venue, venue.pitch_booth)   # the Startup Alley talks (booths.json "schedule"), or None
        self.root = Path(root)
        self.mode: Mode = "simulation"
        self.sources: dict[str, bool] = {"actual": True, "simulated": False}
        self.auto_reset: bool = False
        self.follow: str | None = None
        self._trails_sent: tuple | None = None   # (which trails, when) of the last Crowd heatmap in a snapshot
        self._grid_sent: float | None = None  # when the followed grid was last included in a snapshot
        self.sim: dict = {"status": "stopped", "reason": "", "people": 0}  # filled by the simulator runner
        self.people: int = PEOPLE_DEFAULT  # crowd size asked of the live simulator
        saved = self._load_settings()
        self._max_saved: int = saved.get("max_people", MAX_PEOPLE_DEFAULT)   # the classroom's (and any layout's)
        self._max_by_layout: dict[str, int] = saved.get("by_layout", {})    # a layout's own, once set there
        self.max_people: int = self._layout_max(venue, layout)
        self.people = min(self.people, self.max_people)
        self.level: str | None = None      # the crowd level picked (quiet / easy / busy / crowded), None: a custom count
        self.noise_touched = False         # noise was turned Off at some point: new ingest sockets are told the state
        self.noise: bool = True            # False: simulated crowd, test tags and Move me send exact positions
        self.uwb_rate: int = UWB_RATE_DEFAULT   # the simulated UWB update rate with noise On (Hz)
        self._sim_msgs: deque = deque()         # wall times of the live simulator's truth messages (its update rate)
        # Commands for the live simulator ({"cmd": "place" | "people" | "noise" | "reset", ...}); the API drains this list
        # and sends each one to every open /ws/positions/ingest socket.
        self.commands: list[dict] = []
        self.density_method: str = DEFAULT_METHOD      # crowd density method and alert level: global, like noise
        self.density_threshold: float = DEFAULT_THRESHOLD
        self.grid_cell: float = DEFAULTS["grid"]["cell_m"]   # the Grid method's cell size (organizer's choice)
        self._methods: dict = {}
        self._room = Room.from_venue(venue)
        self._states = {m: self._new_state(m) for m in MODES}
        self._seen: dict[tuple[str, str], float] = {}  # (source, kind) -> last arrival
        self.archive = ReportArchive(self.root)
        self.codes: dict[str, str] = new_codes(b.id for b in venue.booths)   # exhibitor codes, per server start
        self.organizer_token: str = secrets.token_urlsafe(18)   # organizer routes from the network, per server start
        self.staff_token: str = secrets.token_urlsafe(18)       # the Security staff page only: opens nothing else
        self._zones = None                     # (venue_rev, the layout's zones)
        self._summary_secret: bytes | None = None                # personal-summary link keys; see _secret()
        self._items: dict[str, list[dict]] = {}   # booth -> visible reviews and photos this event (per frame)
        self.ach: float = ACH_DEFAULT          # ventilation (air changes per hour): a room property, kept across Reset
        self.sim_clock = SimClock()            # Simulation's clock: fast-forward x1/x2/x5/x10 (backend/sim_clock.py)

    # ---------------------------------------------------------- time

    def now(self) -> float:
        """The current mode's clock: simulated time in Simulation (it runs faster under fast-forward), the computer's
        own time in Real-time."""
        return self.sim_clock.now() if self.mode == "simulation" else time.time()

    @property
    def speed(self) -> int:
        return self.sim_clock.speed if self.mode == "simulation" else 1

    def set_speed(self, n) -> None:
        """Fast-forward the Simulation (x1, x2, x5 or x10). Real-time always runs at x1."""
        if self.mode != "simulation" and n != 1:
            raise ValueError("Fast-forward is for the Simulation only; Real-time always runs at x1.")
        self.sim_clock.set_speed(n)
        self.commands.append({"cmd": "speed", "n": n})

    def speed_status(self) -> dict:
        if self.mode != "simulation":
            return {"requested": 1, "achieved": None}
        return self.sim_clock.status()

    def _dt_max(self, base: float) -> float:
        """The longest one frame may add to a duration: `base` wall seconds, so N times that at xN."""
        return base * self.speed

    def set_venue(self, venue: DemoVenue, layout: str, now: float | None = None, background: bool = False) -> None:
        """Switch to another layout (Edit layout): each mode's running event is ended (its reports are kept), both
        modes start afresh on the new room, and the live simulator is told to reset. Exhibitor codes are kept for
        booths that stay, new booths get new codes (removed booths' codes stop working). With background the ended
        events' reports are written on a worker thread (report_threads), so the switch does not stall the stream."""
        _, writers = self.end_live_events(now, by="layout", defer=True)

        def finish() -> None:   # the ended events' reports, then the old reports beyond the newest 5 are deleted
            for mode, eid, write in writers:
                try:
                    write()
                except Exception:
                    log.exception("Writing the %s event %s reports after a layout switch failed", mode, eid)
            for mode in MODES:
                try:
                    self.archive.prune(mode, keep=5)
                except OSError:
                    log.exception("Pruning old %s reports failed", mode)
        for mode in MODES:
            self._states[mode].store.clear()
        if background:          # deleting old report folders alone took ~3 s on the event loop
            t = threading.Thread(target=finish, name="layout-switch-reports", daemon=False)
            self.report_threads = [x for x in getattr(self, "report_threads", []) if x.is_alive()] + [t]
            t.start()
        else:
            finish()
        self.venue = venue
        self.layout = layout
        self.max_people = self._layout_max(venue, layout)
        if self.level is not None:
            self.set_level(self.level)
        elif self.people > self.max_people:
            self.set_people(self.max_people)
        self.venue_rev = getattr(self, "venue_rev", 0) + 1   # in every full frame: open organizer views reload the venue
        self.timetable = timetable_of(venue, venue.pitch_booth)
        self._room = Room.from_venue(venue)
        self._methods = {}
        fresh = new_codes(b.id for b in venue.booths)
        self.codes = {b.id: self.codes.get(b.id) or fresh[b.id] for b in venue.booths}
        self._states = {m: self._new_state(m) for m in MODES}
        self._grid_sent = None
        self.follow = None
        self._items = {}
        self.commands.append({"cmd": "reset"})

    def _new_state(self, mode: str) -> _ModeState:
        return _ModeState(ModeStore(self.root / mode), PresenceTracker(self.venue),
                          heat=TrailMap(self.venue.width, self.venue.depth,
                                       map_cell(self.venue.width, self.venue.depth, 0.25), TRAIL_KEEP_S),
                          display=DisplayTracker(self.venue.width, self.venue.depth, self.venue.obstacles))

    @property
    def _st(self) -> _ModeState:
        return self._states[self.mode]

    @property
    def staff(self) -> StaffDesk:
        """The current mode's crowded zones and staff answers."""
        return self._st.staff

    @property
    def store(self) -> ModeStore:
        """The current mode's store."""
        return self._st.store

    @property
    def tracker(self) -> PresenceTracker:
        """The current mode's presence tracker."""
        return self._st.tracker

    # ---------------------------------------------------------- settings

    def set_mode(self, mode: str) -> None:
        if mode not in MODES:
            raise ValueError(f"unknown mode {mode!r}")
        if mode == self.mode:
            return
        self.mode = mode
        self._grid_sent = None
        if mode == "realtime" and self.sim_clock.speed != 1:
            self.sim_clock.set_speed(1)                 # Real-time is always x1; Simulation comes back at x1
            self.commands.append({"cmd": "speed", "n": 1})
        if self.auto_reset:
            self.reset()

    def set_sources(self, actual: bool, simulated: bool) -> None:
        if not actual and not simulated:
            raise ValueError("at least one source (actual or simulated) must be on")
        self.sources = {"actual": bool(actual), "simulated": bool(simulated)}

    def reset(self) -> None:
        """Fresh start for the current mode only: files, photos, presence, fixes, trails, test tags. A running event
        that has seen anyone is ended first (its reports are kept); the next tick starts a new event."""
        st = self._st
        if st.event is not None and st.event.ended is None and st.event.so_far() > 0:
            self.end_event(st.last_tick, by="reset")   # the stream's clock, not wall time
        st.event, st.event_id = None, None
        st.summarised.clear()
        st.left_reports.clear()
        self.archive.prune(self.mode, keep=5)
        st.store.clear()
        st.tracker.reset()
        st.latest.clear()
        st.truth.clear()
        st.heat.clear()
        st.display.clear()
        st.shown.clear()
        st.last_tick = None
        self._grid_sent = None
        st.open.clear()
        st.pending.clear()
        st.dragging.clear()
        if not self.noise:
            self.set_noise(True)  # a reset also puts the noise back on
        self.set_density(DEFAULT_METHOD, DEFAULT_THRESHOLD, cell=DEFAULTS["grid"]["cell_m"])   # and density back
        if self.sim_clock.speed != 1:
            self.set_speed(1)                            # and fast-forward back to x1
        self.commands.append({"cmd": "reset"})

    def set_noise(self, on: bool) -> None:
        """Noise on (default): UWB-like error on the simulated crowd and the test tags. Off: exact positions."""
        if type(on) is not bool:
            raise ValueError("noise must be true or false")
        self.noise = on
        self.noise_touched = self.noise_touched or not on
        self.commands.append({"cmd": "noise", "on": on})

    def set_uwb_rate(self, hz: int) -> None:
        """The simulated UWB update rate with noise On: 10 Hz (the LEAPS kit; dropouts and outliers as fitted) or
        20 Hz (the same per-reading statistics, twice as many readings)."""
        if isinstance(hz, bool) or hz not in UWB_RATES:
            raise ValueError(f"UWB update rate must be one of {', '.join(map(str, UWB_RATES))} Hz")
        self.uwb_rate = hz
        self.commands.append({"cmd": "uwb_rate", "hz": hz})

    def sim_rate(self) -> float | None:
        """How many updates a second the live simulator sends (wall clock, last SIM_RATE_WINDOW_S); None when idle."""
        q, now = self._sim_msgs, time.monotonic()
        while q and now - q[0] > SIM_RATE_WINDOW_S:
            q.popleft()
        if len(q) < 3 or q[-1] - q[0] <= 0:
            return None
        return (len(q) - 1) / (q[-1] - q[0])

    def set_density(self, method: str, threshold: float, cell: float | None = None) -> None:
        """Choose the crowd density method, the alert level (people per m2) and, optionally, the Grid's cell size
        (GRID_CELLS; kept when not given). Clears the alerts of both modes without emitting any event."""
        if method not in LIVE_METHODS:
            raise ValueError(f"unknown density method {method!r}")
        if cell is not None:
            if isinstance(cell, bool) or not isinstance(cell, (int, float)) or float(cell) not in GRID_CELLS:
                raise ValueError("the Grid cell size must be one of " + ", ".join(f"{c:g}" for c in GRID_CELLS) + " m")
            self.grid_cell = float(cell)
            self._methods.pop("grid", None)
        lo, hi = THRESHOLD_RANGE
        if (isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not math.isfinite(threshold)
                or not lo <= threshold <= hi):
            raise ValueError(f"threshold must be a number from {lo:g} to {hi:g} people per m2")
        self.density_method, self.density_threshold = method, float(threshold)
        for st in self._states.values():
            st.alerts.reset()
            st.early.reset()
            st.density_events.clear()
            st.density = None
            st.ref_alerts = reference_tracker()
            st.agreement = Agreement()
            st.accuracy = None

    def _density_every(self) -> float:
        return DENSITY_EVERY_S if field_cell(self._room) == FIELD_CELL else DENSITY_EVERY_BIG_S

    def _method(self):
        m = self._methods.get(self.density_method)
        if m is None:
            if self.density_method == "grid":
                m = build_method("grid", self._room, grid_params(self.grid_cell))
            else:
                m = make_method(self.density_method, self._room)
            self._methods[self.density_method] = m
        return m

    def set_people(self, n: int, level: str | None = None) -> None:
        if type(n) is not int or not PEOPLE_MIN <= n <= self.max_people:
            raise ValueError(f"people must be an integer from {PEOPLE_MIN} to {self.max_people} (Max people)")
        self.people = n
        self.level = level
        self.commands.append({"cmd": "people", "n": n})

    def levels(self) -> dict[str, int]:
        """People per crowd level: shares of Max people (crowd_rules.LEVEL_SHARES), rounded up."""
        return level_counts(self.max_people)

    def set_level(self, name: str) -> None:
        """Pick a crowd level; it follows Max people when that changes."""
        if name not in LEVEL_SHARES:
            raise ValueError(f"unknown crowd level {name!r}")
        self.set_people(self.levels()[name], level=name)

    def _layout_max(self, venue: DemoVenue, layout: str) -> int:
        """Max people on this layout: what was set there, else the venue's own default (room.json "crowd":
        the festival ground starts at 300), else the saved setting."""
        if layout in self._max_by_layout:
            return self._max_by_layout[layout]
        lo, hi = MAX_PEOPLE_RANGE
        n = venue.crowd.get("default_max")
        cap = venue.crowd.get("max_cap", hi)
        if isinstance(n, (int, float)) and not isinstance(n, bool):
            return int(min(hi, cap, max(lo, n)))
        return self._max_saved

    def set_max_people(self, n) -> int:
        """The Max people setting, clamped to MAX_PEOPLE_RANGE; kept across a restart. A picked level follows it and
        a custom count above it comes down to it; either way the simulator ramps there (never sudden)."""
        if isinstance(n, bool) or not isinstance(n, (int, float)) or not math.isfinite(n):
            raise ValueError("Max people must be a number")
        lo, hi = MAX_PEOPLE_RANGE
        self.max_people = int(min(hi, max(lo, round(n))))
        if self.layout in self._max_by_layout or self.venue.crowd.get("default_max"):
            self._max_by_layout[self.layout] = self.max_people     # a big venue keeps its own
        else:
            self._max_saved = self.max_people
        self._save_settings()
        if self.level is not None:
            self.set_level(self.level)
        elif self.people > self.max_people:
            self.set_people(self.max_people)
        return self.max_people

    def _load_settings(self) -> dict:
        try:
            data = json.loads((self.root / SETTINGS_FILE).read_text(encoding="utf-8"))
            n = data.get("max_people")
            lo, hi = MAX_PEOPLE_RANGE
            ok = lambda v: isinstance(v, int) and not isinstance(v, bool)  # noqa: E731
            out = {"max_people": int(min(hi, max(lo, n)))} if ok(n) else {}
            by = data.get("by_layout")
            if isinstance(by, dict):
                out["by_layout"] = {str(k): int(min(hi, max(lo, v))) for k, v in by.items() if ok(v)}
            return out
        except (OSError, ValueError, AttributeError):
            return {}

    def _save_settings(self) -> None:
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            (self.root / SETTINGS_FILE).write_text(json.dumps({"max_people": self._max_saved,
                                                                      "by_layout": self._max_by_layout}), encoding="utf-8")
        except OSError as error:   # a read-only folder: the setting lasts until the restart
            log.warning("could not save %s: %s", SETTINGS_FILE, error)

    def _used(self, kind: str) -> bool:
        """Mode routing (spec 7.2)."""
        if self.mode == "simulation":
            return kind in ("simulated", "truth")
        if kind == "actual":
            return self.sources["actual"]
        return self.sources["simulated"]  # simulated and truth

    # ---------------------------------------------------------- input

    def ingest(self, msg: IngestMessage, arrival: float) -> None:
        self._note_source(msg, arrival)
        if msg.kind == "truth" and msg.clock is not None:   # the live simulator: one truth message per update
            if not self._sim_msgs or time.monotonic() - self._sim_msgs[-1] > 1e-3:   # (chunks of one update count once)
                self._sim_msgs.append(time.monotonic())
        if not self._used(msg.kind):
            return
        if msg.clock is not None and self.mode == "simulation":
            self.sim_clock.observe(msg.clock)
        st = self._st
        st.left_reports += [(tag, arrival) for tag in msg.left]
        align = self.venue.alignment.get(msg.source)   # a source's own alignment, else the kit's ("uwb") for a
        if align is None and uwb_alignment.applies_to(msg.source):   # LEAPS / UWB source (backend/alignment.py)
            align = self.venue.alignment.get(uwb_alignment.KEY)
        target = st.truth if msg.kind == "truth" else st.latest
        for p in msg.positions:
            t = arrival if p.t is None or abs(p.t - arrival) > CLOCK_TOLERANCE_S else min(p.t, arrival)
            x, y = align.apply(p.x, p.y) if align else (p.x, p.y)
            if not (math.isfinite(x) and math.isfinite(y)):
                continue
            if target is st.latest and p.tag in st.dragging:
                if arrival - st.dragging[p.tag] <= FRESH_S:
                    continue  # the presenter is dragging this tag: the dragged position wins
                del st.dragging[p.tag]  # the drag was abandoned (no place call for > 1 s)
            if target is st.latest:
                st.display.add(p.tag, x, y, t)   # display only (outliers gated, Kalman-smoothed); never fed back
            prev = target.get(p.tag)
            if prev is not None and t < prev.t:
                continue  # a delayed, older position: the newest one stays
            target[p.tag] = _Latest(msg.kind, msg.source, x, y, t, arrival,
                                    p.intent if target is st.truth else None,
                                    p.group if target is st.truth else None)

    def place(self, tag: str, x: float, y: float, dragging: bool, now: float) -> None:
        """Presenter drags a tag on the map (spec 7.3). While dragging, this position replaces the tag's input
        (same tag id and kind; `actual` for a new tag). On release the simulator is told to put its agent there."""
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError("x and y must be finite")
        st = self._st
        prev = st.latest.get(tag)
        st.latest[tag] = _Latest(prev.kind if prev else "actual", prev.source if prev else "place",
                                 float(x), float(y), now, now)
        st.display.reset(tag, float(x), float(y), now)
        if dragging:
            st.dragging[tag] = now
        else:
            st.dragging.pop(tag, None)
            self.commands.append({"cmd": "place", "tag": tag, "x": float(x), "y": float(y)})

    def set_follow(self, tag: str | None) -> None:
        if tag != self.follow:
            self._grid_sent = None
        self.follow = tag

    def clear_trails(self) -> None:
        """Empty the current mode's dwell cells and paths."""
        self._st.heat.clear()
        self._st.display.clear_paths()
        self._grid_sent = None

    def trails(self) -> dict[str, list[tuple[float, float, float]]]:
        """Current mode's trails: tag -> [(t, x, y)], oldest first, last 30 min (thinned to 2 per second)."""
        return self._st.heat.trails()

    # ---------------------------------------------------------- output

    def _filtered(self, kind: str) -> bool:  # noqa: ARG002 - one rule for every kind today
        """Whose dots the display tracker smooths: every tag while UWB noise is On. Noise Off means exact positions
        (the simulated crowd, test tags, Move me), drawn as they are."""
        return self.noise

    def display_path(self, tag: str) -> list[tuple[float, float, float]]:
        """The display trail of that tag in the current mode: [(x, y, t)] of the tracker's estimate, 2 per second."""
        return self._st.display.path(tag)

    def _fresh(self, rec: _Latest, now: float) -> bool:
        return now - rec.arrival <= FRESH_S and self._used(rec.kind)

    def fixes(self, now: float) -> dict[str, Fix]:
        return {tag: Fix(tag, r.kind, r.x, r.y, max(0.0, now - r.arrival))
                for tag, r in self._st.latest.items() if self._fresh(r, now)}

    def tick(self, now: float) -> list[PresenceEvent]:
        """Run presence for every known tag of the current mode (no fix -> None) and store visits."""
        st = self._st
        fixes = self.fixes(now)
        dt = 0.0 if st.last_tick is None else min(self._dt_max(DWELL_DT_MAX), max(0.0, now - st.last_tick))
        st.last_tick = now
        for tag, f in fixes.items():
            st.heat.add(tag, f.x, f.y, dt, t=now)
        st.heat.prune(now)
        st.shown = {}
        for tag, f in fixes.items():
            if self._filtered(f.kind):
                e = st.display.estimate(tag, now)
                if e is not None:
                    st.shown[tag] = e
                    st.display.record(tag, now)
        events: list[PresenceEvent] = []
        for tag, rec in list(st.latest.items()):
            f = fixes.get(tag)
            evs = st.tracker.update(tag, rec.kind, f.x if f else None, f.y if f else None, now)
            for e in evs:
                if e.kind == "arrive":
                    v = Visit(tag, rec.kind, e.booth_id, e.t)
                    st.open[tag] = v
                    st.store.add_visit(v)
                else:
                    v = st.open.pop(tag, None) or Visit(tag, rec.kind, e.booth_id, e.t)
                    v.end = e.t
                    st.store.add_visit(v)
            events += evs
            if now - rec.arrival > TAG_FORGET_S and st.tracker.at_booth(tag) is None:
                del st.latest[tag]
                st.display.forget(tag)
        st.pending += events
        new_alerts = []
        if st.density is None or st.density_t is None or now - st.density_t >= self._density_every() - 1e-6 \
                or now < st.density_t:
            pts = self._density_points(fixes)
            res = self._method().analyze(pts, self.density_threshold)
            st.density, st.density_t = res, now
            new_alerts = st.alerts.update(now, res.hotspots)
            st.density_events += new_alerts
            st.early.update(now, early_warning.early_spots(pts) if self.density_threshold == early_warning.LEVEL else [])
            st.early.episodes.clear()      # nothing reads their history
            self._accuracy(now, res)
        self._event_tick(now, fixes, events, new_alerts)
        self._crowd_zones(now, self._alert_items(now))      # every tick, so the event report misses nothing
        return events

    def _clusters(self) -> list[dict]:
        """DBSCAN's clusters (each outline with its density) for the map; empty for the other methods."""
        res = self._st.density
        if res is None or not res.clusters:
            return []
        r3 = lambda a: round(a, 3)  # noqa: E731
        return [{"x": r3(h.x), "y": r3(h.y), "people": h.people, "density": round(h.density, 2),
                 "outline": [[r3(x), r3(y)] for x, y in h.outline]} for h in res.clusters]

    def _density_points(self, fixes: dict[str, Fix]) -> list[tuple[float, float]]:
        """What the density methods see: with UWB noise On, each tag's tracker estimate (the dot drawn on the map:
        outliers gated, Kalman-smoothed), so one stray reading neither makes nor breaks a crowd; with noise Off the
        exact positions. Presence, stats and recordings keep the fixes as received."""
        shown = self._st.shown
        out = []
        for tag, f in fixes.items():
            e = shown.get(tag) if self._filtered(f.kind) else None
            out.append((e[0], e[1]) if e is not None else (f.x, f.y))
        return out

    def _accuracy(self, now: float, res: Result) -> None:
        """Simulation only (the true positions exist): the reference (people in the 1 m2 around each true position)
        beside the method, frame by frame, for the organizer's accuracy view."""
        st = self._st
        if self.mode != "simulation":
            st.accuracy = None
            return
        truth = [(r.x, r.y) for r in st.truth.values() if self._fresh(r, now)]
        thr = self.density_threshold
        st.ref_alerts.update(now, reference_hotspots(truth, thr, LIVE_REF_RADIUS_M))
        refs = [tr for tr in st.ref_alerts.alerting() if tr.last_seen == now]
        alerts = st.alerts.alerting()
        st.agreement.add(now, [(tr.hotspot.x, tr.hotspot.y) for tr in alerts], [tr.hotspot.outline for tr in refs])
        dens = reference_density(truth, LIVE_REF_RADIUS_M)
        r3 = lambda a: round(a, 3)  # noqa: E731
        st.accuracy = {
            "reference": {"max_density": round(max(dens), 2) if dens else 0.0, "alerting": bool(refs),
                          "hotspots": [{"x": r3(tr.hotspot.x), "y": r3(tr.hotspot.y), "people": tr.hotspot.people,
                                        "density": round(tr.hotspot.density, 2),
                                        "outline": [[r3(x), r3(y)] for x, y in
                                                    buffered_outline(tr.hotspot.outline)]} for tr in refs]},
            "method": {"max_density": round(max((max(row) for row in res.grid), default=0.0), 2),
                       "alerting": bool(alerts)},
            **st.agreement.scores(now),
        }

    # ---------------------------------------------------------- events and reports

    def _ensure_event(self, now: float) -> EventStats:
        st = self._st
        if st.event is None:
            st.event = EventStats(self.venue, now, self.ach)
            st.event_id = self.archive.new_event_id(self.mode, now)
            st.summarised.clear()
        return st.event

    def _event_tick(self, now: float, fixes: dict, events: list[PresenceEvent], new_alerts) -> None:
        st = self._st
        ev = self._ensure_event(now)
        if ev.ended is not None:
            st.left_reports.clear()
            return
        ev.dt_max = self._dt_max(EVENT_DT_MAX)
        for tag, rec in st.truth.items():
            if rec.intent and tag not in ev.intents:
                ev.intents[tag] = rec.intent
        left = ev.observe(now, fixes, events, st.tracker.at_booth, self.noise)
        ev.on_density(now, st.density, new_alerts, self.density_method, self.density_threshold)
        for tag, t in st.left_reports:
            if ev.mark_left(tag, t):
                left.append(tag)
        st.left_reports.clear()
        for tag in [t for t in st.summarised if t in ev.people and ev.people[t].left_at is None]:
            st.summarised.discard(tag)   # back in the room: the summary is rebuilt when they leave again
        for tag in left:
            self._summarise(tag, now)

    def _check_private(self, report: dict, tags: set[str], what: str) -> bool:
        found = find_private(report, tags)
        if found:
            if os.environ.get("PYTEST_CURRENT_TEST"):
                raise AssertionError(f"{what} report holds private data at {found[:5]}")
            log.error("%s report not written: private data at %s", what, found[:5])
            return False
        return True

    def _summarise(self, tag: str, now: float, st: _ModeState | None = None, mode: str | None = None,
                   venue: DemoVenue | None = None) -> None:
        st = self._st if st is None else st
        mode = self.mode if mode is None else mode
        ev = st.event
        if ev is None or tag not in ev.people:
            return
        photos = st.store.photos()
        mine = [p for p in photos if p["tag"] == tag and p["t"] >= ev.started]
        rep = person_report(ev, tag, now, venue=venue or self.venue, event_id=st.event_id, mode=mode,
                            reviews=st.store.reviews(), photos=photos,
                            photo_uris=photo_uris(st.store, mine))
        self.archive.write(mode, st.event_id, person_key(tag), rep)
        st.summarised.add(tag)

    def end_event(self, now: float | None = None, by: str = "end") -> str:
        """Freeze the current mode's event and write its event, booth and personal reports. Returns the event id."""
        eid, write = self._freeze_event(now, by)
        write()
        return eid

    def _freeze_event(self, now: float | None, by: str):
        """End the current mode's event now (cheap) and return (event id, writer): the writer builds and writes the
        event, booth and personal reports (the analysis takes seconds on a long run). It works only on what it
        captured here, so a layout switch can run it on another thread once the mode states are replaced."""
        st, mode, venue, layout = self._st, self.mode, self.venue, self.layout
        now = time.time() if now is None else now
        ev = st.event
        if ev is None or ev.ended is not None:
            raise EventEnded("The event has already ended.")
        if ev.so_far() == 0:
            raise EventEnded("Nobody has been seen in this event yet, so there is nothing to report.")
        ev.freeze(now, by)
        ev.zones = st.staff.report(ev.people)
        talks = self.talk_windows(ev, now)
        reviews, photos = st.store.reviews(), st.store.photos()

        def write() -> None:
            tags = set(ev.people)
            report = event_report(ev, now, venue=venue, event_id=st.event_id, mode=mode,
                                  reviews=reviews, photos=photos, talks=talks, layout_name=layout)
            if self._check_private(report, tags, "event"):
                self.archive.write(mode, st.event_id, "event", report)
            for b in venue.booths:
                mine = [p for p in photos if p["booth_id"] == b.id and p["t"] >= ev.started]
                br = booth_report(report, b.id, reviews=reviews, photos=photos, photo_uris=photo_uris(st.store, mine))
                if self._check_private(br, tags, "booth"):
                    self.archive.write(mode, st.event_id, f"booth-{b.id}", br)
            for tag in list(ev.people):
                if tag not in st.summarised:
                    self._summarise(tag, now, st, mode, venue)

        return st.event_id, write

    def stop_and_analyse(self, now: float | None = None, defer: bool = False):
        """Stop & analyse (Simulation): end the run like End event (by "stop") and put fast-forward back to x1.
        Pressed again after the event has ended, it returns that event. Returns the event id; the analysis is in
        its event report ("analysis")."""
        if self.mode != "simulation":
            raise EventEnded("Stop & analyse is for the Simulation. In Real-time use End event; its report holds "
                             "the same analysis.")
        st = self._st
        write = None
        if st.event is not None and st.event.ended is not None and st.event_id is not None:
            eid = st.event_id
        else:
            eid, write = self._freeze_event(now, "stop")
            if not defer:
                write()
                write = None
        if self.sim_clock.speed != 1:
            self.set_speed(1)
        return (eid, write) if defer else eid   # defer: the caller runs write (the reports) off the event loop

    def talk_windows(self, ev: EventStats, now: float) -> list[tuple[float, float]]:
        """The Startup Alley talks as (start, end) on this mode's clock, from the event's start to `now`. Simulation:
        the day clock starts at the first talk when the event starts and runs SIM_CLOCK_SPEED times faster.
        Real-time: the computer's time of day."""
        tt = self.timetable
        if not tt:
            return []
        out = []
        if self.mode == "simulation":
            for t in tt.talks:
                a = ev.started + (t.start * 60.0 - tt.day_start_s) / SIM_CLOCK_SPEED
                b = ev.started + (t.end * 60.0 - tt.day_start_s) / SIM_CLOCK_SPEED
                if b > ev.started and a < now:
                    out.append((a, b))
            return out
        lt = time.localtime(ev.started)
        midnight = ev.started - (lt.tm_hour * 3600 + lt.tm_min * 60 + lt.tm_sec + ev.started % 1.0)
        for t in tt.talks:
            a, b = midnight + t.start * 60.0, midnight + t.end * 60.0
            if b > ev.started and a < now:
                out.append((a, b))
        return out

    def end_live_events(self, now: float | None = None, by: str = "shutdown", defer: bool = False):
        """End every mode's running event that has seen anyone (server shutdown), so its reports are not lost.
        Returns the ids ended; with defer, (ids, writers) and the reports are left to the caller's writers.
        The current mode is unchanged."""
        done, writers, keep = [], [], self.mode
        try:
            for mode in MODES:
                ev = self._states[mode].event
                if ev is None or ev.ended is not None or ev.so_far() == 0:
                    continue
                self.mode = mode          # end_event works on the current mode; set directly, so no auto-reset
                try:                      # one mode's failure must not lose the other mode's event
                    eid, write = self._freeze_event(now, by)
                    done.append(eid)
                    if defer:
                        writers.append((mode, eid, write))
                    else:
                        write()
                except Exception:
                    log.exception("Ending the %s event (%s) failed", mode, by)
        finally:
            self.mode = keep
        return (done, writers) if defer else done

    def _secret(self) -> bytes:
        """The key for personal-summary links, kept next to the reports (report-secret.key, created once with owner-only
        permissions where the OS supports it), so archived summaries still open after a restart. If it cannot be
        stored, a per-start key is used and old personal links stop working at the next restart."""
        if self._summary_secret is None:
            path = self.root / SECRET_FILE
            try:
                self._summary_secret = bytes.fromhex(path.read_text("ascii").strip())
            except (OSError, ValueError):
                key = secrets.token_bytes(32)
                try:
                    self.root.mkdir(parents=True, exist_ok=True)
                    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    with os.fdopen(fd, "w", encoding="ascii") as f:
                        f.write(key.hex())
                except FileExistsError:
                    key = bytes.fromhex(path.read_text("ascii").strip())
                except OSError:
                    log.warning("Could not store %s: personal summary links expire on restart", path)
                self._summary_secret = key
        return self._summary_secret

    def summary_key(self, mode: str, event_id: str, tag: str) -> str:
        """HMAC-SHA256 of the server secret over "mode/event/tag", hex, first 16 characters."""
        return hmac.new(self._secret(), f"{mode}/{event_id}/{tag}".encode("utf-8"), hashlib.sha256).hexdigest()[:16]

    def summary_key_ok(self, mode: str, event_id: str, tag: str, key: str | None) -> bool:
        return key is not None and hmac.compare_digest(key.encode("utf-8"),
                                                       self.summary_key(mode, event_id, tag).encode("utf-8"))

    def set_ventilation(self, ach) -> None:
        RoomAir(1.0).set_ach(ach)          # validates (ValueError)
        self.ach = float(ach)
        for st in self._states.values():
            if st.event is not None and st.event.ended is None:
                st.event.set_ach(self.ach)

    def summary_url(self, tag: str | None) -> str | None:
        st = self._st
        if tag is None or tag not in st.summarised or st.event_id is None:
            return None
        key = self.summary_key(self.mode, st.event_id, tag)
        return f"/reports/me/{self.mode}/{st.event_id}/{quote(tag, safe='')}.html?key={key}"

    def day_clock(self, now: float) -> dict:
        """The event-day clock for the "Now speaking" panel: Simulation plays the day from the first talk at
        SIM_CLOCK_SPEED, counting from the event's start; Real-time shows this computer's own time of day."""
        if self.mode == "simulation":
            ev = self._st.event
            elapsed = max(0.0, now - ev.started) if ev is not None else 0.0
            tt = self.timetable
            start = tt.day_start_s if tt else 9 * 3600.0
            return {"day_s": round(start + elapsed * SIM_CLOCK_SPEED, 1),
                    "speed": round(SIM_CLOCK_SPEED * self.sim_clock.rate(), 2), "source": "sim"}
        lt = time.localtime(now)
        return {"day_s": lt.tm_hour * 3600.0 + lt.tm_min * 60.0 + lt.tm_sec + (now % 1.0), "speed": 1.0, "source": "wall"}

    def event_info(self) -> dict:
        st = self._st
        ev = st.event
        if ev is None:
            return {"id": None, "mode": self.mode, "started": None, "ended": None, "ended_by": None, "report": None}
        report = f"/reports/event/{self.mode}/{st.event_id}.html" if ev.ended is not None else None
        return {"id": st.event_id, "mode": self.mode, "started": ev.started, "ended": ev.ended,
                "ended_by": ev.ended_by, "report": report}

    def _note_source(self, msg: IngestMessage, arrival: float) -> None:
        seen = self._seen
        seen[(msg.source, msg.kind)] = arrival
        for key in [k for k, t in seen.items() if arrival - t > SOURCE_SHOW_S]:
            del seen[key]
        while len(seen) > MAX_SOURCES:
            del seen[min(seen, key=seen.get)]

    def source_status(self, now: float) -> list[dict]:
        return [{"source": s, "kind": k, "last_age": round(max(0.0, now - t), 3), "used": self._used(k)}
                for (s, k), t in sorted(self._seen.items()) if now - t <= SOURCE_SHOW_S]

    # ---------------------------------------------------------- reviews and photos

    def _visit_kind(self, tag: str, booth_id: str) -> str:
        if not any(b.id == booth_id for b in self.venue.booths):
            raise ValueError(f"unknown booth {booth_id!r}")
        kind = self.store.visit_kind(tag, booth_id)  # persisted: counts visits in progress, survives a restart
        if kind is None:
            raise NotVisited("Visit this booth first")
        return kind

    def review(self, tag: str, booth_id: str, stars: int, text: str, *, now: float | None = None) -> dict:
        if type(stars) is not int or not 1 <= stars <= MAX_STARS:
            raise ValueError("stars must be an integer from 1 to 5")
        if not isinstance(text, str) or len(text) > MAX_TEXT:
            raise ValueError(f"text must be a string of at most {MAX_TEXT} characters")
        kind = self._visit_kind(tag, booth_id)
        return self._with_url(self.store.add_review(tag, kind, booth_id, stars, text,
                                                    time.time() if now is None else now))

    def photo(self, tag: str, booth_id: str, jpeg: bytes, *, now: float | None = None) -> dict:
        if not isinstance(jpeg, (bytes, bytearray)):
            raise ValueError("photo must be bytes")
        if len(jpeg) > MAX_PHOTO_BYTES:
            raise PhotoTooLarge("Photo is larger than 2 MB")
        if not bytes(jpeg[:3]) == JPEG_MAGIC:
            raise ValueError("photo must be a JPEG")
        kind = self._visit_kind(tag, booth_id)
        return self._with_url(self.store.add_photo(tag, kind, booth_id, bytes(jpeg),
                                                   time.time() if now is None else now))

    def hide(self, item_id: str) -> None:
        """Hide a review or photo from the feed and averages (the files stay)."""
        self.store.hide(item_id)

    @staticmethod
    def _with_url(rec: dict) -> dict:
        if rec.get("type") == "photo":
            rec["url"] = f"/api/demo/photo/{rec['id']}"
        return rec

    def _feed(self) -> list[dict]:
        items = [self._with_url(r) for r in self.store.reviews() + self.store.photos()]
        items.sort(key=lambda r: r["t"], reverse=True)
        return items[:FEED_LEN]

    def _booths(self) -> list[dict]:
        st = self._st
        people: dict[str, int] = {}
        for tag, rec in st.latest.items():
            b = st.tracker.at_booth(tag)
            if b is not None and self._used(rec.kind):
                people[b] = people.get(b, 0) + 1
        visits = st.store.visit_counts()
        stars: dict[str, list[int]] = {}
        for r in st.store.reviews():
            stars.setdefault(r["booth_id"], []).append(r["stars"])
        out = []
        for b in self.venue.booths:
            s = stars.get(b.id, [])
            out.append({"id": b.id, "people": people.get(b.id, 0), "visits": visits.get(b.id, 0),
                        "stars_avg": round(sum(s) / len(s), 2) if s else None, "stars_n": len(s)})
        return out

    def _trail_lines(self, now: float) -> dict[str, list[list[float]]]:
        """Everyone's recent path, tag -> lines (heatmap.trail_lines): the tracker's estimate while UWB noise is On."""
        st = self._st
        paths = st.heat.trails()
        since = now - (TRAIL_LINES_S if len(st.latest) <= TRAIL_MANY else TRAIL_LINES_S / 2)
        step = 0.1 if max(self.venue.width, self.venue.depth) <= 30 else 0.8
        out = {}
        for tag, p in paths.items():
            if p[-1][0] < since:
                continue
            rec = st.latest.get(tag)
            pts = (st.display.path(tag) if rec is not None and self._filtered(rec.kind)
                   else [(x, y, t) for t, x, y in p])
            lines = trail_lines(pts, since, step)
            if lines:
                out[tag] = lines
        return out

    def _heat(self, now: float) -> dict:
        st = self._st
        followed = None
        if self.follow is not None:
            send_grid = self._grid_sent is None or now - self._grid_sent >= FOLLOW_GRID_EVERY_S
            grid = path = smooth = None
            if send_grid:
                grid = [[round(v, 2) for v in row] for row in st.heat.grid(self.follow)]
                path = [[round(x, 3), round(y, 3), round(t, 3)] for x, y, t in st.heat.path(self.follow)]
                rec = st.latest.get(self.follow)
                if rec is not None and self._filtered(rec.kind):
                    smooth = [[round(x, 3), round(y, 3), round(t, 3)] for x, y, t in st.display.path(self.follow)]
                self._grid_sent = now
            followed = {"tag": self.follow, "cell": st.heat.cell, "grid": grid, "path": path, "path_smooth": smooth}
        trails, lines, key = None, None, (id(st.heat), st.heat.cleared)       # another mode or layout, or a clear: sent at once
        if (self._trails_sent is None or self._trails_sent[0] != key
                or now - self._trails_sent[1] >= TRAILS_EVERY_S):
            trails = [[round(v, 1) for v in row] for row in st.heat.grid_all()]
            lines = self._trail_lines(now)
            self._trails_sent = (key, now)
        cell = map_cell(self.venue.width, self.venue.depth)      # 0.5 m in a classroom, 2 m on a festival ground
        crowd = crowd_grid(self.fixes(now), self.venue.width, self.venue.depth, cell)
        return {"followed": followed, "trails": {"cell": st.heat.cell, "grid": trails, "lines": lines},
                "crowd": {"cell": cell, "grid": [[round(v, 2) for v in row] for row in crowd]}}

    def _alert_items(self, now: float) -> list[dict]:
        """The crowding alerts now (organizer only): where (the nearest booth, door, stage or area), how dense, how
        many people and for how long (hub clock), for the map outlines and the organizer's alert banner."""
        v = self.venue
        r3 = lambda a: round(a, 3)  # noqa: E731
        out = []
        for tr in self._st.alerts.alerting():
            h = tr.hotspot
            where, kind = place_name(v, h.x, h.y)
            since = tr.episode.start
            out.append({"id": tr.id, "x": r3(h.x), "y": r3(h.y), "people": h.people,
                        "density": round(h.density, 2), "outline": [[r3(x), r3(y)] for x, y in h.outline],
                        "booth_id": nearest_booth(v, h.x, h.y), "since": since, "where": where, "where_kind": kind,
                        "for_s": round(max(0.0, now - since), 1) if since is not None else 0.0})
        return out

    def _crowd(self, now: float) -> dict:
        """The alerts per group (the map's outlines) and what people act on: the crowded zones, with the security
        staff's answers, and the zones that have just become crowded (the feed)."""
        alerts = self._alert_items(now)
        zones = self._crowd_zones(now, alerts)
        st = self._st
        early = st.early_zones.update((self.mode, st.event_id, getattr(self, "venue_rev", 0)), self._zones[1],
                                      [(tr.hotspot.x, tr.hotspot.y) for tr in st.early.alerting()],
                                      {z["where"] for z in zones}, now)
        return {"alerts": alerts, "zones": zones, "early": early, "zone_events": self.staff.take_started()}

    def _crowd_zones(self, now: float, alerts: list[dict]) -> list[dict]:
        rev = getattr(self, "venue_rev", 0)
        if self._zones is None or self._zones[0] != rev:
            self._zones = (rev, crowd_zones(self.venue))
        names = {b.id: b.name for b in self.venue.booths}
        spots = [{**a, "near": names.get(a["booth_id"])} for a in alerts]
        return self.staff.update((self.mode, self._st.event_id, rev), self._zones[1], spots, now)

    def _density(self, now: float) -> dict:
        st, v = self._st, self.venue
        r3 = lambda a: round(a, 3)  # noqa: E731
        res = st.density
        crowd = self._crowd(now)
        events = [{"kind": e.kind, "id": e.id, "t": e.t, "x": r3(e.x), "y": r3(e.y), "people": e.people,
                   "density": round(e.density, 2), "booth_id": nearest_booth(v, e.x, e.y)}
                  for e in st.density_events]
        st.density_events = []
        return {"method": self.density_method, "threshold": self.density_threshold,
                "cell_m": self.grid_cell, "cells": list(GRID_CELLS),
                "accuracy": st.accuracy, "clusters": self._clusters(),
                "methods": [{"id": m, "label": LABELS[m]} for m in LIVE_METHODS],
                "field": None if res is None else {"cell": res.cell,
                                                   "grid": [[round(x, 2) if x else 0 for x in row] for row in res.grid]},
                **crowd, "events": events}

    def _tags(self, now: float) -> list[dict]:
        st = self._st
        tags = []
        for tag, r in st.latest.items():
            age = max(0.0, now - r.arrival)
            if not self._used(r.kind) or age > TAG_SHOW_S:
                continue
            fresh = age <= FRESH_S
            item = {"tag": tag, "kind": r.kind, "x": r.x if fresh else None, "y": r.y if fresh else None,
                    "age": round(age, 3), "booth": st.tracker.at_booth(tag)}
            e = st.shown.get(tag) if fresh else None
            if e is not None:   # the display estimate (ex, ey) and its velocity: the browser draws the dot there
                item.update(ex=round(e[0], 3), ey=round(e[1], 3), evx=round(e[2], 3), evy=round(e[3], 3))
            tags.append(item)
        return tags

    def _truth(self, now: float) -> list[dict]:
        return [{"tag": tag, "x": r.x, "y": r.y, **({"intent": r.intent} if r.intent else {})}
                for tag, r in self._st.truth.items() if self._fresh(r, now)]

    def _take_events(self) -> list[dict]:
        st = self._st
        events = [{"kind": e.kind, "tag": e.tag, "booth_id": e.booth_id, "t": e.t} for e in st.pending]
        st.pending = []
        return events

    def feed_version(self) -> tuple:
        """Changes whenever the feed (visible reviews and photos) can have changed."""
        st = self.store
        return (self.mode, id(st), len(st._reviews), len(st._photos), len(st._hidden))

    def fast_snapshot(self, now: float) -> dict:
        """What moves, for the 20 Hz frames between two full snapshots (DemoStream): the dots, the true positions,
        the presence events since the last frame, the crowding alerts and the clocks. The browser merges it into the
        last full snapshot (keys absent here keep their last value; "density" is merged key by key)."""
        st = self._st
        r3 = lambda a: round(a, 3)  # noqa: E731
        crowd = self._crowd(now)
        events = [{"kind": e.kind, "id": e.id, "t": e.t, "x": r3(e.x), "y": r3(e.y), "people": e.people,
                   "density": round(e.density, 2), "booth_id": nearest_booth(self.venue, e.x, e.y)}
                  for e in st.density_events]
        st.density_events = []
        return {"type": "fast", "mode": self.mode, "noise": self.noise, "follow": self.follow,
                "tags": self._tags(now), "truth": self._truth(now), "events": self._take_events(),
                "density": {**crowd, "events": events, "clusters": self._clusters()},
                "clock": self.day_clock(now), "speed": self.speed_status(), "sim": dict(self.sim)}

    def snapshot(self, now: float) -> dict:
        st = self._st
        tags = self._tags(now)
        truth = self._truth(now)
        events = self._take_events()
        ev = self._ensure_event(now)
        stats = ev.live(now)
        env = stats.pop("env")
        env["assumptions"] = ev.air.assumptions()
        density = self._density(now)
        n_fixes = sum(1 for t in tags if t["x"] is not None)
        items: dict[str, list[dict]] = {}
        for r in st.store.reviews() + st.store.photos():
            if r["t"] >= ev.started:
                items.setdefault(r["booth_id"], []).append(self._with_url(r))
        self._items = items
        return {
            "type": "full",
            "mode": self.mode,
            "venue_rev": getattr(self, "venue_rev", 0),
            "layout": self.layout,
            "sources": dict(self.sources),
            "auto_reset": self.auto_reset,
            "noise": self.noise,
            "uwb_rate": self.uwb_rate,
            "crowd": {"max_people": self.max_people, "levels": self.levels(), "level": self.level},
            "sim_rate": None if (r := self.sim_rate()) is None else round(r, 1),
            "follow": self.follow,
            "tags": tags,
            "truth": truth,
            "booths": self._booths(),
            "events": events,
            "feed": self._feed(),
            "heat": self._heat(now),
            "density": density,
            "sources_status": self.source_status(now),
            "sim": dict(self.sim),
            "event": self.event_info(),
            "clock": self.day_clock(now),
            "speed": self.speed_status(),
            "stats": stats,
            "env": env,
            "room": room_view(self.venue, self._room, n_fixes, density, env),
            "booth_names": {b.id: b.name for b in self.venue.booths},
        }

    def booth_items(self, booth_id: str) -> list[dict]:
        """The visible reviews and photos at that booth since the event started (as of the last snapshot)."""
        return self._items.get(booth_id, [])
