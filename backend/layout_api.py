"""Routes of the layout planner ("Edit layout" on the Live demo). Organizer only: the organizer token or a loopback
client, like every other organizer route.

GET  /api/layouts                -> {"active": name, "layouts": [{name, title, readonly, booths}]}
GET  /api/layouts/{name}         -> the layout as the planner edits it (backend.layout_planner.LayoutStore.read)
POST /api/layouts/check          {base, door, stage, booths}        -> {ok, errors, warnings, narrow, unreachable}
POST /api/layouts/save           {name, title?, base, door, stage, booths} -> the check; 422 with errors, 409 read-only
POST /api/layouts/switch         {name} -> the live crowd restarts on that layout

Suggested layouts (backend/layout_suggest_run.py), after Stop & analyse:
POST /api/layouts/suggestions         {event?, mode?} -> start working them out for that analysed run (409 if busy)
GET  /api/layouts/suggestions/status  -> {state, progress, current, eta_s, baseline, suggestions: [...], applied}
POST /api/layouts/suggestions/cancel  -> stop the trials
POST /api/layouts/suggestions/use     {n} -> saved as suggested-<date>-<k> and the live crowd switched to it
"""
from __future__ import annotations

import json
import logging

from fastapi import FastAPI, HTTPException, Request

from backend.attendee import MODES, DemoHub
from backend.attendee_api import ORGANIZER_ONLY, DemoStream, is_organizer
from backend.crowd_rules import level_counts
from backend.demo_venue import load_venue
from backend.layout_planner import MAX_NAME, LayoutStore, ReadOnly
from backend.layout_suggest_run import SuggestRunner
from backend.layout_trial import metrics_of
from backend.report_archive import EVENT_ID_RE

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
        return switch(data.get("name"))

    def switch(name) -> dict:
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
        hub.set_venue(venue, name, stream.clock(), background=True)   # reports are written off the event loop
        sim = stream.sim
        if sim is not None:
            sim.venue_dir = folder
            sim.stop()        # the crowd starts afresh on the new geometry,
            sim.sync(hub)     # when the mode wants a simulated crowd
        stream.flush()
        return {"active": hub.layout, "title": venue.name}

    # ------------------------------------------------------------ suggested layouts
    runner = SuggestRunner(store)
    application.state.suggest = runner

    def analysed(mode: str, event: str | None) -> tuple[str, dict]:
        if mode not in MODES:
            raise HTTPException(status_code=422, detail="mode must be simulation or realtime")
        if event is None:
            st = hub._states[mode]
            if st.event is not None and st.event.ended is not None and st.event_id:
                event = st.event_id
            else:
                done = [e for e in hub.archive.events(mode) if e.get("ended") is not None]
                if not done:
                    raise HTTPException(status_code=404, detail="Nothing analysed yet. Press Stop & analyse.")
                event = max(done, key=lambda e: e.get("ended") or 0)["id"]
        if not isinstance(event, str) or not EVENT_ID_RE.match(event):
            raise HTTPException(status_code=404, detail="No analysis for that event.")
        report = hub.archive.read(mode, event, "event")
        if report is None or "analysis" not in report:
            raise HTTPException(status_code=404, detail="No analysis for that event.")
        return event, report

    @application.post("/api/layouts/suggestions")
    async def suggestions_start(request: Request):
        gate(request)
        data = await body(request)
        mode = data.get("mode") or hub.mode
        event, report = analysed(mode, data.get("event"))
        ran_on = (report.get("meta") or {}).get("venue")
        if ran_on is not None and ran_on != hub.venue.name:
            raise HTTPException(status_code=409, detail=f"That run was on another layout ({ran_on}); the live demo now "
                                                        f"runs {hub.venue.name}. Run it and Stop & analyse first.")
        people = level_counts(hub.max_people)[hub.level] if hub.level else hub.people
        try:
            return runner.start(venue=hub.venue, layout=hub.layout, analysis=report["analysis"], people=people,
                                event_id=event, mode=mode, level=hub.level, max_people=hub.max_people)
        except RuntimeError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

    @application.get("/api/layouts/suggestions/status")
    async def suggestions_status(request: Request):
        gate(request)
        return runner.status()

    @application.post("/api/layouts/suggestions/cancel")
    async def suggestions_cancel(request: Request):
        gate(request)
        return runner.cancel()

    @application.post("/api/layouts/suggestions/use")
    async def suggestions_use(request: Request):
        gate(request)
        data = await body(request)
        n = data.get("n")
        if type(n) is not int:
            raise HTTPException(status_code=422, detail="n must be the suggestion's number.")
        try:
            s = runner.suggestion(n)
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        st = runner.status()
        name = runner.name_for()
        title = f"Suggested {name[len('suggested-'):]}: {s['title']}"[:MAX_NAME].rstrip()
        try:
            res = store.save(name, s["layout"], title=title)
        except (ValueError, FileNotFoundError) as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        if res["errors"]:
            raise HTTPException(status_code=422, detail=" ".join(res["errors"]))
        previous = None
        try:
            _, report = analysed(st.get("mode") or hub.mode, st.get("event_id"))
            previous = dict(metrics_of(report["analysis"]), duration_s=report["analysis"].get("duration_s"))
        except HTTPException:
            pass
        out = switch(name)
        runner.applied = {"name": name, "title": title, "n": n, "from_event": st.get("event_id"),
                          "from_layout": st.get("layout"), "mode": st.get("mode"), "previous": previous,
                          "expected": {"before": s["before"], "after": s["after"]}}
        return dict(out, name=name, title=title)
