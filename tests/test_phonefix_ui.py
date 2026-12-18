"""The phone mini-map and the exhibitor page follow the layout in use (no reload) and draw a polygon ground's outline."""
import shutil
import json

import pytest

from conftest import LIVE_APPS
from report_seed import call, control, realtime

CLASSROOM = "classroom_9x7"


@pytest.fixture
def switch(server, tmp_path):
    app = LIVE_APPS[server]
    store = app.state.layouts
    old_root = store.root
    store.root = tmp_path / "layouts"       # a copy of the classroom lives here, never in data/
    shutil.copytree(store.builtin / CLASSROOM, store.root / "class-copy")
    room = store.root / "class-copy" / "room.json"
    data = json.loads(room.read_text(encoding="utf-8"))
    data["name"] = "Classroom copy"
    room.write_text(json.dumps(data), encoding="utf-8")
    realtime(server)

    def go(name):
        status, body = call(server, "/api/layouts/switch", {"name": name})
        assert status == 200, body
    yield go
    call(server, "/api/layouts/switch", {"name": CLASSROOM})
    store.root = old_root


def test_phone_map_follows_layout_switches(server, page, switch):
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(server + "/phone.html?tag=A1")
    page.wait_for_selector(".pm-booth")
    n = page.locator(".pm-booth").count()
    assert page.locator(".pm-ground").count() == 0 and page.locator(".ph-zoom").is_hidden()
    switch("nycu_festival")
    page.wait_for_function("document.querySelectorAll('.pm-booth').length > 20", timeout=8000)
    assert page.locator(".pm-ground").count() == 1 and page.locator(".ph-zoom").is_visible()
    assert page.locator(".ph-venue").inner_text().startswith("NYCU")
    assert page.locator(".pm-exit").count() == 3            # the three exit gates, one of them on an inner edge
    switch(CLASSROOM)
    page.wait_for_function(f"document.querySelectorAll('.pm-booth').length === {n}", timeout=8000)
    assert page.locator(".pm-ground").count() == 0


def test_festival_phone_keeps_the_dot_readable_and_follows_the_visitor(server, page, switch):
    page.set_viewport_size({"width": 390, "height": 844})
    switch("nycu_festival")
    page.goto(server + "/phone.html?tag=A1")
    page.wait_for_selector(".pm-booth")

    def at(x, y):
        call(server, "/api/positions/ingest", {"source": "t", "kind": "actual", "positions": [{"tag": "A1", "x": x, "y": y}]})
    at(72.0, 94.0)
    page.wait_for_function("!document.querySelector('.pm-me').hasAttribute('hidden')", timeout=8000)

    def dot_px():
        return page.evaluate("document.querySelector('.pm-dot').getBoundingClientRect().width")
    near = dot_px()
    assert 8 <= near <= 20                                   # a fixed on-screen size, not metres
    vb = lambda: page.evaluate("document.querySelector('.ph-map').getAttribute('viewBox')")  # noqa: E731
    first = vb()
    at(150.0, 40.0)
    page.wait_for_function(f"document.querySelector('.ph-map').getAttribute('viewBox') !== '{first}'", timeout=8000)
    page.locator(".ph-zoom").click()
    page.wait_for_timeout(300)
    assert abs(dot_px() - near) < 2                         # whole ground: the dot keeps its size


def test_exhibitor_map_follows_layout_switches(server, page, switch):
    links = call(server, "/api/demo/links")[1]["exhibitors"]
    ex = next(e for e in links if e["booth_id"] == "edgemind")
    page.goto(server + ex["path"])
    page.wait_for_selector("#ex-map .pm-booth")
    assert "Tech Expo" in page.locator("#ex-venue-sub").inner_text() or "Classroom" in page.locator("#ex-venue-sub").inner_text()
    assert page.locator("#ex-map .is-here").count() == 1
    switch("class-copy")
    page.wait_for_function("document.getElementById('ex-venue-sub').textContent.includes('Classroom copy')", timeout=8000)
    assert page.locator("#ex-map .is-here").count() == 1
    switch("nycu_festival")                                  # edgemind is not on the festival: the link is refused
    page.wait_for_function("!document.getElementById('ex-refused').hidden", timeout=8000)


def test_exhibitor_frames_carry_no_positions(server, page, switch):
    frames = []
    links = call(server, "/api/demo/links")[1]["exhibitors"]
    ex = next(e for e in links if e["booth_id"] == "edgemind")
    page.on("websocket", lambda ws: ws.on("framereceived", lambda p: frames.append(p if isinstance(p, str) else p.decode())))
    page.goto(server + ex["path"])
    page.wait_for_timeout(1500)
    control(server, action="noop") if False else None
    assert frames and all('"tag"' not in f and '"x"' not in f for f in frames)
