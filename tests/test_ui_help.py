"""How-to hints, tooltips and the glossary, in a real browser."""
import pytest

from data_marks import needs_data

PAGES = [pytest.param("demo", id="demo"), pytest.param("exhibitor", id="exhibitor"),
         pytest.param("attendee", id="attendee"), pytest.param("live", id="live"),
         pytest.param("experiments", id="experiments"), pytest.param("configuration", id="configuration"),
         pytest.param("density", id="density"),
         pytest.param("venue", id="venue", marks=needs_data("venues")),
         pytest.param("insights", id="insights", marks=needs_data("venues")),
         pytest.param("operations", id="operations", marks=needs_data("venues")),
         pytest.param("companion", id="companion", marks=needs_data("venues"))]


@pytest.mark.parametrize("name", PAGES)
def test_every_control_has_a_tooltip(server, page, name):
    page.goto(f"{server}/#{name}")
    page.locator(f"#page-{name}").wait_for(state="visible")
    page.wait_for_function("window.LocusHelp !== undefined")
    page.wait_for_timeout(1500)  # let the page render its controls and the debounced annotate run
    offenders = page.evaluate("LocusHelp.untitledControls()")
    assert offenders == [], f"controls without a title on #{name}: {offenders}"


def test_hint_dismissal_is_remembered(server, page):
    page.goto(f"{server}/#live")
    hint = page.locator(".howto[data-hint=live]")
    hint.wait_for(state="visible")
    hint.locator("button").click()
    assert not hint.is_visible()
    page.reload()
    page.wait_for_function("window.LocusHelp !== undefined")
    page.wait_for_timeout(300)
    assert not page.locator(".howto[data-hint=live]").is_visible()
    page.locator("#show-hints").click()
    page.locator(".howto[data-hint=live]").wait_for(state="visible")


def test_hints_work_when_storage_throws(server, browser):
    context = browser.new_context(viewport={"width": 1400, "height": 900})
    context.add_init_script("Storage.prototype.setItem = () => { throw new Error('blocked') };"
                            "Storage.prototype.getItem = () => { throw new Error('blocked') }")
    pg = context.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(f"{server}/#live")
    hint = pg.locator(".howto[data-hint=live]")
    hint.wait_for(state="visible")
    hint.locator("button").click()
    assert not hint.is_visible()
    pg.locator(".part-switcher a", has_text="Venue replay").click()
    pg.locator("#page-venue").wait_for(state="visible")
    assert pg.evaluate("location.hash").startswith("#venue")
    context.close()
    assert errors == []


def test_jargon_has_plain_tooltips(server, page):
    page.goto(f"{server}/#experiments")
    term = page.locator("#page-experiments abbr.term", has_text="σ").first
    term.wait_for(state="attached", timeout=20000)
    assert term.get_attribute("title").startswith("Sigma")
    page.goto(f"{server}/#configuration")
    term = page.locator("#page-configuration abbr.term", has_text="DBSCAN").first
    term.wait_for(state="attached", timeout=10000)
    assert term.get_attribute("title").startswith("Groups people who stand within 0.55 m of each other")


def test_annotate_is_idempotent_and_skips_controls(server, page):
    page.goto(f"{server}/#configuration")
    page.wait_for_function("window.LocusHelp !== undefined")
    page.evaluate("LocusHelp.annotate(document.body); LocusHelp.annotate(document.body)")
    assert page.locator("abbr.term abbr.term").count() == 0
    assert page.locator("button abbr.term, select abbr.term, option abbr.term").count() == 0


def test_demo_empty_state_says_what_to_do(server, page):
    page.goto(f"{server}/#demo")
    item = page.locator("#page-demo li.is-empty").first
    item.wait_for(state="attached", timeout=20000)
    assert "add a test tag" in item.text_content()  # the list is shown in Real-time mode
