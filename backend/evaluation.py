"""Bounded fixture evaluation through the existing fog, with visible-render evidence.

Only server monotonic clocks measure alert latency. Browser ACKs are an instrumented
visible-render proxy; they do not certify physical display paint or perception.
"""

import asyncio
from contextlib import suppress
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from time import monotonic
from uuid import UUID, uuid4

from .fixtures import load_fixtures, observations
from .simulator import FRAME_INTERVAL, SourceFrame, utc_now

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = {"manifest.json", "frames.jsonl", "cases.json", "crossings.json", "metrics.json", "fixtures.json"}


class EvaluationConflict(ValueError):
    pass


def canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha256_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_json(path, value):
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(canonical_json(value) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def uuid_string(value):
    try:
        return isinstance(value, str) and str(UUID(value)) == value
    except (ValueError, AttributeError):
        return False


def active_cells(snapshot):
    return sorted(cell["id"] for cell in snapshot["cells"] if cell["exceeded"])


def active_event_ids(snapshot):
    """Only the current onset per active 1 m2 cell can be acknowledged as visible."""
    active = set(active_cells(snapshot))
    latest = {}
    for event in snapshot["events"]:
        latest[event["cell"]] = event
    return sorted(event["id"] for cell, event in latest.items()
                  if cell in active and event["kind"] == "EXCEEDED")


def metrics_for(cases, crossings):
    """Aggregate actual completed case rows; undefined rates remain JSON null."""
    confusion = {key: sum(row["confusion"] == key for row in cases) for key in ("TP", "FP", "TN", "FN")}
    count = len(cases)
    pairs = sum(row["density_pairs"] for row in cases)
    normal = confusion["TN"] + confusion["FP"]
    congested = confusion["TP"] + confusion["FN"]
    within = sum(row["outcome"] == "within_2s" for row in crossings)
    late = sum(row["outcome"] == "late" for row in crossings)
    missing = sum(row["outcome"] == "missing" for row in crossings)
    latency = [row["latency_s"] for row in crossings if row.get("latency_s") is not None]
    accuracy = (confusion["TP"] + confusion["TN"]) / count if count else None
    recall = confusion["TP"] / congested if congested else None
    false_alert_rate = confusion["FP"] / normal if normal else None
    success_rate = within / len(crossings) if crossings else None
    return {
        "case_count": count, "normal_count": normal, "congested_count": congested, **confusion,
        "accuracy": accuracy, "recall": recall, "false_alert_rate": false_alert_rate,
        "density_mae": sum(row["density_mae"] * row["density_pairs"] for row in cases) / pairs if pairs else None,
        "density_pairs": pairs,
        "noise_free_mismatches": sum(row.get("noise_free_mismatches", 0) for row in cases),
        "crossings_total": len(crossings), "alerts_within_2s": within,
        "alerts_late": late, "alerts_missing": missing, "alert_success_rate": success_rate,
        "latency_samples": len(latency), "latency_mean_s": sum(latency) / len(latency) if latency else None,
        "latency_max_s": max(latency) if latency else None,
        "classification_target_met": accuracy >= .90 if accuracy is not None else None,
        "latency_target_met": success_rate >= .90 if success_rate is not None else None,
    }


class EvaluationRunner:
    def __init__(self, session, lock, result_dir=None, *, clock=monotonic,
                 sleep=asyncio.sleep, fixture_loader=load_fixtures, observation_builder=observations):
        self.session, self.lock = session, lock
        self.root = Path(result_dir or os.environ.get("LOCUSCONNECT_EVALUATION_DIR", ROOT / "evaluation"))
        self.runs = self.root / "runs"
        self.runs.mkdir(parents=True, exist_ok=True)
        self.clock, self.sleep = clock, sleep
        self.fixture_loader, self.observation_builder = fixture_loader, observation_builder
        self.viewers = {}
        self.selected_connection = None
        self.selected_viewer = None
        self.task = None
        self._task_started = False
        self.context = None
        self.current = None
        self.run = None
        self.tokens = {}
        self._status = {"status": "idle", "run_id": None, "case_id": None, "case_index": 0,
                        "total_cases": 20, "completed_cases": 0}
        self.latest = None
        self._recover()

    @property
    def active(self):
        return self._status["status"] == "running"

    def status(self):
        return deepcopy(self._status)

    def register_viewer(self, viewer_id, connection):
        if not uuid_string(viewer_id):
            raise EvaluationConflict("A canonical UUID viewer identity is required.")
        existing = self.viewers.get(viewer_id)
        if existing is not None and existing is not connection:
            raise EvaluationConflict("Viewer identity is already registered on another live socket.")
        # One connection has one viewer identity. A fresh reconnect must have a new UUID.
        for identity, live in list(self.viewers.items()):
            if live is connection and identity != viewer_id:
                raise EvaluationConflict("Socket already has a different viewer identity.")
        self.viewers[viewer_id] = connection

    def unregister_viewer(self, connection):
        for identity, live in list(self.viewers.items()):
            if live is connection:
                del self.viewers[identity]

    def snapshot(self, viewer_id=None, connection=None):
        snapshot = self.session.snapshot()
        if self.active and self.context and self.current and self.current["frames"]:
            snapshot["evaluation"] = deepcopy(self.context)
            if (viewer_id == self.selected_viewer and connection is self.selected_connection
                    and self.viewers.get(viewer_id) is connection):
                token = str(uuid4())
                snapshot["evaluation"]["render_token"] = token
                self.tokens[token] = {
                    "viewer_id": viewer_id, "connection": connection,
                    **{key: snapshot[key] for key in ("instance_id", "session_id", "frame_id", "revision")},
                    "run_id": self.run["run_id"], "case_id": self.context["case_id"],
                    "render_token": token,
                    "active_cells": active_cells(snapshot),
                    "event_ids": active_event_ids(snapshot), "published": False,
                    "prepared_monotonic": self.clock(), "ack": None,
                }
        return snapshot

    def published(self, token):
        proof = self.tokens.get(token)
        if proof is not None and self.active and self.current is not None:
            proof["published"] = True
            proof["published_monotonic"] = self.clock()
            evidence = {key: value for key, value in proof.items() if key not in ("connection", "ack")}
            self._trace({"type": "publication", **evidence})

    def acknowledge(self, payload):
        receipt = self.clock()
        if not self.active or not self.current:
            raise EvaluationConflict("No case is accepting acknowledgements.")
        proof = self.tokens.get(payload["render_token"])
        if proof is None or not proof["published"]:
            raise EvaluationConflict("Snapshot was not published to the selected viewer.")
        if (self.viewers.get(payload["viewer_id"]) is not self.selected_connection
                or proof["connection"] is not self.selected_connection):
            raise EvaluationConflict("The selected live viewer connection is required.")
        for key in ("viewer_id", "run_id", "case_id", "instance_id", "session_id", "frame_id", "revision", "render_token"):
            if payload[key] != proof[key]:
                raise EvaluationConflict("Acknowledgement identity does not match its published snapshot.")
        if proof["case_id"] != self.current["case"]["case_id"]:
            raise EvaluationConflict("This case has closed; saved outcomes cannot be revised.")
        for field in ("active_cells", "event_ids"):
            values = payload[field]
            if len(values) != len(set(values)) or sorted(values) != proof[field]:
                raise EvaluationConflict("Rendered cells or current onset events do not match the snapshot.")
        if proof["ack"] is not None:
            return {"accepted": True, "duplicate": True, "received_at": proof["ack"]["received_at"]}
        evidence = {**{key: value for key, value in payload.items()},
                    "received_at": utc_now(), "received_monotonic": receipt,
                    "published_monotonic": proof["published_monotonic"]}
        proof["ack"] = evidence
        self.current["acks"].append(evidence)
        self._trace({"type": "acknowledgement", **evidence})
        return {"accepted": True, "duplicate": False, "received_at": evidence["received_at"]}

    def start(self, viewer_id):
        if self.active:
            raise EvaluationConflict("An evaluation is already running.")
        connection = self.viewers.get(viewer_id)
        if connection is None:
            raise EvaluationConflict("Register a live WebSocket viewer before starting evaluation.")
        fixtures = self.fixture_loader()
        identities = [case["case_id"] for case in fixtures["cases"]]
        expected = [f"{prefix}{number:02d}" for prefix in ("N", "C") for number in range(1, 11)]
        if identities != expected:
            raise ValueError("A full study requires the exact twenty ordered catalog fixtures.")
        self.selected_viewer, self.selected_connection = viewer_id, connection
        self.tokens = {}
        run_id = str(uuid4())
        directory = self.runs / run_id
        directory.mkdir()
        fixture_bytes = (canonical_json(fixtures) + "\n").encode()
        if self.fixture_loader is load_fixtures:
            # Preserve the reviewed fixture artifact byte-for-byte, including
            # its published SHA-256, rather than silently reserializing it.
            fixture_bytes = (ROOT / "evaluation" / "fixtures.json").read_bytes()
            if json.loads(fixture_bytes) != fixtures:
                raise ValueError("Fixture artifact changed while the study was starting.")
        (directory / "fixtures.json").write_bytes(fixture_bytes)
        self.run = {"run_id": run_id, "status": "running", "started_at": utc_now(), "completed_at": None,
                    "cases": [], "crossings": [], "metrics": metrics_for([], []), "artifacts": self._artifact_links(run_id)}
        self.run["manifest"] = self._manifest(fixtures, fixture_bytes)
        self.run["manifest"]["actual_executed_case_ids"] = []
        self._write_progress()
        self._status = {"status": "running", "run_id": run_id, "case_id": None, "case_index": 0,
                        "total_cases": 20, "completed_cases": 0}
        self._restore_demo = (self.session.scenario, self.session.threshold, self.session.seed, self.session.cell_m)
        self.session.pause()
        self._task_started = False
        self._termination = None
        self.task = asyncio.create_task(self._execute(fixtures), name="locusconnect-evaluation")
        return self.status()

    def cancel(self, run_id):
        if not self.active or self.run["run_id"] != run_id:
            raise EvaluationConflict("The requested run is not active.")
        self._termination = ("cancelled", "Cancelled by user; partial results are not a completed study.")
        if self._task_started:
            self.task.cancel()
        return self.status()

    async def shutdown(self):
        if self.task is not None and not self.task.done():
            self._termination = ("failed", "Process interrupted before the complete twenty-case study.")
            if self._task_started:
                self.task.cancel()
            with suppress(asyncio.CancelledError):
                await self.task

    async def _execute(self, fixtures):
        try:
            self._task_started = True
            if self._termination:
                raise asyncio.CancelledError
            for index, case in enumerate(fixtures["cases"], 1):
                await self._execute_case(case, index)
            async with self.lock:
                self._finish("completed")
        except asyncio.CancelledError:
            async with self.lock:
                status, error = self._termination or ("failed", "Evaluation task interrupted.")
                self._finish(status, error)
        except Exception as error:
            async with self.lock:
                self._finish("failed", f"{type(error).__name__}: {error}")
        finally:
            async with self.lock:
                self.context, self.current = None, None
                self.tokens = {}
                scenario, threshold, seed, cell_m = self._restore_demo
                self.session.scenario, self.session.threshold, self.session.seed = scenario, threshold, seed
                self.session.cell_m = cell_m
                self.session.reset()

    async def _execute_case(self, case, index):
        packets = self.observation_builder(case)
        start_clock = self.clock()
        async with self.lock:
            self.tokens = {}
            self.current = {"case": case, "frames": [], "acks": [], "events": []}
            self.context = None
            self._status.update(case_id=case["case_id"], case_index=index)
        for packet in packets:
            await self.sleep(max(0, start_clock + packet["elapsed"] - self.clock()))
            source_utc, source_mono = utc_now(), self.clock()
            await self.sleep(packet["delay_s"])
            frame = SourceFrame(packet["frame_id"], packet["elapsed"], source_utc,
                                deepcopy(packet["ground_truth"]), deepcopy(packet["observed"]))
            async with self.lock:
                received_mono = self.clock()
                if packet["frame_id"] == 0:
                    self.session.begin_evaluation(frame, case["threshold"])
                    self.context = {"active": True, "run_id": self.run["run_id"], "case_id": case["case_id"],
                                    "case_index": index, "total_cases": 20, "phase": "frames"}
                    self.run["manifest"]["actual_executed_case_ids"].append(case["case_id"])
                    self._write_progress()
                else:
                    self.session.process_evaluation(frame)
                state = self.session.snapshot()
                previous_ids = {event["id"] for event in self.current["events"]}
                self.current["events"].extend(deepcopy(event) for event in state["events"] if event["id"] not in previous_ids)
                trace = {"type": "frame", "run_id": self.run["run_id"], "case_id": case["case_id"],
                         **deepcopy(packet), "source_at": source_utc, "source_monotonic": source_mono,
                         "received_at": state["received_at"], "received_monotonic": received_mono,
                         "processed_at": state["processed_at"], "processed_monotonic": self.clock(),
                         "instance_id": state["instance_id"], "session_id": state["session_id"],
                         "revision": state["revision"], "cells": state["cells"], "outside": state["outside"],
                         "invalid": state["invalid"], "events": state["events"]}
                self.current["frames"].append(trace)
                self._trace(trace)
        async with self.lock:
            self.context["phase"] = "ack_grace"
            self.session.pause()
        await self.sleep(2.5)
        async with self.lock:
            case_result, crossing_results = self._case_results(self.current)
            self.run["cases"].append(case_result)
            self.run["crossings"].extend(crossing_results)
            self._status["completed_cases"] = len(self.run["cases"])
            self.current = None
            self.context = None
            self.tokens = {}
            self._write_progress()

    def _case_results(self, current):
        case, frames = current["case"], current["frames"]
        observation = next(frame for frame in frames if frame["frame_id"] == case["observation_frame_id"])
        observed_class = "Congested" if any(cell["exceeded"] for cell in observation["cells"]) else "Normal"
        confusion = ("T" if observed_class == case["reference_class"] else "F") + ("P" if observed_class == "Congested" else "N")
        density_error, pairs, mismatches = 0.0, 0, 0
        clean = case["noise"]["distribution"] == "none"
        reference = {frame["frame_id"]: frame for frame in case["frames"]}
        for frame in frames:
            truth = reference[frame["frame_id"]]["reference_cells"]
            observed = {cell["id"]: cell["occupancy"] for cell in frame["cells"]}
            # every cell occupied in the observation or the clean reference; a 1 m2 cell's density = its count
            for cell in sorted(set(truth) | set(observed)):
                error = abs(observed.get(cell, 0) - truth.get(cell, 0))
                density_error += error
                pairs += 1
                if clean and error:
                    mismatches += 1
            if clean and frame["outside"] != reference[frame["frame_id"]]["reference_outside"]:
                mismatches += 1
        crossing_results = []
        used_events = set()
        by_frame = {frame["frame_id"]: frame for frame in frames}
        for crossing in case["crossings"]:
            origin = by_frame[crossing["frame_id"]]["received_monotonic"]
            candidates = [event for event in current["events"]
                          if event["kind"] == "EXCEEDED" and event["cell"] == crossing["cell"]
                          and crossing["frame_id"] <= event["frame_id"] <= crossing["window_end_frame_id"]
                          and event["id"] not in used_events]
            event = min(candidates, key=lambda item: item["frame_id"]) if candidates else None
            if event:
                used_events.add(event["id"])
            acks = [ack for ack in current["acks"] if event and event["id"] in ack["event_ids"]
                    and crossing["cell"] in ack["active_cells"] and ack["received_monotonic"] >= origin]
            ack = min(acks, key=lambda item: item["received_monotonic"]) if acks else None
            latency = ack["received_monotonic"] - origin if ack else None
            early = [item["id"] for item in current["events"] if item["kind"] == "EXCEEDED"
                     and item["cell"] == crossing["cell"] and item["frame_id"] < crossing["frame_id"]]
            crossing_results.append({"case_id": case["case_id"], **crossing,
                                     "origin_received_monotonic": origin,
                                     "event_id": event["id"] if event else None,
                                     "observed_frame_id": event["frame_id"] if event else None,
                                     "ack_received_monotonic": ack["received_monotonic"] if ack else None,
                                     "latency_s": latency,
                                     "outcome": "missing" if latency is None else "within_2s" if latency <= 2.0 else "late",
                                     "reason": "No observed onset in the declared window." if not event else "No valid visible ACK." if not ack else None,
                                     "early_preexisting_event_ids": early})
        result = {"case_id": case["case_id"], "reference_class": case["reference_class"], "observed_class": observed_class,
                  "confusion": confusion,
                  "observed_cells": {cell["id"]: cell["occupancy"] for cell in observation["cells"]},
                  "observed_peak": observation["cells"][0]["occupancy"] if observation["cells"] else 0,
                  "observed_peak_cell": observation["cells"][0]["id"] if observation["cells"] else None,
                  "observed_outside": observation["outside"], "density_mae": density_error / pairs if pairs else None,
                  "density_pairs": pairs, "noise_free_mismatches": mismatches,
                  "crossings_total": len(crossing_results),
                  **{f"alerts_{name}": sum(item["outcome"] == outcome for item in crossing_results)
                     for name, outcome in (("within_2s", "within_2s"), ("late", "late"), ("missing", "missing"))}}
        return result, crossing_results

    def _trace(self, row):
        path = self.runs / self.run["run_id"] / "frames.jsonl"
        with path.open("a", encoding="utf-8") as stream:
            stream.write(canonical_json(row) + "\n")
            stream.flush()

    def _write_progress(self):
        directory = self.runs / self.run["run_id"]
        self.run["metrics"] = metrics_for(self.run["cases"], self.run["crossings"])
        self.run["manifest"]["status"] = self.run["status"]
        atomic_json(directory / "manifest.json", self.run["manifest"])
        atomic_json(directory / "progress.json", self.run)

    def _finish(self, status, error=None):
        if status == "completed" and len(self.run["cases"]) != 20:
            status, error = "failed", "A completed study requires twenty completed cases."
        self.run["status"], self.run["completed_at"] = status, utc_now()
        if error:
            self.run["error"] = error
        self.run["metrics"] = metrics_for(self.run["cases"], self.run["crossings"])
        manifest = self.run["manifest"]
        manifest.update(status=status, completed_at=self.run["completed_at"], completed_cases=len(self.run["cases"]))
        directory = self.runs / self.run["run_id"]
        (directory / "frames.jsonl").touch(exist_ok=True)
        for name in ("cases", "crossings", "metrics"):
            atomic_json(directory / f"{name}.json", self.run[name])
        manifest["artifact_sha256"] = {name: sha256_file(directory / name) for name in ARTIFACTS if name != "manifest.json"}
        atomic_json(directory / "manifest.json", manifest)
        atomic_json(directory / "run.json", self.run)
        for name in ("progress.json",):
            with suppress(FileNotFoundError):
                (directory / name).unlink()
        if status == "completed":
            self.latest = deepcopy(self.run)
            atomic_json(self.root / "latest.json", {"run_id": self.run["run_id"]})
        self._status.update(status=status, error=error, completed_cases=len(self.run["cases"]))

    def _manifest(self, fixtures, fixture_bytes):
        paths = sorted([*(ROOT / "backend").glob("*.py"),
                        *(path for path in (ROOT / "dist").rglob("*") if path.is_file())])
        sources = {path.relative_to(ROOT).as_posix(): sha256_file(path) for path in paths}   # same keys on Windows
        def git(*args):
            try:
                return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True, timeout=5).stdout.strip()
            except (OSError, subprocess.SubprocessError):
                return None
        dirty = git("status", "--porcelain", "--untracked-files=normal")
        return {"schema_version": 1, "run_id": self.run["run_id"], "started_at": self.run["started_at"],
                "selected_viewer_id": self.selected_viewer,
                "protocol": "WebSocket snapshot; current active onset IDs; visible Live document and alert panel in viewport; DOM update + double requestAnimationFrame; server-monotonic receipt ACK",
                "measurement_limit": "Browser visible-render proxy; not certified physical paint or human perception.",
                "python": sys.version, "platform": platform.platform(), "runtime": "single-process loopback simulation",
                "fixture_sha256": hashlib.sha256(fixture_bytes).hexdigest(),
                "catalog_sha256": sha256_file(ROOT / "evaluation" / "PLANNED_TEST_CATALOG.csv"),
                "source_sha256": hashlib.sha256(canonical_json(sources).encode()).hexdigest(), "source_files_sha256": sources,
                "git_parent_commit": git("rev-parse", "HEAD"), "git_dirty": bool(dirty) if dirty is not None else None,
                "parameters": {"sample_interval_s": FRAME_INTERVAL, "ack_deadline_s": 2.0, "ack_grace_s": 2.5,
                               "density_pairs": "every 1 m2 cell occupied in the observed or clean frame (cell-frame pairs)", "classification_frame": "fixture observation_frame_id",
                               "noise_free_mismatches": "cell-frame count mismatches plus frame outside-count mismatches, noise=none only",
                               "crossing_denominator": "all fixture clean EXCEEDED crossings; failures retained",
                               "classification_target": 0.90, "alert_success_target": 0.90,
                               "undefined_rate": None, "threshold_comparison": "people in a 1 m x 1 m cell >= threshold (5)",
                               "fixture_schema_version": fixtures["schema_version"]}}

    @staticmethod
    def _artifact_links(run_id):
        return {name.split(".")[0]: f"/api/evaluation/runs/{run_id}/artifacts/{name}" for name in sorted(ARTIFACTS)}

    def get_run(self, run_id):
        if not uuid_string(run_id):
            return None
        path = self.runs / run_id / "run.json"
        if not path.is_file() or path.is_symlink() or path.parent.is_symlink():
            return None
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            return value if value.get("run_id") == run_id and value.get("status") in ("completed", "cancelled", "failed") else None
        except (ValueError, OSError):
            return None

    def artifact(self, run_id, name):
        if name not in ARTIFACTS or self.get_run(run_id) is None:
            return None
        path = self.runs / run_id / name
        return path if path.is_file() and not path.is_symlink() and not path.parent.is_symlink() else None

    def _recover(self):
        for directory in self.runs.iterdir():
            if not directory.is_dir() or directory.is_symlink() or not uuid_string(directory.name):
                continue
            if (directory / "run.json").is_file():
                continue
            path = directory / "progress.json"
            if not path.is_file():
                continue
            try:
                interrupted = json.loads(path.read_text(encoding="utf-8"))
                if interrupted.get("run_id") != directory.name:
                    continue
                self.run = interrupted
                self._finish("failed", "Process interrupted; partial run is incomplete.")
            except (ValueError, OSError, KeyError):
                continue
        self.run = None
        try:
            pointer = json.loads((self.root / "latest.json").read_text(encoding="utf-8"))
            candidate = self.get_run(pointer["run_id"])
            if candidate and candidate["status"] == "completed" and len(candidate["cases"]) == 20:
                self.latest = candidate
        except (ValueError, OSError, KeyError):
            pass
        self._status = {"status": "idle", "run_id": None, "case_id": None, "case_index": 0,
                        "total_cases": 20, "completed_cases": 0}
