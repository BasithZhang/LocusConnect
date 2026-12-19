"""Routes of the role apps: the attendee and exhibitor streams, the exhibitor page and API (gated by the booth's
code), report pages and downloads, links and the events list. `register_roles` is called at the end of
`attendee_api.register`, so every route here comes before the static-files mount.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from typing import Any
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, HTMLResponse, Response

from backend.attendee_api import (CLOSE_KEY, LOOPBACK, ORGANIZER_ONLY, QUEUE_LEN, SEND_TIMEOUT_S,  # noqa: F401
                                  DemoStream, _run_both, _until_disconnect, is_loopback, is_organizer, token_ok)
from backend.attendee import MODES, DemoHub
from backend.demo_venue import ROOT, load_venue, venue_from_snapshot
from backend.report_archive import BOOTH_ID_RE, person_key
from backend.report_html import render
from backend.roles import check_code, exhibitor_frame

TAG_MAX = 32
EXHIBITOR_HTML = ROOT / "dist" / "exhibitor.html"
NOT_VALID = "This exhibitor link is not valid. Ask the organizer for your booth's QR code."
REFUSED_PAGE = ("<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" "
                "content=\"width=device-width, initial-scale=1\"><title>LocusConnect · Exhibitor</title>"
                "<link rel=\"stylesheet\" href=\"/styles.css\"></head><body><main style=\"max-width:560px;"
                "margin:40px auto;padding:0 20px\"><h1>Exhibitor link</h1><p id=\"ex-not-valid\">" + NOT_VALID
                + "</p><p><a href=\"/\" title=\"Go to the LocusConnect start page.\">Go to the start page</a>"
                "</p></main></body></html>")


def _cli_arg(argv: list[str], name: str) -> str | None:
    for i, a in enumerate(argv):
        if a == name and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith(name + "="):
            return a.split("=", 1)[1]
    return None


def organizer_banner(token: str, argv: list[str] | None = None, env: dict | None = None,
                     staff_token: str | None = None) -> str:
    """The console lines that give the organizer link (with its token) for this server start."""
    argv = sys.argv if argv is None else argv
    env = os.environ if env is None else env
    host = _cli_arg(argv, "--host") or env.get("LOCUSCONNECT_HOST") or "127.0.0.1"
    port = _cli_arg(argv, "--port") or env.get("LOCUSCONNECT_PORT") or "8000"
    lines = [f"Organizer (this computer, no token needed): http://127.0.0.1:{port}/#demo"]
    remote = "<this computer's Wi-Fi IP>" if host in ("0.0.0.0", "::") else host
    lines.append(f"Organizer from another device: http://{remote}:{port}/?token={token}#demo")
    if staff_token:
        lines.append(f"Security staff (their own link, crowded zones only): http://{remote}:{port}/security.html?token={staff_token}")
    if host in ("127.0.0.1", "localhost", "::1"):
        lines.append("  (the server listens on this computer only; set LOCUSCONNECT_HOST=0.0.0.0 for other devices)")
    return "\n".join(lines)


def _split(name: str) -> tuple[str, str]:
    stem, dot, fmt = name.rpartition(".")
    if not dot or fmt not in ("html", "json"):
        raise HTTPException(status_code=404, detail="Report not found.")
    return stem, fmt


def event_venue(report: dict, current, store=None) -> tuple[object, str | None]:
    """The venue an event report draws, and a note when it is not known. The geometry saved with the event; else the
    layout name recorded in it (the layout as it is now on disk); else the layout in use now, with a note."""
    snap = report.get("venue_map")
    if isinstance(snap, dict):
        try:
            return venue_from_snapshot(snap), None
        except ValueError:
            pass
    name = (report.get("meta") or {}).get("layout")
    if isinstance(name, str) and store is not None:
        try:
            if store.exists(name):
                return load_venue(name, folder=store.folder(name)), None
        except (ValueError, OSError, KeyError):
            pass
    return current, "layout not recorded for this event"


def _report_response(report: dict | None, kind: str, fmt: str, download: bool, filename: str, base: str,
                     extra: str, venue, note: str | None = None) -> Response:
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found.")
    sep = "&" if extra else ""
    if fmt == "json":
        body = json.dumps(report, ensure_ascii=False, indent=1)
        headers = {"Content-Disposition": f'attachment; filename="{filename}.json"'} if download else {}
        return Response(body, media_type="application/json", headers=headers)
    if download:
        return HTMLResponse(render(report, kind, tools=False, venue=venue, note=note),
                            headers={"Content-Disposition": f'attachment; filename="{filename}.html"'})
    links = {"html": f"{base}.html?{extra}{sep}download=1", "json": f"{base}.json?{extra}{sep}download=1"}
    return HTMLResponse(render(report, kind, tools=True, links=links, venue=venue, note=note))


async def _pump_role(websocket: WebSocket, queue: asyncio.Queue) -> None:
    while True:
        item = await queue.get()
        if isinstance(item, dict) and CLOSE_KEY in item:
            await websocket.close(code=item[CLOSE_KEY])
            return
        await asyncio.wait_for(websocket.send_json(item), timeout=SEND_TIMEOUT_S)


def register_roles(application: FastAPI, hub: DemoHub, stream: DemoStream) -> None:
    def names() -> dict[str, str]:   # read each time: Edit layout can switch the venue
        return {b.id: b.name for b in hub.venue.booths}

    def gate(booth, code) -> None:
        if not check_code(hub.codes, booth, code):
            raise HTTPException(status_code=403, detail="Wrong exhibitor code.")

    def organizer_gate(request: Request, token: str | None) -> None:
        if not is_organizer(request, token, hub.organizer_token):
            raise HTTPException(status_code=403, detail=ORGANIZER_ONLY)

    def event_entry(mode: str, ev: dict, current: bool) -> dict:
        eid = ev["id"]
        on_disk = set(hub.archive.names(mode, eid)) if eid else set()
        st = hub._states[mode]
        people = []
        if eid:
            tags = sorted(st.summarised) if current and eid == st.event_id else []
            people = [{"tag": t, "url": f"/reports/me/{mode}/{eid}/{quote(t, safe='')}.html"
                                       f"?key={hub.summary_key(mode, eid, t)}"} for t in tags]
        return {"id": eid, "started": ev.get("started"), "ended": ev.get("ended"), "ended_by": ev.get("ended_by"),
                "people": ev.get("people"),
                "report": f"/reports/event/{mode}/{eid}.html" if "event" in on_disk else None,
                "booths": [{"booth_id": b, "name": n,
                            "url": f"/reports/booth/{mode}/{eid}/{b}.html?code={hub.codes[b]}"}
                           for b, n in names().items() if f"booth-{b}" in on_disk],
                "people_reports": people}

    @application.get("/exhibitor")
    async def exhibitor_page(booth: str | None = None, code: str | None = None):
        if not check_code(hub.codes, booth, code):
            return HTMLResponse(REFUSED_PAGE, status_code=403)
        return FileResponse(EXHIBITOR_HTML, media_type="text/html")

    @application.get("/api/exhibitor/live")
    async def exhibitor_live(booth: str | None = None, code: str | None = None):
        gate(booth, code)
        snap = dict(stream.last if stream.last is not None else hub.snapshot(stream.clock()))
        snap["event"] = ev = hub.event_info()
        report = None
        if ev.get("ended") is not None and ev.get("id"):
            report = f"/reports/booth/{snap['mode']}/{ev['id']}/{booth}.html?code={code}"
        return exhibitor_frame(snap, booth, hub.booth_items(booth), report)

    @application.get("/api/exhibitor/reports")
    async def exhibitor_reports(booth: str | None = None, code: str | None = None):
        gate(booth, code)
        out = []
        for mode in MODES:
            for e in hub.archive.events(mode):
                if f"booth-{booth}" in hub.archive.names(mode, e["id"]):
                    out.append({"event_id": e["id"], "mode": mode, "started": e["started"], "ended": e["ended"],
                                "url": f"/reports/booth/{mode}/{e['id']}/{booth}.html?code={code}"})
        out.sort(key=lambda e: e["started"] or 0, reverse=True)
        return out

    @application.get("/api/demo/links")
    async def demo_links(request: Request, token: str | None = None):
        organizer_gate(request, token)
        return {"attendee": "/phone.html", "staff": f"/security.html?token={hub.staff_token}",
                "exhibitors": [{"booth_id": b, "name": n, "code": hub.codes[b],
                                "path": f"/exhibitor?booth={b}&code={hub.codes[b]}"} for b, n in names().items()]}

    @application.get("/api/demo/events")
    async def demo_events(request: Request, mode: str | None = None, token: str | None = None):
        organizer_gate(request, token)
        mode = mode or hub.mode
        if mode not in MODES:
            raise HTTPException(status_code=422, detail="mode must be simulation or realtime")
        st = hub._states[mode]
        current = None
        if st.event is not None:
            ev = st.event
            current = event_entry(mode, {"id": st.event_id, "started": ev.started, "ended": ev.ended,
                                         "ended_by": ev.ended_by, "people": ev.so_far()}, True)
        past = [event_entry(mode, e, False) for e in hub.archive.events(mode) if e["id"] != st.event_id]
        return {"mode": mode, "current": current, "past": past}

    @application.get("/api/attendee/people")
    async def attendee_people():
        # Attendees never see each other, in any mode: no list of tags is handed to a phone. A phone gets its own tag
        # from the "Open as this visitor" link (organizer pages) or from the id printed on the tag itself.
        return {"mode": hub.mode, "listed": False, "present": [], "left": []}

    @application.get("/reports/event/{mode}/{name}")
    async def report_event(request: Request, mode: str, name: str, download: int = 0, token: str | None = None):
        organizer_gate(request, token)
        eid, fmt = _split(name)
        keep = f"token={quote(token, safe='')}" if token_ok(token, hub.organizer_token) else ""   # download links
        report = hub.archive.read(mode, eid, "event")
        venue, note = (hub.venue, None) if report is None else event_venue(report, hub.venue,
                                                                           getattr(application.state, "layouts", None))
        return _report_response(report, "event", fmt, bool(download),
                                f"locusconnect-event-{eid}", f"/reports/event/{mode}/{eid}", keep, venue, note)

    @application.get("/reports/booth/{mode}/{event_id}/{name}")
    async def report_booth(mode: str, event_id: str, name: str, code: str | None = None, download: int = 0):
        booth, fmt = _split(name)
        if not BOOTH_ID_RE.match(booth) or booth not in names():
            raise HTTPException(status_code=404, detail="Report not found.")
        gate(booth, code)
        return _report_response(hub.archive.read(mode, event_id, f"booth-{booth}"), "booth", fmt, bool(download),
                                f"locusconnect-booth-{event_id}-{booth}", f"/reports/booth/{mode}/{event_id}/{booth}",
                                f"code={code}", hub.venue)

    @application.get("/reports/me/{mode}/{event_id}/{rest:path}")
    async def report_me(request: Request, mode: str, event_id: str, rest: str, download: int = 0,
                        key: str | None = None, token: str | None = None):
        tag, fmt = _split(rest)
        if not 1 <= len(tag) <= TAG_MAX:
            raise HTTPException(status_code=404, detail="Report not found.")
        # The key reaches only this person, on their own /ws/attendee?tag= stream; the organizer may open it too.
        key_valid = hub.summary_key_ok(mode, event_id, tag, key)
        if not key_valid and not is_organizer(request, token, hub.organizer_token):
            raise HTTPException(status_code=403, detail="This summary link is not valid.")
        keep = f"key={key}" if key_valid else (f"token={quote(token, safe='')}" if token_ok(token, hub.organizer_token)
                                               else "")
        return _report_response(hub.archive.read(mode, event_id, person_key(tag)), "person", fmt, bool(download),
                                f"locusconnect-me-{event_id}", f"/reports/me/{mode}/{event_id}/{quote(tag, safe='')}",
                                keep, hub.venue)

    @application.websocket("/ws/attendee")
    async def attendee_ws(websocket: WebSocket):
        tag: Any = websocket.query_params.get("tag")
        if tag is not None and not (1 <= len(tag) <= TAG_MAX):
            await websocket.close(code=4422)
            return
        await websocket.accept()
        q: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_LEN)
        stream.attendees[q] = tag
        try:
            await _run_both(_until_disconnect(websocket), _pump_role(websocket, q))
        finally:
            stream.attendees.pop(q, None)

    @application.websocket("/ws/exhibitor")
    async def exhibitor_ws(websocket: WebSocket):
        booth = websocket.query_params.get("booth")
        code = websocket.query_params.get("code")
        if not check_code(hub.codes, booth, code):
            await websocket.close(code=4403)
            return
        await websocket.accept()
        q: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_LEN)
        stream.exhibitors[q] = booth
        stream.exhibitor_codes[q] = code
        try:
            await _run_both(_until_disconnect(websocket), _pump_role(websocket, q))
        finally:
            stream.exhibitors.pop(q, None)
            stream.exhibitor_codes.pop(q, None)
