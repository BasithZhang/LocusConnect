"""The Security staff page and the organizer's view of staff answers, in a real browser."""
import os

import pytest

from conftest import LIVE_APPS
from density_sets import RF6
from test_early_warning import NEARLY
from test_alert_banner_ui import control, groups


@pytest.fixture(autouse=True)
def _room(server):
    control(server, action="mode", mode="realtime")
    control(server, action="reset")
    control(server, action="sources", actual=True, simulated=False)
    control(server, action="density", method="grid", threshold=2)
    yield
    control(server, action="density", method="knn", threshold=2)
    control(server, action="reset")
    control(server, action="mode", mode="simulation")
    control(server, action="reset")


def shot(page, name):
    folder = os.environ.get("STAFF_SHOTS")
    if folder:
        page.screenshot(path=os.path.join(folder, name), full_page=True)


def test_staff_answer_reaches_the_organizer_and_clears_to_the_log(server, page, monkeypatch):
    monkeypatch.setattr("backend.staff.ACT_AFTER_S", 3.0)        # not 30 s: a short test
    token = LIVE_APPS[server].state.attendee.staff_token
    staff = page.context.new_page()
    staff.set_viewport_size({"width": 390, "height": 844})
    errors = []
    staff.on("pageerror", lambda e: errors.append(str(e)))
    staff.goto(f"{server}/security.html?token={token}")
    staff.locator("#security-status[data-level=clear]").wait_for(timeout=10000)
    assert staff.locator("#security-floor .pm-booth").count() > 0
    shot(staff, "phone-clear.png")
    page.goto(f"{server}/#demo")

    th = groups(server, 10, [RF6, [(x, y - 0.9) for x, y in RF6]])      # two groups, one zone
    staff.locator(".alert-item[data-level=look]").wait_for(timeout=8000)
    assert "RoboForge" in staff.locator(".alert-place").text_content()
    assert staff.locator("#security-marks .spot-count").text_content() == "12"
    assert staff.locator(".alert-item").count() == 1
    shot(staff, "phone-look.png")
    staff.locator(".alert-item[data-level=act]").wait_for(timeout=8000)
    assert "Nobody is going" in staff.locator("#security-subline").text_content()
    shot(staff, "phone-act.png")
    staff.fill("#security-who", "Team <b>A</b>")
    staff.click("[data-act=going]")
    staff.wait_for_function("document.querySelector('.alert-staff').textContent.includes('is going')", timeout=3000)
    page.wait_for_function("document.querySelector('#dab-text').textContent.includes('Team <b>A</b> is going')", timeout=3000)
    page.wait_for_function("document.querySelector('#demo-alerts').textContent.includes('is going')", timeout=3000)
    shot(page, "organizer.png")
    shot(staff, "phone-going.png")
    th.join()
    staff.locator("#security-status[data-level=clear]").wait_for(timeout=10000)
    assert "answered after" in staff.locator("#security-log").text_content()
    staff.set_viewport_size({"width": 1366, "height": 850})
    shot(staff, "desktop.png")
    assert errors == []
    staff.close()


def test_this_computer_needs_no_link(server, page):
    page.goto(f"{server}/security.html")                          # this computer needs no link
    page.locator("#security-connection.is-connected").wait_for(timeout=10000)


def test_launcher_page_shows_the_staff_app(server, page):
    page.goto(f"{server}/#staff")
    page.frame_locator("#st-frame").locator("#security-connection.is-connected").wait_for(timeout=10000)
    assert page.locator("#st-qr").inner_text().strip()
    assert LIVE_APPS[server].state.attendee.organizer_token not in page.content()
    shot(page, "launcher.png")


def test_getting_crowded_is_a_quiet_step_on_both_pages(server, page):
    staff = page.context.new_page()
    staff.set_viewport_size({"width": 390, "height": 844})
    errors = []
    staff.on("pageerror", lambda e: errors.append(str(e)))
    page.on("pageerror", lambda e: errors.append(str(e)))
    staff.goto(f"{server}/security.html?token={LIVE_APPS[server].state.attendee.staff_token}")
    staff.locator("#security-status[data-level=clear]").wait_for(timeout=10000)
    page.goto(f"{server}/#demo")
    control(server, action="density", method="combined", threshold=5)      # the early step belongs to the 5 per m2 alert
    th = groups(server, 6, [NEARLY])
    staff.locator("#security-status[data-level=early]").wait_for(timeout=8000)
    assert "Getting crowded: 1 zone" == staff.locator("#security-headline").text_content()
    assert "RoboForge" in staff.locator("#security-early").text_content()
    assert staff.locator(".alert-item").count() == 0                  # nothing to answer yet
    page.wait_for_function("document.querySelector('#dab-text')?.textContent.startsWith('Getting crowded')", timeout=4000)
    shot(staff, "phone-early.png")
    shot(page, "organizer-early.png")
    th.join()
    staff.locator("#security-status[data-level=clear]").wait_for(timeout=10000)
    assert errors == []
    staff.close()
