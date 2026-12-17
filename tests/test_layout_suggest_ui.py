"""Suggested layouts in a real browser: Stop & analyse -> progress -> up to 3 cards -> Preview on map -> Use this layout.
The trial child is a stand-in (tests/test_layout_suggest.py FAKE_CHILD, a little slowed down): the real trials take
minutes; scripts/layout_suggest.py has its own test."""
import os
import socket
import sys
import threading
import time

import pytest
import uvicorn

from backend.app import create_app
from test_ffwd_ui import crowd
from test_layout_suggest import FAKE_CHILD


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("suggest-ui")
    keys = ("LOCUSCONNECT_SIM_CMD", "LOCUSCONNECT_ATTENDEE_DIR", "LOCUSCONNECT_LAYOUTS_DIR")
    saved = {k: os.environ.get(k) for k in keys}
    os.environ.update(LOCUSCONNECT_SIM_CMD="off", LOCUSCONNECT_ATTENDEE_DIR=str(tmp / "attendee"),
                      LOCUSCONNECT_LAYOUTS_DIR=str(tmp / "layouts"))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app = create_app(evaluation_dir=tmp / "evaluation")
    fake = tmp / "fake_child.py"
    fake.write_text(FAKE_CHILD.replace("flush=True)\n        i += 1", "flush=True)\n        __import__('time').sleep(0.3)"
                                                                     "\n        i += 1"), encoding="utf-8")
    app.state.suggest.cmd = [sys.executable, str(fake), "{job}"]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    deadline = time.time() + 30
    while not srv.started and time.time() < deadline:
        time.sleep(0.05)
    assert srv.started
    yield f"http://127.0.0.1:{port}", app
    srv.should_exit = True
    th.join(timeout=15)
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def test_suggest_preview_and_use(server, page):
    base, app = server
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.goto(f"{base}/#demo")
    page.locator("#demo-tab-analysis").click()
    page.locator("#demo-stop-analyse").wait_for(state="visible", timeout=15000)
    crowd(base)
    page.once("dialog", lambda d: d.accept())
    page.locator("#demo-stop-analyse").click()
    view = page.locator("#an-view")
    view.wait_for(state="visible", timeout=10000)
    sec = page.locator("#an-sugg")
    assert "Suggested layouts" in sec.inner_text()
    page.locator("#an-sugg .sg-progress").wait_for(state="visible", timeout=10000)      # starts at once, with progress
    page.locator("#an-sugg .sg-card").first.wait_for(state="visible", timeout=30000)
    cards = page.locator("#an-sugg .sg-card")
    assert 1 <= cards.count() <= 3
    first = cards.first
    text = first.inner_text().lower()
    for part in ("People in the room", "Door queue", "Doors jammed", "Stuck in an aisle", "Peak density", "Now",
                 "Suggested", "better"):
        assert part.lower() in text, part
    assert first.locator("svg.sg-map").count() == 1 and first.locator(".sg-moves li").count() >= 1
    assert page.evaluate("LocusHelp.untitledControls()") == []

    # preview: the analysis closes and the suggestion is drawn over the live map
    first.locator("[data-sg='preview']").click()
    view.wait_for(state="hidden", timeout=3000)
    page.locator("#sg-banner").wait_for(state="visible", timeout=3000)
    assert page.locator("#demo-l-suggest .sg-p-table").count() == len(app.state.attendee.venue.booths)
    assert page.locator("#demo-l-suggest .lx-door-g").count() >= 1
    page.locator("#sg-banner-close").click()
    assert page.locator("#demo-l-suggest > *").count() == 0 and page.locator("#sg-banner").is_hidden()

    # use it from the analysis: saved as suggested-<date>-1, the live map switches to it
    page.locator("#demo-see-analysis").click()
    view.wait_for(state="visible", timeout=5000)
    page.locator("#an-sugg .sg-card").first.wait_for(state="visible", timeout=5000)
    doors_before = len(app.state.attendee.venue.doors)
    want = app.state.suggest.status()["suggestions"][0]["layout"]["doors"]
    page.once("dialog", lambda d: d.accept())
    page.locator("#an-sugg .sg-card").first.locator("[data-sg='use']").click()
    page.wait_for_function("document.getElementById('demo-feedback') && /suggested-/.test(document.getElementById('demo-feedback').textContent)",
                           timeout=10000)
    name = f"suggested-{time.strftime('%Y-%m-%d')}-1"
    assert app.state.attendee.layout == name
    assert [d.role for d in app.state.attendee.venue.doors] == [d["role"] for d in want]
    page.wait_for_function(f"document.querySelectorAll('#demo-l-base .lx-door-g').length === {len(want)}", timeout=10000)
    assert doors_before >= 1

    # run on it and analyse again: the analysis compares with the run before the change
    page.wait_for_timeout(500)
    crowd(base)
    page.once("dialog", lambda d: d.accept())
    page.locator("#demo-tab-analysis").click()
    page.locator("#demo-stop-analyse").click()
    view.wait_for(state="visible", timeout=10000)
    page.locator("#sg-compare").wait_for(state="visible", timeout=10000)
    assert "Against the run before the change" in page.locator("#sg-compare").inner_text()
    assert "% of the run" in page.locator("#sg-compare").inner_text()
