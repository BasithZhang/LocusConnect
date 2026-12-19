"""Shared test setup."""
import os
import socket
import threading
import time
import urllib.request

import pytest
import uvicorn

from backend.app import create_app


@pytest.fixture(autouse=True)
def no_live_simulator(monkeypatch, tmp_path_factory):
    """Never spawn the real live crowd simulator from an app lifespan; tests that need a child set their own cmd.
    Attendee reports go to a temp folder, never data/: an app's shutdown now ends a live event and writes it."""
    monkeypatch.setenv("LOCUSCONNECT_SIM_CMD", "off")
    monkeypatch.setenv("LOCUSCONNECT_UWB_PORT", "off")     # no real kit's packets in a test
    if not os.environ.get("LOCUSCONNECT_ATTENDEE_DIR"):
        monkeypatch.setenv("LOCUSCONNECT_ATTENDEE_DIR", str(tmp_path_factory.getbasetemp() / "attendee-default"))
    if not os.environ.get("LOCUSCONNECT_RECORDINGS_DIR"):   # Live demo recordings: never the repo's recordings/
        monkeypatch.setenv("LOCUSCONNECT_RECORDINGS_DIR", str(tmp_path_factory.getbasetemp() / "recordings-default"))


LIVE_APPS: dict = {}   # base url -> the FastAPI app the module-scoped `server` fixture runs


# Browser UI tests (test_parts_ui.py, test_noise_switch_ui.py): one real server per module, one Chromium per module.
@pytest.fixture(scope="module")
def server(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("parts-ui")
    saved = {k: os.environ.get(k) for k in ("LOCUSCONNECT_SIM_CMD", "LOCUSCONNECT_ATTENDEE_DIR",
                                             "LOCUSCONNECT_RECORDINGS_DIR", "LOCUSCONNECT_UWB_PORT")}
    os.environ["LOCUSCONNECT_SIM_CMD"] = "off"
    os.environ["LOCUSCONNECT_UWB_PORT"] = "off"
    os.environ["LOCUSCONNECT_RECORDINGS_DIR"] = str(tmp / "recordings")
    os.environ["LOCUSCONNECT_ATTENDEE_DIR"] = str(tmp / "attendee")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app = create_app(evaluation_dir=tmp / "evaluation")
    LIVE_APPS[f"http://127.0.0.1:{port}"] = app   # browser tests that must change server state reach the app here
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    deadline = time.time() + 30
    while not srv.started and time.time() < deadline:
        time.sleep(0.05)
    assert srv.started, "the test server did not start"
    # The first /api/validation computes the results (about 46 s cold) and blocks the server; do it once, up front.
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/api/validation", timeout=180).read()
    except OSError:  # an error status still means the server answered (no data/ gives one)
        pass
    yield f"http://127.0.0.1:{port}"
    srv.should_exit = True
    thread.join(timeout=15)
    for key, value in saved.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


@pytest.fixture(scope="module")
def browser():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as pw:
        try:
            chromium = pw.chromium.launch()
        except Exception as error:  # no Chromium installed, sandbox refuses to launch, ...
            pytest.skip(f"Chromium cannot launch: {error}")
        yield chromium
        chromium.close()


@pytest.fixture
def page(browser):
    context = browser.new_context(viewport={"width": 1400, "height": 900})
    pg = context.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    yield pg
    context.close()
    assert errors == []
