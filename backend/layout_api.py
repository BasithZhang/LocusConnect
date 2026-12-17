"""Routes of the layout planner ("Edit layout" on the Live demo). Organizer only: the organizer token or a loopback
client, like every other organizer route.

GET  /api/layouts                -> {"active": name, "layouts": [{name, title, readonly, booths}]}
GET  /api/layouts/{name}         -> the layout as the planner edits it (backend.layout_planner.LayoutStore.read)
POST /api/layouts/check          {base, door, stage, booths}        -> {ok, errors, warnings, narrow, unreachable}
POST /api/layouts/save           {name, title?, base, door, stage, booths} -> the check; 422 with errors, 409 read-only
POST /api/layouts/switch         {name} -> the live crowd restarts on that layout
"""
from __future__ import annotations

import json
import logging

from fastapi import FastAPI, HTTPException, Request

from backend.attendee import DemoHub
from backend.attendee_api import ORGANIZER_ONLY, DemoStream, is_organizer
from backend.demo_venue import load_venue
from backend.layout_planner import LayoutStore, ReadOnly

MAX_BODY = 64 * 1024
log = logging.getLogger(__name__)


def register_layouts(application: FastAPI, hub: DemoHub, stream: DemoStream, store: LayoutStore) -> None:
    application.state.layouts = store

    def gate(request: Request) -> None:
        if not is_organizer(request, request.query_params.get("token"), hub.organizer_token):
            raise HTTPException(status_code=403, detail=ORGANIZER_ONLY)

    async def body(request: Request) -> dict:
        raw = await request.body()
        if len(raw) > MAX_BODY:
            raise HTTPException(status_code=413, detail="The layout is too large.")
        try:
            data = json.loads(raw)
        except ValueError as error:
            raise HTTPException(status_code=422, detail="The body must be JSON.") from error
        if not isinstance(data, dict):
            raise HTTPException(status_code=422, detail="The body must be a JSON object.")
        return data

    def unknown(name: str) -> HTTPException:
        return HTTPException(status_code=404, detail=f"There is no layout called {name}.")

    @application.get("/api/layouts")
    async def layouts_list(request: Request):
        gate(request)
        return {"active": hub.layout, "layouts": store.list()}

    @application.get("/api/layouts/{name}")
    async def layout_read(request: Request, name: str):
        gate(request)
        try:
            return store.read(name)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except FileNotFoundError as error:
            raise unknown(name) from error

    @application.post("/api/layouts/check")
    async def layout_check(request: Request):
        gate(request)
        data = await body(request)
        try:
            return store.check(data)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except FileNotFoundError as error:
            raise unknown(str(data.get("base"))) from error

    @application.post("/api/layouts/save")
    async def layout_save(request: Request):
        gate(request)
        data = await body(request)
        title = data.get("title")
        try:
            res = store.save(data.get("name"), data, title=title if title else None)
        except ReadOnly as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except FileNotFoundError as error:
            raise unknown(str(data.get("base"))) from error
        if res["errors"]:
            raise HTTPException(status_code=422, detail=" ".join(res["errors"]))
        return dict(res, name=data["name"])

    @application.post("/api/layouts/switch")
    async def layout_switch(request: Request):
        gate(request)
        data = await body(request)
        name = data.get("name")
        try:
            if not store.exists(name):
                raise unknown(str(name))
            folder = store.folder(name)
            venue = load_venue(folder=folder)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except (OSError, KeyError, TypeError) as error:
            log.exception("Loading layout %s failed", name)
            raise HTTPException(status_code=422, detail=f"The layout {name} cannot be read.") from error
        hub.set_venue(venue, name, stream.clock())
        sim = stream.sim
        if sim is not None:
            sim.venue_dir = folder
            sim.stop()        # the crowd starts afresh on the new geometry,
            sim.sync(hub)     # when the mode wants a simulated crowd
        stream.flush()
        return {"active": hub.layout, "title": venue.name}
