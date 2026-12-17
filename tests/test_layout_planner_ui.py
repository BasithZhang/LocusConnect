"""Edit layout in a real browser: drag a booth, see the check, save under a name, switch the live crowd to it."""
import json
import os
import shutil
import socket
import threading
import time
import urllib.request
from pathlib import Path

import pytest
import uvicorn

from backend.app import create_app


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    """A server whose saved layouts go to a temp folder (never venues/)."""
    tmp = tmp_path_factory.mktemp("planner-ui")
    keys = ("LOCUSCONNECT_SIM_CMD", "LOCUSCONNECT_ATTENDEE_DIR", "LOCUSCONNECT_LAYOUTS_DIR")
    saved = {k: os.environ.get(k) for k in keys}
    os.environ.update(LOCUSCONNECT_SIM_CMD="off", LOCUSCONNECT_ATTENDEE_DIR=str(tmp / "attendee"),
                      LOCUSCONNECT_LAYOUTS_DIR=str(tmp / "layouts"))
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
    yield f"http://127.0.0.1:{port}", tmp / "layouts"
    srv.should_exit = True
    th.join(timeout=15)
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def get(url):
    with urllib.request.urlopen(url, timeout=10) as r:
        return json.loads(r.read())


def centre(locator):
    box = locator.bounding_box()
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def test_drag_save_and_switch(server, page):
    base, layouts = server
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.goto(f"{base}/#demo")
    page.locator("#demo-edit-layout").click()
    page.locator('#demo-l-plan [data-part="table"][data-id="chipcraft"]').wait_for(state="visible", timeout=10000)
    page.wait_for_function("document.querySelectorAll('#lp-issues li.lp-ok').length === 1", timeout=10000)
    assert page.locator("#demo-l-tags").is_hidden()                    # the live layers make way for the plan
    assert page.evaluate("LocusHelp.untitledControls()") == []

    # drag ChipCraft's table about 0.1 m to the right: the whole booth (table and visitor area) moves, snapped to 0.1 m
    table = page.locator('#demo-l-plan [data-part="table"][data-id="chipcraft"]')
    x, y = centre(table)
    floor = page.locator('#demo-l-plan [data-part="floor"]').bounding_box()
    px_per_m = floor["width"] / 9.0
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 0.05 * px_per_m, y, steps=3)
    page.mouse.move(x + 0.12 * px_per_m, y, steps=3)
    page.mouse.up()
    b = page.evaluate("LocusLayoutPlanner.plan.booths.find(b => b.id === 'chipcraft')")
    assert b["table"] == [5.3, 6.2, 6.9, 7.0] and b["area"] == [5.0, 5.2, 7.2, 6.2]
    page.wait_for_function("document.querySelector('#lp-issues li') && !document.querySelector('#lp-issues .lp-error')",
                           timeout=5000)

    # an overlap is shown in red and blocks saving
    page.evaluate("""() => { const p = LocusLayoutPlanner.plan;
        p.booths.find(b => b.id === 'roboforge').table = p.booths.find(b => b.id === 'edgemind').table.slice(); }""")
    page.locator("#lp-add").click()          # any edit re-checks; this also adds a booth in a free spot
    page.wait_for_selector("#lp-issues .lp-error", timeout=5000)
    assert page.locator("#lp-save").is_disabled()
    page.evaluate("""() => { const p = LocusLayoutPlanner.plan;
        p.booths.find(b => b.id === 'roboforge').table = [0, 4.6, 0.8, 6.2]; }""")
    page.locator("#lp-name").fill("Brand new booth")
    page.wait_for_function("!document.querySelector('#lp-issues .lp-error')", timeout=5000)

    page.locator("#lp-save-name").fill("ui-plan")
    page.locator("#lp-save").click()
    page.wait_for_function("document.getElementById('demo-feedback').textContent.includes('Saved as ui-plan')", timeout=5000)
    assert (layouts / "ui-plan" / "booths.json").exists()
    saved = json.loads((layouts / "ui-plan" / "booths.json").read_text(encoding="utf-8"))["booths"]
    assert saved["chipcraft"]["table"] == [5.3, 6.2, 6.9, 7.0]
    assert any(v["name"] == "Brand new booth" for v in saved.values())

    page.locator("#lp-layout").select_option("ui-plan")
    page.locator("#lp-switch").click()
    page.wait_for_function("document.getElementById('demo-feedback').textContent.includes('now uses ui-plan')", timeout=5000)
    assert get(f"{base}/api/layouts")["active"] == "ui-plan"
    page.wait_for_function("document.getElementById('demo-map-sub').textContent.includes('Plan ui-plan')", timeout=5000)
    assert page.locator("#lp-panel").is_hidden()
    assert page.locator('#demo-l-furniture [data-booth]').count() == 8


def test_legacy_desk_layout_renders_the_stage(server, page):
    """A layout saved before the rename (room.json with "desk", no "stage") opens, and the map draws it as the Stage."""
    base, layouts = server
    folder = layouts / "old-desk"
    shutil.copytree(Path(__file__).resolve().parents[1] / "venues" / "classroom_9x7", folder)
    room = json.loads((folder / "room.json").read_text(encoding="utf-8"))
    room["desk"] = room.pop("stage")
    (folder / "room.json").write_text(json.dumps(room), encoding="utf-8")
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.goto(f"{base}/#demo")
    page.locator("#demo-edit-layout").click()
    page.locator("#lp-layout").wait_for(state="visible", timeout=10000)
    page.locator("#lp-layout").select_option("old-desk")
    page.locator('#demo-l-plan [data-part="stage"]').wait_for(state="visible", timeout=10000)     # the planner shows it
    assert "Stage" in page.locator("#demo-l-plan .lp-stage-g").text_content()
    page.locator("#lp-layout").select_option("old-desk")
    page.locator("#lp-switch").click()                                          # run on it: the live map draws it
    page.wait_for_function("document.getElementById('demo-feedback').textContent.includes('now uses old-desk')", timeout=5000)
    assert page.locator("#lp-panel").is_hidden()
    label = page.locator("#demo-l-furniture .dm-stage-label")
    label.wait_for(state="attached", timeout=5000)
    assert label.text_content() == "STAGE" and page.locator("#demo-l-furniture .dm-stage").count() == 1
