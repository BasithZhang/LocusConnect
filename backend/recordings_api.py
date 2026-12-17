"""Routes of the Live demo recordings (backend/recordings.py). All organizer only (the organizer token or this
computer): a Real-time recording holds real tag ids and movement, so it stays local.

POST   /api/recordings/start            start recording the current mode
GET    /api/recordings/status           recording state (also in every /ws/demo frame as "recording")
POST   /api/recordings/stop {name}      stop and save as recordings/<name>/ (a-z, 0-9, _ and -)
POST   /api/recordings/discard          stop and throw it away
GET    /api/recordings                  saved recordings
DELETE /api/recordings/{name}           delete one
GET    /api/recordings/{name}/download  one recording as a .zip
"""
from __future__ import annotations

import os
import tempfile
import zipfile
from typing import Awaitable, Callable

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict
from starlette.background import BackgroundTask

from backend import venue as venue_mod
from backend.attendee import DemoHub
from backend.attendee_api import ORGANIZER_ONLY, DemoStream, is_organizer
from backend.recordings import Recorder, RecordingError, delete_recording, list_recordings, recording_dir


class StopRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str


def register_recordings(application: FastAPI, hub: DemoHub, stream: DemoStream,
                        on_delete: Callable[[str], Awaitable[None]] | None = None) -> Recorder:
    recorder = Recorder(hub)
    stream.recorder = recorder
    application.state.recorder = recorder

    def gate(request: Request, token: str | None) -> None:
        if not is_organizer(request, token, hub.organizer_token):
            raise HTTPException(status_code=403, detail=ORGANIZER_ONLY)

    def name_dir(name: str):
        try:
            return recording_dir(name)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @application.post("/api/recordings/start")
    async def rec_start(request: Request, token: str | None = None):
        gate(request, token)
        try:
            return recorder.start(stream.clock())
        except RecordingError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

    @application.get("/api/recordings/status")
    async def rec_status(request: Request, token: str | None = None):
        gate(request, token)
        return recorder.status()

    @application.post("/api/recordings/stop")
    async def rec_stop(body: StopRequest, request: Request, token: str | None = None):
        gate(request, token)
        try:
            return recorder.stop(body.name)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except RecordingError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

    @application.post("/api/recordings/discard")
    async def rec_discard(request: Request, token: str | None = None):
        gate(request, token)
        try:
            recorder.discard()
        except RecordingError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        return recorder.status()

    @application.get("/api/recordings")
    async def rec_list(request: Request, token: str | None = None):
        gate(request, token)
        return list_recordings()

    @application.delete("/api/recordings/{name}")
    async def rec_delete(name: str, request: Request, token: str | None = None):
        gate(request, token)
        name_dir(name)
        if on_delete is not None:
            await on_delete(venue_mod.REC_PREFIX + name)
        try:
            delete_recording(name)
        except FileNotFoundError as error:
            raise HTTPException(status_code=404, detail="No such recording.") from error
        return {"deleted": name}

    @application.get("/api/recordings/{name}/download")
    async def rec_download(name: str, request: Request, token: str | None = None):
        gate(request, token)
        d = name_dir(name)
        if not (d / "meta.json").exists():
            raise HTTPException(status_code=404, detail="No such recording.")
        fd, path = tempfile.mkstemp(suffix=".zip")
        os.close(fd)
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(d.iterdir()):
                if p.is_file():
                    z.write(p, f"{name}/{p.name}")
        return FileResponse(path, media_type="application/zip", filename=f"locusconnect-recording-{name}.zip",
                            background=BackgroundTask(os.unlink, path))

    return recorder
