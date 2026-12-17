"""Attendee app (phone.html) on /ws/attendee, in a real browser at 390 x 844: only its own position, the Room tab,
read-only noise, the personal summary after leaving, the picker, and a new event resetting the session."""
import threading
import time
import urllib.request

import pytest

from report_seed import call, control, post, realtime

EDGEMIND = (1.3, 2.8)
NEAR_DOOR = (8.0, 0.5)
RF6 = [(1.2, 5.3), (1.3, 5.3), (1.4, 5.3), (1.2, 5.45), (1.3, 5.45), (1.4, 5.45)]


@pytest.fixture
def phone(server, page):
    page.set_viewport_size({"width": 390, "height": 844})
    realtime(server)
    control(server, action="noise", on=True)
    control(server, action="reset")
    yield page
    control(server, action="reset")


def in_background(fn, *args):
    th = threading.Thread(target=fn, args=args, daemon=True)
    th.start()
    return th


def test_phone_uses_attendee_stream_only(server, phone):
    urls = []
    phone.on("websocket", lambda ws: urls.append(ws.url))
    phone.goto(server + "/phone.html?tag=A1")
    phone.wait_for_timeout(1500)
    assert urls and all("/ws/attendee" in u for u in urls), urls
    assert not any("/ws/demo" in u for u in urls)


def test_no_other_positions_reach_the_phone(server, phone):
    frames = []
    phone.on("websocket", lambda ws: ws.on("framereceived", lambda p: frames.append(p if isinstance(p, str) else p.decode())))
    phone.goto(server + "/phone.html?tag=A1")
    post(server, {"A1": (2.5, 5.0), "B1": (6.4321, 4.5678)}, 2.5)
    phone.wait_for_timeout(500)
    assert frames
    for f in frames:
        assert "B1" not in f and "6.432" not in f and "4.568" not in f
    assert "A1" in phone.locator(".ph-who").inner_text()


def test_room_tab_shows_busyness_air_exit_and_avoid(server, phone):
    control(server, action="density", method="grid", threshold=2)    # Grid alerts on a group of six (k-NN needs 7)
    phone.goto(server + "/phone.html?tag=A1")
    th = in_background(post, server, {**{f"R{i}": xy for i, xy in enumerate(RF6)}, "A1": (4.0, 3.0)}, 6.0)
    phone.locator('.ph-tabs [data-tab="room"]').click()
    phone.wait_for_function("document.querySelector('.ph-avoid') && "
                            "document.querySelector('.ph-avoid').textContent.includes('Crowded near RoboForge')", timeout=8000)
    assert phone.locator(".ph-air").inner_text().startswith("Air:")
    assert "0.0052" in phone.locator(".ph-est").get_attribute("title")
    assert "m from you" in phone.locator(".ph-exit").inner_text()
    assert "people" in phone.locator(".ph-busy").inner_text()
    assert phone.locator(".pm-exit").count() == 1
    th.join()


def test_noise_is_shown_not_switchable(server, phone):
    phone.goto(server + "/phone.html?tag=A1")
    chip = phone.locator(".ph-noise")
    phone.wait_for_function("document.querySelector('.ph-noise').textContent === 'UWB noise On'", timeout=5000)
    assert chip.locator("button").count() == 0
    control(server, action="noise", on=False)
    phone.wait_for_function("document.querySelector('.ph-noise').textContent === 'UWB noise Off'", timeout=2000)
    control(server, action="noise", on=True)


def leave_by_the_door(server, tag):
    post(server, {tag: EDGEMIND}, 6.0)
    post(server, {tag: NEAR_DOOR}, 1.0)


def test_summary_after_leaving(server, phone):
    phone.goto(server + f"/phone.html?tag=A1")
    leave_by_the_door(server, "A1")
    phone.locator(".ph-v-summary").wait_for(state="visible", timeout=8000)
    phone.wait_for_function("document.querySelector('.ph-v-summary').textContent.includes('EdgeMind AI')", timeout=5000)
    href = phone.locator(".ph-v-summary a.ph-summary-link").get_attribute("href")
    with urllib.request.urlopen(server + href, timeout=10) as r:
        assert r.status == 200


def test_realtime_picker_asks_for_own_tag_id(server, phone):
    """Real-time: no list of other people's tags; the attendee types the id printed on their own tag."""
    leave_by_the_door(server, "A2")
    status, people = call(server, "/api/attendee/people")
    assert status == 200 and people["listed"] is False and people["present"] == [] and people["left"] == []
    phone.goto(server + "/phone.html")
    field = phone.locator("#ph-tag-id")
    field.wait_for(state="visible", timeout=5000)
    assert phone.locator(".ph-v-picker [data-pick]").count() == 0
    assert "tag id" in phone.locator("label[for='ph-tag-id']").inner_text().lower()
    assert phone.locator("#ph-tag-hint").inner_text().strip()
    assert field.get_attribute("aria-describedby") == "ph-tag-hint"
    field.fill("A2")
    phone.locator(".ph-tag-go").click()
    # the summary is built 5 s after the last reading by the door; allow for a slow machine
    phone.locator(".ph-v-summary").wait_for(state="visible", timeout=20000)
    assert "tag=A2" in phone.url


def test_typed_tag_survives_picker_rerender(server, phone):
    """Regression: the first socket frame turns on Move me and rebuilt the picker, wiping a tag id typed before it.
    The frames are held back until the id is typed, so the rebuild happens after typing every time."""
    held, release = [], []

    def route(ws):
        srv = ws.connect_to_server()
        srv.on_message(lambda m: ws.send(m) if release else held.append(m))
    phone.route_web_socket("**/ws/attendee*", route)
    phone.goto(server + "/phone.html")
    field = phone.locator("#ph-tag-id")
    field.wait_for(state="visible", timeout=5000)
    assert phone.locator("[data-move-new]").count() == 0     # no frame yet: Move me is not offered
    field.fill("A7")
    release.append(True)
    phone.locator("[data-move-new]").wait_for(state="visible", timeout=5000)   # the picker was rebuilt
    assert phone.locator("#ph-tag-id").input_value() == "A7"
    phone.locator(".ph-tag-go").click()
    phone.wait_for_function("location.search.includes('tag=A7')", timeout=5000)


def test_simulation_picker_lists_nobody(server, phone):
    """Simulation too: the phone never lists other people. It asks for your own tag id and says where a simulated
    visitor's link comes from."""
    control(server, action="mode", mode="simulation")
    control(server, action="sources", actual=True, simulated=True)
    try:
        th = in_background(lambda: [call(server, "/api/positions/ingest", {"source": "t", "kind": "simulated",
                                     "positions": [{"tag": "S9", "x": 4.0, "y": 3.0}]}) or time.sleep(0.25)
                                     for _ in range(24)])
        phone.goto(server + "/phone.html")
        phone.locator("#ph-tag-id").wait_for(state="visible", timeout=8000)
        phone.wait_for_function("document.querySelector('#ph-tag-hint').textContent.includes('Open as this visitor')",
                                timeout=8000)
        assert phone.locator(".ph-v-picker [data-pick]").count() == 0
        assert "S9" not in phone.locator(".ph-v-picker").inner_text()
        th.join()
    finally:
        realtime(server)


def test_event_change_resets_phone_session(server, phone):
    phone.goto(server + "/phone.html?tag=A3")
    post(server, {"A3": EDGEMIND}, 5.5)
    phone.locator('.ph-tabs [data-tab="visits"]').click()
    phone.wait_for_function("document.querySelectorAll('.ph-visits li').length >= 1", timeout=5000)
    control(server, action="reset")
    post(server, {"A3": (4.5, 1.2)}, 1.5)   # outside every booth area
    # the new event's session starts on the map; My visits is empty there
    phone.wait_for_function("!document.querySelector('.ph-v-map').hidden", timeout=5000)
    phone.locator('.ph-tabs [data-tab="visits"]').click()
    phone.wait_for_function("document.querySelectorAll('.ph-visits li').length === 0", timeout=5000)
    assert "No visits yet" in phone.locator(".ph-v-visits").inner_text()
    assert phone.locator(".ph-v-summary").is_hidden()


def test_move_me_still_works_standalone(server, phone):
    phone.goto(server + "/phone.html")
    btn = phone.locator("[data-move-new]")
    btn.wait_for(state="visible", timeout=5000)
    btn.click()
    phone.wait_for_function("document.querySelector('.ph-who').textContent.includes('TEST')", timeout=5000)


def test_hint_and_titles(server, phone):
    phone.goto(server + "/phone.html?tag=A1")
    hint = phone.locator('.howto[data-hint="phone"]')
    hint.wait_for(state="visible", timeout=5000)
    phone.wait_for_timeout(400)
    assert phone.evaluate("LocusHelp.untitledControls()") == []
    hint.locator("button").click()
    phone.reload()
    phone.locator(".ph-who").wait_for(state="visible", timeout=5000)
    phone.wait_for_timeout(300)
    assert phone.locator('.howto[data-hint="phone"]').count() == 0
