import pytest

from backend.event_stats import EventStats
from backend.report_html import TERMS, render
from backend.reports import booth_report, event_report, person_report, photo_uris
from backend.svg_charts import line_chart
from report_fixtures import TAGS, make_store, run_event


@pytest.fixture(scope="module")
def event_run():
    return run_event()


@pytest.fixture
def reports(event_run, tmp_path):
    venue, stats, now = event_run
    store = make_store(tmp_path)
    ev = event_report(stats, now, venue=venue, event_id="20261217-100000", mode="simulation",
                      reviews=store.reviews(), photos=store.photos())
    edge = [p for p in store.photos() if p["booth_id"] == "edgemind"]
    br = booth_report(ev, "edgemind", reviews=store.reviews(), photos=store.photos(),
                      photo_uris=photo_uris(store, edge))
    pr = person_report(stats, "P01", now, venue=venue, event_id="20261217-100000", mode="simulation",
                       reviews=store.reviews(), photos=store.photos(),
                       photo_uris=photo_uris(store, [p for p in store.photos() if p["tag"] == "P01"]))
    return {"event": ev, "booth": br, "person": pr}


@pytest.mark.parametrize("kind", ["event", "booth", "person"])
def test_downloads_are_self_contained(reports, kind):
    html = render(reports[kind], kind, tools=False)
    for bad in ("<script", "<link", 'src="http', 'src="/', 'href="/', 'href="http'):
        assert bad not in html, bad
    assert html.startswith("<!DOCTYPE html>") and "<style>" in html and "@media print" in html
    assert html.count("<svg") >= (5 if kind == "event" else 1)
    if kind in ("booth", "person"):
        assert "data:image/jpeg;base64," in html


def test_viewing_has_tools_and_hint(reports):
    html = render(reports["event"], "event", tools=True, links={"html": "/x.html?download=1", "json": "/x.json?download=1"})
    assert 'id="dl-html"' in html and 'id="dl-json"' in html and 'class="howto"' in html
    assert html.count("<script") == 1 and 'href="/x.html?download=1"' in html


def test_text_is_escaped(reports):
    html = render(reports["person"], "person", tools=False)
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html


def test_glossary_terms_are_abbr(reports):
    from html import escape
    html = render(reports["booth"], "booth", tools=False)
    assert '<abbr class="term" title="' + escape(TERMS["conversion rate"]) in html
    ev = render(reports["event"], "event", tools=False)
    assert ev.count('<abbr class="term"') >= 5


def test_empty_states_say_what_happened():
    from backend.demo_venue import load_venue
    venue = load_venue()
    stats = EventStats(venue, 0.0)
    stats.freeze(5.0)
    ev = event_report(stats, 5.0, venue=venue, event_id="e", mode="realtime", reviews=[], photos=[])
    html = render(ev, "event", tools=False)
    assert "No visitors were seen during this event." in html and "No crowding alerts" in html
    assert "Positions from real tags" in html


def test_event_html_has_no_tags(reports):
    for kind in ("event", "booth"):
        html = render(reports[kind], kind, tools=True, links={})
        assert not any(t in html for t in TAGS), kind
    assert "Positions from the simulated crowd" in render(reports["event"], "event", tools=False)


def test_line_chart_reference_lines():
    svg = line_chart([("CO₂", [(0, 500), (60, 1500)])], y_label="ppm", ref_lines=[(1000, "1000 ppm"), (1400, "1400 ppm")])
    assert "1000 ppm" in svg and "1400 ppm" in svg and svg.count('<line class="ref"') == 2
    assert svg.startswith('<svg role="img"') and "<title>" in svg
