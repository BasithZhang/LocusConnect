"""The Live demo's density method buttons (a segmented row by the map), Alert-at level, alert outlines and feed
items, in a real browser."""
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
    page.wait_for_function("document.querySelectorAll('#demo-method [data-method]').length === 6", timeout=10000)
    page.click("#demo-tab-density")                       # the method buttons live in the side panel's Density tab


PRESSED = "#demo-method [data-method][aria-pressed=true]"
METHOD_IS = "document.querySelector(\"#demo-method [aria-pressed=true]\").dataset.method === '{}'"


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


def test_method_buttons_list_the_methods_by_the_map(server, page):
    open_demo(server, page)
    assert page.locator("#demo-method [data-method]").all_text_contents() == [
        "DBSCAN + Grid", "Grid", "DBSCAN", "KDE", "Voronoi", "k-NN"]
    assert page.locator(PRESSED).get_attribute("data-method") == "combined"   # the default: DBSCAN + Grid
    assert page.locator("#demo-method").get_attribute("aria-label") == "Density method"
    assert page.locator("#demo-method .demo-label").text_content() == "Density"
    # in the side panel's Density tab, and every button is visible
    assert page.locator("#demo-density-tab #demo-method").count() == 1
    assert all(b.is_visible() for b in page.locator("#demo-method [data-method]").all())
    assert all(b.get_attribute("title") for b in page.locator("#demo-method [data-method]").all())
    thr = page.locator("#demo-threshold")
    assert (thr.input_value(), thr.get_attribute("min"), thr.get_attribute("max")) == ("5", "1", "6")
    assert page.locator("#demo-density-tab label[for=demo-threshold] .demo-label").text_content() == "Alert at"
    offenders = page.evaluate("LocusHelp.untitledControls()")
    assert not [o for o in offenders if "demo-method" in o or "demo-threshold" in o], offenders


def test_choosing_a_method_sends_control(server, page):
    open_demo(server, page)
    control(server, action="density", method="knn", threshold=5)      # not the default: pressing it again sends nothing
    page.wait_for_function(METHOD_IS.format("knn"), timeout=5000)
    with page.expect_request(lambda r: r.url.endswith("/api/demo/control") and r.method == "POST") as sent:
        page.click("#demo-method [data-method=dbscan]")
    assert json.loads(sent.value.post_data) == {"action": "density", "method": "dbscan", "threshold": 5, "cell": 1}
    assert page.locator(PRESSED).get_attribute("data-method") == "dbscan"
    with page.expect_request(lambda r: r.url.endswith("/api/demo/control") and r.method == "POST") as sent:
        page.click("#demo-method [data-method=kde]")
    assert json.loads(sent.value.post_data) == {"action": "density", "method": "kde", "threshold": 5, "cell": 1}
    assert control(server, action="follow", tag=None)["density"]["method"] == "kde"
    with page.expect_request(lambda r: r.url.endswith("/api/demo/control") and r.method == "POST") as sent:
        page.fill("#demo-threshold", "3")
        page.press("#demo-threshold", "Enter")
    assert json.loads(sent.value.post_data) == {"action": "density", "method": "kde", "threshold": 3, "cell": 1}
    term = page.locator("#demo-method-desc abbr.term")
    # the description follows the server frame, which can lag the click by one frame
    page.wait_for_function("() => (document.querySelector('#demo-method-desc abbr.term') || {}).textContent === 'KDE'", timeout=5000)
    assert term.text_content() == "KDE" and term.get_attribute("title").startswith("Kernel density estimate")


def test_alert_outline_and_feed_item(server, page):
    open_demo(server, page)
    control(server, action="density", method="grid", threshold=2)    # Grid alerts on a group of six (k-NN needs 7)
    th = cluster(server, 5)
    label = page.locator("#demo-l-alerts .dm-alert-label").first
    label.wait_for(state="attached", timeout=6000)
    text = label.text_content()
    assert "6 people" in text and "/m²" in text
    if page.locator("#demo-tab-feed").is_visible():
        page.click("#demo-tab-feed")
    page.wait_for_function("document.querySelector('#demo-feed').textContent.includes('Crowded: RoboForge')",
                           timeout=6000)
    assert "RoboForge" in page.locator("#demo-alerts").text_content()
    th.join()


def test_alerts_empty_state(server, page):
    open_demo(server, page)
    page.wait_for_function("document.querySelector('#demo-alerts').textContent.includes('No crowded zones')",
                           timeout=6000)
    assert "Alert at" in page.locator("#demo-alerts").text_content()


def test_rejected_threshold_reverts(server, page):
    open_demo(server, page)
    page.route("**/api/demo/control", lambda route: route.fulfill(
        status=422, content_type="application/json", body=json.dumps({"detail": "threshold out of range"})))
    page.fill("#demo-threshold", "4")
    page.press("#demo-threshold", "Enter")
    page.wait_for_function("document.querySelector('#demo-threshold').value === '5'", timeout=3000)
    assert page.locator("#demo-feedback").text_content().strip() != ""


def test_out_of_range_threshold_is_not_sent(server, page):
    open_demo(server, page)
    sent = []
    page.on("request", lambda r: sent.append(r) if r.url.endswith("/api/demo/control") else None)
    page.fill("#demo-threshold", "9")
    page.press("#demo-threshold", "Enter")
    page.wait_for_function("document.querySelector('#demo-threshold').value === '5'", timeout=3000)
    assert "from 1 to 6" in page.locator("#demo-feedback").text_content() and sent == []


def test_reset_returns_to_the_default_and_five(server, page):
    open_demo(server, page)
    control(server, action="density", method="kde", threshold=4)
    page.wait_for_function(METHOD_IS.format("kde"), timeout=3000)
    control(server, action="reset")
    page.wait_for_function(METHOD_IS.format("combined") + " && document.querySelector('#demo-threshold').value === '5'",
                           timeout=3000)


# --- Research lab: the Density methods page ------------------------------------------------------------------

SCORE_KEYS = ("time_precision", "time_recall", "time_f1", "precision", "recall", "f1", "false_alarms_per_min", "delay_median_s", "delay_p95_s", "density_mae",
              "flicker_per_min", "cost_median_ms", "cost_p95_ms")
LABELS = {"grid": "Grid", "dbscan": "DBSCAN", "kde": "KDE", "voronoi": "Voronoi", "knn": "k-NN",
          "lab_grid": "Lab grid", "grid_1m": "Grid 1 m"}


def _ms(v):
    return {"mean": v, "sd": None if v is None else 0.05, "n": 0 if v is None else 2}


def _cell(f1_on, f1_off, rob):
    on = {k: _ms(0.5) for k in SCORE_KEYS}
    off = {k: _ms(0.6) for k in SCORE_KEYS}
    on["f1"], off["f1"] = _ms(f1_on), _ms(f1_off)
    on["time_f1"], off["time_f1"] = _ms(f1_on), _ms(f1_off)
    return {"on": on, "off": off, "robustness": _ms(rob)}


def _lab_cell():
    c = _cell(0.0, 0.0, None)
    c["own_reference"] = {"threshold": 5.0, "reference_crowded_share": _ms(0.04),
                          "on": {"time_f1": _ms(0.31)}, "off": {"time_f1": _ms(0.42)}}
    return c


FIXTURE = {
    "schema_version": 2, "generated": "2026-12-17T12:00:00+08:00",
    "config": {"sizes": [20, 60], "seeds": 2, "minutes": 2.0, "frame_s": 0.2, "fresh_s": 1.0, "threshold": 2.0,
               "reference": "people within 1.0 m, self included, / π m²", "crowd_model": "cfsm", "quick": False},
    "methods": {m: {"label": l, "params": {"k": 4} if m == "knn" else {"cell_m": 0.5},
                    "demo": m not in ("lab_grid", "grid_1m")} for m, l in LABELS.items()},
    "results": {"grid": {"20": _cell(0.4, 0.5, None), "60": _cell(0.6, 0.7, 0.86)},
                "knn": {"20": _cell(None, None, None), "60": _cell(0.8, 0.9, 0.89)},
                "lab_grid": {"20": _lab_cell(), "60": _lab_cell()}},
    "reference_crowded_share": {"20": _ms(0.3), "60": _ms(0.88)},
    "notes": ["Grid counts people in 0.5 m squares and needs at least 2 in one square, so it really alerts at about "
              "8 people/m², whatever the Alert at level says."],
    "best": {"method": "knn", "reason": "highest mean F1 with UWB noise On at 60 people (0.80)"},
    "verdicts": {"grid": "Grid: F1 0.60 with UWB noise On, 0.70 Off; behind the best on these simulated runs",
                 "knn": "k-NN: F1 0.80 with UWB noise On, 0.90 Off; best on these simulated runs"},
}


def open_density(server, page, status=200, body=None):
    page.route("**/api/density-methods**", lambda route: route.fulfill(
        status=status, content_type="application/json",
        body=json.dumps(FIXTURE if body is None else body)))
    page.goto(f"{server}/#density")
    page.locator("#page-density").wait_for(state="visible", timeout=20000)


def test_density_page_in_lab_part(server, page):
    open_density(server, page)
    assert page.locator('.part-switcher [aria-current="page"]').get_attribute("data-part") == "lab"
    labels = [t.strip() for t in page.locator(".sidebar .nav-link:visible .nav-label").all_inner_texts()]
    assert labels == ["Live Monitor", "Experiments & Results", "Density methods", "Architecture & configuration"]
    page.locator(".howto[data-hint=density]").wait_for(state="visible", timeout=5000)


def test_density_page_shows_on_and_off_side_by_side(server, page):
    open_density(server, page)
    page.locator("#dm-table").wait_for(timeout=10000)
    head = page.locator("#dm-table thead").inner_text()
    assert "Time-F1" in head and "Per-alert F1" in head and "On" in head and "Off" in head
    assert page.locator("#dm-size option").all_text_contents() == ["20", "60"]
    assert page.input_value("#dm-size") == "60"
    legend = page.locator("#dm-chart").text_content()
    assert "UWB noise On" in legend and "UWB noise Off" in legend
    before = page.locator("#dm-table tbody").inner_text()
    page.select_option("#dm-size", "20")
    page.wait_for_function("t => document.querySelector('#dm-table tbody').innerText !== t", arg=before, timeout=3000)


def test_density_page_switches_between_the_alert_levels(server, page):
    """The committed reports: 5 people/m2 (the Live demo's level) first, the first comparison at 2 one press away."""
    page.goto(f"{server}/#density")
    page.locator("#dm-layouts").wait_for(timeout=10000)
    assert page.locator(".dm-levels [aria-pressed=true]").get_attribute("data-level") == "5"
    assert page.locator('#dm-table tr[data-method="combined"]').count() == 1
    assert page.locator("#dm-layouts tbody tr").count() == 8 and page.locator("#dm-dur-alerts tbody tr").count() == 4
    page.click('.dm-levels [data-level="2"]')
    page.locator('#dm-table tr[data-method="lab_grid"]').wait_for(timeout=10000)
    assert page.locator("#dm-layouts").count() == 0 and "2 people/m²" in page.locator(".dm-summary").inner_text()


def test_density_page_renders_nulls_as_dash(server, page):
    open_density(server, page)
    page.locator("#dm-table").wait_for(timeout=10000)
    page.select_option("#dm-size", "20")
    cell = page.locator('#dm-table tr[data-method="knn"] td[data-score="f1"][data-cond="on"]')
    cell.wait_for(timeout=3000)
    assert cell.inner_text().strip() == "—"
    assert cell.get_attribute("title").startswith("Not defined on these runs")
    text = page.locator("#page-density").inner_text()
    assert "NaN" not in text and "null" not in text


def test_density_page_empty_state(server, page):
    open_density(server, page, status=404, body={"detail": "Run scripts/density_compare.py first."})
    empty = page.locator(".density-empty")
    empty.wait_for(timeout=10000)
    assert "scripts/density_compare.py" in empty.text_content()


def test_density_glossary(server, page):
    open_density(server, page)
    page.locator("#dm-table").wait_for(timeout=10000)
    page.wait_for_function("['DBSCAN', 'KDE', 'Voronoi', 'k-NN'].every(t => [...document.querySelectorAll("
                           "'#page-density abbr.term')].some(a => a.textContent === t))", timeout=8000)


def test_density_page_notes_lab_grid_and_crowded_share(server, page):
    open_density(server, page)
    page.locator("#dm-table").wait_for(timeout=10000)
    assert "8 people/m²" in page.locator("#dm-notes").inner_text()
    nc = page.locator('#dm-table tr[data-method="lab_grid"] .dm-nc')
    assert nc.inner_text().strip() == "not comparable at threshold 2"
    assert "0.31" in nc.get_attribute("title") and "0.42" in nc.get_attribute("title")
    assert "88 % of the time at 60 people" in page.locator(".dm-summary").inner_text()
    assert "Lab grid" not in page.locator("#dm-chart").text_content()
    assert "Time-F1" in page.locator("#dm-chart").text_content()


# ---------------------------------------------------------------- the accuracy view (Density tab, organizer only)

CROWD8 = RF6 + [(1.3, 5.6), (1.2, 5.6)]     # 8 people within 1 m of each other: the reference says crowded


def sim_cluster(server, seconds):
    """Simulation: eight simulated readings and their true positions at RoboForge, every 0.2 s on a thread."""
    control(server, action="mode", mode="simulation")
    stop = time.monotonic() + seconds

    def run():
        while time.monotonic() < stop:
            for kind in ("simulated", "truth"):
                post(server, "/api/positions/ingest", {"source": "ui-test", "kind": kind, "positions": [
                    {"tag": f"Q{i}", "x": x, "y": y} for i, (x, y) in enumerate(CROWD8)]})
            time.sleep(0.2)
    th = threading.Thread(target=run, daemon=True)
    th.start()
    return th


def test_accuracy_view_in_simulation_and_reference_outline(server, page):
    open_demo(server, page)
    control(server, action="mode", mode="simulation")
    th = sim_cluster(server, 7)
    page.wait_for_function("document.querySelector('#demo-accuracy').textContent.includes('Crowded')", timeout=8000)
    text = page.locator("#demo-accuracy").text_content()
    assert "Reference" in text and "Max density" in text and "Agreement (time-F1)" in text
    assert page.locator("#demo-accuracy .demo-acc-table tbody tr").count() == 2
    assert not page.locator("#demo-ref-toggle").is_disabled()
    page.check("#demo-ref-toggle")
    page.locator("#demo-l-alerts .dm-ref polygon").first.wait_for(state="attached", timeout=4000)
    page.uncheck("#demo-ref-toggle")
    page.wait_for_function("!document.querySelector('#demo-l-alerts .dm-ref')", timeout=4000)
    th.join()


def test_accuracy_view_says_it_cannot_be_measured_in_real_time(server, page):
    open_demo(server, page)
    control(server, action="mode", mode="realtime")
    page.wait_for_function("document.querySelector('#demo-accuracy').textContent.includes(\"can't be measured\")",
                           timeout=6000)
    assert page.locator("#demo-ref-toggle").is_disabled()


def test_dbscan_draws_every_cluster_with_its_density(server, page):
    open_demo(server, page)
    control(server, action="density", method="dbscan", threshold=6)     # 6 /m2: the cluster stays below it
    control(server, action="mode", mode="realtime")
    control(server, action="sources", actual=True, simulated=False)
    grid = [(2.0 + 0.55 * i, 3.0 + 0.55 * j) for i in range(3) for j in range(3)]   # 9 people, 0.55 m apart
    stop = time.monotonic() + 5

    def run():
        while time.monotonic() < stop:
            post(server, "/api/positions/ingest", {"source": "ui-test", "kind": "actual", "positions": [
                {"tag": f"G{i}", "x": x, "y": y} for i, (x, y) in enumerate(grid)]})
            time.sleep(0.2)
    th = threading.Thread(target=run, daemon=True)
    th.start()
    label = page.locator("#demo-l-alerts .dm-cluster-label").first
    label.wait_for(state="attached", timeout=6000)
    assert "/m²" in label.text_content()
    th.join()


def test_grid_cell_and_alert_level_are_easy_to_find(server, page):
    open_demo(server, page)
    sel = page.locator("#demo-grid-cell")
    assert sel.input_value() == "1" and sel.locator("option").all_text_contents() == ["0.5 m", "1 m", "1.5 m", "2 m"]
    page.click("#demo-method [data-method=grid]")
    page.wait_for_function("document.querySelector('#demo-legend-density').textContent.includes('Grid, 1 m cells')", timeout=5000)
    with page.expect_request(lambda r: r.url.endswith("/api/demo/control") and r.method == "POST") as sent:
        sel.select_option("1.5")
    assert json.loads(sent.value.post_data) == {"action": "density", "method": "grid", "threshold": 5, "cell": 1.5}
    assert control(server, action="follow", tag=None)["density"]["cell_m"] == 1.5
    page.wait_for_function("document.querySelector('#demo-alert-level').textContent.includes('1.5 m cells')", timeout=5000)
    page.click("#demo-tab-overview")
    page.click("#demo-alert-change")                                  # Overview's Safety block leads to the control
    assert page.evaluate("document.activeElement.id") == "demo-threshold"
