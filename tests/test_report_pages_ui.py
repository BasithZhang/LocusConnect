"""Report pages in a real browser: downloads, remembered hint, titled controls, print view."""
import json
from pathlib import Path

import pytest

from report_seed import control, seeded_event


@pytest.fixture(scope="module")
def report_url(server):
    ev = seeded_event(server)
    yield server + ev["report"]
    control(server, action="reset")


def test_report_page_downloads(page, report_url):
    page.goto(report_url)
    with page.expect_download() as info:
        page.click("#dl-html")
    d = info.value
    assert d.suggested_filename.endswith(".html")
    assert "<script" not in Path(d.path()).read_text(encoding="utf-8")
    with page.expect_download() as info:
        page.click("#dl-json")
    data = json.loads(Path(info.value.path()).read_text(encoding="utf-8"))
    assert data["attendance"]["total_visitors"] >= 2


def test_report_hint_dismissal_is_remembered(page, report_url):
    page.goto(report_url)
    hint = page.locator('.howto[data-hint="report"]')
    assert hint.is_visible()
    hint.locator("button").click()
    assert not hint.is_visible()
    page.reload()
    assert not page.locator('.howto[data-hint="report"]').is_visible()


def test_report_controls_have_titles(page, report_url):
    page.goto(report_url)
    for el in page.locator("a.button, button").all():
        if el.is_visible():
            assert (el.get_attribute("title") or "").strip(), el.inner_text()


def test_print_hides_toolbar(page, report_url):
    page.goto(report_url)
    page.emulate_media(media="print")
    assert not page.locator(".report-tools").is_visible()
    assert "Event report" in page.locator("h1").inner_text()
