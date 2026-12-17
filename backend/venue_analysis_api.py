"""Venue replay analysis routes (backend/venue_analysis.py, backend/venue_report.py).

GET /api/venue/analysis?run=      The analysis of a replayed run (default: the run loaded now), with report links.
GET /reports/venue/{run}.html     The analysis as a report page (?download=1: the offline file, no script).
GET /reports/venue/{run}.json     The numbers behind it (?download=1: as a file).

Computed once per run export, off the event loop (a 2,500-person run takes a few seconds).
"""
from __future__ import annotations

import asyncio
import json
from typing import Callable
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response

from backend import venue as venue_mod
from backend.attendee_api import ORGANIZER_ONLY, is_organizer
from backend.venue_analysis import Site, analysis_for
from backend.venue_report import render


def _links(run_id: str, token: str | None = None) -> dict:
    base = f"/reports/venue/{run_id}"
    t = f"token={quote(token, safe='')}" if token else ""
    q, a = (f"?{t}", f"&{t}") if t else ("", "")
    return {"html": f"{base}.html{q}", "json": f"{base}.json{q}", "download_html": f"{base}.html?download=1{a}",
            "download_json": f"{base}.json?download=1{a}"}


async def _analysis(run_id: str | None) -> dict:
    if not run_id or run_id not in venue_mod.run_ids():
        raise HTTPException(status_code=404, detail="Unknown venue run.")
    try:
        return await asyncio.to_thread(analysis_for, run_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail="Unknown venue run.") from error


def register_venue_analysis(application: FastAPI, current_run: Callable[[], str | None]) -> None:
    def gate(conn, token: str | None, run_id: str | None) -> None:
        """A Live demo recording (real tag ids and movement in Real-time) is the organizer's only."""
        if venue_mod.is_recording(run_id):
            hub = getattr(application.state, "attendee", None)
            if hub is None or not is_organizer(conn, token, hub.organizer_token):
                raise HTTPException(status_code=403, detail=ORGANIZER_ONLY)

    @application.get("/api/venue/analysis")
    async def venue_analysis(request: Request, run: str | None = None, token: str | None = None):
        run_id = run or current_run()
        gate(request, token, run_id)
        an = await _analysis(run_id)
        return {"run": run_id, "analysis": an, "report": _links(run_id, token if venue_mod.is_recording(run_id) else None)}

    @application.get("/reports/venue/{name}")
    async def venue_report(name: str, request: Request, download: int = 0, token: str | None = None):
        stem, dot, fmt = name.rpartition(".")
        if not dot or fmt not in ("html", "json"):
            raise HTTPException(status_code=404, detail="Report not found.")
        gate(request, token, stem)
        an = await _analysis(stem)
        filename = f"locusconnect-venue-{stem}"
        if fmt == "json":
            headers = {"Content-Disposition": f'attachment; filename="{filename}.json"'} if download else {}
            return Response(json.dumps({"run": stem, "analysis": an}, ensure_ascii=False, indent=1),
                            media_type="application/json", headers=headers)
        site = Site(venue_mod.VenueRun.get(stem))
        if download:
            return HTMLResponse(render(an, tools=False, site=site),
                                headers={"Content-Disposition": f'attachment; filename="{filename}.html"'})
        links = _links(stem, token if venue_mod.is_recording(stem) else None)
        return HTMLResponse(render(an, tools=True, links={"html": links["download_html"],
                                                          "json": links["download_json"]}, site=site))
