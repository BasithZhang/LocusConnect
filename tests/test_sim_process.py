"""Live simulator child process run by the fog node (backend/sim_process.py, spec 7.2-7.3)."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import backend.sim_process as sim_process
from backend.app import create_app
from backend.sim_process import SimProcess

ROOT = Path(__file__).resolve().parent.parent
SLEEP = [sys.executable, "-c", "import time; time.sleep(60)"]
EXIT_3 = [sys.executable, "-c", "import sys; sys.exit(3)"]
URL = "ws://127.0.0.1:9/ws/positions/ingest"


def wait_for(pred, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.05)
    return pred()


@pytest.fixture
def fake_sim_cmd(monkeypatch):
    monkeypatch.setenv("LOCUSCONNECT_SIM_CMD", json.dumps(SLEEP))


@pytest.fixture
def fake_sim_cmd_exit_3(monkeypatch):
    monkeypatch.setenv("LOCUSCONNECT_SIM_CMD", json.dumps(EXIT_3))


@pytest.fixture
def app(tmp_path):
    return create_app(evaluation_dir=tmp_path / "evaluation", attendee_dir=tmp_path / "attendee")


def control(client, **body):
    r = client.post("/api/demo/control", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def snap_sim(client, app):
    return client.portal.call(app.state.demo_stream.frame)["sim"]


# ---------------------------------------------------------------- SimProcess on its own

def test_start_stop_restart(fake_sim_cmd):
    sim = SimProcess(URL)
    assert sim.status() == {"status": "stopped", "reason": "", "people": 0}
    sim.start(7)
    try:
        assert sim.status() == {"status": "running", "reason": "", "people": 7}
        first = sim.proc
        sim.start(9)                      # already running: no second child
        assert sim.proc is first
        sim.restart(12)
        assert sim.proc is not first and first.poll() is not None
        assert sim.status()["people"] == 12
    finally:
        sim.stop()
    assert sim.status() == {"status": "stopped", "reason": "", "people": 0}
    assert sim.proc is None


def test_crash_reported(fake_sim_cmd_exit_3):
    sim = SimProcess(URL)
    sim.start(5)
    assert wait_for(lambda: sim.status()["status"] == "stopped")
    st = sim.status()
    assert "3" in st["reason"] and st["people"] == 0
    sim.stop()


def test_missing_jupedsim_reported(monkeypatch):
    monkeypatch.delenv("LOCUSCONNECT_SIM_CMD")
    monkeypatch.setattr(sim_process.importlib.util, "find_spec", lambda name: None)
    sim = SimProcess(URL)
    sim.start(25)
    assert sim.proc is None
    assert sim.status() == {"status": "missing", "reason": "Install requirements-sim.txt", "people": 0}


def test_disabled_by_env(monkeypatch):
    monkeypatch.setenv("LOCUSCONNECT_SIM_CMD", "off")
    sim = SimProcess(URL)
    sim.start(25)
    assert sim.proc is None
    assert sim.status() == {"status": "stopped", "reason": "disabled", "people": 0}


def test_default_command(monkeypatch):
    monkeypatch.delenv("LOCUSCONNECT_SIM_CMD")
    cmd = SimProcess(URL).command(17)
    assert cmd[0] == sys.executable
    assert Path(cmd[1]) == ROOT / "scripts" / "live_sim.py"
    assert cmd[cmd.index("--url") + 1] == URL
    assert cmd[cmd.index("--people") + 1] == "17"
    assert "--exit-on-stdin-eof" in cmd


def test_noise_off_adds_the_flag(monkeypatch):
    monkeypatch.delenv("LOCUSCONNECT_SIM_CMD", raising=False)
    sim = SimProcess(URL)
    assert "--no-noise" not in sim.command(5)
    assert sim.command(5, "S", noise=False)[-1] == "--no-noise"
    seen = []
    monkeypatch.setattr(sim_process.subprocess, "Popen", lambda cmd, **kw: seen.append(cmd) or _FakeProc())
    monkeypatch.setattr(sim_process.importlib.util, "find_spec", lambda name: object())
    sim.start(5, noise=False)
    assert seen[0][-1] == "--no-noise"


class _FakeProc:
    stdin = None

    def poll(self):
        return None


def test_command_override_forms(monkeypatch):
    monkeypatch.setenv("LOCUSCONNECT_SIM_CMD", json.dumps(["py", "x.py", "--n", "{people}", "--u", "{url}"]))
    assert SimProcess(URL).command(4) == ["py", "x.py", "--n", "4", "--u", URL]
    monkeypatch.setenv("LOCUSCONNECT_SIM_CMD", 'py "my script.py" --people {people}')
    assert SimProcess(URL).command(3) == ["py", "my script.py", "--people", "3"]
    assert SimProcess(URL, cmd=["a", "{people}"]).command(2) == ["a", "2"]


def test_default_url(monkeypatch):
    monkeypatch.delenv("LOCUSCONNECT_PORT", raising=False)
    assert sim_process.default_url() == "ws://127.0.0.1:8000/ws/positions/ingest"
    monkeypatch.setenv("LOCUSCONNECT_PORT", "8011")
    assert sim_process.default_url() == "ws://127.0.0.1:8011/ws/positions/ingest"


# ---------------------------------------------------------------- wired into the fog node

def test_starts_and_stops_with_mode(fake_sim_cmd, app):
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        sim = app.state.attendee_sim
        assert sim.status()["status"] == "running"          # default mode is simulation: started at startup
        assert snap_sim(client, app) == {"status": "running", "reason": "", "people": 25}
        proc = sim.proc
        control(client, action="mode", mode="realtime")     # realtime, actual only
        assert proc.poll() is not None
        assert snap_sim(client, app)["status"] == "stopped"
        control(client, action="sources", actual=True, simulated=True)
        assert snap_sim(client, app)["status"] == "running"
        control(client, action="people", n=9)               # pushed as a command; status follows
        assert snap_sim(client, app)["people"] == 9
        control(client, action="sources", actual=True, simulated=False)
        assert snap_sim(client, app)["status"] == "stopped"
        control(client, action="mode", mode="simulation")
        assert snap_sim(client, app) == {"status": "running", "reason": "", "people": 9}
        proc = sim.proc
    assert proc.poll() is not None                          # lifespan shutdown stopped the child
    assert sim.proc is None


def test_crash_shows_in_snapshot_and_sim_restart(fake_sim_cmd_exit_3, app, monkeypatch):
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        sim = app.state.attendee_sim
        assert wait_for(lambda: sim.status()["status"] == "stopped")
        st = snap_sim(client, app)
        assert st["status"] == "stopped" and "3" in st["reason"]
        monkeypatch.setenv("LOCUSCONNECT_SIM_CMD", json.dumps(SLEEP))
        body = control(client, action="sim_restart")
        assert body["mode"] == "simulation"
        assert snap_sim(client, app) == {"status": "running", "reason": "", "people": 25}


def test_realtime_actual_works_without_simulator(monkeypatch, app):
    monkeypatch.setenv("LOCUSCONNECT_SIM_CMD", "off")
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        control(client, action="mode", mode="realtime")
        r = client.post("/api/positions/ingest",
                        json={"source": "kit", "kind": "actual", "positions": [{"tag": "A1", "x": 4.0, "y": 3.0}]})
        assert r.status_code == 200
        snap = client.portal.call(app.state.demo_stream.frame)
        assert snap["sim"] == {"status": "stopped", "reason": "disabled", "people": 0}
        assert [t["tag"] for t in snap["tags"]] == ["A1"]
        assert control(client, action="sim_restart")["mode"] == "realtime"   # no-op, no error


# ---------------------------------------------------------------- live_sim exits with its parent

@pytest.mark.skipif(importlib.util.find_spec("jupedsim") is None, reason="needs requirements-sim.txt")
def test_live_sim_exits_on_stdin_eof():
    proc = subprocess.Popen([sys.executable, str(ROOT / "scripts" / "live_sim.py"), "--url", URL, "--people", "2",
                             "--exit-on-stdin-eof"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, cwd=ROOT)
    try:
        time.sleep(1.0)
        assert proc.poll() is None        # running, retrying the unreachable fog node
        proc.stdin.close()
        assert proc.wait(timeout=15) is not None
    finally:
        if proc.poll() is None:
            proc.kill()


def test_every_run_gets_its_own_tag_prefix(monkeypatch):
    """I1: a restarted simulator must not reuse tag ids (the hub keeps trails and visits by tag)."""
    monkeypatch.delenv("LOCUSCONNECT_SIM_CMD")
    sim = SimProcess(URL)
    prefixes = [sim.next_prefix() for _ in range(5)]
    assert len(set(prefixes)) == 5
    for p in prefixes:
        assert p.startswith("S") and not p.startswith("TEST") and len(p) + 3 <= 32
    cmd = sim.command(3, prefixes[0])
    assert cmd[cmd.index("--tag-prefix") + 1] == prefixes[0]
    assert SimProcess(URL, cmd=["a", "{prefix}"]).command(1, "Sx-") == ["a", "Sx-"]
