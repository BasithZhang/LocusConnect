"""Live demo recordings in a real browser: Record, Stop and name in the Live demo, then the recording shows in Venue
replay, plays, Analyse this run opens with per-intention outcomes, and Delete removes it. No data/ needed."""
import json
import os
import socket
import threading
import time
import urllib.request

import pytest
import uvicorn

from backend import venue as venue_mod
from backend.app import create_app


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("recordings-ui")
    keys = ("LOCUSCONNECT_SIM_CMD", "LOCUSCONNECT_ATTENDEE_DIR", "LOCUSCONNECT_RECORDINGS_DIR")
    saved = {k: os.environ.get(k) for k in keys}
    os.environ.update(LOCUSCONNECT_SIM_CMD="off", LOCUSCONNECT_ATTENDEE_DIR=str(tmp / "attendee"),
                      LOCUSCONNECT_RECORDINGS_DIR=str(tmp / "recordings"))
    mp = pytest.MonkeyPatch()
    mp.setattr(venue_mod, "VENUE_DIR", tmp / "no-venues")           # recordings only, like a checkout without data/
    venue_mod._CACHE.clear()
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
    yield f"http://127.0.0.1:{port}", tmp / "recordings"
    srv.should_exit = True
    th.join(timeout=15)
    mp.undo()
    venue_mod._CACHE.clear()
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


def crowd(base, seconds):
    """Four simulated people walking slowly across the room, two browsers and two goal-directed."""
    end, i = time.time() + seconds, 0
    while time.time() < end:
        people = [(f"S{k}", 1.5 + 0.05 * i + k, 3.0 + 0.3 * k, "browser" if k < 2 else "goal") for k in range(4)]
        post(f"{base}/api/positions/ingest", {"source": "live-sim", "kind": "simulated",
                                              "positions": [{"tag": t, "x": x, "y": y} for t, x, y, _ in people]})
        post(f"{base}/api/positions/ingest", {"source": "live-sim", "kind": "truth",
                                              "positions": [{"tag": t, "x": x, "y": y, "intent": it}
                                                            for t, x, y, it in people]})
        i += 1
        time.sleep(0.15)


def test_record_stop_name_then_replay_analyse_and_delete(server, page):
    base, rec_dir = server
    page.goto(base + "/#demo")
    page.locator("#demo-tab-analysis").click()           # Record sits with the run controls in the Analysis tab
    page.wait_for_selector("#demo-rec")
    assert page.locator("#demo-rec").inner_text().strip() == "● Record"
    assert not page.locator("#demo-rec-ind").is_visible()
    page.click("#demo-rec")
    page.wait_for_selector("#demo-rec-ind:visible")
    crowd(base, 3.0)
    page.wait_for_function("() => /REC 00:0[2-9]/.test(document.getElementById('demo-rec-ind').textContent)")
    assert "Stop" in page.locator("#demo-rec").inner_text()

    answers = iter(["Not Valid!", "ui_rec"])
    page.on("dialog", lambda d: d.accept(next(answers)) if d.type == "prompt" else d.accept())
    page.click("#demo-rec")
    page.wait_for_function("() => /Saved/.test(document.getElementById('demo-feedback').textContent)")
    assert (rec_dir / "ui_rec" / "meta.json").exists()
    page.wait_for_function("() => document.getElementById('demo-rec').textContent.trim() === '● Record'"
                           " && document.getElementById('demo-rec-ind').hidden")

    page.goto(base + "/#venue")
    page.wait_for_function("() => [...document.querySelectorAll('#venue-location option')]"
                           ".some(o => o.value === 'Live demo recording')")
    page.select_option("#venue-location", "Live demo recording")
    page.wait_for_function("() => window.LocusVenue.state() && window.LocusVenue.state().run === 'rec-ui_rec'"
                           " && window.LocusVenue.map() && window.LocusVenue.map().run === 'rec-ui_rec'")
    assert page.locator("#venue-map .booth").count() >= 1           # the classroom's booths drawn as polygons
    assert "Live demo recording" in page.locator("#venue-map-sub").inner_text()
    page.select_option("#venue-speed", "1")
    page.click("#venue-start")
    page.wait_for_function("() => window.LocusVenue.state().t > 0.4")
    assert page.locator("#venue-rec-delete").is_visible()

    page.click("#venue-analyse")
    page.wait_for_selector("#va-suggestions li", timeout=20000)
    text = page.locator("#venue-analysis").inner_text()
    assert "Browser / looker" in text and "Goal-directed" in text

    page.click("#venue-rec-delete")                                  # confirm() is accepted by the handler above
    page.wait_for_function("() => ![...document.querySelectorAll('#venue-location option')]"
                           ".some(o => o.value === 'Live demo recording')")
    assert not (rec_dir / "ui_rec").exists()
