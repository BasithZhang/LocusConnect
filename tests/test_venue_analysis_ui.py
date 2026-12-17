"""Venue replay analysis in a real browser (#venue): Analyse this run opens the panel; a replay that ends opens it by
itself; the report links work. A synthetic run (tests/venue_fixture.py) needs no data/; one test uses the real runs."""
import json
import os
import socket
import threading
import time
import urllib.request

import pytest
import uvicorn

from backend.app import create_app
from tests.data_marks import needs_data
from tests.venue_fixture import RUN_ID, make_run


def _serve(tmp, venue_dir=None):
    from backend import venue as venue_mod
    from backend import venue_analysis
    mp = pytest.MonkeyPatch()
    mp.setenv("LOCUSCONNECT_SIM_CMD", "off")
    mp.setenv("LOCUSCONNECT_ATTENDEE_DIR", str(tmp / "attendee"))
    if venue_dir is not None:
        mp.setattr(venue_mod, "VENUE_DIR", venue_dir)
    venue_mod._CACHE.clear()
    venue_analysis.clear_cache()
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

    def stop():
        srv.should_exit = True
        th.join(timeout=15)
        mp.undo()
        venue_mod._CACHE.clear()
        venue_analysis.clear_cache()
    return f"http://127.0.0.1:{port}", stop


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("venue-analysis-ui")
    make_run(tmp / "venues")
    base, stop = _serve(tmp, tmp / "venues")
    yield base
    stop()


def control(base, body):
    req = urllib.request.Request(base + "/api/venue/control", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def open_venue(page, base):
    page.goto(base + "/#venue")
    page.wait_for_function("() => window.LocusVenue && window.LocusVenue.state() && window.LocusVenue.map()")
    page.wait_for_selector("#venue-analyse")


def test_analyse_this_run_opens_the_panel(server, page):
    control(server, {"action": "reset"})
    open_venue(page, server)
    page.click("#venue-analyse")
    page.wait_for_selector("#va-suggestions li")
    panel = page.locator("#venue-analysis")
    assert panel.is_visible()
    text = panel.inner_text()
    assert "South lane" in text and "Bottlenecks" in text and "Stuck and near-stuck spots" in text
    assert page.locator("#venue-analysis .va-map .va-bn").count() >= 1
    assert page.locator("#venue-analysis .va-map .va-stuck").count() >= 1
    assert "no visitor types" in page.locator("#va-no-personas").inner_text()
    href = page.get_attribute("#va-report", "href")
    assert href == f"/reports/venue/{RUN_ID}.html"
    with urllib.request.urlopen(server + href, timeout=20) as r:
        assert "Venue run analysis" in r.read().decode()
    with urllib.request.urlopen(server + page.get_attribute("#va-dl-json", "href"), timeout=20) as r:
        assert "attachment" in r.headers["Content-Disposition"]
    page.click("#va-close")
    assert not panel.is_visible()


def test_panel_opens_when_the_replay_ends(server, page):
    control(server, {"action": "reset"})
    open_venue(page, server)
    assert not page.locator("#venue-analysis").is_visible()
    control(server, {"action": "loop", "loop": "off"})
    control(server, {"action": "speed", "speed": 10})
    control(server, {"action": "seek", "t": 58.0})
    control(server, {"action": "start"})
    page.wait_for_selector("#va-suggestions li", timeout=20000)
    assert page.locator("#venue-analysis").is_visible()


@needs_data("venues")
def test_real_run_analysis_panel(tmp_path_factory, page):
    base, stop = _serve(tmp_path_factory.mktemp("venue-analysis-real"))
    try:
        open_venue(page, base)
        page.click("#venue-analyse")
        page.wait_for_selector("#va-suggestions li", timeout=60000)
        assert page.locator("#venue-analysis .va-map").count() == 1
        assert page.locator("#venue-analysis .va-map rect").count() > 0
    finally:
        stop()
