"""Exhibitor app (/exhibitor?booth=&code=), in a real browser: live counts, no positions, reviews, reports, refused links."""
import json
import time
import urllib.error
import urllib.request

from conftest import LIVE_APPS
from report_seed import call, control, post, realtime

BOOTH = "edgemind"
SPOT = (1.3, 2.8)


def code_of(server, booth=BOOTH):
    links = json.loads(urllib.request.urlopen(server + "/api/demo/links", timeout=10).read())
    return next(e["code"] for e in links["exhibitors"] if e["booth_id"] == booth)


def open_app(server, page, booth=BOOTH):
    page.goto(f"{server}/exhibitor?booth={booth}&code={code_of(server, booth)}")
    page.wait_for_function("document.getElementById('ex-status').textContent === 'Live' || "
                           "document.getElementById('ex-status').textContent === 'Event ended'", timeout=10000)


def test_wrong_code_is_refused(server, page):
    resp = page.goto(f"{server}/exhibitor?booth={BOOTH}&code=AAAAAA")
    assert resp.status == 403
    assert "not valid" in page.locator("body").inner_text()


def test_live_tiles_update_from_positions(server, page):
    realtime(server)
    control(server, action="reset")
    open_app(server, page)
    assert page.locator("#ex-empty").is_visible()
    assert "No reviews yet" in page.locator("#ex-reviews").inner_text()
    assert "No photos yet" in page.locator("#ex-photos").inner_text()
    assert page.locator("#ex-noise").inner_text().startswith("UWB noise ")
    post(server, {"X1": SPOT}, 6.0)
    page.wait_for_function("document.getElementById('ex-visits').textContent === '1'", timeout=5000)
    assert page.locator("#ex-now").inner_text() == "1"
    assert page.locator("#ex-name").inner_text() == "EdgeMind AI"
    control(server, action="reset")


def test_no_positions_reach_the_page(server, page):
    realtime(server)
    control(server, action="reset")
    frames = []
    page.on("websocket", lambda ws: ws.on("framereceived", lambda payload: frames.append(payload)))
    open_app(server, page)
    post(server, {"X1": SPOT, "X2": (6.4321, 4.5678)}, 2.0)
    post(server, {"X1": (SPOT[0], SPOT[1] + 0.3), "X2": (6.1, 4.2)}, 1.0)
    page.wait_for_timeout(500)   # the sync API delivers buffered socket events only inside a Playwright call
    assert frames, "no exhibitor frames arrived"

    def keys(o):
        if isinstance(o, dict):
            for k, v in o.items():
                yield k
                yield from keys(v)
        elif isinstance(o, list):
            for v in o:
                yield from keys(v)
    for raw in frames:
        text = raw if isinstance(raw, str) else raw.decode()
        assert "X1" not in text and "X2" not in text
        assert not {"x", "y", "tag", "tags"} & set(keys(json.loads(text)))
    control(server, action="reset")


def test_review_appears_as_new(server, page):
    realtime(server)
    control(server, action="reset")
    open_app(server, page)
    post(server, {"X3": SPOT}, 5.0)
    status, body = call(server, "/api/demo/review", {"tag": "X3", "booth_id": BOOTH, "stars": 4, "text": "Great demo"})
    assert status == 200, body
    page.locator("#ex-reviews .is-new").wait_for(state="visible", timeout=3000)
    assert "Great demo" in page.locator("#ex-reviews").inner_text()
    assert "★" in page.locator("#ex-rating").inner_text()
    control(server, action="reset")


def test_report_link_after_end_event(server, page):
    realtime(server)
    control(server, action="reset")
    open_app(server, page)
    post(server, {"X4": SPOT}, 5.5)
    status, body = control(server, action="end_event")
    assert status == 200, body
    page.locator("#ex-ended a").wait_for(state="visible", timeout=5000)
    page.locator("#ex-reports a").first.wait_for(state="visible", timeout=5000)
    for sel in ("#ex-ended a", "#ex-reports a"):
        href = page.locator(sel).first.get_attribute("href")
        with urllib.request.urlopen(server + href, timeout=10) as r:
            assert r.status == 200
            assert "Booth report" in r.read().decode()
    control(server, action="reset")


def test_refused_socket_stops_retrying(server, page):
    hub = LIVE_APPS[server].state.attendee
    opened = []
    page.on("websocket", lambda ws: opened.append(ws.url))
    open_app(server, page)
    before = len(opened)
    old = hub.codes[BOOTH]
    hub.codes[BOOTH] = "ZZZZZZ" if old != "ZZZZZZ" else "YYYYYY"
    try:
        page.locator("#ex-refused").wait_for(state="visible", timeout=5000)
        n = len(opened)
        page.wait_for_timeout(5000)
        assert len(opened) - n <= 1
        assert len(opened) >= before
        assert page.locator("#ex-status").inner_text() == "Link not valid"
    finally:
        hub.codes[BOOTH] = old


def test_hint_and_titles(server, page):
    open_app(server, page)
    hint = page.locator('.howto[data-hint="exhibitor-app"]')
    hint.wait_for(state="visible", timeout=5000)
    page.wait_for_function("window.LocusHelp && LocusHelp.untitledControls().length === 0", timeout=5000)
    page.wait_for_function("document.querySelectorAll('#ex-app abbr.term').length >= 2", timeout=5000)
    hint.locator("button").click()
    page.reload()
    page.wait_for_function("document.getElementById('ex-status').textContent !== 'Connecting…'", timeout=10000)
    assert page.locator('.howto[data-hint="exhibitor-app"]').count() == 0
    for t in page.locator(".ex-tile").all():
        assert t.get_attribute("title")
