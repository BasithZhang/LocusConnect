"""Stop & analyse routes (organizer only: loopback or ?token=).

POST /api/demo/stop-analyse   Simulation: end the run like End event, fast-forward back to x1, return the analysis.
GET  /api/demo/analysis       The analysis of an ended event (?mode=, ?event=; default: this mode's latest).

The analysis lives in the event report ("analysis", backend/analysis.py), so the report page and these routes show
the same numbers.
"""
from __future__ import annotations

import asyncio

from fastapi import FastAPI, HTTPException, Request

from backend.attendee import MODES, DemoHub, EventEnded
from backend.attendee_api import ORGANIZER_ONLY, DemoStream, is_organizer
from backend.layout_trial import metrics_of
from backend.report_archive import EVENT_ID_RE


def _metrics(analysis: dict) -> dict | None:
    try:
        return metrics_of(analysis)
    except (KeyError, TypeError):           # an analysis from before the doors section
        return None


def register_analysis(application: FastAPI, hub: DemoHub, stream: DemoStream) -> None:
    def gate(request: Request, token: str | None) -> None:
        if not is_organizer(request, token, hub.organizer_token):
            raise HTTPException(status_code=403, detail=ORGANIZER_ONLY)

    def body(mode: str, eid: str) -> dict:
        report = hub.archive.read(mode, eid, "event")
        if report is None or "analysis" not in report:
            raise HTTPException(status_code=404, detail="No analysis for that event.")
        return {"mode": mode, "event_id": eid, "meta": report.get("meta"), "analysis": report["analysis"],
                "report": f"/reports/event/{mode}/{eid}.html", "booth_names": {b.id: b.name for b in hub.venue.booths},
                "room": {"width": hub.venue.width, "depth": hub.venue.depth},
                "metrics": _metrics(report["analysis"])}   # what a suggested layout is compared on

    @application.post("/api/demo/stop-analyse")
    async def stop_analyse(request: Request, token: str | None = None):
        gate(request, token)
        try:
            eid, write = hub.stop_and_analyse(stream.clock(), defer=True)
        except EventEnded as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        finally:
            stream.flush()          # the speed command reaches the simulator now
        if write is not None:
            await asyncio.to_thread(write)   # the analysis takes seconds on a long run: the map keeps streaming
        return body(hub.mode, eid) | {"event": hub.event_info(), "speed": hub.speed_status()}

    @application.get("/api/demo/analysis")
    async def analysis(request: Request, mode: str | None = None, event: str | None = None, token: str | None = None):
        gate(request, token)
        mode = mode or hub.mode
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
        if not EVENT_ID_RE.match(event):
            raise HTTPException(status_code=404, detail="No analysis for that event.")
        return body(mode, event)
