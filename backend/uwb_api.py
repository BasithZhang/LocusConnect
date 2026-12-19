"""Routes for real UWB data on the Live demo: replay a LEAPS recording, and the alignment tool. Organizer only (the
organizer token or a loopback client, like every organizer route).

POST /api/demo/leaps?loop=true|false   body: the CSV (text/csv, at most MAX_UPLOAD bytes) -> what was loaded; the
                                        demo switches to Real-time and plays it
GET  /api/demo/leaps[?points=false]    -> {loaded, playing, finished, loop, tags, frames, duration_s, position_s,
                                           points: the recording's x, y in the kit's own frame (for the preview)}
POST /api/demo/leaps/control           {"action": "play" | "stop" | "unload" | "loop", "loop"?: bool} ("loop": only
                                        change looping)
GET  /api/demo/alignment               -> {layout, alignment, saved, presets, anchors, room}
POST /api/demo/alignment               {"alignment": {dx, dy, rotation_deg, flip_x, flip_y, scale, preset?} | null}
                                        -> saved into the active layout's room.json "alignment" (null: identity)
GET  /api/demo/uwb-live                -> the real kit's stream over Wi-Fi (backend/uwb_live.py): receiving?, tags, anchors, fit
POST /api/demo/uwb-live                {"anchor": id, "corner": "top-left" | ...} -> which corner one anchor hangs in
                                       {"places": {id: [x, y], ...} | null} -> where each anchor is (m); null: the corners
POST /api/demo/alignment/autofit       -> backend.alignment.auto_fit on the loaded recording (nothing is saved)

The replay plays at the recorded timing: on every 10 Hz frame (DemoStream.frame) the frames that are due go through
hub.ingest as {"source": "leaps", "kind": "actual"}, exactly like a kit's messages, so the room's UWB alignment is
applied on the way in. It plays in Real-time only: switching to Simulation stops it.
"""
from __future__ import annotations

import dataclasses
import json
from typing import Any

from fastapi import FastAPI, HTTPException, Request

from backend import alignment as al
from backend import leaps_csv, uwb_live
from backend.attendee import DemoHub, IngestMessage, attendee_root
from backend.attendee_api import ORGANIZER_ONLY, DemoStream, is_organizer

SOURCE = "leaps"
MAX_UPLOAD = leaps_csv.MAX_BYTES
MAX_PREVIEW = 3000
CHUNK = 500


class LeapsReplay:
    """Frames due by the stream's clock, at the recorded timing; with `loop`, round again one period after the end."""

    def __init__(self, frames: list[leaps_csv.LeapsFrame], loop: bool = False, name: str = ""):
        self.frames = frames
        self.loop = loop
        self.name = name
        dts = sorted(b.t - a.t for a, b in zip(frames, frames[1:]) if b.t > a.t)
        self.period = dts[len(dts) // 2] if dts else 0.1
        self.duration = leaps_csv.duration(frames)
        self.t0 = 0.0
        self.i = 0
        self.playing = False
        self.finished = False
        self.position = 0.0

    def start(self, now: float) -> None:
        self.t0, self.i, self.playing, self.finished = now, 0, True, False

    def stop(self) -> None:
        self.playing = False

    def due(self, now: float) -> list[leaps_csv.LeapsFrame]:
        if not self.playing:
            return []
        out = []
        for _ in range(2):
            elapsed = now - self.t0
            self.position = max(0.0, min(self.duration, elapsed))
            while self.i < len(self.frames) and self.frames[self.i].t <= elapsed + 1e-9:
                out.append(self.frames[self.i])
                self.i += 1
            if self.i < len(self.frames):
                break
            if not self.loop:
                self.playing, self.finished = False, True
                break
            self.t0 += self.duration + self.period
            self.i = 0
        return out


def info(replay: LeapsReplay | None, points: bool = False) -> dict:
    if replay is None:
        return {"loaded": False, "playing": False, "finished": False}
    out = {"loaded": True, "name": replay.name, "playing": replay.playing, "finished": replay.finished,
           "loop": replay.loop, "tags": leaps_csv.tags_of(replay.frames), "frames": len(replay.frames),
           "duration_s": round(replay.duration, 3), "position_s": round(replay.position, 2),
           "hz": round((len(replay.frames) - 1) / replay.duration, 2) if replay.duration > 0 else None}
    if points:
        step = max(1, len(replay.frames) // MAX_PREVIEW)
        out["points"] = [[f.x, f.y] for f in replay.frames[::step]]
    return out


def register_uwb(application: FastAPI, hub: DemoHub, stream: DemoStream) -> None:
    state: dict[str, Any] = {"replay": None}
    application.state.leaps = state

    def gate(request: Request) -> None:
        if not is_organizer(request, request.query_params.get("token"), hub.organizer_token):
            raise HTTPException(status_code=403, detail=ORGANIZER_ONLY)

    def feed(now: float) -> None:
        """Called by DemoStream.frame before the hub ticks: the replay's due frames, through the normal ingest."""
        r: LeapsReplay | None = state["replay"]
        if r is None or not r.playing:
            return
        if hub.mode != "realtime":
            r.stop()
            return
        due = r.due(now)
        for i in range(0, len(due), CHUNK):
            msg = IngestMessage(source=SOURCE, kind="actual",
                                positions=[{"tag": f.tag, "x": f.x, "y": f.y} for f in due[i:i + CHUNK]])
            hub.ingest(msg, now)

    stream.feeds.append(feed)
    kit = uwb_live.LiveKit(hub, attendee_root() / "uwb-live.json", uwb_live.port_setting())
    application.state.uwb_live = kit
    stream.feeds.append(kit.feed)

    def to_realtime() -> None:
        if hub.mode != "realtime":
            hub.set_mode("realtime")
            stream.flush()
            if stream.sim is not None:
                stream.sim.sync(hub)

    async def json_body(request: Request) -> dict:
        raw = await request.body()
        if len(raw) > 64 * 1024:
            raise HTTPException(status_code=413, detail="The request is too large.")
        try:
            data = json.loads(raw or b"{}")
        except ValueError as error:
            raise HTTPException(status_code=422, detail="The body must be JSON.") from error
        if not isinstance(data, dict):
            raise HTTPException(status_code=422, detail="The body must be a JSON object.")
        return data

    @application.post("/api/demo/leaps")
    async def leaps_load(request: Request, loop: bool = False, name: str = ""):
        gate(request)
        size = request.headers.get("content-length")
        if size is not None and size.isdigit() and int(size) > MAX_UPLOAD:
            raise HTTPException(status_code=413, detail=f"The file is larger than {MAX_UPLOAD // 1_000_000} MB.")
        raw = b""
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > MAX_UPLOAD:
                raise HTTPException(status_code=413, detail=f"The file is larger than {MAX_UPLOAD // 1_000_000} MB.")
        try:
            frames = leaps_csv.parse(raw)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        replay = LeapsReplay(frames, loop=loop, name=name[:80])
        state["replay"] = replay
        to_realtime()
        replay.start(stream.clock())
        return info(replay)

    @application.get("/api/demo/leaps")
    async def leaps_status(request: Request, points: bool = True):
        gate(request)
        return info(state["replay"], points=points)

    @application.post("/api/demo/leaps/control")
    async def leaps_control(request: Request):
        gate(request)
        data = await json_body(request)
        action, loop = data.get("action"), data.get("loop")
        if action not in ("play", "stop", "unload", "loop") or set(data) - {"action", "loop"} or (
                loop is not None and type(loop) is not bool) or (action == "loop" and loop is None):
            raise HTTPException(status_code=422,
                                detail='Send {"action": "play" | "stop" | "unload" | "loop", "loop"?: bool}.')
        r: LeapsReplay | None = state["replay"]
        if action == "unload":
            state["replay"] = None
            return info(None)
        if r is None:
            raise HTTPException(status_code=409, detail="Load a LEAPS recording first.")
        if loop is not None:
            r.loop = loop
        if action == "play":
            to_realtime()
            r.start(stream.clock())
        elif action == "stop":
            r.stop()
        return info(r)

    @application.get("/api/demo/uwb-live")
    async def uwb_live_status(request: Request):
        gate(request)
        return kit.status()

    @application.post("/api/demo/uwb-live")
    async def uwb_live_corner(request: Request):
        gate(request)
        data = await json_body(request)
        if set(data) == {"places"} and (data["places"] is None or isinstance(data["places"], dict)):
            try:
                kit.set_places(data["places"])
            except ValueError as error:
                raise HTTPException(status_code=422, detail=str(error)) from error
            return kit.status()
        if set(data) != {"anchor", "corner"} or not all(isinstance(v, str) for v in data.values()):
            raise HTTPException(status_code=422, detail='Send {"anchor": id, "corner": "top-left"}.')
        try:
            kit.set_corner(data["anchor"], data["corner"])
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        return kit.status()

    def alignment_json() -> dict:
        v = hub.venue
        saved = v.alignment.get(al.KEY)
        preset = None
        try:
            room = application.state.layouts.raw(hub.layout)[0]
            preset = ((room.get("alignment") or {}).get(al.KEY) or {}).get("preset")
        except (OSError, ValueError, FileNotFoundError):
            pass
        return {"layout": hub.layout, "saved": saved is not None,
                "alignment": al.to_dict(saved or al.Alignment(), preset),
                "presets": al.presets(v), "anchors": [list(a) for a in v.anchors],
                "room": {"width": v.width, "depth": v.depth}}

    @application.get("/api/demo/alignment")
    async def alignment_get(request: Request):
        gate(request)
        return alignment_json()

    @application.post("/api/demo/alignment")
    async def alignment_save(request: Request):
        gate(request)
        data = await json_body(request)
        if set(data) != {"alignment"}:
            raise HTTPException(status_code=422, detail='Send {"alignment": {...} or null}.')
        a = data["alignment"]
        try:
            parsed = None if a is None else al.from_dict(a)
            application.state.layouts.save_alignment(hub.layout, a)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except FileNotFoundError as error:
            raise HTTPException(status_code=404, detail=f"There is no layout called {hub.layout}.") from error
        new = dict(hub.venue.alignment)
        if parsed is None:
            new.pop(al.KEY, None)
        else:
            new[al.KEY] = parsed
        hub.venue = dataclasses.replace(hub.venue, alignment=new)
        return alignment_json()

    @application.post("/api/demo/alignment/autofit")
    async def alignment_autofit(request: Request):
        gate(request)
        r: LeapsReplay | None = state["replay"]
        if r is None:
            raise HTTPException(status_code=409, detail="Load a LEAPS recording first: auto-fit works on its points.")
        try:
            return al.auto_fit([(f.x, f.y) for f in r.frames], hub.venue)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
