"""The organizer's crowding alert banner over the Live demo map, in a real browser (Real-time, then Presentation)."""
import json
import threading
import time
import urllib.request

import pytest

from density_sets import RF6

GC6 = [(x + 6.4, y) for x, y in RF6]          # the same group of six, in front of GreenCompute


def post(server, path, body):
    req = urllib.request.Request(server + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read() or b"null")


def control(server, **body):
    return post(server, "/api/demo/control", body)


def groups(server, seconds, sets):
    stop = time.monotonic() + seconds

    def run():
        while time.monotonic() < stop:
            pos = [{"tag": f"G{k}D{i}", "x": x, "y": y} for k, pts in enumerate(sets) for i, (x, y) in enumerate(pts)]
            post(server, "/api/positions/ingest", {"source": "ui-test", "kind": "actual", "positions": pos})
            time.sleep(0.2)
    th = threading.Thread(target=run, daemon=True)
    th.start()
    return th


@pytest.fixture(autouse=True)
def _restore(server):
    yield
    control(server, action="density", method="knn", threshold=2)
    control(server, action="mode", mode="realtime")
    control(server, action="reset")
    control(server, action="mode", mode="simulation")
    control(server, action="reset")


def test_banner_shows_worst_alert_more_show_on_map_and_clears(server, page):
    control(server, action="mode", mode="realtime")
    control(server, action="reset")
    control(server, action="sources", actual=True, simulated=False)
    control(server, action="density", method="grid", threshold=2)
    page.goto(f"{server}/#demo")
    page.locator("#demo-map").wait_for(state="attached", timeout=20000)
    banner = page.locator("#demo-alert-banner")
    banner.wait_for(state="attached", timeout=10000)
    assert banner.is_hidden()

    th = groups(server, 6, [RF6, GC6])
    page.wait_for_function("(document.querySelector('#dab-more') || {}).textContent === '+1 more'", timeout=8000)
    text = page.locator("#dab-text").text_content()
    assert text.startswith("Crowded near ") and "people/m²" in text and "6 people" in text and " for " in text
    assert ("RoboForge" in text) or ("GreenCompute" in text)
    assert banner.get_attribute("role") == "alert"
    cls = banner.get_attribute("class")
    assert "is-orange" in cls or "is-red" in cls
    page.click("#dab-show")
    page.locator("#demo-l-focus .dab-ring").first.wait_for(state="attached", timeout=2000)

    # Presentation keeps the banner over the map
    page.click("#demo-present")
    assert banner.is_visible()
    page.keyboard.press("Escape")
    th.join()

    page.wait_for_function("document.querySelector('#demo-alert-banner').classList.contains('is-cleared')", timeout=12000)
    assert "Cleared" in page.locator("#dab-text").text_content()
    page.wait_for_function("document.querySelector('#demo-alert-banner').hidden", timeout=9000)
