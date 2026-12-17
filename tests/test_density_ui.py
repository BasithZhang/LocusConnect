"""The Live demo's density Method picker, Alert-at level, alert outlines and feed items, in a real browser."""
import json
import threading
import time
import urllib.request

import pytest

from density_sets import RF6


def post(server, path, body):
    req = urllib.request.Request(server + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read() or b"null")


def control(server, **body):
    return post(server, "/api/demo/control", body)


def cluster(server, seconds):
    """Six actual tags at the RF6 points (RoboForge), posted every 0.2 s on a thread."""
    control(server, action="mode", mode="realtime")
    control(server, action="sources", actual=True, simulated=False)
    stop = time.monotonic() + seconds

    def run():
        while time.monotonic() < stop:
            post(server, "/api/positions/ingest", {"source": "ui-test", "kind": "actual", "positions": [
                {"tag": f"D{i}", "x": x, "y": y} for i, (x, y) in enumerate(RF6)]})
            time.sleep(0.2)
    th = threading.Thread(target=run, daemon=True)
    th.start()
    return th


def open_demo(server, page):
    control(server, action="reset")
    page.goto(f"{server}/#demo")
    page.locator("#demo-method").wait_for(state="attached", timeout=20000)
    page.wait_for_function("document.querySelectorAll('#demo-method option').length === 5", timeout=10000)


def wait_until(fn, timeout_s, what):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if fn():
            return
        time.sleep(0.2)
    raise AssertionError("timed out waiting for " + what)


@pytest.fixture(autouse=True)
def _restore(server):
    yield
    control(server, action="mode", mode="realtime")
    control(server, action="reset")
    control(server, action="mode", mode="simulation")
    control(server, action="reset")


def test_method_picker_lists_five_methods(server, page):
    open_demo(server, page)
    assert page.locator("#demo-method option").all_text_contents() == ["Grid", "DBSCAN", "KDE", "Voronoi", "k-NN"]
    assert page.input_value("#demo-method") == "grid"
    thr = page.locator("#demo-threshold")
    assert (thr.input_value(), thr.get_attribute("min"), thr.get_attribute("max")) == ("2", "1", "6")
    assert page.locator("label[for=demo-method] .demo-label").text_content() == "Method"
    assert page.locator("label[for=demo-threshold] .demo-label").text_content() == "Alert at"
    offenders = page.evaluate("LocusHelp.untitledControls()")
    assert not [o for o in offenders if "demo-method" in o or "demo-threshold" in o], offenders


def test_choosing_a_method_sends_control(server, page):
    open_demo(server, page)
    with page.expect_request(lambda r: r.url.endswith("/api/demo/control") and r.method == "POST") as sent:
        page.select_option("#demo-method", "kde")
    assert json.loads(sent.value.post_data) == {"action": "density", "method": "kde", "threshold": 2}
    assert control(server, action="follow", tag=None)["density"]["method"] == "kde"
    with page.expect_request(lambda r: r.url.endswith("/api/demo/control") and r.method == "POST") as sent:
        page.fill("#demo-threshold", "3")
        page.press("#demo-threshold", "Enter")
    assert json.loads(sent.value.post_data) == {"action": "density", "method": "kde", "threshold": 3}
    term = page.locator("#demo-method-desc abbr.term")
    term.wait_for(state="attached", timeout=5000)
    assert term.text_content() == "KDE" and term.get_attribute("title").startswith("Kernel density estimate")


def test_alert_outline_and_feed_item(server, page):
    open_demo(server, page)
    th = cluster(server, 5)
    label = page.locator("#demo-l-alerts .dm-alert-label").first
    label.wait_for(state="attached", timeout=6000)
    text = label.text_content()
    assert "6 people" in text and "/m²" in text
    if page.locator("#demo-tab-feed").is_visible():
        page.click("#demo-tab-feed")
    page.wait_for_function("document.querySelector('#demo-feed').textContent.includes('Crowded near RoboForge')",
                           timeout=6000)
    assert "RoboForge" in page.locator("#demo-alerts").text_content()
    th.join()


def test_alerts_empty_state(server, page):
    open_demo(server, page)
    page.wait_for_function("document.querySelector('#demo-alerts').textContent.includes('No crowded spots')",
                           timeout=6000)
    assert "Alert at" in page.locator("#demo-alerts").text_content()


def test_rejected_threshold_reverts(server, page):
    open_demo(server, page)
    page.route("**/api/demo/control", lambda route: route.fulfill(
        status=422, content_type="application/json", body=json.dumps({"detail": "threshold out of range"})))
    page.fill("#demo-threshold", "4")
    page.press("#demo-threshold", "Enter")
    page.wait_for_function("document.querySelector('#demo-threshold').value === '2'", timeout=3000)
    assert page.locator("#demo-feedback").text_content().strip() != ""


def test_out_of_range_threshold_is_not_sent(server, page):
    open_demo(server, page)
    sent = []
    page.on("request", lambda r: sent.append(r) if r.url.endswith("/api/demo/control") else None)
    page.fill("#demo-threshold", "9")
    page.press("#demo-threshold", "Enter")
    page.wait_for_function("document.querySelector('#demo-threshold').value === '2'", timeout=3000)
    assert "from 1 to 6" in page.locator("#demo-feedback").text_content() and sent == []


def test_reset_returns_to_grid_and_two(server, page):
    open_demo(server, page)
    control(server, action="density", method="kde", threshold=4)
    page.wait_for_function("document.querySelector('#demo-method').value === 'kde'", timeout=3000)
    control(server, action="reset")
    page.wait_for_function("document.querySelector('#demo-method').value === 'grid' && "
                           "document.querySelector('#demo-threshold').value === '2'", timeout=3000)
