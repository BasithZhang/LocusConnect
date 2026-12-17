"""Suggested layouts: the fog node's side (design 2026-12-18, Part 2).

`SuggestRunner.start` builds the candidates (backend/layout_suggest.py) from the run's analysis, writes each one (and
the layout as it is, the baseline) into a scratch folder and runs the headless trials in ONE child process
(scripts/layout_suggest.py: JuPedSim, one trial at a time, below-normal priority so the 20 Hz live stream keeps its
rate). A worker thread reads the child's JSON lines, so the event loop never waits. The result: up to MAX_SHOWN
suggestions, each with its moves in plain words, the layout, what changed (for the mini map) and the trial metrics
before (the layout now) and after.

Only geometry and counts: never a position or a tag id.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from backend.layout_planner import LayoutStore, plan_of
from backend.layout_suggest import MAX_TRIED, candidates, mean_runs, rank

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "layout_suggest.py"
# One 180 s trial per layout (60 s fill-up), seed 1 for every layout: about 43 s each on the weak PC at 75 people, so
# the layout as it is plus 4 candidates take about 3.5 minutes. Measured on the classroom at Crowded / Max people 100
# (report layout-suggest-report.md): 100 s trials x 2 seeds ranked the candidates wrongly (the door jams and the people
# kept out build up after the first ~2 minutes, when visitors start to leave), 180 s x 1 seed ranked them as 300 s x 2.
TRIAL_S = 180.0
WARMUP_S = 60.0
SEEDS = (1,)
DENSITY_EVERY_S = 0.5
STALL_S = 120.0          # no word from the child this long (it reports every simulated 10 s): it is stuck, stop it
log = logging.getLogger(__name__)


def _now() -> float:
    return time.time()


class SuggestRunner:
    """One suggestion job at a time; its status is what GET /api/layouts/suggestions/status returns."""

    def __init__(self, store: LayoutStore, cmd: list[str] | None = None):
        self.store = store
        self.cmd = cmd                    # tests: a stand-in child; "{job}" is replaced by the job file
        self.seconds, self.warmup, self.seeds = TRIAL_S, WARMUP_S, SEEDS
        self.most = MAX_TRIED
        self.stall_s = STALL_S
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()
        self._status: dict = {"state": "idle"}
        self._cands: dict[str, dict] = {}
        self.applied: dict | None = None

    # ------------------------------------------------------------ status

    def status(self) -> dict:
        with self._lock:
            st = json.loads(json.dumps(self._status))
        if st.get("state") == "running":
            st["elapsed_s"] = round(_now() - st["started"], 1)
            done, total = st.get("done", 0), st.get("total", 0)
            share = st.get("progress", 0.0)
            if share > 0.02:
                st["eta_s"] = round(st["elapsed_s"] * (1 - share) / share)
            elif total:
                st["eta_s"] = round(total * self._guess_trial_s())
            st["done"] = done
        st["applied"] = self.applied
        return st

    def _guess_trial_s(self) -> float:
        return self.seconds / 4.0          # about 4x real time on the weak PC

    def running(self) -> bool:
        with self._lock:
            return self._status.get("state") in ("starting", "running")

    def _set(self, **kw) -> None:
        with self._lock:
            self._status.update(kw)

    # ------------------------------------------------------------ start / cancel

    def start(self, *, venue, layout: str, analysis: dict, people: int, event_id: str, mode: str,
              level: str | None, max_people: int) -> dict:
        if self.running():
            raise RuntimeError("Suggested layouts are already being worked out. Wait, or cancel them first.")
        self._cancel.clear()
        with self._lock:
            self._status = {"state": "starting", "event_id": event_id, "mode": mode, "layout": layout,
                            "venue": venue.name, "people": people, "level": level, "max_people": max_people,
                            "trial": {"seconds": self.seconds, "warmup_s": self.warmup, "seeds": list(self.seeds)},
                            "started": _now(), "done": 0, "total": 0, "progress": 0.0,
                            "current": "Finding candidate layouts…", "suggestions": [], "tried": [],
                            "baseline": None, "error": None}
            self._cands = {}
        plan = plan_of(venue)
        base_folder = self.store.folder(layout)
        self._thread = threading.Thread(target=self._work, args=(plan, analysis, layout, base_folder, people),
                                        name="layout-suggest", daemon=True)
        self._thread.start()
        return self.status()

    def cancel(self) -> dict:
        self._cancel.set()
        self._kill()
        if self.running():
            self._set(state="cancelled", current="Cancelled.")
        return self.status()

    def close(self) -> None:
        self._cancel.set()
        self._kill()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def _kill(self) -> None:
        p = self._proc
        if p is not None and p.poll() is None:
            try:
                p.kill()
            except OSError:
                pass

    # ------------------------------------------------------------ the job (worker thread)

    def _work(self, plan, analysis, layout, base_folder, people) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="locus-suggest-"))
        try:
            cands = candidates(plan, analysis, base=layout, most=self.most)
            if self._cancel.is_set():
                return
            if not cands:
                self._set(state="done", progress=1.0, current="No candidate layout passed the checks.")
                return
            runs = [{"key": "base", "folder": str(base_folder)}]
            for c in cands:
                folder = tmp / c.key
                res = self.store.write_to(folder, c.payload, title=f"Suggestion {c.key}")
                if res["errors"]:                       # never: candidates passed check already
                    log.warning("Suggestion %s refused: %s", c.key, res["errors"])
                    continue
                runs.append({"key": c.key, "folder": str(folder)})
                self._cands[c.key] = c.to_json()
            job = {"runs": runs, "people": people, "seconds": self.seconds, "warmup": self.warmup,
                   "seeds": list(self.seeds), "density_every_s": DENSITY_EVERY_S}
            job_path = tmp / "job.json"
            job_path.write_text(json.dumps(job), encoding="utf-8")
            total = len(runs) * len(self.seeds)
            self._set(state="running", total=total, current=f"Testing {len(cands)} candidate layouts…",
                      tried=[dict(c.to_json(), layout=None) for c in cands])
            results = self._run_child(job_path, tmp, total)
            if self._cancel.is_set():
                return
            self._finish(results)
        except Exception as error:  # noqa: BLE001 - shown to the organizer
            log.exception("Suggested layouts failed")
            self._set(state="error", error=f"Suggested layouts failed: {error}", current="Failed.")
        finally:
            self._proc = None
            shutil.rmtree(tmp, ignore_errors=True)

    def _command(self, job_path: Path) -> list[str]:
        if self.cmd is not None:
            return [part.replace("{job}", str(job_path)) for part in self.cmd]
        return [sys.executable, str(SCRIPT), str(job_path), "--exit-on-stdin-eof"]

    def _run_child(self, job_path: Path, tmp: Path, total: int) -> dict[str, list[dict]]:
        kw: dict = {}
        if os.name == "nt":
            kw["creationflags"] = subprocess.BELOW_NORMAL_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW
        else:
            kw["preexec_fn"] = lambda: os.nice(10)          # noqa: PLW1509 - the live stream comes first
        err = open(tmp / "child.log", "wb")
        try:
            self._proc = subprocess.Popen(self._command(job_path), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          stderr=err, cwd=str(ROOT), **kw)
            results: dict[str, list[dict]] = {}
            done = 0
            heard = [time.monotonic()]
            stalled = threading.Event()

            def watchdog(proc=self._proc):
                while proc.poll() is None:
                    if time.monotonic() - heard[0] > self.stall_s:
                        stalled.set()
                        proc.kill()
                        return
                    time.sleep(1.0)
            threading.Thread(target=watchdog, name="layout-suggest-watchdog", daemon=True).start()
            names = {k: c["title"] for k, c in self._cands.items()}
            order = ["base"] + list(self._cands)
            for raw in self._proc.stdout:
                heard[0] = time.monotonic()
                if self._cancel.is_set():
                    break
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                if "start" in msg:
                    key = msg["start"]
                    what = ("the layout as it is" if key == "base"
                            else f"suggestion {order.index(key)} of {len(order) - 1} ({names.get(key, key)})")
                    self._set(current=f"Testing {what} · seed {msg['seed']} · trial {msg['i'] + 1} of {msg['n']}")
                elif "progress" in msg:
                    self._set(progress=float(msg["progress"]))
                elif "done" in msg:
                    results.setdefault(msg["done"], []).append(msg)
                    done += 1
                    self._set(done=done, progress=done / total)
                elif "error" in msg:
                    log.warning("Trial %s seed %s failed: %s", msg["error"], msg.get("seed"), msg.get("message"))
                    done += 1
                    self._set(done=done)
            self._proc.wait(timeout=30)
        finally:
            err.close()
            self._kill()
        if stalled.is_set() and not self._cancel.is_set():
            raise RuntimeError(f"the trials stopped answering for {self.stall_s:.0f} s and were stopped.")
        if not self._cancel.is_set() and "base" not in results:
            tail = (tmp / "child.log").read_text(encoding="utf-8", errors="replace")[-400:]
            raise RuntimeError(f"the trial of the layout as it is did not finish. {tail.strip()}".strip())
        return results

    def _finish(self, results: dict[str, list[dict]]) -> None:
        base = mean_runs(results["base"])
        tried = []
        for key, c in self._cands.items():
            if key in results:
                tried.append({"key": key, "result": mean_runs(results[key])})
        top = rank(tried, base)
        out = []
        for n, r in enumerate(top, start=1):
            c = self._cands[r["key"]]
            out.append(dict(c, n=n, score=r["score"], before=base, after=r["result"]))
        by_key = {t["key"]: t for t in tried}
        with self._lock:
            self._status.update(state="done", progress=1.0, baseline=base, suggestions=out,
                                tried=[dict(c, layout=None, result=by_key.get(k, {}).get("result"))
                                       for k, c in self._cands.items()],
                                finished=_now(),
                                current=(f"{len(out)} suggested layout{'s' if len(out) != 1 else ''} beat the layout "
                                         f"as it is." if out else "None of the tried layouts beat the layout as it "
                                         "is."))

    # ------------------------------------------------------------ use one

    def suggestion(self, n: int) -> dict:
        with self._lock:
            if self._status.get("state") != "done":
                raise LookupError("There are no suggested layouts yet.")
            for s in self._status.get("suggestions") or []:
                if s["n"] == n:
                    return json.loads(json.dumps(s))
        raise LookupError(f"There is no suggestion {n}.")

    def name_for(self, day: str | None = None) -> str:
        """suggested-<date>-<n>: the next free n for today."""
        day = day or time.strftime("%Y-%m-%d")
        k = 1
        while self.store.exists(f"suggested-{day}-{k}"):
            k += 1
        return f"suggested-{day}-{k}"
