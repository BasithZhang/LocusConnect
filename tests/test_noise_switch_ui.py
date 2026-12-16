"""The one "UWB noise On/Off" switch on every page that shows simulated UWB positions, in a real browser."""
import json
import re
import urllib.request

import pytest

from data_marks import needs_data


def post(base, path, body):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=30))


def get(base, path):
    return json.load(urllib.request.urlopen(base + path, timeout=30))


def pressed(pg, switch, which):
    return pg.locator(f'{switch} [data-noise="{which}"]').get_attribute("aria-pressed")


PAGES = [pytest.param("demo", id="demo"), pytest.param("live", id="live"),
         pytest.param("venue", id="venue", marks=needs_data("venues")),
         pytest.param("insights", id="insights", marks=needs_data("venues")),
         pytest.param("operations", id="operations", marks=needs_data("venues")),
         pytest.param("companion", id="companion", marks=needs_data("venues"))]


@pytest.mark.parametrize("name", PAGES)
def test_switch_is_worded_the_same_everywhere(server, page, name):
    page.goto(f"{server}/#{name}")
    switch = page.locator(f"#page-{name} .noise-switch:visible")
    switch.first.wait_for(timeout=20000)
    assert switch.count() == 1
    assert re.search(r"UWB noise\s*On\s*Off", switch.text_content())
    assert switch.get_attribute("aria-label") == "UWB noise"
    assert switch.get_attribute("title")


def test_lab_switch_disabled_for_scripted(server, page):
    post(server, "/api/control", {"action": "scenario", "scenario": "dispersed"})
    page.goto(f"{server}/#live")
    switch = page.locator('#live-noise[aria-disabled="true"]')
    switch.wait_for()
    assert "exact paths" in switch.get_attribute("title")
    # Disabled means neither On nor Off is in effect, so neither button looks pressed.
    assert pressed(page, "#live-noise", "on") == "false"
    assert pressed(page, "#live-noise", "off") == "false"


def test_demo_switch_looks_like_the_others(server, page):
    page.goto(f"{server}/#demo")
    switch = page.locator("#demo-noise")
    switch.wait_for()
    assert "noise-switch" in switch.get_attribute("class")
    assert "demo-seg" not in switch.get_attribute("class")
    assert switch.locator(".noise-switch-label").count() == 1
    assert pressed(page, "#demo-noise", "on") in ("true", "false")


@needs_data("jupedsim/convergence.json")
def test_lab_switch_drives_fog_input(server, page):
    post(server, "/api/control", {"action": "scenario", "scenario": "jps_convergence"})
    page.goto(f"{server}/#live")
    page.locator("#live-noise:not([aria-disabled])").wait_for()
    page.locator("#live-noise [data-noise=off]").click()
    page.wait_for_function("document.querySelector('#live-noise [data-noise=off]').getAttribute('aria-pressed') === 'true'")
    assert get(server, "/api/state")["fog_input"] == "truth"
    page.locator("#live-noise [data-noise=on]").click()
    page.wait_for_function("document.querySelector('#live-noise [data-noise=on]').getAttribute('aria-pressed') === 'true'")
    assert get(server, "/api/state")["fog_input"] == "uwb"


@needs_data("venues/nycu_festival/meta.json")
def test_venue_switch_drives_fog_input(server, page):
    post(server, "/api/venue/control", {"action": "load", "run": "nycu_festival"})
    page.goto(f"{server}/#venue")
    page.locator("#venue-noise:not([aria-disabled])").wait_for()
    page.locator("#venue-noise [data-noise=off]").click()
    page.wait_for_function("document.querySelector('#venue-noise [data-noise=off]').getAttribute('aria-pressed') === 'true'")
    assert get(server, "/api/venue/state")["fog_input"] == "truth"


@needs_data("venues/nycu_festival/insights.json")
def test_insights_switch_changes_source(server, page):
    page.goto(f"{server}/#insights")
    page.locator("#ins-run").wait_for()
    page.locator("#ins-run").select_option("nycu_festival")
    page.locator("#insights-noise [data-noise=on]").wait_for()
    page.locator("#insights-noise [data-noise=on]").click()
    page.locator(".ins-notice").wait_for(state="visible")
    assert "UWB fixes" in page.locator(".ins-notice").text_content()
    page.locator("#insights-noise [data-noise=off]").click()
    page.locator(".ins-notice").wait_for(state="detached")


@needs_data("venues/nycu_festival/live.json")
def test_replay_live_pages_explain_why_disabled(server, page):
    for name, switch in (("operations", "#ops-noise"), ("companion", "#cc-noise")):
        page.goto(f"{server}/#{name}")
        sw = page.locator(f'{switch}[aria-disabled="true"]')
        sw.wait_for()
        assert "exact positions only" in sw.get_attribute("title")


@needs_data("jupedsim/convergence.json")
def test_rejected_noise_change_reverts(server, page):
    post(server, "/api/control", {"action": "scenario", "scenario": "jps_convergence"})
    page.goto(f"{server}/#live")
    page.locator("#live-noise:not([aria-disabled])").wait_for()
    page.route("**/api/control", lambda r: r.fulfill(status=409, body='{"detail":"Demo controls are locked during evaluation."}',
                                                      content_type="application/json"))
    page.locator("#live-noise [data-noise=off]").click()
    page.wait_for_function("document.querySelector('#live-noise-note').textContent.includes('locked')")
    assert pressed(page, "#live-noise", "on") == "true"
    assert pressed(page, "#live-noise", "off") == "false"


def insights_run_and_booth(server):
    for run in get(server, "/api/venue/insights/runs"):
        data = get(server, "/api/venue/insights?run=" + run["id"])
        sources = data.get("sources", {})
        if sources.get("uwb") and sources["uwb"].get("booths") and sources.get("truth", {}).get("booths"):
            return run["id"], sources["uwb"]["booths"][0]["id"]
    pytest.skip("needs a venue run whose insights hold a UWB source")


@needs_data("venues")
def test_portal_switch_changes_source_and_insights_follows(server, page):
    run, booth = insights_run_and_booth(server)
    page.goto(f"{server}/#portal?run={run}&booth={booth}")
    page.locator("#portal-noise:not([aria-disabled])").wait_for(timeout=20000)
    page.locator("#portal-noise [data-noise=on]").click()
    page.locator("#portal-noise [data-noise=on][aria-pressed=true]").wait_for(timeout=20000)
    assert page.evaluate("localStorage.getItem('ins.src')") == "uwb"
    page.locator("#portal-noise [data-noise=off]").click()
    page.locator("#portal-noise [data-noise=off][aria-pressed=true]").wait_for(timeout=20000)
    assert page.evaluate("localStorage.getItem('ins.src')") == "truth"
    # Crowd Insights, opened first with UWB, must pick up the portal's later choice when it is shown again.
    page.evaluate("localStorage.setItem('ins.src', 'uwb')")
    page.goto(f"{server}/#insights")
    page.locator("#insights-noise [data-noise=on][aria-pressed=true]").wait_for(timeout=20000)
    page.evaluate("location.hash = '#portal?run=%s&booth=%s'" % (run, booth))
    page.locator("#portal-noise [data-noise=on][aria-pressed=true]").wait_for(timeout=20000)
    page.locator("#portal-noise [data-noise=off]").click()
    page.wait_for_function("localStorage.getItem('ins.src') === 'truth'")
    page.evaluate("location.hash = '#insights'")
    page.locator("#insights-noise [data-noise=off][aria-pressed=true]").wait_for(timeout=10000)
