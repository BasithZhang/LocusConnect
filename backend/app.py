"""Run with: python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000."""

import asyncio
import csv
import io
import json
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .evaluation import EvaluationConflict, EvaluationRunner, uuid_string
from .leaps_stream import LeapsStreamHub, LeapsTagExtractor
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


class ViewerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    viewer_id: str

    @model_validator(mode="after")
    def valid_identity(self):
        if not uuid_string(self.viewer_id):
            raise ValueError("A canonical UUID viewer identity is required.")
        return self


class CancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    run_id: str

    @model_validator(mode="after")
    def valid_identity(self):
        if not uuid_string(self.run_id):
            raise ValueError("A canonical UUID run identity is required.")
        return self


class RenderAck(ViewerRequest):
    run_id: str
    case_id: str
    instance_id: str
    session_id: str
    frame_id: int = Field(ge=0)
    revision: int = Field(ge=0)
    render_token: str
    active_zones: list[Literal["A", "B", "C"]] = Field(max_length=3)
    event_ids: list[str] = Field(max_length=3)


class LeapsBrokerConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(ge=1, le=65535)
    username: str = ""
    password: str = ""
    network_id: str = "+"


def create_app(evaluation_dir=None):
    session = Session()
    lock = asyncio.Lock()
    evaluation = EvaluationRunner(session, lock, evaluation_dir)
    leaps_hub = LeapsStreamHub()
    leaps_extractor = LeapsTagExtractor(on_event=leaps_hub.publish_from_thread)

    async def producer():
        while True:
            await asyncio.sleep(FRAME_INTERVAL)
            async with lock:
                if not evaluation.active:
                    session.tick()

    @asynccontextmanager
    async def lifespan(application):
        leaps_hub.bind_loop(asyncio.get_running_loop())
        leaps_extractor.start()
        task = asyncio.create_task(producer(), name="locusconnect-source")
        try:
            yield
        finally:
            leaps_extractor.stop()
            await evaluation.shutdown()
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    application = FastAPI(title="LocusConnect local simulation", lifespan=lifespan)
    application.state.session = session
    application.state.evaluation = evaluation
    application.state.leaps_extractor = leaps_extractor
    application.state.leaps_hub = leaps_hub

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
            return evaluation.snapshot()

    @application.post("/api/control")
    async def control(command: Control):
        async with lock:
            if evaluation.active:
                raise HTTPException(status_code=409, detail="Demo controls are locked during evaluation.")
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

    @application.get("/api/evaluation/status")
    async def evaluation_status():
        async with lock:
            return evaluation.status()

    @application.get("/api/evaluation/latest")
    async def evaluation_latest():
        async with lock:
            return evaluation.latest

    @application.post("/api/evaluation/start")
    async def evaluation_start(command: ViewerRequest):
        async with lock:
            try:
                return evaluation.start(command.viewer_id)
            except EvaluationConflict as error:
                raise HTTPException(status_code=409, detail=str(error)) from error

    @application.post("/api/evaluation/cancel")
    async def evaluation_cancel(command: CancelRequest):
        async with lock:
            try:
                return evaluation.cancel(command.run_id)
            except EvaluationConflict as error:
                raise HTTPException(status_code=409, detail=str(error)) from error

    @application.post("/api/evaluation/ack")
    async def evaluation_ack(command: RenderAck):
        async with lock:
            try:
                return evaluation.acknowledge(command.model_dump())
            except EvaluationConflict as error:
                raise HTTPException(status_code=409, detail=str(error)) from error

    @application.get("/api/evaluation/runs/{run_id}")
    async def evaluation_run(run_id: str):
        result = evaluation.get_run(run_id)
        if result is None:
            raise HTTPException(status_code=404, detail="Completed or aborted evaluation run not found.")
        return result

    @application.get("/api/evaluation/runs/{run_id}/artifacts/{name}")
    async def evaluation_artifact(run_id: str, name: str):
        path = evaluation.artifact(run_id, name)
        if path is None:
            raise HTTPException(status_code=404, detail="Evaluation artifact not found.")
        return FileResponse(path, filename=name, media_type="application/x-ndjson" if name.endswith(".jsonl") else "application/json")

    @application.get("/api/catalog")
    async def catalog():
        with (ROOT / "evaluation" / "PLANNED_TEST_CATALOG.csv").open(newline="", encoding="utf-8") as file:
            return list(csv.DictReader(file))

    @application.get("/api/leaps/state")
    async def leaps_state(limit: int = 250):
        clamped = max(0, min(500, limit))
        return leaps_extractor.get_state(history_limit=clamped)

    @application.get("/api/leaps/latest")
    async def leaps_latest():
        return leaps_extractor.get_latest()

    @application.post("/api/leaps/clear")
    async def leaps_clear():
        leaps_extractor.clear_history()
        return {"ok": True}

    @application.post("/api/leaps/config")
    async def leaps_config(config: LeapsBrokerConfig):
        return leaps_extractor.reconfigure(
            host=config.host,
            port=config.port,
            username=config.username,
            password=config.password,
            network_id=config.network_id,
        )

    @application.get("/api/leaps/export.csv")
    async def leaps_export_csv():
        history = leaps_extractor.get_history()
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "seq", "received_at", "network_id", "tag_id", "label",
            "x", "y", "z", "quality", "hz", "device_timestamp_us", "topic",
        ])
        for row in history:
            writer.writerow([
                row.get("seq"), row.get("received_at"), row.get("network_id"),
                row.get("tag_id"), row.get("label"), row.get("x"), row.get("y"),
                row.get("z"), row.get("quality"), row.get("hz"),
                row.get("device_timestamp_us"), row.get("topic"),
            ])
        return Response(
            content=buf.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="leaps_tag_stream.csv"'},
        )

    @application.get("/api/leaps/stream")
    async def leaps_stream(request: Request, limit: int = 100):
        clamped = max(0, min(250, limit))

        async def event_generator():
            queue = leaps_hub.subscribe()
            try:
                snapshot = json.dumps(
                    {"type": "snapshot", **leaps_extractor.get_state(history_limit=clamped)},
                    separators=(",", ":"),
                )
                yield f"data: {snapshot}\n\n".encode("utf-8")
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        frame = await asyncio.wait_for(queue.get(), timeout=15.0)
                        yield frame
                    except asyncio.TimeoutError:
                        yield b": keepalive\n\n"
            except asyncio.CancelledError:
                pass
            finally:
                leaps_hub.unsubscribe(queue)

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @application.websocket("/ws")
    async def stream(websocket: WebSocket):
        await websocket.accept()
        viewer_id = None
        send_lock = asyncio.Lock()

        async def send_snapshot():
            async with lock:
                snapshot = evaluation.snapshot(viewer_id, websocket)
            async with send_lock:
                await asyncio.wait_for(websocket.send_json(snapshot), timeout=2)
            token = snapshot.get("evaluation", {}).get("render_token")
            if token:
                async with lock:
                    evaluation.published(token)

        async def publish():
            await send_snapshot()
            while True:
                await asyncio.sleep(FRAME_INTERVAL)
                await send_snapshot()

        async def receive_until_disconnect():
            nonlocal viewer_id
            while True:
                message = await websocket.receive()
                if message["type"] == "websocket.disconnect":
                    return
                try:
                    payload = json.loads(message.get("text", ""))
                except (ValueError, TypeError):
                    continue
                if isinstance(payload, dict) and payload.get("type") == "evaluation_viewer":
                    try:
                        async with lock:
                            evaluation.register_viewer(payload.get("viewer_id"), websocket)
                            viewer_id = payload["viewer_id"]
                        async with send_lock:
                            await websocket.send_json({"type": "evaluation_viewer_ready", "viewer_id": viewer_id})
                    except EvaluationConflict:
                        # Invalid identities never gain measurement authority.
                        continue
                # Other inbound messages remain ignored; demo controls use HTTP.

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
            async with lock:
                evaluation.unregister_viewer(websocket)
            for task in (publisher, receiver):
                task.cancel()
            for task in (publisher, receiver):
                with suppress(asyncio.CancelledError, WebSocketDisconnect, RuntimeError, asyncio.TimeoutError):
                    await task

    application.mount("/", StaticFiles(directory=ROOT / "dist", html=True), name="dashboard")
    return application


app = create_app()
