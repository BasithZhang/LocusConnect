"""Run with: python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000."""

import asyncio
import csv
import json
import logging
import os
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .attendee import DemoHub, attendee_root
from .attendee_api import FRAME_S as DEMO_FRAME_S, register as register_attendee
from .role_api import organizer_banner
from . import data_status as data_status_module
from .demo_venue import load_venue
from .layout_api import register_layouts
from .uwb_api import register_uwb
from .layout_planner import DEFAULT_LAYOUT, LayoutStore
from .evaluation import EvaluationConflict, EvaluationRunner, uuid_string
from .sim_process import SimProcess, default_url as default_sim_url
from .simulator import FRAME_INTERVAL, Session, validate_threshold
from .venue_analysis_api import register_venue_analysis
from .venue import (SPEEDS, TICK_S, VenueRun, VenueSession, forget_run, is_recording, run_dir, run_ids, size_job,
                    start_size_job)
from .recordings_api import register_recordings
from .attendee_api import ORGANIZER_ONLY, is_organizer
from . import venue_analysis as venue_analysis_module


logger = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parent.parent
DENSITY_METHODS_5_JSON = ROOT / "evaluation" / "density_methods_5.json"   # the same at the Live demo's 5 people/m2
DENSITY_METHODS_JSON = ROOT / "evaluation" / "density_methods.json"   # scripts/density_compare.py; read per request
STUDIO_PORT = 8765


def fine_timer(on: bool) -> None:
    """Windows: ask for a 1 ms system timer while the server runs. With the default 15.6 ms tick an asyncio sleep of
    50 ms lasts 62.5 ms, so the 20 Hz Live demo stream only reached about 16 frames a second."""
    import sys
    if sys.platform != "win32":
        return
    try:
        import ctypes
        winmm = ctypes.WinDLL("winmm")
        (winmm.timeBeginPeriod if on else winmm.timeEndPeriod)(1)
    except (OSError, AttributeError):
        pass


def server_log() -> None:
    """LOCUSCONNECT_LOG=<file> (start_windows.bat sets logs/server.log): the server's log, uvicorn's included, also
    goes to that file (rotated at 5 MB, 3 kept), and a hard crash writes its Python stack there, so a dashboard that
    stopped answering or vanished can be explained afterwards."""
    import faulthandler
    import os
    from logging.handlers import RotatingFileHandler
    path = os.environ.get("LOCUSCONNECT_LOG")
    if not path:
        return
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(path, maxBytes=5_000_000, backupCount=3, encoding="utf-8")
    except OSError:
        return
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    for name in ("", "uvicorn", "uvicorn.error", "uvicorn.access"):
        lg = logging.getLogger(name)
        if name and lg.propagate:
            continue                    # it reaches the root logger's handler already: once per line
        if not any(getattr(h, "baseFilename", None) == handler.baseFilename for h in lg.handlers):
            lg.addHandler(handler)
    logging.getLogger().setLevel(logging.INFO)
    global _crash_file
    try:
        _crash_file = open(Path(path).with_suffix(".crash.log"), "a", encoding="utf-8")
        faulthandler.enable(_crash_file)
    except OSError:
        pass
    logger.info("LocusConnect server starting (pid %s)", os.getpid())


_crash_file = None


def venue_sim_dir():
    """venue-sim checkout: LOCUSCONNECT_VENUE_SIM, else ../Simulation/venue-sim next to this project."""
    import os
    return Path(os.environ.get("LOCUSCONNECT_VENUE_SIM") or ROOT.parent / "Simulation" / "venue-sim")


def ensure_studio(timeout_s=25):
    """Start the Studio (venue-sim/studio.py --no-browser) unless it already listens on 127.0.0.1:STUDIO_PORT."""
    import os
    import socket
    import subprocess
    import sys
    import time

    def up():
        with socket.socket() as s:
            s.settimeout(0.3)
            return s.connect_ex(("127.0.0.1", STUDIO_PORT)) == 0
    url = f"http://127.0.0.1:{STUDIO_PORT}/"
    if up():
        return {"url": url, "started": False}
    vs = venue_sim_dir()
    py = vs / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
    if not (vs / "studio.py").exists() or not py.exists():
        raise RuntimeError(f"venue-sim not found at {vs} (set LOCUSCONNECT_VENUE_SIM). Start its studio.bat manually.")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen([str(py), "studio.py", "--no-browser", "--port", str(STUDIO_PORT)], cwd=vs,
                     env={**os.environ, "PYTHONUTF8": "1"}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, creationflags=flags if sys.platform == "win32" else 0)
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        if up():
            return {"url": url, "started": True}
        time.sleep(0.4)
    raise RuntimeError("The Studio did not start in time. Run venue-sim\\studio.bat manually.")


class Control(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    action: Literal["start", "pause", "reset", "scenario", "configure", "speed", "people", "cell_size", "fog_input"]
    scenario: Literal["dispersed", "convergence", "narrow",
                      "corridor_dispersed", "corridor_convergence", "corridor_narrow",
                      "jps_dispersed", "jps_convergence", "jps_narrow",
                      "jps_corridor_dispersed", "jps_corridor_convergence", "jps_corridor_narrow",
                      "jps_mixed", "jps_corridor_mixed"] | None = None
    threshold: float | int | None = None
    speed: Literal[1, 2, 5, 10] | None = None
    people: int | None = None                      # 1-99, checked by the session
    cell_size: float | int | None = None
    fog_input: Literal["uwb", "truth"] | None = None

    @model_validator(mode="after")
    def valid_payload(self):
        if self.action == "speed":
            if self.speed is None or self.scenario is not None or self.threshold is not None or self.people is not None:
                raise ValueError("Speed action requires only a speed value (1, 2, 5 or 10).")
            return self
        if self.action == "people":
            if self.people is None or self.scenario is not None or self.threshold is not None or self.speed is not None \
                    or self.cell_size is not None:
                raise ValueError("People action requires only a people value (1-99).")
            return self
        if self.action == "fog_input":
            if self.fog_input is None or any(v is not None for v in (self.scenario, self.threshold, self.speed,
                                                                      self.people, self.cell_size)):
                raise ValueError("Fog input action requires only fog_input ('uwb' or 'truth').")
            return self
        if self.fog_input is not None:
            raise ValueError("Only the fog_input action accepts fog_input.")
        if self.action == "cell_size":
            if self.cell_size is None or any(v is not None for v in (self.scenario, self.threshold, self.speed, self.people)):
                raise ValueError("Cell size action requires only a cell_size value (0.5, 1, 1.5 or 2 m).")
            return self
        if self.speed is not None or self.people is not None or self.cell_size is not None:
            raise ValueError("Only the speed / people / cell_size actions accept those values.")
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


class VenueControl(BaseModel):
    """Venue Simulation page (venue-sim runs). Separate from the lab session and its evaluation."""
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    action: Literal["load", "start", "pause", "reset", "speed", "seek", "threshold", "layers", "loop",
                    "alert_mode", "cell_n", "cell_size", "fog_input"]
    run: str | None = None
    speed: int | None = None
    t: float | int | None = None
    threshold: float | int | None = None
    layers: dict[str, bool] | None = None
    loop: bool | Literal["off", "repeat", "continuous"] | None = None
    alert_mode: Literal["zones", "grid"] | None = None
    cell_n: int | None = None
    cell_size: float | int | None = None
    fog_input: Literal["uwb", "truth"] | None = None

    @model_validator(mode="after")
    def valid_payload(self):
        need = {"load": "run", "speed": "speed", "seek": "t", "threshold": "threshold", "layers": "layers", "loop": "loop",
                "alert_mode": "alert_mode", "cell_n": "cell_n", "cell_size": "cell_size", "fog_input": "fog_input"}
        given = [k for k in ("run", "speed", "t", "threshold", "layers", "loop", "alert_mode", "cell_n", "cell_size",
                             "fog_input")
                 if getattr(self, k) is not None]
        expected = [need[self.action]] if self.action in need else []
        if given != expected:
            raise ValueError(f"Action '{self.action}' takes {expected or 'no values'}.")
        if self.action == "speed" and self.speed not in SPEEDS:
            raise ValueError(f"Speed must be one of {SPEEDS}.")
        return self


class VenueSizeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    run: str
    people: int


class CompanionReport(BaseModel):
    """A located report from the attendee app: a booth rating, an issue, or a help request."""
    model_config = ConfigDict(extra="forbid")
    run: str = Field(min_length=1, max_length=120)
    kind: Literal["rating", "issue", "help", "view", "save", "queue", "order", "redeem"]
    t: float = Field(ge=0, le=86_400)                 # simulated time of the report
    x: float = Field(ge=-100_000, le=100_000)
    y: float = Field(ge=-100_000, le=100_000)
    visitor: str = Field(default="", max_length=20)
    booth: str = Field(default="", max_length=60)
    stars: int | None = Field(default=None, ge=1, le=5)
    topic: str = Field(default="", max_length=40)
    text: str = Field(default="", max_length=280)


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
    active_cells: list[str] = Field(max_length=72)      # "ix,iy" of the 72 cells of the 12 x 6 m lab
    event_ids: list[str] = Field(max_length=72)


def create_app(evaluation_dir=None, attendee_dir=None):
    session = Session()
    lock = asyncio.Lock()
    evaluation = EvaluationRunner(session, lock, evaluation_dir)

    venue = VenueSession()
    sim = SimProcess(default_sim_url())   # the Live demo's live crowd simulator (started in lifespan)
    venue_lock = asyncio.Lock()

    async def producer():
        while True:
            # faster playback = shorter interval, so every frame (and every threshold crossing) is still processed;
            # the controlled evaluation does not use this loop
            await asyncio.sleep(FRAME_INTERVAL / session.speed)
            async with lock:
                if not evaluation.active:
                    session.poll_generation()       # a JuPedSim run of the chosen crowd size has just been simulated
                    session.tick()

    async def venue_producer():
        # The venue replay pauses and locks while the lab's controlled evaluation measures alert latency.
        while True:
            await asyncio.sleep(TICK_S)
            async with venue_lock:
                if evaluation.active:
                    if venue.running:
                        venue.pause()
                    venue.locked = True
                    continue
                venue.locked = False
                venue.tick()

    async def demo_producer():
        # Live demo: one tick + one frame per DEMO_FRAME_S, the same frame sent to every /ws/demo client. Frames
        # keep to a fixed schedule (the time a frame takes is not added to the wait); a frame more than one period
        # late is skipped rather than sent in a burst.
        loop = asyncio.get_running_loop()
        due = loop.time()
        while True:
            due += DEMO_FRAME_S
            now = loop.time()
            if due < now - DEMO_FRAME_S:
                due = now
            await asyncio.sleep(max(0.0, due - now))
            try:
                application.state.demo_stream.frame()
            except Exception:                 # e.g. a locked visits file: log it and keep the demo streaming
                logger.exception("Live demo frame failed")

    @asynccontextmanager
    async def lifespan(application):
        fine_timer(True)
        server_log()
        task = asyncio.create_task(producer(), name="locusconnect-source")
        venue_task = asyncio.create_task(venue_producer(), name="locusconnect-venue")
        demo_task = asyncio.create_task(demo_producer(), name="locusconnect-live-demo")
        sim.sync(application.state.attendee)   # the live simulator runs from startup in Simulation mode
        print(organizer_banner(application.state.attendee.organizer_token,
                               staff_token=application.state.attendee.staff_token), flush=True)
        try:
            yield
        finally:
            sim.stop()
            suggest = getattr(application.state, "suggest", None)
            if suggest is not None:
                suggest.close()                 # a suggested-layouts child never outlives the fog node
            await evaluation.shutdown()
            for t in (task, venue_task, demo_task):
                t.cancel()
            for t in (task, venue_task, demo_task):
                with suppress(asyncio.CancelledError):
                    await t
            try:   # a running event with data is ended, so stopping the server does not lose its reports
                application.state.attendee.end_live_events(application.state.demo_stream.clock(), by="shutdown")
            except Exception:
                logger.exception("Ending the live event at shutdown failed")
            fine_timer(False)

    application = FastAPI(title="LocusConnect local simulation", lifespan=lifespan)
    application.state.session = session
    application.state.evaluation = evaluation
    application.state.venue = venue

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
            elif command.action == "speed":
                session.set_speed(command.speed)
            elif command.action == "fog_input":
                session.set_fog_input(command.fog_input)
            elif command.action == "cell_size":
                try:
                    session.set_cell_size(command.cell_size)
                except ValueError as error:
                    raise HTTPException(status_code=422, detail=str(error)) from error
            elif command.action == "people":
                try:
                    session.set_people(command.people)
                except ValueError as error:
                    raise HTTPException(status_code=422, detail=str(error)) from error
            elif command.action == "scenario":
                try:
                    session.set_scenario(command.scenario)
                except ValueError as error:          # e.g. venue-sim replay data not exported
                    raise HTTPException(status_code=422, detail=str(error)) from error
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

    # --- Venue Simulation (venue-sim runs; see backend/venue.py)
    @application.get("/api/noise-study")
    async def noise_study():
        """Noise and cell-size study (scripts/noise_study.py): Gaussian noise levels x cell sizes vs exact positions."""
        path = ROOT / "evaluation" / "noise_study.json"
        if not path.exists():
            raise HTTPException(status_code=404, detail="Run scripts/noise_study.py first.")
        return json.loads(path.read_text(encoding="utf-8"))

    @application.get("/api/density-methods")
    async def density_methods(level: Literal["2", "5"] = "2"):
        """Crowd density methods compared on simulated runs, UWB noise On and Off (scripts/density_compare.py), at an
        alert level of 2 or 5 people/m2."""
        path = DENSITY_METHODS_5_JSON if level == "5" else DENSITY_METHODS_JSON
        if not path.exists():
            raise HTTPException(status_code=404, detail="Run scripts/density_compare.py first.")
        return json.loads(path.read_text(encoding="utf-8"))

    # --- Crowd Companion (attendee app) and the organizer's live view: data/venues/<run>/live.json
    companion_dir = ROOT / "data" / "companion"

    @application.get("/api/app-tips-study")
    async def app_tips_study():
        """Do crowd-aware app tips lower crowding? (scripts/app_tips_study.py)"""
        path = ROOT / "evaluation" / "app_tips_study.json"
        if not path.exists():
            raise HTTPException(status_code=404, detail="Run scripts/app_tips_study.py first.")
        return json.loads(path.read_text(encoding="utf-8"))

    @application.get("/api/companion/runs")
    async def companion_runs():
        out = []
        for run_id in run_ids():
            if (run_dir(run_id) / "live.json").exists():
                meta = VenueRun.meta_of(run_id)
                out.append({"id": run_id, "location": meta.get("location") or meta.get("venue") or run_id,
                            "behaviour": meta.get("behaviour") or meta.get("title") or run_id,
                            "crowd_size": meta.get("crowd_size") or "Normal", "people": meta.get("people")})
        return sorted(out, key=lambda r: (r["location"], r["behaviour"], r["people"] or 0))

    @application.get("/api/companion/data")
    async def companion_data(run: str):
        if run not in run_ids() or is_recording(run) or not (run_dir(run) / "live.json").exists():
            raise HTTPException(status_code=404, detail="No live data for this run. Run scripts/venue_live.py.")
        return FileResponse(run_dir(run) / "live.json", media_type="application/json")

    def _reports(run):
        path = companion_dir / f"{run}.jsonl"
        if not path.exists():
            return []
        rows = []
        for line in path.read_text(encoding="utf-8").splitlines():
            with suppress(ValueError):
                rows.append(json.loads(line))
        return rows

    @application.post("/api/companion/report")
    async def companion_report(report: CompanionReport):
        if report.run not in run_ids():
            raise HTTPException(status_code=404, detail="Unknown venue run.")
        if report.kind == "rating" and (report.stars is None or not report.booth):
            raise HTTPException(status_code=422, detail="A rating needs a booth and 1-5 stars.")
        if report.kind in ("view", "save", "queue", "order", "redeem") and not report.booth:
            raise HTTPException(status_code=422, detail=f"A {report.kind} needs a booth.")
        companion_dir.mkdir(parents=True, exist_ok=True)
        from datetime import datetime, timezone
        row = {**report.model_dump(), "id": __import__("uuid").uuid4().hex, "received": datetime.now(timezone.utc).isoformat()}
        with (companion_dir / f"{report.run}.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return row

    @application.get("/api/companion/reports")
    async def companion_reports(run: str):
        """Every report for a run (newest first) and per-booth ratings, for the organizer and exhibitor views."""
        rows = sorted(_reports(run), key=lambda r: r.get("received", ""), reverse=True)
        ratings = {}
        for r in rows:
            if r.get("kind") == "rating" and r.get("booth"):
                ratings.setdefault(r["booth"], []).append(r["stars"])
        actions = {}                          # app engagement per booth (exhibitor portal)
        for r in rows:
            if r.get("kind") in ("view", "save", "queue", "order", "redeem") and r.get("booth"):
                a = actions.setdefault(r["booth"], {"view": 0, "save": 0, "queue": 0, "order": 0, "redeem": 0})
                a[r["kind"]] += 1
        return {"reports": rows[:500], "actions": actions,
                "ratings": {b: {"n": len(v), "mean": round(sum(v) / len(v), 2)} for b, v in ratings.items()}}

    @application.delete("/api/companion/reports")
    async def companion_reports_clear(run: str):
        path = companion_dir / f"{run}.jsonl"
        if path.exists():
            path.unlink()
        return {"cleared": True}

    @application.get("/api/venue/insights/runs")
    async def venue_insight_runs():
        """Runs with booth / gate / zone insights (scripts/venue_insights.py writes data/venues/<run>/insights.json)."""
        out = []
        for run_id in run_ids():
            if (run_dir(run_id) / "insights.json").exists():
                meta = VenueRun.meta_of(run_id)
                out.append({"id": run_id, "location": meta.get("location") or meta.get("venue") or run_id,
                            "behaviour": meta.get("behaviour") or meta.get("title") or run_id,
                            "crowd_size": meta.get("crowd_size") or "Normal", "people": meta.get("people")})
        return sorted(out, key=lambda r: (r["location"], r["behaviour"], r["people"] or 0))

    @application.get("/api/venue/insights")
    async def venue_insights(run: str):
        """Booth, sponsor, gate and zone insights for one run (Insights page)."""
        if run not in run_ids():
            raise HTTPException(status_code=404, detail="Unknown venue run.")
        path = run_dir(run) / "insights.json"
        if not path.exists():
            raise HTTPException(status_code=404, detail="No insights for this run yet. Run scripts/venue_insights.py.")
        return FileResponse(path, media_type="application/json")

    @application.get("/api/venue/size-job")
    async def venue_size_job():
        """Progress of the custom crowd size being simulated (status idle | running | done | failed)."""
        return size_job()

    @application.post("/api/venue/size-job")
    async def venue_size_start(request: VenueSizeRequest):
        try:
            return start_size_job(request.run, request.people)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @application.get("/api/data-status")
    async def data_status_route():
        """What data/ holds (counts), so pages can say what is missing."""
        return data_status_module.data_status()

    # Live demo recordings (backend/recordings.py) hold real tag ids and movement: organizer only (token or this
    # computer), like recording itself. The large-scale runs stay open to every viewer.
    def organizer(conn, token=None) -> bool:
        hub_ = getattr(application.state, "attendee", None)
        return hub_ is not None and is_organizer(conn, token, hub_.organizer_token)

    def recording_gate(conn, token, run_id) -> None:
        if is_recording(run_id) and not organizer(conn, token):
            raise HTTPException(status_code=403, detail=ORGANIZER_ONLY)

    @application.get("/api/venue/runs")
    async def venue_runs(request: Request, token: str | None = None):
        out = []
        show_recordings = organizer(request, token)
        for run_id in run_ids():
            if is_recording(run_id) and not show_recordings:
                continue
            meta = VenueRun.meta_of(run_id)
            out.append({"id": run_id, "title": meta.get("title"), "venue": meta.get("venue"),
                        "recording": is_recording(run_id), "has_truth": meta.get("has_truth", True) is not False,
                        "location": meta.get("location") or meta.get("venue") or run_id,
                        "behaviour": meta.get("behaviour") or meta.get("title") or run_id,
                        "crowd_size": meta.get("crowd_size") or "Normal",
                        "people": meta.get("people"), "duration_s": meta.get("duration_s"),
                        "anchors": meta.get("anchors"), "description": meta.get("description", "")})
        size_order = {"Light": 0, "Normal": 1, "Packed": 2}
        return sorted(out, key=lambda r: (r["recording"], r["location"], r["behaviour"],
                                          size_order.get(r["crowd_size"], 9), r["people"] or 0))

    @application.get("/api/venue/map")
    async def venue_map(request: Request, token: str | None = None):
        async with venue_lock:
            if venue.run is None:
                raise HTTPException(status_code=404, detail="No venue run exported. See venue-sim/export_venue.py.")
            recording_gate(request, token, venue.run.id)
            return {"run": venue.run.id, "meta": venue.run.meta, **venue.run.map,
                    "org_zones": [{"id": z["id"], "name": z["name"], "kind": z["kind"], "area_m2": z["area"],
                                   "rings": z["raw"]} for z in venue.run.org]}

    @application.get("/api/venue/basemap")
    async def venue_basemap(run: str, style: str = "street"):
        # Map design exported with the run (map tiles resampled to the venue's local metres); served as a local file.
        if run not in run_ids():
            raise HTTPException(status_code=404, detail="Unknown venue run.")
        styles = {b["id"]: b["file"] for b in (VenueRun.get(run).map.get("basemaps") or [])}
        path = run_dir(run) / styles[style] if style in styles else None
        if path is None or not path.exists():
            raise HTTPException(status_code=404, detail="No such map design exported for this run.")
        return FileResponse(path, media_type="image/jpeg")

    @application.get("/api/venue/positions")
    async def venue_positions(request: Request, source: Literal["fixes", "readings", "truth"] = "fixes",
                              t: float | None = None, token: str | None = None):
        """Positions at simulated time t (default: the current replay time), for analysis modules (e.g. DBSCAN).
        fixes: what the fog node uses (each tag's newest arrived reading, <= 1 s old); readings: every raw UWB reading
        that arrived in (t - 1 s, t]; truth: exact simulated positions (evaluation only)."""
        async with venue_lock:
            if venue.run is None:
                raise HTTPException(status_code=404, detail="No venue run loaded.")
            recording_gate(request, token, venue.run.id)
            try:
                return venue.positions(source, venue.t if t is None else t)
            except ValueError as error:
                raise HTTPException(status_code=422, detail=str(error)) from error

    @application.post("/api/studio/open")
    async def studio_open():
        """Start venue-sim's Studio (planning tool, port 8765) if it is not running, and return its address."""
        try:
            return await asyncio.to_thread(ensure_studio)
        except RuntimeError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error

    @application.get("/api/venue/plan")
    async def venue_plan():
        async with venue_lock:
            run_id = venue.run.id if venue.run else None
        path = run_dir(run_id) / "plan.json" if run_id else None
        if path is None or not path.exists():
            raise HTTPException(status_code=404, detail="No plan exported for this run (venue-sim/export_venue.py).")
        return {"run": run_id, **json.loads(path.read_text(encoding="utf-8"))}

    @application.get("/api/venue/state")
    async def venue_state():
        async with venue_lock:
            return venue.snapshot()

    @application.post("/api/venue/control")
    async def venue_control(command: VenueControl, request: Request, token: str | None = None):
        async with venue_lock:
            if venue.locked or evaluation.active:
                raise HTTPException(status_code=409, detail="Venue controls are locked during the lab evaluation.")
            if command.action == "load":
                recording_gate(request, token, command.run)
            elif venue.run is None:
                raise HTTPException(status_code=409, detail="No venue run loaded. Pick one first.")
            try:
                if command.action == "load":
                    venue.load(command.run)
                elif command.action in ("start", "pause", "reset"):
                    getattr(venue, command.action)()
                elif command.action == "speed":
                    venue.set_speed(command.speed)
                elif command.action == "seek":
                    venue.seek(command.t)
                elif command.action == "threshold":
                    venue.configure(command.threshold)
                elif command.action == "loop":
                    venue.set_loop(command.loop)
                elif command.action == "alert_mode":
                    venue.set_alert_mode(command.alert_mode)
                elif command.action == "cell_n":
                    venue.set_cell_n(command.cell_n)
                elif command.action == "cell_size":
                    venue.set_cell_size(command.cell_size)
                elif command.action == "fog_input":
                    venue.set_fog_input(command.fog_input)
                else:
                    venue.set_layers(command.layers)
            except ValueError as error:
                raise HTTPException(status_code=422, detail=str(error)) from error
            return venue.snapshot()

    @application.websocket("/ws/venue")
    async def venue_stream(websocket: WebSocket):
        await websocket.accept()
        try:
            while True:
                async with venue_lock:
                    snapshot = venue.snapshot()
                await asyncio.wait_for(websocket.send_json(snapshot), timeout=2)
                await asyncio.sleep(TICK_S)
        except (WebSocketDisconnect, RuntimeError, asyncio.TimeoutError):
            pass

    @application.websocket("/ws/venue/positions")
    async def venue_positions_stream(websocket: WebSocket):
        """Real-time positions for teammates' algorithms (density, DBSCAN, ...): one message per fog tick (4 per second)
        while the replay runs. ?source=fixes (default: what the fog node uses), truth (evaluation only) or both."""
        source = websocket.query_params.get("source", "fixes")
        may_see_recordings = organizer(websocket, websocket.query_params.get("token"))
        await websocket.accept()
        if source not in ("fixes", "truth", "both"):
            await websocket.close(code=1008, reason="source must be fixes, truth or both")
            return
        last = None
        try:
            while True:
                async with venue_lock:
                    key = (venue.run.id if venue.run else None, venue.t, venue.loops)
                    msg = None
                    if venue.run is not None and key != last and (may_see_recordings or not venue.run.recording):
                        msg = {"type": "venue_positions", "run": venue.run.id, "t": round(venue.t, 2),
                               "running": venue.running, "coords": "local metres, x east, y north (map.json bounds)"}
                        for src in (("fixes", "truth") if source == "both" else (source,)):
                            msg[src] = venue.positions(src, venue.t)["positions"]
                        last = key
                if msg is not None:
                    await asyncio.wait_for(websocket.send_json(msg), timeout=2)
                await asyncio.sleep(TICK_S)
        except (WebSocketDisconnect, RuntimeError, asyncio.TimeoutError):
            pass

    @application.get("/api/scenario-results")
    async def scenario_results():
        """Per Live Monitor scenario: fog result vs exact positions (accuracy, recall, false alerts, alerts raised)."""
        from .results import all_results
        return await asyncio.to_thread(all_results)

    @application.get("/api/validation")
    async def jps_validation():
        """Controlled validation of the JuPedSim runs: fog fed true positions vs fog fed the UWB model."""
        from .results import validation_shared
        return await asyncio.to_thread(validation_shared)

    @application.get("/api/catalog")
    async def catalog():
        with (ROOT / "evaluation" / "PLANNED_TEST_CATALOG.csv").open(newline="", encoding="utf-8") as file:
            return list(csv.DictReader(file))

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
                await asyncio.sleep(FRAME_INTERVAL / (1 if evaluation.active else session.speed))   # smooth when faster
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

    # Edit layout (backend/layout_planner.py): LOCUSCONNECT_LAYOUT starts on a saved layout, else the classroom.
    layouts = LayoutStore()
    start_layout = os.environ.get("LOCUSCONNECT_LAYOUT") or DEFAULT_LAYOUT
    try:
        start_venue = load_venue(folder=layouts.folder(start_layout)) if layouts.exists(start_layout) else None
    except (ValueError, OSError, KeyError):
        start_venue = None
    if start_venue is None:
        if start_layout != DEFAULT_LAYOUT:
            logger.warning("Layout %s not found; starting on %s", start_layout, DEFAULT_LAYOUT)
        start_layout, start_venue = DEFAULT_LAYOUT, load_venue()
    else:
        sim.venue_dir = layouts.folder(start_layout) if start_layout != DEFAULT_LAYOUT else None
    hub = DemoHub(start_venue, attendee_dir or attendee_root(), layout=start_layout)
    stream = register_attendee(application, hub, sim)
    register_layouts(application, hub, stream, layouts)
    register_uwb(application, hub, stream)
    register_venue_analysis(application, lambda: venue.run.id if venue.run else None)

    async def forget_recording(run_id: str) -> None:
        """A deleted recording: unload it from Venue replay and drop it from the caches."""
        async with venue_lock:
            if venue.run is not None and venue.run.id == run_id:
                venue.unload()
            forget_run(run_id)
            venue_analysis_module.clear_cache()
    register_recordings(application, hub, stream, forget_recording)

    @application.middleware("http")
    async def no_stale_dashboard(request, call_next):
        response = await call_next(request)
        if not request.url.path.startswith("/api/") and request.url.path.rsplit(".", 1)[-1] in ("html", "js", "css", "/"):
            response.headers["Cache-Control"] = "no-cache"          # revalidate: updates show on a normal reload
        elif request.url.path == "/":
            response.headers["Cache-Control"] = "no-cache"
        return response

    application.mount("/", StaticFiles(directory=ROOT / "dist", html=True), name="dashboard")
    return application


app = create_app()
