"""The part switcher, hash routing and the "data folder not found" panel, in a real browser (skips without Chromium)."""
import os
import socket
import threading
import time
import urllib.request

import pytest
import uvicorn

from backend import data_status as data_status_module
from backend.app import create_app

PART_PAGES = {
    "demo": ["Monitor", "Phone page"],
    "venue": ["Venue Simulation", "Crowd Insights", "Live Operations", "Crowd Companion"],
    "lab": ["Live Monitor", "Experiments & Results", "Architecture & configuration"],
}


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("parts-ui")
    saved = {k: os.environ.get(k) for k in ("LOCUSCONNECT_SIM_CMD", "LOCUSCONNECT_ATTENDEE_DIR")}
    os.environ["LOCUSCONNECT_SIM_CMD"] = "off"
    os.environ["LOCUSCONNECT_ATTENDEE_DIR"] = str(tmp / "attendee")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(create_app(evaluation_dir=tmp / "evaluation"), host="127.0.0.1", port=port,
                                        log_level="warning"))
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


def sidebar_labels(pg):
    return [t.strip() for t in pg.locator(".sidebar .nav-link:visible .nav-label").all_inner_texts()]


def current_part(pg):
    return pg.locator('.part-switcher [aria-current="page"]').get_attribute("data-part")


def assert_live_demo(pg):
    pg.locator("#page-demo").wait_for(state="visible")
    assert pg.evaluate("location.hash") == "#demo"
    assert current_part(pg) == "demo"
    assert sidebar_labels(pg) == PART_PAGES["demo"]


def test_root_opens_live_demo(server, page):
    page.goto(server + "/")
    assert_live_demo(page)


@pytest.mark.parametrize("url", ["/#nonsense", "/#", "/#constructor"])
def test_unknown_hash_opens_live_demo(server, page, url):
    page.goto(server + url)
    assert_live_demo(page)


@pytest.mark.parametrize("hash_,part,labels", [("#venue", "venue", PART_PAGES["venue"]),
                                               ("#live", "lab", PART_PAGES["lab"])])
def test_each_part_shows_only_its_pages(server, page, hash_, part, labels):
    page.goto(server + "/" + hash_)
    page.locator('.part-switcher [aria-current="page"]').wait_for()
    assert current_part(page) == part
    assert sidebar_labels(page) == labels


@pytest.mark.parametrize("hash_,page_id,part", [
    ("live", "live", "lab"), ("experiments", "experiments", "lab"), ("configuration", "configuration", "lab"),
    ("architecture", "configuration", "lab"), ("venue", "venue", "venue"), ("insights", "insights", "venue"),
    ("operations", "operations", "venue"), ("companion", "companion", "venue"), ("demo", "demo", "demo"),
    ("portal?run=x&booth=y", "portal", "venue")])
def test_old_hashes_select_their_part(server, page, hash_, page_id, part):
    page.goto(server + "/#" + hash_)
    page.locator(f"#page-{page_id}").wait_for(state="visible")
    visible = page.evaluate("[...document.querySelectorAll('main .page')].filter(e => !e.hidden).map(e => e.id)")
    assert visible == [f"page-{page_id}"]
    assert current_part(page) == part
    if hash_.startswith("portal"):
        assert "run=x&booth=y" in page.evaluate("location.hash")


def test_part_switch_remembers_last_page(server, page):
    page.goto(server + "/#venue")
    page.locator(".sidebar .nav-link", has_text="Crowd Insights").click()
    page.locator("#page-insights").wait_for(state="visible")
    page.locator(".part-switcher a", has_text="Research lab").click()
    page.locator("#page-live").wait_for(state="visible")
    assert page.evaluate("location.hash") == "#live"
    page.locator(".part-switcher a", has_text="Venue replay").click()
    page.locator("#page-insights").wait_for(state="visible")
    assert page.evaluate("location.hash") == "#insights"


def test_part_intro_names_needs(server, page):
    page.goto(server + "/#venue")
    page.locator("#part-intro").wait_for()
    text = page.locator("#part-intro").inner_text()
    assert "Venue replay" in text and "data/" in text


def test_missing_data_shows_data_folder_not_found(server, page, monkeypatch, tmp_path):
    monkeypatch.setattr(data_status_module, "DATA_DIR", tmp_path / "none")
    for hash_ in ("#venue", "#insights", "#operations", "#companion", "#portal?run=x&booth=y"):
        page.goto(server + "/" + hash_)
        panel = page.locator(".data-missing:visible")
        panel.first.wait_for(timeout=10000)
        assert "Data folder not found" in panel.first.inner_text() and "data/" in panel.first.inner_text()
    page.goto(server + "/#venue")
    page.locator("#part-warning").wait_for(state="visible", timeout=10000)
    assert "not found" in page.locator("#part-warning").inner_text()
    page.goto(server + "/#live")
    page.locator("#tag-markers .tag-point").nth(4).wait_for(timeout=20000)
    assert page.locator("#tag-markers .tag-point").count() == 5
    option = page.locator('#source-select option[value="jps"]')
    option.wait_for(state="attached")
    page.wait_for_function("document.querySelector('#source-select option[value=jps]').disabled")
    assert "data/jupedsim" in option.get_attribute("title")
    page.goto(server + "/#demo")
    page.locator("#page-demo").wait_for(state="visible")
    assert page.locator(".data-missing:visible").count() == 0


def test_partial_data_says_what_is_missing(server, page, monkeypatch, tmp_path):
    (tmp_path / "empty").mkdir()
    monkeypatch.setattr(data_status_module, "DATA_DIR", tmp_path / "empty")
    page.goto(server + "/#insights")
    panel = page.locator(".data-missing:visible").first
    panel.wait_for(timeout=10000)
    text = panel.inner_text()
    assert "No " in text and "data/" in text and "Data folder not found" not in text
