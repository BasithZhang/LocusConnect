"""Honest drawing of live positions (dist/live-motion.js) in a real browser: a dot glides only between two real
samples at most 0.3 s apart, holds then jumps across a dropout, never runs ahead of the newest sample; Smooth display
Off draws the raw samples; trails are polylines of the recorded points, broken at gaps; the raw UWB reading is drawn
with noise On. The motion logic is checked with explicit clocks (no timing flakes); the map with a live server.

(Replaces test_dot_glides_between_two_updates, a flaky timing test of the old glide-and-extrapolate drawing.)"""
from report_seed import call, control, realtime

DOT = "#demo-l-tags [data-tag='GL1']"


def ingest(base, x, y, tag="GL1"):
    status, body = call(base, "/api/positions/ingest",
                        {"source": "motion-test", "kind": "actual", "positions": [{"tag": tag, "x": x, "y": y}]})
    assert status == 200, body


def open_map(server, page, noise):
    realtime(server)
    control(server, action="reset")
    control(server, action="noise", on=noise)
    page.goto(f"{server}/#demo")
    page.wait_for_function("window.LocusMotion && document.getElementById('demo-l-tags')", timeout=20000)


def motion(page, script):
    """Run `script` with `M = LocusMotion.create()` and `up(x, age, now, opts)` (one sample of tag A)."""
    return page.evaluate("""(script) => {
        const M = LocusMotion.create();
        const up = (x, now, opts) => M.update([{tag: 'A', x, y: 1, age: 0}], opts || {smooth: true, noise: false}, now);
        return (new Function('M', 'up', script))(M, up); }""", script)


def test_glides_between_close_samples_and_never_runs_ahead(server, page):
    open_map(server, page, noise=False)
    r = motion(page, """up(2.0, 10.0); up(2.1, 10.1);
        return [M.pos('A', 10.1)[0], M.pos('A', 10.15)[0], M.pos('A', 10.2)[0], M.pos('A', 10.6)[0], M.jumps('A')];""")
    assert r[0] == 2.0 and 2.0 < r[1] < 2.1          # starts where it was drawn, glides ...
    assert r[2] == r[3] == 2.1                        # ... and holds on the newest sample: no extrapolation
    assert r[4] == 0


def test_a_dropout_is_not_bridged(server, page):
    open_map(server, page, noise=False)
    r = motion(page, """up(2.0, 10.0); const before = M.pos('A', 10.5)[0]; up(2.4, 10.7);
        return [before, M.pos('A', 10.7)[0], M.pos('A', 10.75)[0], M.jumps('A')];""")
    assert r[0] == 2.0                                # held at the last sample during the 0.7 s gap ...
    assert r[1] == r[2] == 2.4 and r[3] == 1          # ... then a jump, never a glide across it


def test_smooth_display_off_draws_raw_samples(server, page):
    open_map(server, page, noise=True)
    r = motion(page, """const o = {smooth: false, noise: true}; up(2.0, 10.0, o); up(2.1, 10.1, o); up(2.5, 10.2, o);
        return [M.pos('A', 10.2)[0], M.pos('A', 10.25)[0]];""")
    assert r == [2.5, 2.5]


def test_noise_on_light_smoothing_is_the_mean_of_three(server, page):
    open_map(server, page, noise=True)
    r = motion(page, """const o = {smooth: true, noise: true}; up(2.0, 10.0, o); up(2.3, 10.1, o); up(2.6, 10.2, o);
        up(2.9, 10.3, o); return M.pos('A', 11.0)[0];""")
    assert abs(r - 2.6) < 1e-9                        # (2.3 + 2.6 + 2.9) / 3


def test_trails_are_polylines_broken_at_gaps(server, page):
    open_map(server, page, noise=False)
    raw, smooth = page.evaluate("""() => {
        const pts = [[1, 1, 0], [1.5, 1.2, 0.5], [2, 1, 1.0], [2.5, 1.2, 1.5], [3, 1, 4.0], [3.5, 1, 4.5]];
        return [LocusMotion.trailPath(pts, {smooth: false}), LocusMotion.trailPath(pts, {smooth: true})]; }""")
    assert raw["d"] == "M1 1L1.5 1.2L2 1L2.5 1.2M3 1L3.5 1"      # the recorded points; a new piece after 2.5 s
    assert "C" not in smooth["d"] and smooth["d"].count("M") == 2
    assert smooth["d"].startswith("M1 1L1.5 1.1")                 # light 3-point smoothing of the inner points
    assert raw["end"] == [3.5, 1]


def test_live_map_holds_then_jumps_and_shows_raw_reading(server, page):
    open_map(server, page, noise=True)
    ingest(server, 2.0, 3.0)
    page.locator(DOT).wait_for(timeout=10000)
    page.wait_for_function("document.querySelectorAll('#demo-l-raw .dm-raw').length >= 1", timeout=5000)
    assert "Raw UWB reading" in page.locator(".demo-legend").inner_text()
    page.wait_for_timeout(300)
    page.evaluate("""() => { window.__xs = []; const t0 = performance.now();
        const tick = () => { const g = document.querySelector("#demo-l-tags [data-tag='GL1']");
          if (g) { const m = /translate\\(([-\\d.]+)/.exec(g.getAttribute('transform')); if (m) window.__xs.push(+m[1]); }
          if (performance.now() - t0 < 1200) requestAnimationFrame(tick); };
        requestAnimationFrame(tick); }""")
    page.wait_for_timeout(500)                       # no new sample for 0.5 s: a dropout
    ingest(server, 3.0, 3.0)
    page.wait_for_timeout(900)
    xs = page.evaluate("window.__xs")
    assert not [x for x in xs if 201 < x < 299], xs   # never drawn between the two samples
    assert abs(xs[-1] - 300) <= 1.0, xs
    control(server, action="noise", on=True)


def test_smooth_display_toggle_is_remembered(server, page):
    open_map(server, page, noise=False)
    box = page.locator("#demo-smooth")
    assert box.is_checked() and "dropout" in box.locator("xpath=..").get_attribute("title")
    box.uncheck()
    page.reload()
    page.wait_for_function("document.getElementById('demo-smooth')", timeout=20000)
    assert not page.locator("#demo-smooth").is_checked()
    page.locator("#demo-smooth").check()


def test_long_jump_snaps_and_trail_is_a_polyline(server, page):
    open_map(server, page, noise=False)
    ingest(server, 2.0, 3.0)
    page.locator(DOT).wait_for(timeout=10000)
    control(server, action="follow", tag="GL1")
    for i in range(8):                                # walk right; the trail keeps 2 points a second
        ingest(server, 2.0 + 0.25 * i, 3.0 + (0.1 if i % 2 else -0.1))
        page.wait_for_timeout(260)
    page.wait_for_function("document.querySelector('#demo-l-path path.dm-path')", timeout=8000)
    d = page.locator("#demo-l-path path.dm-path").first.get_attribute("d")
    assert d.startswith("M") and "L" in d and "C" not in d, d
    ingest(server, 6.0, 3.0)                          # 4 m at once (a drag, a re-entry): drawn at once
    page.wait_for_function(
        "(() => { const g = document.querySelector(\"#demo-l-tags [data-tag='GL1']\");"
        " return g && /translate\\(600/.test(g.getAttribute('transform')); })()", timeout=3000)
