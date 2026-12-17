"""Routes of the role apps: the attendee and exhibitor streams, the exhibitor page and API (gated by the booth's
code), report pages and downloads, links and the events list. `register_roles` is called at the end of
`attendee_api.register`, so every route here comes before the static-files mount.
"""
from __future__ import annotations

import asyncio
from typing import Any

from fastapi import FastAPI, WebSocket

from backend.attendee_api import CLOSE_KEY, QUEUE_LEN, SEND_TIMEOUT_S, DemoStream, _run_both, _until_disconnect
from backend.attendee import DemoHub
from backend.roles import check_code

TAG_MAX = 32


async def _pump_role(websocket: WebSocket, queue: asyncio.Queue) -> None:
    while True:
        item = await queue.get()
        if isinstance(item, dict) and CLOSE_KEY in item:
            await websocket.close(code=item[CLOSE_KEY])
            return
        await asyncio.wait_for(websocket.send_json(item), timeout=SEND_TIMEOUT_S)


def register_roles(application: FastAPI, hub: DemoHub, stream: DemoStream) -> None:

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
