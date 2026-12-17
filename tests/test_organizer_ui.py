"""Organizer app (#demo): Safety and estimated Air blocks, ventilation, booth columns, End event, Trends and Reports tabs."""
import json
import urllib.request

from report_seed import control, realtime, seeded_event


def open_demo(server, page):
    page.set_viewport_size({"width": 1400, "height": 900})
    page.goto(server + "/#demo")
    page.wait_for_function("window.LocusDemo && LocusDemo.state.snapshot && LocusDemo.state.snapshot.env", timeout=15000)


def tab(page, name):
    page.locator(f"#demo-tab-{name}").click()
    page.wait_for_function(f"document.getElementById('demo-lower').dataset.tab === '{name}'")


def test_safety_block_holds_density_controls(server, page):
    open_demo(server, page)
    block = page.locator("#demo-safety-block")
    block.wait_for(state="visible")
    for sel in ("#demo-method-desc", "#demo-alerts", "#demo-peak", "#demo-above", "#demo-clear-time"):
        assert block.locator(sel).count() == 1, sel
    # the method buttons and Alert at moved out of this block, to a row by the map (easier to reach)
    assert page.locator(".demo-map-strip #demo-method").count() == 1 and page.locator(".demo-map-strip #demo-threshold").count() == 1
    page.wait_for_function("document.getElementById('demo-clear-time').textContent.includes('door')")


def test_air_block_shows_estimated_values(server, page):
    open_demo(server, page)
    page.locator("#demo-air-block").wait_for(state="visible")
    page.wait_for_function("document.getElementById('demo-co2').textContent.includes('ppm')")
    assert page.locator("#demo-co2").inner_text().startswith("≈")
    assert "°C" in page.locator("#demo-temp").inner_text()
    assert "estimate" in page.locator("#demo-air-block").inner_text().lower()
    page.locator("#demo-air-block details summary").click()
    assert page.locator("#demo-assume-list li").count() >= 2


def test_ventilation_sends_control_and_reverts_on_422(server, page):
    open_demo(server, page)
    page.fill("#demo-ach", "6")
    page.locator("#demo-ach").dispatch_event("change")
    page.wait_for_function("LocusDemo.state.snapshot.env.ach === 6", timeout=5000)
    page.fill("#demo-ach", "40")
    page.locator("#demo-ach").dispatch_event("change")
    page.wait_for_function("document.getElementById('demo-ach').value === '6'", timeout=5000)
    assert "0.5 to 12" in page.locator("body").inner_text()
    control(server, action="ventilation", ach=3.0)


def test_booth_table_has_new_columns(server, page):
    open_demo(server, page)
    heads = page.locator("#demo-booths thead th").all_inner_texts()
    text = " ".join(heads).lower()
    for word in ("queue", "stopp", "dwell"):
        assert word in text, heads
    for th in page.locator("#demo-booths thead th").all():
        assert th.get_attribute("title"), th.inner_text()


def test_end_event_builds_reports_and_shows_banner(server, page):
    realtime(server)
    control(server, action="reset")
    open_demo(server, page)
    page.on("dialog", lambda d: d.accept())
    from report_seed import post
    post(server, {"OR1": (1.3, 2.8)}, 5.5)
    page.locator("#demo-end-event").click()
    page.locator("#demo-ended").wait_for(state="visible", timeout=8000)
    href = page.get_attribute("#demo-ended-link", "href")
    assert href and href.startswith("/reports/event/")
    assert page.locator("#demo-end-event").is_disabled()
    with urllib.request.urlopen(server + href, timeout=10) as r:
        assert r.status == 200
    control(server, action="reset")


def test_reports_tab_lists_events_and_exhibitor_links(server, page):
    seeded_event(server, tags=("OR2",))
    open_demo(server, page)
    tab(page, "reports")
    page.wait_for_function("document.querySelectorAll('#demo-report-list a').length > 0", timeout=8000)
    venue = json.loads(urllib.request.urlopen(server + "/api/demo/venue", timeout=10).read())
    page.wait_for_function(f"document.querySelectorAll('#demo-exhibitor-links tr').length === {len(venue['booths'])}",
                           timeout=8000)
    page.locator("#demo-exhibitor-links [data-qr]").first.click()
    page.locator("#demo-exhibitor-links .demo-inline-qr").first.wait_for(state="visible", timeout=5000)
    assert page.locator("#demo-exhibitor-links [data-qr]").first.get_attribute("aria-expanded") == "true"
    control(server, action="reset")


def test_trends_empty_state(server, page):
    realtime(server)
    control(server, action="reset")
    open_demo(server, page)
    tab(page, "trends")
    page.wait_for_function("document.getElementById('demo-trends').textContent.includes('No data yet')", timeout=5000)


def test_reports_empty_state(server, page, tmp_path):
    realtime(server)
    control(server, action="reset")
    open_demo(server, page)
    page.route("**/api/demo/events*", lambda r: r.fulfill(status=200, content_type="application/json",
                                                         body=json.dumps({"current": None, "past": []})))
    tab(page, "reports")
    page.wait_for_function("document.getElementById('demo-report-list').textContent.includes('No reports yet')",
                           timeout=5000)


def test_every_new_control_titled(server, page):
    open_demo(server, page)
    for sel in ("#demo-end-event", "#demo-ach", "#demo-tab-trends", "#demo-tab-reports"):
        assert page.get_attribute(sel, "title"), sel
    tab(page, "reports")
    page.wait_for_function("document.querySelectorAll('#demo-exhibitor-links button').length > 0", timeout=8000)
    for b in page.locator("#demo-exhibitor-links button").all():
        assert b.get_attribute("title")


def test_organizer_page_carries_its_token(server, page):
    """Opened from another device with ?token=, every organizer request and the event report links keep the token."""
    from conftest import LIVE_APPS
    token = LIVE_APPS[server].state.attendee.organizer_token
    seeded_event(server, tags=("OR3",))
    seen, sockets = [], []
    page.on("request", lambda r: seen.append(r.url) if any(p in r.url for p in (
        "/api/demo/events", "/api/demo/links", "/api/demo/control")) else None)
    page.on("websocket", lambda ws: sockets.append(ws.url))
    page.set_viewport_size({"width": 1400, "height": 900})
    page.goto(server + f"/?token={token}#demo")
    page.wait_for_function("window.LocusDemo && LocusDemo.state.snapshot && LocusDemo.state.snapshot.env", timeout=15000)
    tab(page, "reports")
    page.wait_for_function("document.querySelectorAll('#demo-report-list a').length > 0", timeout=8000)
    page.locator("#demo-tab-trends").click()                     # a control request from the page
    page.evaluate("LocusDemo.control('clear_trails')")
    assert seen and all(f"token={token}" in u for u in seen), seen
    assert any("/api/demo/control" in u for u in seen), seen
    assert sockets and all(f"token={token}" in u for u in sockets if "/ws/demo" in u), sockets
    href = page.locator("#demo-report-list a").first.get_attribute("href")
    assert href.startswith("/reports/event/") and f"token={token}" in href
    ended = page.get_attribute("#demo-ended-link", "href")
    assert ended is None or ended == "#" or f"token={token}" in ended
    control(server, action="reset")
