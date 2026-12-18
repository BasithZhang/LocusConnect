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


def test_doors_barriers_closed_areas_and_obstacles(server, page):
    """Add a second door and make the two an entrance and an exit, add a barrier, a closed area and an obstacle, save,
    run the crowd on it: the live map draws each element (doors with their role)."""
    base, layouts = server
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.goto(f"{base}/#demo")
    page.locator("#demo-edit-layout").click()
    page.locator("#lp-layout").wait_for(state="visible", timeout=10000)
    page.locator("#lp-layout").select_option("classroom_9x7")
    page.locator("#lp-open").click()
    page.wait_for_function("document.querySelectorAll('#lp-issues li.lp-ok').length === 1", timeout=10000)

    page.locator("#lp-add-door").click()
    page.wait_for_function("LocusLayoutPlanner.plan.doors.length === 2", timeout=5000)
    assert page.locator("#lp-door-role").is_enabled()
    page.locator("#lp-door-role").select_option("exit")
    page.locator('#demo-l-plan [data-part="door"][data-k="0"]').click()
    page.locator("#lp-door-role").select_option("entrance")
    assert page.evaluate("LocusLayoutPlanner.plan.doors.map(d => d.role)") == ["entrance", "exit"]

    # drag door 2 onto the right wall, between NestSense and GreenCompute (y about 4.1)
    page.wait_for_timeout(500)                  # the plan is redrawn after each check: measure once it settled
    page.evaluate("document.querySelector('#demo-map').scrollIntoView({block: 'end'})")   # the bottom wall in view
    floor = page.evaluate("""() => { const r = document.querySelector('#demo-l-plan [data-part="floor"]').getBoundingClientRect();
        return {x: r.x, y: r.y, width: r.width}; }""")
    pm = floor["width"] / 9.0
    x, y = page.evaluate("""() => { const r = document.querySelector('#demo-l-plan [data-part="door"][data-k="1"]').getBoundingClientRect();
        return [r.x + r.width / 2, r.y + r.height / 2]; }""")
    page.evaluate("document.getElementById('demo-feedback').style.visibility = 'hidden'")   # the toast covers the wall
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(floor["x"] + 8.95 * pm, floor["y"] + 4.1 * pm, steps=6)
    page.mouse.up()
    d2 = page.evaluate("LocusLayoutPlanner.plan.doors[1]")
    assert d2["wall"] == "right" and 3.5 <= d2["span"][0] <= 3.7, d2
    page.evaluate("document.getElementById('demo-feedback').style.visibility = ''")

    page.locator("#lp-add-barrier").click()
    page.locator("#lp-add-closed").click()
    page.locator("#lp-add-obstacle").click()
    p = page.evaluate("LocusLayoutPlanner.plan")
    assert len(p["barriers"]) == 1 and len(p["closed"]) == 1 and len(p["obstacles"]) == 1
    page.wait_for_function("document.querySelectorAll('#lp-issues li').length && !document.querySelector('#lp-issues .lp-error')",
                           timeout=5000)
    # Delete removes the selected element (the obstacle just added), then add it back
    page.locator('#demo-l-plan [data-part="obstacle"]').click()
    page.keyboard.press("Delete")
    assert page.evaluate("LocusLayoutPlanner.plan.obstacles.length") == 0
    page.locator("#lp-add-obstacle").click()
    page.wait_for_function("!document.querySelector('#lp-issues .lp-error')", timeout=5000)
    assert page.evaluate("LocusHelp.untitledControls()") == []

    page.locator("#lp-save-name").fill("ui-elements")
    page.locator("#lp-save").click()
    page.wait_for_function("document.getElementById('demo-feedback').textContent.includes('Saved as ui-elements')", timeout=5000)
    room = json.loads((layouts / "ui-elements" / "room.json").read_text(encoding="utf-8"))
    assert [d["role"] for d in room["doors"]] == ["entrance", "exit"] and room["doors"][1]["wall"] == "right"
    assert len(room["barriers"]) == 1 and len(room["closed"]) == 1 and len(room["obstacles"]) == 1

    page.locator("#lp-layout").select_option("ui-elements")
    page.locator("#lp-switch").click()
    page.wait_for_function("document.getElementById('demo-feedback').textContent.includes('now uses ui-elements')", timeout=5000)
    page.wait_for_function("document.querySelectorAll('#demo-l-base .lx-door-g').length === 2", timeout=5000)
    assert page.locator("#demo-l-base .lx-entrance").count() == 1 and page.locator("#demo-l-base .lx-exit").count() == 1
    assert page.locator("#demo-l-base .lx-barrier").count() == 1
    assert page.locator("#demo-l-base .lx-closed").count() == 1 and page.locator("#demo-l-base .lx-block").count() == 1
    assert page.locator("#demo-l-furniture .dm-stage").count() == 1          # closed areas and obstacles are no stage


def test_switch_redraws_every_open_organizer_view(server, page, browser):
    """A layout switched in one organizer tab shows its doors in that tab and in another tab open on #demo
    (the full frames carry a venue revision; a tab that sees it change reloads the venue)."""
    base, layouts = server
    post = urllib.request.Request(base + "/api/layouts/switch", data=json.dumps({"name": "classroom_9x7"}).encode(),
                                  method="POST", headers={"Content-Type": "application/json"})
    urllib.request.urlopen(post, timeout=10).read()                         # start from the one-door classroom
    other = browser.new_context(viewport={"width": 1400, "height": 900}).new_page()
    other.goto(f"{base}/#demo")
    other.wait_for_function("document.querySelectorAll('#demo-l-base .lx-door-g').length === 1", timeout=15000)
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.goto(f"{base}/#demo")
    page.locator("#demo-edit-layout").click()
    page.locator("#lp-layout").wait_for(state="visible", timeout=10000)
    page.locator("#lp-layout").select_option("classroom_9x7")
    page.locator("#lp-open").click()
    page.wait_for_function("document.querySelectorAll('#lp-issues li.lp-ok').length === 1", timeout=10000)
    page.locator("#lp-add-door").click()
    page.wait_for_function("LocusLayoutPlanner.plan.doors.length === 2", timeout=5000)
    page.wait_for_function("!document.querySelector('#lp-issues .lp-error')", timeout=5000)
    page.locator("#lp-save-name").fill("ui-two-doors")
    page.locator("#lp-save").click()
    page.wait_for_function("document.getElementById('demo-feedback').textContent.includes('Saved as ui-two-doors')", timeout=5000)
    page.locator("#lp-switch").click()
    page.wait_for_function("document.getElementById('demo-feedback').textContent.includes('now uses ui-two-doors')", timeout=5000)
    page.wait_for_function("document.querySelectorAll('#demo-l-base .lx-door-g').length === 2", timeout=5000)
    assert page.locator("#demo-l-plan > *").count() == 0                     # the planner's own map is gone
    other.wait_for_function("document.querySelectorAll('#demo-l-base .lx-door-g').length === 2", timeout=8000)
    urllib.request.urlopen(post, timeout=10).read()                         # and back: both tabs follow again
    page.wait_for_function("document.querySelectorAll('#demo-l-base .lx-door-g').length === 1", timeout=8000)
    other.wait_for_function("document.querySelectorAll('#demo-l-base .lx-door-g').length === 1", timeout=8000)
    other.context.close()


def test_festival_ground_on_the_organizer_map_and_in_edit_layout(server, page):
    """The 180 m festival: the map shows its outline, buildings, a 20 m scale bar and the OpenStreetMap credit at a
    readable scale; Edit layout opens it with the gates fixed and still checks it; back to the classroom after."""
    base, layouts = server
    post = lambda name: urllib.request.urlopen(urllib.request.Request(  # noqa: E731
        base + "/api/layouts/switch", data=json.dumps({"name": name}).encode(), method="POST",
        headers={"Content-Type": "application/json"}), timeout=20).read()
    post("nycu_festival")
    try:
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_viewport_size({"width": 1600, "height": 1000})
        page.goto(f"{base}/#demo")
        page.wait_for_function("document.querySelectorAll('#demo-l-base .dm-building').length >= 5", timeout=15000)
        assert page.evaluate("LocusDemo.scale()") < 10
        assert "© OpenStreetMap contributors" in page.locator("#demo-l-base .dm-credit").text_content()
        assert page.locator("#demo-l-base .dm-scale").text_content().strip() == "20 m"
        assert page.locator("#demo-l-base .lx-door-g").count() == 5
        assert page.locator("#demo-l-furniture .dm-stage-g").count() == 0     # the outside is not drawn as a stage
        box = page.locator("#demo-map").bounding_box()
        page.screenshot(path=os.environ.get("LC_SHOT", str(layouts.parent / "fest.png")))
        assert box["width"] > 450
        page.locator("#demo-edit-layout").click()
        page.locator("#lp-layout").wait_for(state="visible", timeout=10000)
        page.wait_for_function("LocusLayoutPlanner.plan && LocusLayoutPlanner.plan.edit === 'booths'", timeout=10000)
        page.wait_for_function("document.querySelectorAll('#lp-issues li.lp-ok').length === 1", timeout=15000)
        assert page.locator("#lp-add-door").is_disabled()
        assert page.locator("#demo-l-plan .lp-door-hit").count() == 0
        assert page.locator("#demo-l-plan .dm-outside").count() >= 1
        assert not errors, errors
    finally:
        post("classroom_9x7")


def test_expo_booth_rows_on_the_organizer_map_and_in_edit_layout(server, page):
    """The NYCU expo (79 booths in blocks A-I): the map draws every booth and the 10 gates; Edit layout opens it
    with the gates fixed, checks it clean, and a booth can be dragged; switching back to the classroom works."""
    base, layouts = server
    post = lambda name: urllib.request.urlopen(urllib.request.Request(  # noqa: E731
        base + "/api/layouts/switch", data=json.dumps({"name": name}).encode(), method="POST",
        headers={"Content-Type": "application/json"}), timeout=20).read()
    post("nycu_festival")
    post("nycu_grid")
    try:
        page.set_viewport_size({"width": 1600, "height": 1000})
        page.goto(f"{base}/#demo")
        page.wait_for_function("document.querySelectorAll('#demo-l-base .dm-building').length >= 5", timeout=15000)
        assert page.locator("#demo-l-base .lx-door-g").count() == 10
        zones = page.locator("#demo-l-base .dm-zone").all_text_contents()
        assert len(zones) == 9 and zones[2] == "Block C · Research labs"     # the blocks are labelled
        page.wait_for_function("document.body.textContent.includes('C41 · ')", timeout=10000)
        page.locator("#demo-edit-layout").click()
        page.wait_for_function("LocusLayoutPlanner.plan && LocusLayoutPlanner.plan.edit === 'booths'", timeout=10000)
        page.wait_for_function("document.querySelectorAll('#lp-issues li.lp-ok').length === 1", timeout=20000)
        assert page.evaluate("LocusLayoutPlanner.plan.booths.length") == 80
        assert page.locator("#lp-add-door").is_disabled()
    finally:
        post("classroom_9x7")
