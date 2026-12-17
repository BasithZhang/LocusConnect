"""Live demo bar in a real browser: the crowd level chips show their counts (shares of Max people), Max people is
clamped and kept, and the UWB update rate sits next to the noise switch (noise On only)."""
from report_seed import control


def open_demo(server, page):
    control(server, action="mode", mode="simulation")
    page.goto(f"{server}/#demo")
    page.wait_for_function("document.getElementById('demo-max-people') && window.LocusMotion", timeout=20000)


def chips(page):
    return [" ".join(t.split()) for t in page.locator("#demo-levels [data-level]").all_inner_texts()]


def test_level_chips_follow_max_people(server, page):
    control(server, action="max_people", max_people=100)
    open_demo(server, page)
    page.wait_for_function("document.querySelector('#demo-levels').textContent.includes('Crowded 75')", timeout=8000)
    assert chips(page) == ["Quiet 10", "Easy 25", "Busy 50", "Crowded 75"]
    box = page.locator("#demo-max-people")
    assert "shares" in box.locator("xpath=..").get_attribute("title")
    box.fill("150")
    box.dispatch_event("change")
    page.wait_for_function("document.querySelector('#demo-levels').textContent.includes('Crowded 113')", timeout=8000)
    assert chips(page) == ["Quiet 15", "Easy 38", "Busy 75", "Crowded 113"]
    box.fill("9")
    box.dispatch_event("change")
    page.wait_for_function("document.getElementById('demo-max-people').value === '10'", timeout=8000)   # clamped
    page.locator("#demo-levels [data-level='busy']").click()
    page.wait_for_function("document.querySelector(\"#demo-levels [data-level='busy']\").getAttribute('aria-pressed') === 'true'",
                           timeout=8000)
    control(server, action="max_people", max_people=100)


def test_uwb_rate_next_to_the_noise_switch(server, page):
    open_demo(server, page)
    control(server, action="noise", on=True)
    sel = page.locator("#demo-noise #demo-uwb-rate")
    page.wait_for_function("!document.getElementById('demo-uwb-rate').disabled", timeout=8000)
    assert sel.input_value() == "10" and "LEAPS" in sel.get_attribute("title")
    sel.select_option("20")
    page.wait_for_function("document.getElementById('demo-uwb-rate').value === '20'", timeout=8000)
    status, body = control(server, action="uwb_rate", hz=10)
    assert status == 200 and body["uwb_rate"] == 10
    control(server, action="noise", on=False)
    page.wait_for_function("document.getElementById('demo-uwb-rate').disabled", timeout=8000)   # noise Off: exact
    control(server, action="noise", on=True)
