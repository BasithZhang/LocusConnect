"""The live crowd simulator (scripts/live_sim.py) as a child process of the fog node (spec 7.2-7.3).

`SimProcess` starts, stops and watches one child. It runs when the demo is in Simulation mode, or in Real-time with the
simulated source on (`sync`). The child gets a stdin pipe and `--exit-on-stdin-eof`: when the fog node dies, the pipe
closes and the simulator exits too, so it never outlives the fog node.

LOCUSCONNECT_SIM_CMD overrides the command: a JSON list of strings, or a plain string split like a shell would;
"{url}", "{people}" and "{prefix}" (the run's tag id prefix) in it are filled in (it does not get `--no-noise`). LOCUSCONNECT_SIM_CMD=off never starts a child (status "stopped",
reason "disabled"); the test suite sets it. This module never imports jupedsim, it only looks for it.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
LIVE_SIM = ROOT / "scripts" / "live_sim.py"
STOP_WAIT_S = 3.0
MISSING_REASON = "Install requirements-sim.txt"


def default_url() -> str:
    port = os.environ.get("LOCUSCONNECT_PORT") or "8000"
    return f"ws://127.0.0.1:{port}/ws/positions/ingest"


def _split(text: str) -> list[str]:
    if os.name != "nt":
        return shlex.split(text)
    parts = shlex.split(text, posix=False)          # keep Windows backslashes; drop the quotes it leaves on
    return [p[1:-1] if len(p) >= 2 and p[0] == p[-1] and p[0] in "\"'" else p for p in parts]


_BASE36 = "0123456789abcdefghijklmnopqrstuvwxyz"


def _base36(n: int) -> str:
    out = ""
    while n:
        n, r = divmod(n, 36)
        out = _BASE36[r] + out
    return out or "0"


class SimProcess:
    def __init__(self, url: str, cmd: list[str] | None = None):
        self.url = url
        self.cmd = cmd
        self.proc: subprocess.Popen | None = None
        self.people = 0
        self.error = ""          # why the last start failed (the command could not be run)
        self.venue_dir: Path | None = None   # the layout the crowd walks in (Edit layout); None: the classroom
        self._run = 0            # last run number: tag ids differ for every child, even across fog node restarts

    # ------------------------------------------------------------ command

    def _override(self) -> list[str] | str | None:
        """The command template, "off", or None for the default command."""
        if self.cmd is not None:
            return list(self.cmd)
        text = os.environ.get("LOCUSCONNECT_SIM_CMD", "").strip()
        if not text:
            return None
        if text.lower() == "off":
            return "off"
        if text.startswith("["):
            try:
                value = json.loads(text)
            except ValueError as error:
                raise ValueError(f"LOCUSCONNECT_SIM_CMD is not valid JSON: {error}") from error
            if not isinstance(value, list) or not value or not all(isinstance(v, str) for v in value):
                raise ValueError("LOCUSCONNECT_SIM_CMD must be a JSON list of strings")
            return value
        return _split(text)

    def next_prefix(self) -> str:
        """A tag id prefix no earlier child used: "S" + the start time in base 36 (kept increasing) + "-".
        Ids are at most 11 characters (the ingest limit is 32) and never look like TEST# tags."""
        self._run = max(self._run + 1, int(time.time()))
        return f"S{_base36(self._run)}-"

    def command(self, people: int, prefix: str = "S", noise: bool = True) -> list[str] | None:
        """The command line for `people` people (`--no-noise` when noise is off); None when starting is disabled."""
        template = self._override()
        if template == "off":
            return None
        if template is None:
            cmd = [sys.executable, str(LIVE_SIM), "--url", self.url, "--people", str(people), "--tag-prefix", prefix,
                   "--exit-on-stdin-eof"]
            if self.venue_dir is not None:
                cmd += ["--venue-dir", str(self.venue_dir)]
            return cmd if noise else cmd + ["--no-noise"]
        return [part.replace("{url}", self.url).replace("{people}", str(people)).replace("{prefix}", prefix)
                for part in template]

    def _blocked(self) -> dict | None:
        """Why no child can start, as a status, or None."""
        try:
            template = self._override()
        except ValueError as error:
            return {"status": "stopped", "reason": str(error), "people": 0}
        if template == "off":
            return {"status": "stopped", "reason": "disabled", "people": 0}
        if template is None and importlib.util.find_spec("jupedsim") is None:
            return {"status": "missing", "reason": MISSING_REASON, "people": 0}
        return None

    # ------------------------------------------------------------ control

    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self, people: int, noise: bool = True) -> None:
        """Start the child unless it is already running (or disabled, or JuPedSim is missing)."""
        if self.running() or self._blocked() is not None:
            return
        self._drop()
        try:
            self.proc = subprocess.Popen(self.command(people, self.next_prefix(), noise), stdin=subprocess.PIPE, cwd=ROOT)
        except OSError as error:
            self.error = f"Could not start the simulator: {error}"
            return
        self.error = ""
        self.people = people

    def stop(self) -> None:
        """Close the child's stdin (it exits by itself), terminate it, and kill it if it lingers past 3 s."""
        proc, self.proc = self.proc, None
        self.people = 0
        self.error = ""
        if proc is None:
            return
        try:
            if proc.stdin is not None:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=STOP_WAIT_S)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=STOP_WAIT_S)
        except OSError:
            pass

    def restart(self, people: int, noise: bool = True) -> None:
        self.stop()
        self.start(people, noise)

    def sync(self, hub: Any) -> None:
        """Run the child exactly when the hub needs simulated positions: Simulation, or Real-time with simulated on."""
        wanted = hub.mode == "simulation" or (hub.mode == "realtime" and bool(hub.sources.get("simulated")))
        if wanted:
            self.start(hub.people, getattr(hub, "noise", True))
        elif self.proc is not None:
            self.stop()

    def _drop(self) -> None:
        """Forget an exited child (closing its pipe)."""
        if self.proc is not None:
            if self.proc.stdin is not None:
                try:
                    self.proc.stdin.close()
                except OSError:
                    pass
            self.proc = None

    # ------------------------------------------------------------ status

    def status(self) -> dict:
        """{"status": "running" | "stopped" | "missing", "reason": str, "people": int}; polls the child."""
        if self.proc is not None:
            code = self.proc.poll()
            if code is None:
                return {"status": "running", "reason": "", "people": self.people}
            return {"status": "stopped", "reason": f"Simulator exited with code {code}", "people": 0}
        blocked = self._blocked()
        if blocked is not None:
            return blocked
        return {"status": "stopped", "reason": self.error, "people": 0}
