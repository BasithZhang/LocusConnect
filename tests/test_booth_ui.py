"""Booth details, the Startup Alley talks with demo captions, and "Open as this visitor", in a real browser."""
import threading
import time
from urllib.parse import urlparse

import pytest

from report_seed import call, control


def simulation(server):
    control(server, action="mode", mode="simulation")
    control(server, action="sources", actual=False, simulated=True)
    control(server, action="reset")


def feed_sim(server, seconds, tag="S9", where=(4.0, 3.0)):
    stop = time.monotonic() + seconds

    def run():
        while time.monotonic() < stop:
            call(server, "/api/positions/ingest", {"source": "t", "kind": "simulated",
                                                    "positions": [{"tag": tag, "x": where[0], "y": where[1]}]})
            time.sleep(0.25)
    th = threading.Thread(target=run, daemon=True)
    th.start()
    return th


@pytest.fixture
def phone(server, page):
    page.set_viewport_size({"width": 390, "height": 844})
    simulation(server)
    yield page
    control(server, action="mode", mode="realtime")
    control(server, action="sources", actual=True, simulated=False)
    control(server, action="reset")


def open_card(page, server, booth):
    page.goto(f"{server}/phone.html?tag=S9")
    page.locator(f'.pm-booth[data-booth="{booth}"]').wait_for(state="attached", timeout=10000)
    page.locator(f'.pm-booth[data-booth="{booth}"]').dispatch_event("click")
    page.locator(".ph-v-booth .lb").wait_for(state="visible", timeout=5000)


def test_booth_card_shows_team_highlights_tags_and_next_demo(server, phone):
    th = feed_sim(server, 6)
    open_card(phone, server, "edgemind")
    text = phone.locator(".ph-v-booth").inner_text()
    assert "Team:" in text and "Four students" in text
    assert phone.locator(".lb-highlights li").count() >= 2
    assert phone.locator(".lb-tag").count() >= 2
    assert "Next demo:" in phone.locator(".lb-demo").inner_text()
    assert phone.locator(".lb-talks").count() == 0          # only Startup Alley has talks
    assert "At the booth now" in phone.locator(".ph-busy-now").inner_text()
    th.join()


def test_startup_alley_now_speaking_up_next_and_demo_captions(server, phone):
    requests = []
    phone.on("request", lambda r: requests.append(r.url))
    th = feed_sim(server, 8)
    open_card(phone, server, "startup")
    now = phone.locator(".lb-now")
    now.wait_for(state="visible", timeout=5000)
    assert "Now speaking:" in now.inner_text() and "PlantPal" in now.inner_text() and "until 10:16" in now.inner_text()
    assert "Up next:" in phone.locator(".lb-next").inner_text() and "QueueLess" in phone.locator(".lb-next").inner_text()
    assert phone.locator(".lb-cap-tag").inner_text() == "Demo captions \u2014 not live speech"
    assert phone.locator(".lb-line.is-current").inner_text().strip()
    labels = phone.locator(".lb-lang option").all_inner_texts()
    assert labels == ["English", "\u4e2d\u6587", "Bahasa Indonesia"]
    phone.locator(".lb-lang").select_option("zh")
    line = phone.locator(".lb-line.is-current").inner_text()
    assert any("\u4e00" <= ch <= "\u9fff" for ch in line)
    phone.locator(".lb-lang").select_option("id")
    assert phone.locator(".lb-line.is-current").get_attribute("lang") == "id"
    assert phone.locator(".lb-line.is-current").inner_text() != line
    assert all(urlparse(u).hostname in ("127.0.0.1", "localhost", None) for u in requests), requests   # no external calls
    th.join()


def test_captions_advance_with_the_event_clock(server, phone):
    phone.goto(f"{server}/phone.html?tag=S9")
    phone.wait_for_function("window.LocusBooth", timeout=5000)
    got = phone.evaluate("""async () => {
      const v = await (await fetch('/api/demo/venue')).json();
      const talk = v.booths.find(b => b.id === 'startup').schedule[0];
      const B = window.LocusBooth, a = 600 * 60;                       // 10:00 on the event clock
      const idx = [0, 4, 8, 12, 15.9].map(m => B.lineIndex(talk, 'zh', a + m * 60));
      return { idx, n: talk.captions.zh.length, now: B.nowNext(v.booths.find(b => b.id === 'startup').schedule, 12.5 * 3600),
               next: B.nowNext(v.booths.find(b => b.id === 'startup').schedule, 10.5 * 3600) };
    }""")
    assert got["idx"] == sorted(got["idx"]) and got["idx"][0] == 0 and got["idx"][-1] == got["n"] - 1
    assert got["now"]["now"] is None and got["now"]["next"]["start"] == "13:00"      # the lunch break
    assert got["next"]["now"]["start"] == "10:20" and got["next"]["next"]["start"] == "10:40"


def test_exhibitor_app_shows_the_booth_card(server, phone):
    status, links = call(server, "/api/demo/links")
    assert status == 200
    startup = next(x for x in links["exhibitors"] if x["booth_id"] == "startup")
    phone.set_viewport_size({"width": 1280, "height": 800})
    phone.goto(server + startup["path"])
    phone.locator("#ex-binfo .lb-team").wait_for(state="visible", timeout=8000)
    assert "Now speaking" in phone.locator("#ex-binfo").inner_text()


def test_live_demo_booth_card_and_open_as_visitor(server, page):
    simulation(server)
    th = feed_sim(server, 12)
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.goto(f"{server}/#demo")
    page.locator("#demo-visitor-random").wait_for(state="attached", timeout=20000)
    # nobody simulated yet or followed: the buttons say why through their state
    page.wait_for_function("document.querySelectorAll('#demo-l-tags .dm-tag').length >= 1 || !document.querySelector('#demo-visitor-random').disabled",
                           timeout=10000)
    page.click("#demo-tab-booths")
    page.locator('#demo-l-furniture [data-booth="edgemind"]').click()
    page.locator("#demo-booth-card .lb-team").wait_for(state="visible", timeout=5000)
    assert "EdgeMind AI" in page.locator("#demo-booth-card").inner_text()
    page.locator('#demo-booth-rows tr[data-booth-row="startup"]').click()
    page.locator("#demo-booth-card .lb-now").wait_for(state="visible", timeout=5000)
    assert "Demo captions" in page.locator("#demo-booth-card").inner_text()
    page.locator("#demo-booth-card .demo-card-close").click()
    assert page.locator("#demo-booth-card").is_hidden()
    page.click("#demo-tab-overview")                     # follow and the visitor buttons are on the Overview tab
    page.wait_for_function("!document.querySelector('#demo-visitor-random').disabled", timeout=10000)
    page.locator("#demo-follow").select_option("S9")
    page.wait_for_function("!document.querySelector('#demo-visitor-this').disabled", timeout=10000)
    with page.expect_popup() as popup:
        page.locator("#demo-visitor-this").click()
    assert "/phone.html?tag=S9" in popup.value.url
    popup.value.close()
    with page.expect_popup() as popup:
        page.locator("#demo-visitor-random").click()
    assert "/phone.html?tag=S9" in popup.value.url
    popup.value.close()
    th.join()
    control(server, action="mode", mode="realtime")
    control(server, action="sources", actual=True, simulated=False)
    control(server, action="reset")
