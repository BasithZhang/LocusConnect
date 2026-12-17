"""Live demo part: the dashboard's Exhibitor and Attendee launcher pages, in a real browser."""
import json
import time
import urllib.request

from report_seed import call, control, post, realtime


def links(server):
    return json.loads(urllib.request.urlopen(server + "/api/demo/links", timeout=10).read())


def test_exhibitor_page_previews_each_booth(server, page):
    code = next(e["code"] for e in links(server)["exhibitors"] if e["booth_id"] == "roboforge")
    page.goto(server + "/#exhibitor")
    page.locator("#ex-booth option").first.wait_for(state="attached")
    page.select_option("#ex-booth", "roboforge")
    page.wait_for_function("document.getElementById('ex-frame').getAttribute('src').includes('roboforge')")
    assert page.get_attribute("#ex-frame", "src") == f"/exhibitor?booth=roboforge&code={code}"
    assert page.locator("#ex-qr").inner_text().strip() != ""
    frame = page.frame_locator("#ex-frame")
    frame.locator("#ex-name").wait_for(state="visible", timeout=10000)
    assert "RoboForge" in frame.locator("#ex-name").inner_text()


def test_attendee_page_lists_people_and_previews_phone(server, page):
    realtime(server)
    control(server, action="reset")
    page.goto(server + "/#attendee")
    post(server, {"A1": (3.0, 1.5)}, 0.6)
    page.wait_for_function("[...document.querySelectorAll('#at-person option')].some(o => o.value === 'A1')", timeout=5000)
    page.select_option("#at-person", "A1")
    assert page.get_attribute("#at-frame", "src") == "phone.html?tag=A1"
    control(server, action="reset")


def test_attendee_page_empty_state(server, page):
    realtime(server)
    control(server, action="reset")
    time.sleep(0.2)
    page.goto(server + "/#attendee")
    empty = page.locator("#at-empty")
    empty.wait_for(state="visible", timeout=15000)
    assert "Start the simulated crowd" in empty.inner_text()


def test_attendee_page_noise_switch_drives_room_noise(server, page):
    control(server, action="noise", on=True)
    page.goto(server + "/#attendee")
    page.locator("#attendee-noise [data-noise=off]").click()
    page.wait_for_function("LocusDemo.state.snapshot && LocusDemo.state.snapshot.noise === false", timeout=5000)
    status, body = control(server, action="mode", mode="realtime")
    assert body["noise"] is False
    page.goto(server + "/#demo")
    page.wait_for_function("document.querySelector('#demo-noise [data-noise=off]')?.getAttribute('aria-pressed') === 'true'",
                           timeout=5000)
    control(server, action="noise", on=True)


def test_demo_socket_stays_open_across_live_demo_pages(server, page):
    page.goto(server + "/#demo")
    page.wait_for_function("window.LocusDemo && LocusDemo.state.connected", timeout=10000)
    for h in ("#attendee", "#exhibitor"):
        page.evaluate(f"location.hash = '{h}'")
        page.wait_for_timeout(600)
        assert page.evaluate("LocusDemo.state.connected")


def test_hints_on_new_pages(server, page):
    for name in ("exhibitor", "attendee"):
        page.goto(f"{server}/#{name}")
        page.locator(f'.howto[data-hint="{name}"]').wait_for(state="visible", timeout=5000)
