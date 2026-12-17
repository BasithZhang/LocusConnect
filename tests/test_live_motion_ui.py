"""Live demo map motion in a real browser: a dot glides between two updates, a long jump snaps, the noisy reading is
shown as a faint dot with noise On, and the trail is a smooth curve."""
import re

from report_seed import call, control, realtime

DOT = "#demo-l-tags [data-tag='GL1']"


def ingest(base, x, y, tag="GL1"):
    status, body = call(base, "/api/positions/ingest",
                        {"source": "motion-test", "kind": "actual", "positions": [{"tag": tag, "x": x, "y": y}]})
    assert status == 200, body


def xs_after_move(page, server, to):
    """Post the new position, then read the dot's x (SVG units) on every animation frame for 0.6 s."""
    ingest(server, 2.0, 3.0)                            # still fresh (a fix counts for 1 s)
    page.wait_for_timeout(300)
    page.evaluate("""() => { window.__xs = []; const t0 = performance.now();
        const tick = () => { const g = document.querySelector("#demo-l-tags [data-tag='GL1']");
          if (g) { const m = /translate\\(([-\\d.]+)/.exec(g.getAttribute('transform')); if (m) window.__xs.push(+m[1]); }
          if (performance.now() - t0 < 600) requestAnimationFrame(tick); };
        requestAnimationFrame(tick); }""")
    ingest(server, *to)
    page.wait_for_timeout(750)
    return page.evaluate("window.__xs")


def open_map(server, page, noise):
    realtime(server)
    control(server, action="reset")
    control(server, action="noise", on=noise)
    page.goto(f"{server}/#demo")
    page.wait_for_function("window.LocusMotion && document.getElementById('demo-l-tags')", timeout=20000)
    ingest(server, 2.0, 3.0)
    page.locator(DOT).wait_for(timeout=10000)
    page.wait_for_timeout(400)


def test_dot_glides_between_two_updates(server, page):
    open_map(server, page, noise=False)
    xs = xs_after_move(page, server, (3.0, 3.0))       # 1 m to the right: under the snap distance
    between = sorted({round(x, 1) for x in xs if 200.5 < x < 299.5})
    assert len(between) >= 4, xs                        # drawn at several places on the way, not in one jump
    top = xs.index(max(xs))
    assert all(b >= a - 0.5 for a, b in zip(xs[:top], xs[1:top + 1])), xs   # forwards ...
    assert max(xs) <= 300 + 55, xs                      # ... at most a short extrapolation past the fix ...
    assert abs(xs[-1] - 300) <= 1.0, xs                 # ... and it settles on the new position
    control(server, action="noise", on=True)


def test_long_jump_snaps(server, page):
    open_map(server, page, noise=False)
    xs = xs_after_move(page, server, (6.0, 3.0))       # 4 m: a drag or a re-entry, drawn at once
    assert not [x for x in xs if 205 < x < 595], xs
    assert abs(xs[-1] - 600) <= 1.0
    control(server, action="noise", on=True)


def test_noise_on_shows_raw_reading_and_smooth_trail(server, page):
    open_map(server, page, noise=True)
    page.wait_for_function("document.querySelectorAll('#demo-l-raw .dm-raw').length >= 1", timeout=5000)
    assert "smoothed" in page.locator(".demo-legend").inner_text()
    control(server, action="follow", tag="GL1")
    for i in range(12):                                 # walk right; the trail keeps 2 points a second
        ingest(server, 2.0 + 0.25 * i, 3.0 + (0.1 if i % 2 else -0.1))
        page.wait_for_timeout(260)
    page.wait_for_function("document.querySelector('#demo-l-path path.dm-path')", timeout=8000)
    d = page.locator("#demo-l-path path.dm-path").first.get_attribute("d")
    assert d.startswith("M") and "C" in d and not re.search(r"[LQ]", d), d   # cubic curve segments, not a polyline
