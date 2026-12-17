"""Fast-forward and Stop & analyse in a real browser: the speed buttons, then Stop & analyse opens the analysis."""
import json
import os
import socket
import threading
import time
import urllib.request

import pytest
import uvicorn

from backend.app import create_app


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("ffwd-ui")
    keys = ("LOCUSCONNECT_SIM_CMD", "LOCUSCONNECT_ATTENDEE_DIR")
    saved = {k: os.environ.get(k) for k in keys}
    os.environ.update(LOCUSCONNECT_SIM_CMD="off", LOCUSCONNECT_ATTENDEE_DIR=str(tmp / "attendee"))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app = create_app(evaluation_dir=tmp / "evaluation")
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    deadline = time.time() + 30
    while not srv.started and time.time() < deadline:
        time.sleep(0.05)
    assert srv.started
    yield f"http://127.0.0.1:{port}"
    srv.should_exit = True
    th.join(timeout=15)
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def post(url, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"},
                                 method="POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def crowd(base, seconds=2.0):
    """A few simulated people standing in the aisle between EdgeMind AI and Startup Alley."""
    spots = [(2.2, 2.9), (2.4, 3.1), (2.25, 3.3)]
    end = time.time() + seconds
    while time.time() < end:
        for kind in ("truth", "simulated"):
            post(f"{base}/api/positions/ingest", {"source": "live-sim", "kind": kind, "positions": [
                {"tag": f"S{i}", "x": x, "y": y, **({"intent": "browser"} if kind == "truth" else {})}
                for i, (x, y) in enumerate(spots)]})
        time.sleep(0.2)


def test_speed_buttons_then_stop_and_analyse(server, page):
    base = server
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.goto(f"{base}/#demo")
    page.locator("#demo-tab-analysis").click()           # the run controls live in the side panel's Analysis tab
    page.locator("#demo-speed [data-speed='5']").wait_for(state="visible", timeout=15000)
    assert page.locator("#demo-stop-analyse").is_visible()
    assert page.locator("#demo-speed [data-speed='1']").get_attribute("aria-pressed") == "true"

    page.locator("#demo-speed [data-speed='5']").click()
    page.wait_for_function("document.querySelector('#demo-speed [data-speed=\"5\"]').getAttribute('aria-pressed') === 'true'"
                           " && !document.getElementById('demo-speed-chip').hidden", timeout=5000)
    assert "×5" in page.locator("#demo-speed-chip").inner_text()     # no simulator here: waiting for its clock
    page.wait_for_timeout(2500)                                        # past the click's pending window: from frames
    assert page.locator("#demo-speed [data-speed='5']").get_attribute("aria-pressed") == "true"
    assert page.evaluate("LocusHelp.untitledControls()") == []

    crowd(base)
    page.once("dialog", lambda d: d.accept())
    page.locator("#demo-stop-analyse").click()
    view = page.locator("#an-view")
    view.wait_for(state="visible", timeout=10000)
    text = view.inner_text()
    for part in ("Analysis", "Suggestions", "Bottlenecks", "Stuck and near-stuck spots", "Booths that blocked each other",
                 "Crowded time", "What each kind of visitor got"):
        assert part in text, part
    assert view.locator("svg.an-map").count() == 1
    assert "/reports/event/simulation/" in view.locator("#an-report").get_attribute("href")
    page.wait_for_function("document.querySelector('#demo-speed [data-speed=\"1\"]').getAttribute('aria-pressed') === 'true'",
                           timeout=5000)                                # Stop & analyse puts the speed back to x1

    page.keyboard.press("Escape")
    view.wait_for(state="hidden", timeout=3000)
    page.wait_for_function("!document.getElementById('demo-ended').hidden", timeout=5000)
    page.locator("#demo-see-analysis").click()                          # reopen from the ended banner
    view.wait_for(state="visible", timeout=5000)
    page.locator("#an-close").click()
    view.wait_for(state="hidden", timeout=3000)
