"""Drawing live positions (dist/live-motion.js) in a real browser. Exact positions (noise Off): a dot glides only
between two samples at most GAP_S (0.6 s, was 0.3 s: the 20 Hz stream bridges short gaps) apart, holds then jumps
across a longer dropout, never runs ahead of the newest sample. With the fog node's estimate (noise On): the dot follows
the estimate and blends each correction in, never faster than CATCH_MPS (no jump). Smooth display Off draws the raw
samples; trails are polylines, broken at gaps; the raw UWB reading is drawn with noise On. The motion logic is checked
with explicit clocks (no timing flakes); the map with a live server.

(Replaces test_dot_glides_between_two_updates, a flaky timing test of the old glide-and-extrapolate drawing.)"""
import pytest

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


def test_a_short_gap_is_glided_over(server, page):
    open_map(server, page, noise=False)
    r = motion(page, """up(2.0, 10.0); up(2.4, 10.5);
        return [M.pos('A', 10.5)[0], M.pos('A', 10.75)[0], M.pos('A', 11.0)[0], M.jumps('A')];""")
    assert r[0] == 2.0 and 2.1 < r[1] < 2.3 and r[2] == 2.4 and r[3] == 0   # 0.5 s apart: a glide, no jump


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


def test_estimate_is_followed_and_a_step_is_blended_in_at_bounded_speed(server, page):
    """Noise On: the dot sits on the fog node's estimate (ex, ey), carries on along its velocity between frames (at
    most EXTRAP_S), and a 1 m correction is blended in, never faster than CATCH_MPS: no jump, no overshoot."""
    open_map(server, page, noise=True)
    r = page.evaluate("""() => {
        const M = LocusMotion.create(), o = {smooth: true, noise: true};
        const up = (ex, vx, now) => M.update([{tag: 'A', x: 9, y: 1, age: 0, ex, ey: 1, evx: vx, evy: 0}], o, now);
        up(2.0, 1.0, 10.0);
        const a = [M.pos('A', 10.0)[0], M.pos('A', 10.1)[0], M.pos('A', 11.0)[0]];
        up(3.4, 0, 10.5);                                  // the estimate moves 1 m: blended in
        const xs = []; for (let k = 0; k <= 60; k++) xs.push(M.pos('A', 10.5 + k / 60)[0]);
        return {a, xs, jumps: M.jumps('A'), cap: LocusMotion.CATCH_MPS, ex: LocusMotion.EXTRAP_S}; }""")
    assert r["a"][0] == 2.0 and abs(r["a"][1] - 2.1) < 1e-9          # on the estimate, then along its velocity ...
    assert abs(r["a"][2] - (2.0 + r["ex"])) < 1e-9                     # ... for at most EXTRAP_S
    xs = r["xs"]
    steps = [b - a for a, b in zip(xs, xs[1:])]
    assert max(steps) <= r["cap"] / 60 + 1e-9                          # never faster than CATCH_MPS
    assert min(steps) >= -1e-9 and max(xs) <= 3.4 + 1e-9               # monotone, no overshoot
    assert abs(xs[-1] - 3.4) < 0.02 and r["jumps"] == 0


def test_trails_are_polylines_broken_at_gaps(server, page):
    open_map(server, page, noise=False)
    raw, smooth = page.evaluate("""() => {
        const pts = [[1, 1, 0], [1.5, 1.2, 0.5], [2, 1, 1.0], [2.5, 1.2, 1.5], [3, 1, 4.0], [3.5, 1, 4.5]];
        return [LocusMotion.trailPath(pts, {smooth: false}), LocusMotion.trailPath(pts, {smooth: true})]; }""")
    assert raw["d"] == "M1 1L1.5 1.2L2 1L2.5 1.2M3 1L3.5 1"      # the recorded points; a new piece after 2.5 s
    assert "C" not in smooth["d"] and smooth["d"].count("M") == 2
    assert smooth["d"].startswith("M1 1L1.5 1.1")                 # light 3-point smoothing of the inner points
    assert raw["end"] == [3.5, 1]


def test_live_map_raw_holds_then_jumps_and_shows_raw_reading(server, page):
    """Smooth display Off with noise On: the dot is the raw reading, held through a dropout, then moved at once."""
    open_map(server, page, noise=True)
    page.evaluate("() => { const b = document.getElementById('demo-smooth'); if (b.checked) b.click(); }")
    ingest(server, 2.0, 3.0)
    page.locator(DOT).wait_for(timeout=10000)
    page.wait_for_function("document.querySelectorAll('#demo-l-raw .dm-raw').length >= 1", timeout=5000)
    page.click("#demo-tab-overview")
    assert "Raw UWB reading" in " ".join(page.locator(".demo-legend").inner_text().split())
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
    page.evaluate("() => { const b = document.getElementById('demo-smooth'); if (!b.checked) b.click(); }")
    control(server, action="noise", on=True)


def test_live_map_noise_on_dot_moves_without_jumping(server, page):
    """Smooth display On with noise On: the dot follows the fog node's tracker; a new reading 1 m away moves it over
    several frames (never more than CATCH_MPS), and the raw reading is drawn as its own faint dot."""
    open_map(server, page, noise=True)
    for i in range(5):
        ingest(server, 2.0, 3.0)
        page.wait_for_timeout(100)
    page.locator(DOT).wait_for(timeout=10000)
    page.evaluate("""() => { window.__xs = []; const t0 = performance.now();
        const tick = () => { const g = document.querySelector("#demo-l-tags [data-tag='GL1']");
          if (g) { const m = /translate\\(([-\\d.]+)/.exec(g.getAttribute('transform')); if (m) window.__xs.push([performance.now(), +m[1]]); }
          if (performance.now() - t0 < 1500) requestAnimationFrame(tick); };
        requestAnimationFrame(tick); }""")
    for i in range(4):
        ingest(server, 3.0, 3.0)
        page.wait_for_timeout(100)
    page.wait_for_timeout(1200)
    xs = page.evaluate("window.__xs")
    speeds = [(b[1] - a[1]) / max(1e-3, (b[0] - a[0]) / 1000) / 100 for a, b in zip(xs, xs[1:])]   # m/s (100 px/m)
    assert max(speeds) <= 2.0 + 0.3, max(speeds)        # CATCH_MPS plus frame-timing slack: never a jump
    assert xs[-1][1] > 250, xs[-1]                       # it got (most of) the way there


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


def test_a_person_is_drawn_to_scale_outline_and_ring_included(server, page):
    """The outermost edge of a dot is the 0.4 m body (12 units, 7 on a big venue), with and without intention ring."""
    open_map(server, page, noise=False)
    got = page.evaluate("""() => {
      const svg = document.getElementById('demo-map'), was = svg.classList.contains('is-big'), out = {};
      for (const big of [false, true]) for (const ring of [false, true]) {
        svg.classList.toggle('is-big', big);
        const g = document.createElementNS('http://www.w3.org/2000/svg', 'g');
        g.setAttribute('class', 'dm-tag is-sim');
        g.innerHTML = (ring ? '<circle r="17" class="dm-intent is-goal"/>' : '') + '<circle r="12" class="dm-dot"/>';
        document.getElementById('demo-l-tags').append(g);
        out[(big ? 'big' : 'room') + (ring ? '+ring' : '')] = Math.max(...[...g.children].map(c => {
          const s = getComputedStyle(c); return parseFloat(s.r) + parseFloat(s.strokeWidth) / 2; }));
        g.remove();
      }
      svg.classList.toggle('is-big', was);
      return out; }""")
    assert got == pytest.approx({"room": 12, "room+ring": 12, "big": 7, "big+ring": 7}, abs=0.01)


def test_crowd_heatmap_is_the_default_and_shows_everyones_trails(server, page):
    """Crowd: all trails together, whoever is followed; the Density tab swaps in the density now, and back."""
    open_map(server, page, noise=False)
    for i in range(10):
        ingest(server, 2.0 + 0.2 * i, 3.0)
        ingest(server, 5.0, 5.0, tag="GL2")
        page.wait_for_timeout(250)
    page.wait_for_function("!!document.querySelector('#demo-l-heat image')", timeout=5000)
    assert page.locator('#demo-heat [aria-pressed="true"]').text_content() == "Crowd"
    page.wait_for_function("document.querySelectorAll('#demo-l-path path.dm-trail').length === 1", timeout=5000)
    d = page.locator("#demo-l-path path.dm-trail").get_attribute("d")      # GL1 walked (GL2 stood still: no line)
    assert d.startswith("M200 300L") and page.locator("#demo-l-path path.dm-path").count() == 0
    at = """([x, y]) => new Promise(done => { const im = document.querySelector('#demo-l-heat image'), i = new Image();
        i.onload = () => { const c = document.createElement('canvas'); c.width = i.width; c.height = i.height;
          const g = c.getContext('2d'); g.drawImage(i, 0, 0);
          done([...g.getImageData(x * 100 / im.width.baseVal.value * i.width | 0,
                                  y * 100 / im.height.baseVal.value * i.height | 0, 1, 1).data]); };
        i.src = im.getAttribute('href'); })"""
    for spot in ([2.5, 3.1], [5.1, 5.1]):                                  # both people's spots are coloured
        r, g, b, a = page.evaluate(at, spot)
        assert a > 10 and r > b, (spot, r, g, b, a)
    assert page.evaluate(at, [8.0, 1.0])[3] == 0                           # nobody has been there
    page.locator("#demo-tab-density").click()
    page.wait_for_function("!!document.querySelector('#demo-heat-key .is-crowd')", timeout=5000)
    page.locator("#demo-tab-overview").click()
    page.wait_for_function("!!document.querySelector('#demo-heat-key .is-follow')", timeout=5000)
