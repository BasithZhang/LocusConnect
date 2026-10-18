"""Run with: python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000."""

import asyncio
import csv
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, model_validator

from .simulator import FRAME_INTERVAL, Session, validate_threshold


ROOT = Path(__file__).resolve().parent.parent


class Control(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    action: Literal["start", "pause", "reset", "scenario", "configure"]
    scenario: Literal["dispersed", "convergence", "narrow"] | None = None
    threshold: float | int | None = None

    @model_validator(mode="after")
    def valid_payload(self):
        if self.action == "scenario":
            if self.scenario is None or self.threshold is not None:
                raise ValueError("Scenario action requires only a scenario value.")
        elif self.action == "configure":
            if self.scenario is not None or self.threshold is None:
                raise ValueError("Configure action requires only a threshold value.")
            validate_threshold(self.threshold)
        elif self.scenario is not None or self.threshold is not None:
            raise ValueError("This action does not accept scenario or threshold values.")
        return self


def create_app():
    session = Session()
    lock = asyncio.Lock()

    async def producer():
        while True:
            await asyncio.sleep(FRAME_INTERVAL)
            async with lock:
                session.tick()

    @asynccontextmanager
    async def lifespan(application):
        task = asyncio.create_task(producer(), name="locusconnect-source")
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    application = FastAPI(title="LocusConnect local simulation", lifespan=lifespan)
    application.state.session = session

    @application.exception_handler(RequestValidationError)
    async def invalid_control(request: Request, error: RequestValidationError):
        # Do not echo inputs: even malformed nonfinite JSON must yield a safe 422.
        detail = [{"loc": item["loc"], "msg": item["msg"], "type": item["type"]}
                  for item in error.errors()]
        return JSONResponse(status_code=422, content={"detail": detail})

    @application.get("/api/health")
    async def health():
        return {"status": "ok", "mode": "simulation"}

    @application.get("/api/state")
    async def state():
        async with lock:
            return session.snapshot()

    @application.post("/api/control")
    async def control(command: Control):
        async with lock:
            if command.action == "start":
                session.start()
            elif command.action == "pause":
                session.pause()
            elif command.action == "reset":
                session.reset()
            elif command.action == "scenario":
                session.set_scenario(command.scenario)
            else:
                session.configure(command.threshold)
            return session.snapshot()

    @application.get("/api/catalog")
    async def catalog():
        with (ROOT / "evaluation" / "PLANNED_TEST_CATALOG.csv").open(newline="", encoding="utf-8") as file:
            return list(csv.DictReader(file))

    @application.websocket("/ws")
    async def stream(websocket: WebSocket):
        await websocket.accept()

        async def send_snapshot():
            async with lock:
                snapshot = session.snapshot()
            await asyncio.wait_for(websocket.send_json(snapshot), timeout=2)

        async def publish():
            await send_snapshot()
            while True:
                await asyncio.sleep(FRAME_INTERVAL)
                await send_snapshot()

        async def receive_until_disconnect():
            while True:
                message = await websocket.receive()
                if message["type"] == "websocket.disconnect":
                    return
                # WebSocket is output-only. Controls use the validated HTTP API.

        publisher = asyncio.create_task(publish(), name="locusconnect-heartbeat")
        receiver = asyncio.create_task(receive_until_disconnect(), name="locusconnect-disconnect")
        try:
            done, _ = await asyncio.wait({publisher, receiver}, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except (WebSocketDisconnect, RuntimeError):
            pass
        except asyncio.TimeoutError:
            with suppress(asyncio.TimeoutError, RuntimeError):
                await asyncio.wait_for(websocket.close(code=1011), timeout=0.5)
        finally:
            for task in (publisher, receiver):
                task.cancel()
            for task in (publisher, receiver):
                with suppress(asyncio.CancelledError, WebSocketDisconnect, RuntimeError, asyncio.TimeoutError):
                    await task

    application.mount("/", StaticFiles(directory=ROOT / "dist", html=True), name="dashboard")
    return application


app = create_app()
