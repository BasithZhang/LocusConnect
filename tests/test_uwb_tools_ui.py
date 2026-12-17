"""Live demo layout and the UWB data panel in a real browser: map height / hide, loading a LEAPS recording, the
alignment preview, turning, dragging, Auto-fit and Save (into a temporary copy of the layout, never the repo's)."""
import shutil

import pytest

from conftest import LIVE_APPS
from report_seed import call, control
from backend.demo_venue import VENUES_DIR

HEADER = "seq,received_at,network_id,tag_id,label,x,y,z,quality,hz,device_timestamp_us,topic\n"


def leaps_csv(path, n=120):
    """A walk in a kit frame centred on the room (origin at the room centre), 10 Hz."""
    rows = [f"{i + 1},23:00:00.000,0fff,dc17,IDDC17,{-2.5 + 0.04 * i:.3f},{0.8 if i % 20 < 10 else 1.0},-1.0,11,10.0,"
            f"{1_000_000 + i * 100_000},leaps/0fff/node/uplink/location/dc17\n" for i in range(n)]
    path.write_text(HEADER + "".join(rows), encoding="utf-8")
    return path


@pytest.fixture
def layouts(server, tmp_path):
    """The running app's layouts point at a temporary copy while the test saves alignments."""
    store = LIVE_APPS[server].state.layouts
    old = (store.builtin, store.root)
    shutil.copytree(VENUES_DIR / "classroom_9x7", tmp_path / "venues" / "classroom_9x7")
    store.builtin = store.root = tmp_path / "venues"
    yield tmp_path / "venues"
    call(server, "/api/demo/alignment", {"alignment": None})
    hub = LIVE_APPS[server].state.attendee
    import dataclasses
    hub.venue = dataclasses.replace(hub.venue, alignment={})
    store.builtin, store.root = old
    call(server, "/api/demo/leaps/control", {"action": "unload"})
    control(server, action="mode", mode="simulation")


def open_demo(server, page):
    page.goto(f"{server}/#demo")
    page.wait_for_selector("#demo-map .dm-floor", state="attached", timeout=20000)


@pytest.mark.parametrize("size", [(1920, 1080), (1280, 800), (1366, 768), (1440, 900)])
def test_map_left_and_one_tabbed_panel_right(server, browser, size):
    ctx = browser.new_context(viewport={"width": size[0], "height": size[1]})
    page = ctx.new_page()
    try:
        open_demo(server, page)
        tabs = page.locator("#demo-lower [role=tab]")
        assert [t.strip() for t in tabs.all_text_contents()][:4] == ["Overview", "Booths", "Feed", "Density"]
        assert page.locator("#demo-lower [role=tablist]").count() == 1
        info = page.evaluate("""() => {
            const r = s => document.querySelector(s).getBoundingClientRect();
            const bar = r('.demo-bar');
            return {scrollW: document.documentElement.scrollWidth, innerW: innerWidth, barH: bar.height,
                    map: r('#demo-map'), panel: r('#demo-lower'), mapPanel: r('.demo-map-panel')}; }""")
        assert info["scrollW"] <= info["innerW"] + 1, info          # nothing pokes out sideways
        assert info["barH"] <= 52, info                             # the top bar stays on one row
        assert info["panel"]["left"] >= info["mapPanel"]["right"] - 1, info   # the panel is beside the map
        assert 300 <= info["panel"]["width"] <= 450, info
        assert info["map"]["width"] >= 400 and info["map"]["height"] >= 450, info
        # arrow keys move between the tabs, and the last tab is remembered
        page.locator("#demo-tab-overview").focus()
        page.keyboard.press("ArrowRight")
        assert page.locator("#demo-tab-booths").get_attribute("aria-selected") == "true"
        assert page.locator("#demo-booths").is_visible() and not page.locator("#demo-overview").is_visible()
        page.reload()
        page.wait_for_selector("#demo-tab-booths", timeout=20000)
        assert page.locator("#demo-tab-booths").get_attribute("aria-selected") == "true"
        page.click("#demo-tab-overview")
    finally:
        ctx.close()


def test_load_a_leaps_recording_preview_turn_drag_autofit_save(server, page, layouts, tmp_path):
    open_demo(server, page)
    page.click("#demo-uwb")
    page.wait_for_selector("#uwb-file", timeout=5000)
    assert page.locator("#demo-uwb").get_attribute("aria-pressed") == "true"
    assert page.locator("#uwb-preset option").count() == 6         # no change, the centre, anchors 1-4
    page.set_input_files("#uwb-file", str(leaps_csv(tmp_path / "leaps_tag_stream.csv")))
    page.wait_for_function("document.getElementById('uwb-rec').textContent.includes('120 frames')", timeout=8000)
    assert "dc17" in page.locator("#uwb-rec").text_content()
    page.wait_for_function("document.querySelectorAll('#demo-l-align circle').length >= 100", timeout=5000)
    page.locator("#demo-l-tags [data-tag='dc17']").wait_for(timeout=8000)     # played as a tag in Real-time
    assert LIVE_APPS[server].state.attendee.mode == "realtime"
    # identity: the kit frame is centred on 0, so most points are off the room
    assert "% of the recording" in page.locator("#uwb-status").text_content()
    page.select_option("#uwb-preset", "centre")
    page.wait_for_function("document.getElementById('uwb-status').textContent.startsWith('100 %')", timeout=3000)
    page.click("#uwb-rot-r")
    assert page.locator("#uwb-rot-val").text_content() == "90°"
    # drag the preview 1 m to the right
    page.click("#uwb-hint-hide")
    page.locator("#demo-map .dm-floor").scroll_into_view_if_needed()
    floor = page.locator("#demo-map .dm-floor").bounding_box()
    m = floor["width"] / 9.0
    x, y = floor["x"] + floor["width"] / 2, floor["y"] + floor["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + m * 0.5, y, steps=3)
    page.mouse.move(x + m, y, steps=3)
    page.mouse.up()
    shift = page.locator("#uwb-shift").text_content()
    assert shift.startswith("Shift 1") or shift.startswith("Shift 0.9"), shift
    page.click("#uwb-autofit")
    page.wait_for_function("document.getElementById('uwb-status').textContent.startsWith('Auto-fit') && !document.getElementById('uwb-status').textContent.includes('trying')", timeout=8000)
    assert page.locator("#uwb-cands [data-cand]").count() >= 1
    page.click("#uwb-save")
    page.wait_for_function("document.getElementById('uwb-status').textContent.includes('saved')", timeout=5000)
    saved = call(server, "/api/demo/alignment")[1]
    assert saved["saved"] is True and saved["alignment"]["preset"] == "centre"
    assert '"uwb"' in (layouts / "classroom_9x7" / "room.json").read_text(encoding="utf-8")
    page.click("#uwb-stop")
    page.wait_for_function("document.getElementById('uwb-rec').textContent.includes('stopped')", timeout=5000)
    page.click("#uwb-done")
    assert page.locator("#uwb-panel").is_hidden() and page.locator("#demo-l-align *").count() == 0


def test_bad_file_says_why(server, page, layouts, tmp_path):
    open_demo(server, page)
    page.click("#demo-uwb")
    bad = tmp_path / "x.csv"
    bad.write_text("a,b\n1,2\n", encoding="utf-8")
    page.set_input_files("#uwb-file", str(bad))
    page.wait_for_function("document.getElementById('uwb-status').classList.contains('is-error')", timeout=5000)
    assert "missing column" in page.locator("#uwb-status").text_content()
