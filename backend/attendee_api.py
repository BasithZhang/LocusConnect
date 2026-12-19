"""HTTP and WebSocket API of the Live demo (spec 7.1-7.7).

Routes: GET /api/demo/venue, POST /api/positions/ingest, WS /ws/positions/ingest, WS /ws/demo, WS /ws/security,
POST /api/security/respond, POST /api/demo/control, POST /api/demo/review, POST /api/demo/photo, GET /api/demo/photo/{id}, GET /api/demo/lan;
Stop & analyse in backend/analysis_api.py.

`DemoStream.frame()` is the only caller of `hub.snapshot()`: the 20 Hz producer in app.py calls it, it ticks the hub,
takes one snapshot and puts that same object on every /ws/demo client's queue. Commands the hub queues for the live
simulator (`hub.commands`) are sent to every open /ws/positions/ingest socket by `flush()`.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import hmac
import json
import os
import socket
import time
from collections import deque
from contextlib import suppress
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from starlette.requests import HTTPConnection
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError, model_validator

from backend.talks import schedule_json
from backend.roles import attendee_frame, check_code, exhibitor_frame, security_frame
from backend.attendee import (MAX_PHOTO_BYTES, MAX_TEXT, PEOPLE_DEFAULT, PEOPLE_MAX, UWB_RATE_DEFAULT, DemoHub, EventEnded, IngestMessage, NotVisited,
                              PhotoTooLarge)

FULL_EVERY = 10         # every 10th frame (2 Hz) is a full snapshot; the others carry only what moves
FEED_EVERY = 10         # a full snapshot carries the feed when it changed, and every 10th one anyway (5 s)
FRAME_S = 0.05          # 20 Hz snapshots (the browser moves each dot between them); hub logic runs on the hub's
#                         clock: real time, or simulated time under fast-forward (backend/sim_clock.py)
SEND_TIMEOUT_S = 2.0
QUEUE_LEN = 4           # frames or commands waiting for a slow client; the oldest is dropped
# Organizer routes (/ws/demo, /api/demo/control, links, events, the event report) answer the organizer's own computer
# (a loopback client) or a request with ?token=<the organizer token printed in the console at start>.
LOOPBACK = frozenset({"127.0.0.1", "::1", "::ffff:127.0.0.1"})
ORGANIZER_ONLY = "Organizer only. Open the organizer link printed in the server console, or use this computer."


def token_ok(token: str | None, organizer_token: str) -> bool:
    return token is not None and hmac.compare_digest(token.encode("utf-8"), organizer_token.encode("utf-8"))


def is_loopback(conn: HTTPConnection) -> bool:
    return conn.client is not None and conn.client.host in LOOPBACK


def is_staff(conn: HTTPConnection, token: str | None, hub) -> bool:
    """The Security staff page: its own token (which opens nothing else), or the organizer."""
    return token_ok(token, hub.staff_token) or is_organizer(conn, token, hub.organizer_token)


def is_organizer(conn: HTTPConnection, token: str | None, organizer_token: str) -> bool:
    """The right token, or a loopback client. Starlette's TestClient reports the host "testclient", which is
    deliberately not loopback: tests that play the organizer's computer pass client=("127.0.0.1", port)."""
    return token_ok(token, organizer_token) or is_loopback(conn)


CLOSE_KEY = "__close__"  # a queue item {CLOSE_KEY: code} makes a role socket's pump close the socket with that code
MAX_PHOTO_B64 = (MAX_PHOTO_BYTES + 2) // 3 * 4 + 64   # base64 of 2 MB, plus room for a data-URL prefix

_NEEDS: dict[str, set[str]] = {
    "mode": {"mode"}, "sources": {"actual", "simulated"}, "follow": {"tag"}, "reset": set(),
    "auto_reset": {"on"}, "people": {"n"}, "place": {"tag", "x", "y", "dragging"}, "clear_trails": set(),
    "hide": {"id"}, "sim_restart": set(), "noise": {"on"}, "density": {"method", "threshold"},
    "end_event": set(), "ventilation": {"ach"}, "speed": {"speed"}, "uwb_rate": {"hz"},
    "level": {"level"}, "max_people": {"max_people"},
}
_OPTIONAL: dict[str, set[str]] = {"density": {"cell"}}   # density: the Grid cell size may be given too


class DemoControl(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action: Literal["mode", "sources", "follow", "reset", "auto_reset", "people", "place", "clear_trails", "hide",
                    "sim_restart", "noise", "density", "end_event", "ventilation", "speed", "uwb_rate", "level",
                    "max_people"]
    mode: Literal["simulation", "realtime"] | None = None
    actual: bool | None = None
    simulated: bool | None = None
    tag: str | None = Field(default=None, min_length=1, max_length=32)   # follow: null stops following
    on: bool | None = None
    n: int | None = Field(default=None, ge=1, le=PEOPLE_MAX)        # the hub checks it against Max people
    x: float | None = Field(default=None, ge=-500, le=500, allow_inf_nan=False)
    y: float | None = Field(default=None, ge=-500, le=500, allow_inf_nan=False)
    dragging: bool | None = None
    id: str | None = Field(default=None, min_length=1, max_length=64)
    method: Literal["combined", "grid", "dbscan", "kde", "voronoi", "knn"] | None = None
    threshold: float | None = Field(default=None, ge=1, le=6, allow_inf_nan=False)
    cell: float | None = Field(default=None, ge=0.5, le=2, allow_inf_nan=False)   # Grid cell size (m)
    ach: float | int | None = Field(default=None, ge=0.5, le=12, allow_inf_nan=False)
    speed: StrictInt | None = None                  # fast-forward x1/x2/x5/x10 (Simulation only; the hub checks it)
    hz: Literal[10, 20] | None = None               # uwb_rate: the simulated UWB update rate with noise On
    level: Literal["quiet", "easy", "busy", "crowded"] | None = None
    max_people: StrictInt | None = None             # clamped by the hub to 10-300

    @model_validator(mode="after")
    def valid_payload(self):
        given = self.model_fields_set - {"action"}
        need = _NEEDS[self.action]
        if not need <= given <= need | _OPTIONAL.get(self.action, set()):
            raise ValueError(f"Action '{self.action}' takes {sorted(need) or 'no values'}.")
        if self.action != "follow" and any(getattr(self, k) is None for k in need):
            raise ValueError(f"Action '{self.action}' needs a value for each of {sorted(need)}.")
        return self


class StaffAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: int
    state: Literal["going", "there"] | None      # null takes the answer back
    who: str = Field(default="", max_length=64)


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    tag: str = Field(min_length=1, max_length=32)
    booth_id: str = Field(min_length=1, max_length=64)
    stars: int = Field(ge=1, le=5)
    text: str = Field(default="", max_length=MAX_TEXT)


class PhotoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    tag: str = Field(min_length=1, max_length=32)
    booth_id: str = Field(min_length=1, max_length=64)
    jpeg_base64: str


def _short_error(error: ValidationError) -> str:
    """First validation problem as 'loc: msg' (never the input value)."""
    e = error.errors()[0]
    loc = ".".join(str(p) for p in e["loc"])
    return f"invalid message: {loc + ': ' if loc else ''}{e['msg']}"[:200]


def _put(queue: asyncio.Queue, item: Any) -> None:
    """Non-blocking put; a full queue (slow client) drops its oldest item."""
    while True:
        try:
            queue.put_nowait(item)
            return
        except asyncio.QueueFull:
            with suppress(asyncio.QueueEmpty):
                queue.get_nowait()


MAX_ACKS = 8      # replies ({"accepted": n}, errors) kept for a client that is slow to read; the oldest is dropped
MAX_COMMANDS = 64


class Outbox:
    """What waits to be sent to one /ws/positions/ingest socket. Commands for the live simulator (messages with
    "cmd") go first and are only dropped, oldest first, if 64 pile up; replies are lossy: a client that never reads
    them only ever has the newest few queued. `put` never blocks, so reading the socket never waits on writing it."""

    def __init__(self):
        self.commands: deque = deque(maxlen=MAX_COMMANDS)
        self.replies: deque = deque(maxlen=MAX_ACKS)
        self._ready = asyncio.Event()

    def put(self, item: dict) -> None:
        (self.commands if "cmd" in item else self.replies).append(item)
        self._ready.set()

    def get_nowait(self) -> dict | None:
        if self.commands:
            return self.commands.popleft()
        if self.replies:
            return self.replies.popleft()
        return None

    async def get(self) -> dict:
        while True:
            item = self.get_nowait()
            if item is not None:
                return item
            self._ready.clear()
            await self._ready.wait()


class DemoStream:
    """Fan-out for /ws/demo snapshots and simulator commands. All methods run on the event loop."""

    def __init__(self, hub: DemoHub, sim: Any = None):
        self.hub = hub
        self.sim = sim                  # backend.sim_process.SimProcess, or None
        self.clock = hub.now            # the mode's clock (simulated time in Simulation); tests use a fake clock
        self.viewers: set[asyncio.Queue] = set()   # /ws/demo clients
        self.senders: set[Outbox] = set()   # /ws/positions/ingest sockets (live simulator, kits)
        self.attendees: dict[asyncio.Queue, str | None] = {}   # /ws/attendee clients -> their tag (or None)
        self.exhibitors: dict[asyncio.Queue, str] = {}          # /ws/exhibitor clients -> their booth
        self.exhibitor_codes: dict[asyncio.Queue, str] = {}     # the code each exhibitor socket was opened with
        self.security_viewers: set[asyncio.Queue] = set()       # /ws/security clients: crowded zones as totals only
        self._security_key = None       # what staff were last told: a change goes out at once, the rest at 2 Hz
        self.last: dict | None = None   # the latest snapshot (the exhibitor live API reads it)
        self.feeds: list = []           # feed(now) before every tick: a LEAPS replay (backend/uwb_api.py)
        self._rec_state = None          # the recorder state the last full frame carried
        self.recorder = None            # backend.recordings.Recorder: captures every frame while recording
        self.dirty = True               # a full snapshot goes out on the next frame (a control changed something)
        self._frames = 0
        self._fulls = 0
        self._feed_version = None

    def frame(self) -> dict:
        now = self.clock()
        for feed in self.feeds:
            feed(now)
        self.hub.tick(now)
        if self.recorder is not None:
            try:
                self.recorder.capture(now)
            except OSError as error:    # disk full, file locked: stop recording, keep the demo running
                self.recorder._halt(f"Recording stopped: {error}. Name it to keep what was recorded.")
        if self.sim is not None:        # poll the child every frame: a crash shows as "stopped" with its exit code
            self.hub.sim = self.sim.status()
            if self.hub.sim["status"] == "running":
                self.hub.sim["people"] = self.hub.people   # people changes reach a running child as commands
        # a recording that starts, fills or stops shows on the next frame
        state = self.recorder.status().get("state") if self.recorder is not None else None
        if state != self._rec_state:
            self._rec_state, self.dirty = state, True
        full = self._frames % FULL_EVERY == 0 or self.dirty
        self._frames += 1
        if full:
            self.dirty = False
            snap = self.hub.snapshot(now)
            if self.recorder is not None:
                snap["recording"] = self.recorder.status()
            self.last = snap
            out = snap
            ver = self.hub.feed_version()
            self._fulls += 1
            if ver == self._feed_version and self._fulls % FEED_EVERY != 0:
                out = {k: v for k, v in snap.items() if k != "feed"}   # unchanged: the browser keeps its list
            self._feed_version = ver
        else:
            out = self.hub.fast_snapshot(now)
            snap = merge_frame(self.last, out)
            self.last = snap
        if self.viewers:
            text = json.dumps(out, separators=(",", ":"), ensure_ascii=False)   # once, for every viewer
            for q in self.viewers:
                _put(q, text)
        self.fan_out(snap)
        self.flush()
        return snap

    def join(self, q: asyncio.Queue) -> None:
        """A new /ws/demo viewer: the last full picture first (with the feed), then the frames as they come."""
        self.viewers.add(q)
        if self.last is not None:
            _put(q, {**self.last, "type": "full"})

    def join_security(self, q: asyncio.Queue) -> None:
        self.security_viewers.add(q)
        if self.last is not None:
            _put(q, security_frame(self.last, self.hub.staff.history()))

    def fan_out(self, snap: dict) -> None:
        """Role frames: each attendee gets its own filtered frame, each exhibitor its booth's frame, security staff the
        crowded zones as totals. An exhibitor socket whose code is no longer valid (the codes changed) is told to
        close with 4403."""
        hub = self.hub
        ev_now = hub._st.event
        since = ev_now.started if ev_now is not None else None
        for q, tag in list(self.attendees.items()):
            mine = hub.store.visits_of(tag, since) if tag else None
            _put(q, attendee_frame(snap, tag, hub.summary_url(tag), mine))
        if self.security_viewers:
            key = [(z["id"], z["level"], z["clearing"], z["staff"])
                   for z in (snap.get("density") or {}).get("zones", [])]
            if key != self._security_key or snap.get("type") != "fast":
                self._security_key = key
                frame = security_frame(snap, hub.staff.history())
                for q in list(self.security_viewers):
                    _put(q, frame)
        ev = snap.get("event") or {}
        for q, booth in list(self.exhibitors.items()):
            code = self.exhibitor_codes.get(q)
            if not check_code(hub.codes, booth, code):
                _put(q, {CLOSE_KEY: 4403})
                continue
            report = None
            if ev.get("ended") is not None and ev.get("id"):
                report = f"/reports/booth/{snap['mode']}/{ev['id']}/{booth}.html?code={code}"
            _put(q, exhibitor_frame(snap, booth, hub.booth_items(booth), report))

    def flush(self) -> None:
        cmds = list(self.hub.commands)
        self.hub.commands.clear()
        for cmd in cmds:
            for box in self.senders:
                box.put(cmd)


def merge_frame(last: dict | None, fast: dict) -> dict:
    """The full picture after a fast frame: the last full snapshot with the fast frame's keys on top ("density" is
    merged key by key, so the field and the method stay). What the browser does with the frames, too."""
    if last is None:
        return dict(fast)
    out = {**last, **fast}
    out["density"] = {**(last.get("density") or {}), **(fast.get("density") or {})}
    return out


async def _pump(websocket: WebSocket, queue: asyncio.Queue) -> None:
    while True:
        item = await queue.get()
        send = websocket.send_text(item) if isinstance(item, str) else websocket.send_json(item)
        await asyncio.wait_for(send, timeout=SEND_TIMEOUT_S)


async def _pump_ingest(websocket: WebSocket, box: Outbox) -> None:
    """Send replies and commands to an ingest socket. A client that never reads makes this wait inside send (no
    timeout: a sender that ignores replies is allowed); the socket is still read by `receive`, and this task ends
    with it."""
    while True:
        await websocket.send_json(await box.get())


async def _until_disconnect(websocket: WebSocket) -> None:
    while (await websocket.receive())["type"] != "websocket.disconnect":
        pass


async def _run_both(*coros) -> None:
    """Run until the first coroutine ends (disconnect or send failure), then cancel the rest."""
    tasks = [asyncio.create_task(c) for c in coros]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for t in done:
            with suppress(WebSocketDisconnect, RuntimeError, asyncio.TimeoutError):
                t.result()
    finally:
        for t in tasks:
            t.cancel()
        for t in tasks:
            with suppress(asyncio.CancelledError, WebSocketDisconnect, RuntimeError, asyncio.TimeoutError):
                await t


async def serve_ingest(websocket: WebSocket, hub: DemoHub, stream: DemoStream) -> None:
    await websocket.accept()
    out = Outbox()
    stream.senders.add(out)
    if hub.noise_touched:   # a noise command sent while no socket was open was lost: tell this one the current state
        out.put({"cmd": "noise", "on": hub.noise})
    if hub.uwb_rate != UWB_RATE_DEFAULT:   # a restarted simulator starts at 10 Hz: tell it the UWB rate
        out.put({"cmd": "uwb_rate", "hz": hub.uwb_rate})
    if hub.speed != 1:      # a restarted simulator starts at x1: tell it the fast-forward
        out.put({"cmd": "speed", "n": hub.speed})
    if hub.people != PEOPLE_DEFAULT:   # a people change sent while the simulator was (re)starting was lost: the count
        out.put({"cmd": "people", "n": hub.people})

    async def receive():
        while True:
            m = await websocket.receive()
            if m["type"] == "websocket.disconnect":
                return
            text = m.get("text")
            if text is None:
                out.put({"error": "send JSON text frames"})
                continue
            try:
                message = IngestMessage.model_validate_json(text)
            except ValidationError as error:
                out.put({"error": _short_error(error)})
                continue
            hub.ingest(message, stream.clock())
            out.put({"accepted": len(message.positions)})

    try:
        await _run_both(receive(), _pump_ingest(websocket, out))
    finally:
        stream.senders.discard(out)


def venue_json(hub: DemoHub) -> dict:
    v = hub.venue
    rect = lambda r: [r.x0, r.y0, r.x1, r.y1]  # noqa: E731
    return {
        "name": v.name,
        "layout": hub.layout,
        "rev": getattr(hub, "venue_rev", 0),      # the layout counter the frames carry: a page redraws when it changes
        "room": {"width": v.width, "depth": v.depth},
        "door": list(v.door),
        "doors": [dict(d.to_json(), segment=list(d.segment)) for d in v.doors],
        "barriers": [[list(pt) for pt in b] for b in v.barriers],
        "closed": [rect(r) for r in v.closed],
        "blocks": [rect(r) for r in v.blocks],
        "obstacles": [rect(r) for r in v.obstacles],
        "booths": [{"id": b.id, "name": b.name, "category": b.category, "category_label": b.category_label,
                    "description": b.description, "demos": list(b.demos), "offer": b.offer,
                    "team": b.team, "highlights": list(b.highlights), "tags": list(b.tags),
                    "schedule": schedule_json(b.schedule),
                    "table": rect(b.table), "area": rect(b.area)} for b in v.booths],
        "anchors": [list(a) for a in v.anchors],
        "presence": {"enter_s": float(v.presence.enter_s), "leave_s": float(v.presence.leave_s),
                     "leave_margin_m": float(v.presence.leave_margin_m)},
        # a polygon venue (the festival ground): the outline, the box outside it (also in "obstacles"), buildings
        # around it and their credit; the organizer's map draws them
        "walkable": None if v.walkable is None else {"outer": [list(p) for p in v.walkable[0]],
                                                     "holes": [[list(p) for p in h] for h in v.walkable[1]]},
        "outside": [rect(r) for r in v.outside],
        "buildings": [[list(p) for p in b] for b in v.buildings],
        "attribution": v.attribution,
        "outdoor": v.outdoor,
        "edit": v.edit,
        "zones": [{"name": n, "rect": rect(r)} for n, r in v.zones],   # blocks of booths (the expo): map labels
    }


LOCAL_HOSTS = ("127.0.0.1", "localhost")


def lan_info() -> dict:
    """Where phones can reach this server: the bind host and port from start_windows.bat's environment, and (only
    when bound beyond this computer) the machine's IPv4 addresses for the monitor's phone link."""
    host = os.environ.get("LOCUSCONNECT_HOST") or "127.0.0.1"
    try:
        port = int(os.environ.get("LOCUSCONNECT_PORT") or 8000)
    except ValueError:
        port = 8000
    lan = host not in LOCAL_HOSTS
    out: dict = {"host": host, "port": port, "lan": lan}
    if lan:
        ips: list[str] = []
        try:
            infos = socket.getaddrinfo(socket.gethostname(), None)
        except (OSError, UnicodeError):
            infos = []
        for family, *_rest, addr in infos:
            ip = addr[0] if addr else ""
            if family == socket.AF_INET and not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
        out["ips"] = ips
    return out


def register(application: FastAPI, hub: DemoHub, sim: Any = None) -> DemoStream:
    """Add the Live demo routes. `sim` is the live simulator process (backend.sim_process.SimProcess) or None;
    after every control that can change whether it should run, `sim.sync(hub)` starts or stops it."""
    stream = DemoStream(hub, sim)
    application.state.attendee = hub
    application.state.demo_stream = stream
    application.state.attendee_sim = sim

    def settings() -> dict:
        return {"mode": hub.mode, "sources": dict(hub.sources), "auto_reset": hub.auto_reset,
                "follow": hub.follow, "people": hub.people, "noise": hub.noise, "speed": hub.speed_status(),
                "max_people": hub.max_people, "levels": hub.levels(), "level": hub.level, "uwb_rate": hub.uwb_rate,
                "density": {"method": hub.density_method, "threshold": hub.density_threshold,
                            "cell_m": hub.grid_cell}, "ach": hub.ach}

    @application.get("/api/demo/venue")
    async def demo_venue():
        return venue_json(hub)

    @application.get("/api/demo/lan")
    async def demo_lan():
        return lan_info()

    @application.get("/api/demo/security-link")
    async def demo_security_link(request: Request, token: str | None = None):
        if not is_organizer(request, token, hub.organizer_token):
            raise HTTPException(status_code=403, detail=ORGANIZER_ONLY)
        return {"token": hub.staff_token, "path": f"/security.html?token={hub.staff_token}"}

    @application.post("/api/positions/ingest")
    async def positions_ingest(message: IngestMessage):
        hub.ingest(message, stream.clock())
        return {"accepted": len(message.positions)}

    @application.websocket("/ws/positions/ingest")
    async def positions_ingest_ws(websocket: WebSocket):
        await serve_ingest(websocket, hub, stream)

    @application.websocket("/ws/demo")
    async def demo_ws(websocket: WebSocket):
        if not is_organizer(websocket, websocket.query_params.get("token"), hub.organizer_token):
            await websocket.close(code=1008)      # policy violation: every tag and position is on this stream
            return
        await websocket.accept()
        q: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_LEN)
        stream.join(q)
        try:
            await _run_both(_until_disconnect(websocket), _pump(websocket, q))
        finally:
            stream.viewers.discard(q)

    @application.websocket("/ws/security")
    async def security_ws(websocket: WebSocket):
        await websocket.accept()      # before any refusal: a browser only sees the close code of an opened socket
        if not is_staff(websocket, websocket.query_params.get("token"), hub):
            await websocket.close(code=4403)
            return
        q: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_LEN)
        stream.join_security(q)
        try:
            await _run_both(_until_disconnect(websocket), _pump(websocket, q))
        finally:
            stream.security_viewers.discard(q)

    @application.post("/api/security/respond")
    async def security_respond(answer: StaffAnswer, request: Request, token: str | None = None):
        if not is_staff(request, token, hub):
            raise HTTPException(status_code=403, detail="This staff link is not valid. Ask the organizer for a new one.")
        if not hub.staff.respond(answer.id, answer.state, answer.who):
            raise HTTPException(status_code=409, detail="That zone has already cleared.")
        stream.dirty = True
        return {"ok": True}

    @application.post("/api/demo/control")
    async def demo_control(command: DemoControl, request: Request, token: str | None = None):
        if not is_organizer(request, token, hub.organizer_token):
            raise HTTPException(status_code=403, detail=ORGANIZER_ONLY)
        c = command
        write = None                    # End event: its reports are built off the event loop (seconds on a long run)
        try:
            if c.action == "mode":
                hub.set_mode(c.mode)
            elif c.action == "sources":
                hub.set_sources(c.actual, c.simulated)
            elif c.action == "follow":
                hub.set_follow(c.tag)
            elif c.action == "reset":
                hub.reset()
            elif c.action == "auto_reset":
                hub.auto_reset = c.on
            elif c.action == "people":
                hub.set_people(c.n)
            elif c.action == "place":
                hub.place(c.tag, c.x, c.y, c.dragging, stream.clock())
            elif c.action == "clear_trails":
                hub.clear_trails()
            elif c.action == "noise":
                hub.set_noise(c.on)
            elif c.action == "density":
                hub.set_density(c.method, float(c.threshold), cell=c.cell)
            elif c.action == "end_event":
                _, write = hub._freeze_event(stream.clock(), "end")
            elif c.action == "ventilation":
                hub.set_ventilation(c.ach)
            elif c.action == "speed":
                hub.set_speed(c.speed)
            elif c.action == "uwb_rate":
                hub.set_uwb_rate(c.hz)
            elif c.action == "level":
                hub.set_level(c.level)
            elif c.action == "max_people":
                hub.set_max_people(c.max_people)
            elif c.action == "sim_restart":
                if sim is not None:
                    sim.restart(hub.people, hub.noise)
            else:
                hub.hide(c.id)
        except EventEnded as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        finally:
            stream.flush()
            if c.action != "place":
                stream.dirty = True     # the settings changed: the next frame is a full snapshot
            if sim is not None and c.action in ("mode", "sources", "reset"):
                sim.sync(hub)
        if write is not None:
            await asyncio.to_thread(write)   # the map keeps streaming while the report is written
        if c.action in ("end_event", "ventilation"):
            return settings() | {"event": hub.event_info()}
        return settings()

    @application.post("/api/demo/review")
    async def demo_review(request: ReviewRequest):
        try:
            return hub.review(request.tag, request.booth_id, request.stars, request.text, now=stream.clock())
        except NotVisited as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @application.post("/api/demo/photo")
    async def demo_photo(request: PhotoRequest):
        data = request.jpeg_base64
        if data.startswith("data:"):
            data = data.partition(",")[2]
        if len(data) > MAX_PHOTO_B64:
            raise HTTPException(status_code=413, detail="Photo is larger than 2 MB")
        try:
            jpeg = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError) as error:
            raise HTTPException(status_code=422, detail="jpeg_base64 is not valid base64") from error
        try:
            return hub.photo(request.tag, request.booth_id, jpeg, now=stream.clock())
        except PhotoTooLarge as error:
            raise HTTPException(status_code=413, detail=str(error)) from error
        except NotVisited as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @application.get("/api/demo/photo/{photo_id}")
    async def demo_photo_file(photo_id: str):
        path = hub.store.photo_path(photo_id)
        if path is None:
            raise HTTPException(status_code=404, detail="Photo not found.")
        return FileResponse(path, media_type="image/jpeg")

    from backend.role_api import register_roles
    register_roles(application, hub, stream)
    from backend.analysis_api import register_analysis
    register_analysis(application, hub, stream)
    return stream
