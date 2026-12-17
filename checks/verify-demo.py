#!/usr/bin/env python3
"""Browser checks for the Attendee Demo page (#demo) and its embedded phone.

Assumes a server is already running (like verify-browser.py). It needs the live
simulator (jupedsim, installed in .venv) and an EMPTY data folder so the checks
never touch real data. Start one (PowerShell, from the repo root):

    $dir = Join-Path $env:TEMP ("lc-demo-" + [guid]::NewGuid())
    New-Item -ItemType Directory $dir | Out-Null
    $env:LOCUSCONNECT_PORT = "8014"
    $env:LOCUSCONNECT_ATTENDEE_DIR = $dir
    .venv\\Scripts\\python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8014

then, in another terminal:

    .venv\\Scripts\\python.exe checks/verify-demo.py --base-url http://127.0.0.1:8014

Restart the server (with a fresh empty folder) for a clean run. Because groups
3 and 5 write reviews and click Reset in both modes, the script refuses to run
(exit 2) against a server whose Simulation or Real-time data already has reviews
or photos, against auto-reset being on, or against a non-loopback --base-url.
--allow-nonempty overrides all of that (it WILL wipe that data). Groups: layout
(4 viewports), simulation crowd, review flow, drag release, reset,
test tag (Add test tag, arrow keys, drag, remove), move me (phone: embedded and stand-alone), presentation, noise
switch, test tag noise (exact positions while Noise is Off), real-time crowd layer (a real tag auto-followed beside simulated people),
density method buttons (each of the seven methods reaches the hub; the Crowd heatmap draws), edit layout (drag a booth, an overlap refused; never saves), density alert (six tags at
RoboForge raise an outline and a "Crowded near RoboForge" feed item, which clears when they leave). The JSON
report and screenshots go to verification/demo/. Exit code 0 only if every
group passes. At the end the server is put back in Simulation, actual on /
simulated off.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request
import urllib.parse
import uuid

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
VIEWPORTS = [(1920, 1080), (1280, 800), (1024, 768), (390, 844)]
EDGEMIND_XY = (1.3, 2.8)          # the middle of EdgeMind AI's presence strip
RF6 = [(1.2, 5.3), (1.3, 5.3), (1.4, 5.3), (1.2, 5.45), (1.3, 5.45), (1.4, 5.45)]   # six people in RoboForge's strip
DENSITY_METHODS = ('grid', 'grid_1m', 'lab_grid', 'dbscan', 'kde', 'voronoi', 'knn')
FEED = '#demo-feed .demo-item'


def api(base, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data, method='POST' if body is not None else 'GET',
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=10) as r:
        raw = r.read()
    return json.loads(raw) if raw else None


def control(base, action, **kw):
    return api(base, '/api/demo/control', dict(action=action, **kw))


def ws_snapshot(base, want_mode=None, timeout_s=10):
    """Read one /ws/demo snapshot (of want_mode, if given)."""
    from websockets.sync.client import connect
    url = 'ws' + base[4:] + '/ws/demo'
    deadline = time.monotonic() + timeout_s
    with connect(url, open_timeout=5) as ws:
        while time.monotonic() < deadline:
            try:
                frame = json.loads(ws.recv(timeout=2))
            except TimeoutError:
                continue
            if isinstance(frame, dict) and 'feed' in frame and (want_mode is None or frame.get('mode') == want_mode):
                return frame
    raise AssertionError('no demo snapshot received')


def guard(base, allow_nonempty):
    """Return a refusal message, or None when it is safe to run (and reset) against this server."""
    host = urllib.parse.urlparse(base).hostname
    problems = []
    if host not in ('127.0.0.1', 'localhost', '::1'):
        problems.append('--base-url host %r is not loopback' % host)
    try:
        first = ws_snapshot(base)
        if first.get('auto_reset'):
            # switching modes would reset (wipe) the mode we switch to; never do that unless told to
            if not allow_nonempty:
                problems.append('auto-reset is on (inspecting the other mode would wipe its data)')
                return 'Refusing to run: ' + '; '.join(problems) + '. Turn auto-reset off, or pass --allow-nonempty.'
        elif host in ('127.0.0.1', 'localhost', '::1') or allow_nonempty:
            start = first['mode']
            other = 'realtime' if start == 'simulation' else 'simulation'
            seen = {start: first}
            control(base, 'mode', mode=other)
            try:
                seen[other] = ws_snapshot(base, other)
            finally:
                control(base, 'mode', mode=start)
            for mode, snap in seen.items():
                n = sum(1 for f in snap['feed'] if f.get('type') in ('review', 'photo'))
                if n:
                    problems.append('%s already has %d review/photo item(s)' % (mode, n))
    except Exception as error:
        problems.append('could not inspect the server: %s' % error)
    if problems and not allow_nonempty:
        return 'Refusing to run: ' + '; '.join(problems) + '. Use a fresh server with an empty LOCUSCONNECT_ATTENDEE_DIR, or pass --allow-nonempty.'
    return None


class Sender(threading.Thread):
    """Posts one actual test tag every 0.2 s (positions count for 1 s)."""

    def __init__(self, base, tag, xy, kind='actual'):
        super().__init__(daemon=True)
        self.base, self.tag, self.xy, self.kind, self.stop = base, tag, xy, kind, threading.Event()

    def run(self):
        while not self.stop.is_set():
            try:
                api(self.base, '/api/positions/ingest', {'source': 'test', 'kind': self.kind,
                    'positions': [{'tag': self.tag, 'x': self.xy[0], 'y': self.xy[1]}]})
            except Exception:
                pass
            self.stop.wait(0.2)


def wait_for(page, fn, what, timeout_s):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if fn():
            return
        page.wait_for_timeout(250)
    raise AssertionError('Timed out waiting for ' + what)


BENIGN_CONSOLE = ('favicon.ico',)   # a missing favicon is a harmless 404, not an app error


def run(base_url, output):
    base = base_url.rstrip('/')
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    report = {'started_at': datetime.now(timezone.utc).isoformat(), 'base_url': base, 'groups': {},
              'screenshots': [], 'page_errors': [], 'console_errors': [], 'failed': [], 'fatal': None}
    place_requests = []
    senders = []

    def group(name, fn):
        try:
            fn()
            report['groups'][name] = 'pass'
            print('PASS', name, flush=True)
        except Exception as error:  # a failed group must not stop the others
            report['groups'][name] = 'fail: %s: %s' % (type(error).__name__, error)
            report['failed'].append(name)
            print('FAIL', name, '-', error, flush=True)

    def shot(page, name):
        path = output / name
        page.evaluate('window.scrollTo(0, 0)')
        page.wait_for_timeout(150)
        page.screenshot(path=str(path), full_page=True)
        report['screenshots'].append(str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path))

    def open_demo(page):
        page.goto(base + '/#demo', wait_until='domcontentloaded', timeout=60000)
        page.wait_for_selector('#demo-map .dm-floor', state='attached', timeout=15000)
        page.wait_for_selector('#demo-phone .ph', state='attached', timeout=15000)

    def set_mode(page, mode, actual=None, simulated=None):
        control(base, 'mode', mode=mode)
        if actual is not None:
            control(base, 'sources', actual=actual, simulated=simulated)
        sel = '#demo-mode-sim' if mode == 'simulation' else '#demo-mode-rt'
        wait_for(page, lambda: page.get_attribute(sel, 'aria-pressed') == 'true', 'UI to show mode ' + mode, 10)

    def show_feed(page):
        # wide layouts may show the feed next to the booths; narrower ones hide it behind a tab
        if page.locator('#demo-tab-feed').is_visible():
            page.click('#demo-tab-feed')

    def feed_items(page):
        show_feed(page)
        return page.locator(FEED).count()

    def feed_text(page):
        show_feed(page)
        return page.locator('#demo-feed').inner_text()

    def seed_sim_review(page, tag, text):
        """Simulation only routes simulated positions, so a simulated test tag stands in EdgeMind's strip."""
        set_mode(page, 'simulation', actual=False, simulated=True)
        sender = Sender(base, tag, EDGEMIND_XY, kind='simulated')
        senders.append(sender)
        sender.start()
        try:
            def at_booth():
                snap = ws_snapshot(base, 'simulation')
                return next((t['booth'] for t in snap['tags'] if t['tag'] == tag and t['booth']), None)
            booth = None
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline and not booth:
                booth = at_booth()
            assert booth, 'Simulation test tag never reached a booth'
            api(base, '/api/demo/review', {'tag': tag, 'booth_id': booth, 'stars': 4, 'text': text})
        finally:
            sender.stop.set()
        wait_for(page, lambda: text in feed_text(page), 'seeded Simulation review in its feed', 5)

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=shutil.which('chromium') or shutil.which('chromium-browser'), headless=True,
                args=['--no-sandbox', '--disable-dev-shm-usage'])
            report['browser_version'] = browser.version

            def new_page(width=1440, height=1000):
                """A fresh context+page, so every load exercises page and console errors again."""
                context = browser.new_context(viewport={'width': width, 'height': height})
                page = context.new_page()
                page.on('pageerror', lambda e: report['page_errors'].append(str(e)))

                def on_console(m):
                    if m.type == 'error' and not any(b in (m.location.get('url') or '') for b in BENIGN_CONSOLE):
                        report['console_errors'].append('%s (%s)' % (m.text, m.location.get('url')))
                page.on('console', on_console)

                def on_request(req):
                    if req.url.endswith('/api/demo/control') and req.method == 'POST':
                        try:
                            body = json.loads(req.post_data or '{}')
                        except ValueError:
                            return
                        if body.get('action') == 'place':
                            place_requests.append(body)
                page.on('request', on_request)
                return context, page

            # The dashboard shell's own endpoints (noise study, validation, ...) compute on their first request
            # and block the server for seconds on a cold start; warm them so page loads are not timed against that.
            for warm in ('/api/catalog', '/api/state', '/api/scenario-results', '/api/validation', '/api/noise-study'):
                try:
                    urllib.request.urlopen(base + warm, timeout=120).read()
                except Exception as error:
                    print('warm-up', warm, 'failed:', error, file=sys.stderr)

            # Start from a known state: Simulation, simulated crowd only.
            control(base, 'mode', mode='simulation')
            control(base, 'sources', actual=False, simulated=True)

            # 1. layout x 4 viewports (a new browser context per viewport = a true fresh load)
            def layout():
                problems = []
                for w, h in VIEWPORTS:
                    context, page = new_page(w, h)
                    pending = set()
                    page.on('request', lambda r, pend=pending: pend.add(r.url))
                    page.on('requestfinished', lambda r, pend=pending: pend.discard(r.url))
                    page.on('requestfailed', lambda r, pend=pending: pend.discard(r.url))
                    errs_before = len(report['page_errors']) + len(report['console_errors'])
                    tag = '%dx%d' % (w, h)
                    try:
                        open_demo(page)
                    except Exception as error:
                        t0 = time.monotonic()
                        try:
                            urllib.request.urlopen(base + '/', timeout=10).read()
                            probe = 'GET / answered in %.2fs' % (time.monotonic() - t0)
                        except Exception as e2:
                            probe = 'GET / failed: %s' % e2
                        raise AssertionError('%s: page did not load: %s (%s; pending: %s)' % (
                            tag, str(error).splitlines()[0], probe, sorted(pending)[:5]))
                    page.wait_for_timeout(1500)
                    if not page.evaluate('document.documentElement.scrollWidth <= innerWidth'):
                        problems.append(tag + ': horizontal overflow (scrollWidth %s > %s)' % (
                            page.evaluate('document.documentElement.scrollWidth'), w))
                    if len(report['page_errors']) + len(report['console_errors']) > errs_before:
                        problems.append(tag + ': page or console error')
                    for sel, label in (('#demo-phone .ph', 'phone frame'), ('#demo-map', 'monitor map')):
                        loc = page.locator(sel)
                        if loc.count() == 0:
                            problems.append('%s: %s missing' % (tag, label))
                            continue
                        loc.scroll_into_view_if_needed()
                        if w >= 1024 and not loc.is_visible():
                            problems.append('%s: %s not visible' % (tag, label))
                        box = loc.bounding_box()
                        if not box or box['width'] < 50 or box['height'] < 50:
                            problems.append('%s: %s has no size' % (tag, label))
                    if (w, h) == (1920, 1080):   # regression floor for "use the whole screen"
                        sizes = page.evaluate('''() => {
                            const svg = document.querySelector('#demo-map'), vb = svg.viewBox.baseVal, bb = svg.getBoundingClientRect();
                            const k = Math.min(bb.width / vb.width, bb.height / vb.height);
                            return {mapW: vb.width * k, phoneW: document.querySelector('#demo-phone').getBoundingClientRect().width,
                                    scrollH: document.documentElement.scrollHeight, innerH: innerHeight}; }''')
                        if sizes['scrollH'] > sizes['innerH'] + 1:
                            problems.append('%s: page scrolls vertically (%s > %s)' % (tag, sizes['scrollH'], sizes['innerH']))
                        # floor 720 (was 750): the density method row by the map (2026-12-17) takes ~36 px of the
                        # map's height, and the map is height-bound at 1920x1080 (745 px measured, 722 at bb8f878 here)
                        if sizes['mapW'] < 720:
                            problems.append('%s: map only %d px wide (floor 720)' % (tag, sizes['mapW']))
                        if sizes['phoneW'] < 380:
                            problems.append('%s: phone only %d px wide (floor 380)' % (tag, sizes['phoneW']))
                        report['layout_1920x1080_sizes'] = sizes
                    shot(page, 'layout-%s.png' % tag)
                    context.close()
                assert not problems, '; '.join(problems)
            group('layout', layout)

            context, page = new_page()

            # 2. simulation crowd
            def crowd():
                open_demo(page)
                started = time.monotonic()
                wait_for(page, lambda: page.locator('#demo-map .dm-tag.is-sim').count() >= 5,
                         '>= 5 hollow simulated tags', 30)
                report['sim_tags_after_s'] = round(time.monotonic() - started, 1)
                wait_for(page, lambda: feed_items(page) >= 1, 'a feed item', 120)
                shot(page, 'simulation.png')
            group('simulation crowd', crowd)

            # 3. review flow (Real-time, actual only)
            run_id = uuid.uuid4().hex[:8]
            rt_text = 'verify-demo RT review ' + run_id

            def review():
                set_mode(page, 'realtime', actual=True, simulated=False)
                sender = Sender(base, 'TEST1', EDGEMIND_XY)
                senders.append(sender)
                sender.start()
                wait_for(page, lambda: page.locator('#demo-map .dm-tag.is-actual').count() >= 1,
                         'TEST1 drawn solid on the map', 10)
                control(base, 'follow', tag='TEST1')
                phone = page.locator('#demo-phone')
                wait_for(page, lambda: phone.locator('.ph-v-booth').is_visible()
                         and "You're at" in phone.locator('.ph-v-booth').inner_text()
                         and 'EdgeMind' in phone.locator('.ph-v-booth').inner_text(),
                         "phone card 'You're at EdgeMind'", 10)
                phone.locator('.ph-rate').click()
                phone.locator('[data-star="5"]').click()
                phone.locator('.ph-text').fill(rt_text)
                phone.locator('.ph-post').click()
                wait_for(page, lambda: rt_text in feed_text(page), 'the review in the monitor Live feed', 5)
                shot(page, 'review-flow.png')
                senders[-1].stop.set()
            group('review flow', review)

            # 4. drag release
            def drag():
                set_mode(page, 'simulation', actual=False, simulated=True)
                wait_for(page, lambda: page.locator('#demo-map .dm-tag.is-sim').count() >= 1, 'a simulated tag', 30)
                box = None
                for _ in range(3):   # a simulated person may walk out of the door just as it is picked: pick another
                    tag = page.locator('#demo-map .dm-tag.is-sim').last.get_attribute('data-tag')
                    control(base, 'follow', tag=tag)
                    wait_for(page, lambda: page.locator('#demo-map .dm-tag.is-followed').count() == 1, 'followed tag', 10)
                    page.locator('#demo-map').scroll_into_view_if_needed()
                    box = page.locator('#demo-map .dm-tag.is-followed .dm-dot').bounding_box()
                    if box is not None:
                        break
                    page.wait_for_timeout(500)
                assert box is not None, 'the followed simulated dot is not on the map'
                del place_requests[:]
                x, y = box['x'] + box['width'] / 2, box['y'] + box['height'] / 2
                page.mouse.move(x, y)
                page.mouse.down()
                for i in range(1, 13):
                    page.mouse.move(x + 6 * i, y + 4 * i)
                    page.wait_for_timeout(60)
                page.mouse.up()
                page.wait_for_timeout(500)
                assert any(p.get('dragging') is True for p in place_requests), 'no place request with dragging:true'
                assert place_requests[-1].get('dragging') is False, 'last place request was not dragging:false: %r' % (place_requests[-1],)
                shot(page, 'drag.png')
            group('drag release', drag)

            # 5. reset. Texts, not counts: each mode holds a unique review and only the reset mode loses it.
            #    Sequence: Real-time has R (group 3). Seed Simulation with S1. Reset Simulation: S1 gone, R still
            #    there. Seed Simulation with S2. Reset Real-time: R gone, S2 still there (and S1 stays gone).
            def reset():
                s1, s2 = 'verify-demo SIM review A ' + run_id, 'verify-demo SIM review B ' + run_id
                page.on('dialog', lambda d: d.accept())
                set_mode(page, 'realtime', actual=True, simulated=False)
                assert rt_text in feed_text(page), 'precondition: the group 3 Real-time review is missing'
                seed_sim_review(page, 'TEST2', s1)

                page.click('#demo-reset')           # resets Simulation
                wait_for(page, lambda: s1 not in feed_text(page), 'Simulation review A gone after the Simulation reset', 5)
                set_mode(page, 'realtime', actual=True, simulated=False)
                assert rt_text in feed_text(page), 'Real-time review vanished after resetting Simulation'

                seed_sim_review(page, 'TEST3', s2)
                set_mode(page, 'realtime', actual=True, simulated=False)
                page.click('#demo-reset')           # resets Real-time
                wait_for(page, lambda: rt_text not in feed_text(page), 'Real-time review gone after the Real-time reset', 5)
                set_mode(page, 'simulation', actual=False, simulated=True)
                text = feed_text(page)
                assert s2 in text, 'Simulation review B vanished after resetting Real-time'
                assert s1 not in text, 'Simulation review A came back'
                shot(page, 'reset.png')
            group('reset', reset)

            # 6. test tag (Real-time, Actual on): add, arrow keys, drag, remove. Runs after the reset, so TEST1 is free.
            def test_tag():
                def tag_x(tag):
                    t = next((t for t in ws_snapshot(base, 'realtime')['tags'] if t['tag'] == tag), None)
                    return t['x'] if t and t['x'] is not None else None
                set_mode(page, 'simulation', actual=False, simulated=True)
                assert page.locator('#demo-add-test').is_disabled(), 'Add test tag should be disabled in Simulation'
                assert 'Real-time' in (page.get_attribute('#demo-add-test', 'title') or ''), 'disabled button has no reason'
                wait_for(page, lambda: page.inner_text('#mode-badge-text') == 'SIMULATION', 'top-bar badge says SIMULATION', 10)
                set_mode(page, 'realtime', actual=True, simulated=False)
                wait_for(page, lambda: page.inner_text('#mode-badge-text') == 'REAL-TIME', 'top-bar badge says REAL-TIME', 10)
                control(base, 'follow', tag=None)
                wait_for(page, lambda: page.locator('#demo-add-test').is_enabled(), 'Add test tag enabled in Real-time', 10)
                wait_for(page, lambda: page.evaluate('!window.LocusDemo.state.snapshot.follow'), 'nobody followed on the page', 10)
                del place_requests[:]
                page.click('#demo-add-test')
                wait_for(page, lambda: page.locator('#demo-map .dm-tag.is-actual[data-tag="TEST1"]').count() == 1,
                         'TEST1 drawn solid', 10)
                wait_for(page, lambda: 'TEST1' in page.locator('#demo-phone .ph-who').inner_text(),
                         'the phone panel following the first test tag', 10)
                x0 = None
                wait_for(page, lambda: tag_x('TEST1') is not None, 'a TEST1 position in the snapshot', 5)
                x0 = tag_x('TEST1')
                # the test tag starts just inside the door, which is near the right wall: move left, into the room
                page.keyboard.down('ArrowLeft')
                page.wait_for_timeout(1000)
                page.keyboard.up('ArrowLeft')
                page.wait_for_timeout(700)
                x1 = tag_x('TEST1')
                assert x1 is not None and 0.6 < x0 - x1 < 1.9, 'ArrowLeft for ~1 s moved x by %r (expected ~-1.2)' % (None if x1 is None else x1 - x0,)
                box = page.locator('#demo-map .dm-tag[data-tag="TEST1"] .dm-dot').bounding_box()
                bx, by = box['x'] + box['width'] / 2, box['y'] + box['height'] / 2
                page.mouse.move(bx, by)
                page.mouse.down()
                for i in range(1, 9):
                    page.mouse.move(bx - 12 * i, by + 6 * i)
                    page.wait_for_timeout(50)
                page.mouse.up()
                page.wait_for_timeout(700)
                x2 = tag_x('TEST1')
                assert x2 is not None and x2 < x1 - 0.3, 'dragging TEST1 left moved x from %r to %r' % (x1, x2)
                assert not any(p.get('tag') == 'TEST1' for p in place_requests), 'a test tag drag must not use place'
                shot(page, 'test-tag.png')
                page.click('[data-tt-rm="TEST1"]')
                wait_for(page, lambda: page.locator('.demo-tt').count() == 0, 'the test tag chip removed', 5)
                wait_for(page, lambda: tag_x('TEST1') is None, 'TEST1 fading out after the 1 s freshness', 6)
            group('test tag', test_tag)

            # 7. phone "Move me" (Real-time, Actual on): embedded phone, then the stand-alone phone page.
            def move_me():
                def snap_tag(tag):
                    return next((t for t in ws_snapshot(base, 'realtime')['tags'] if t['tag'] == tag), None)

                def drag_on(ph, mx, my):
                    # drag across the phone map and end on room point (mx, my) metres
                    px = ph.locator('.ph-map').evaluate(
                        '(svg, m) => { const c = svg.getScreenCTM(); return [m[0]*100*c.a + c.e, m[1]*100*c.d + c.f]; }', [mx, my])
                    box = ph.locator('.ph-map').bounding_box()
                    ph.page.mouse.move(box['x'] + box['width'] * 0.3, box['y'] + box['height'] * 0.4)
                    ph.page.mouse.down()
                    ph.page.mouse.move((box['x'] + box['width'] * 0.3 + px[0]) / 2, (box['y'] + box['height'] * 0.4 + px[1]) / 2, steps=4)
                    ph.page.mouse.move(px[0], px[1], steps=4)
                    ph.page.mouse.up()
                    ph.page.wait_for_timeout(800)

                set_mode(page, 'realtime', actual=True, simulated=False)
                control(base, 'follow', tag=None)
                wait_for(page, lambda: page.evaluate('!window.LocusDemo.state.snapshot.follow'), 'nobody followed on the page', 10)
                ph = page.locator('#demo-phone')
                ph.scroll_into_view_if_needed()
                wait_for(page, lambda: ph.locator('.ph-move-cb').is_enabled(), 'Move me enabled in Real-time', 10)
                ph.locator('.ph-move-cb').check()
                wait_for(page, lambda: 'TEST' in ph.locator('.ph-who').inner_text(), 'Move me made a test tag', 10)
                tag = ph.locator('.ph-who').inner_text().split()[1]
                assert ph.locator('.ph-map').evaluate('e => getComputedStyle(e).touchAction') == 'none', 'touch-action is not none while Move me is on'
                drag_on(ph, 6.5, 4.5)
                t = snap_tag(tag)
                assert t and t['kind'] == 'actual' and t['x'] is not None, 'server has no actual fix for %s' % tag
                assert abs(t['x'] - 6.5) < 0.6 and abs(t['y'] - 4.5) < 0.6, '%s at (%r, %r), expected near (6.5, 4.5)' % (tag, t['x'], t['y'])
                shot(page, 'move-me.png')
                ph.locator('.ph-move-cb').uncheck()
                wait_for(page, lambda: (snap_tag(tag) or {}).get('x') is None, tag + ' losing its fix after Move me is turned off', 4)

                # stand-alone phone page: no tag yet, so the picker offers Move me and makes the next free TEST#
                control(base, 'follow', tag=None)
                page2 = browser.new_page(viewport={'width': 390, 'height': 844}, has_touch=True)
                try:
                    page2.on('pageerror', lambda e: report['page_errors'].append('phone.html: %s' % e))
                    page2.goto(base + '/phone.html', wait_until='domcontentloaded', timeout=60000)
                    page2.wait_for_selector('[data-move-new]', timeout=15000)
                    page2.click('[data-move-new]')
                    wait_for(page2, lambda: 'TEST' in page2.locator('.ph-who').inner_text(), 'stand-alone Move me made a test tag', 10)
                    tag2 = page2.locator('.ph-who').inner_text().split()[1]
                    class P:   # a locator-like wrapper so drag_on can reach the page
                        def __init__(self, pg): self.page = pg
                        def locator(self, sel): return self.page.locator(sel)
                    drag_on(P(page2), 2.5, 5.0)
                    t = snap_tag(tag2)
                    assert t and t['kind'] == 'actual' and abs(t['x'] - 2.5) < 0.6 and abs(t['y'] - 5.0) < 0.6, \
                        'stand-alone %s at %r, expected near (2.5, 5.0)' % (tag2, t and (t['x'], t['y']))
                finally:
                    page2.close()
                wait_for(page, lambda: (snap_tag(tag2) or {}).get('x') is None, 'the stand-alone test tag fading after its page closed', 5)
            group('move me', move_me)

            # 8. Presentation (1920x1080): hides the dashboard sidebar and top bar, the map grows, Esc / the button / leaving #demo exit
            def presentation():
                set_mode(page, 'simulation', actual=False, simulated=True)
                context2, pg = new_page(1920, 1080)
                try:
                    open_demo(pg)
                    pg.wait_for_timeout(1500)
                    size = lambda sel: (lambda b: (b['width'], b['height']))(pg.locator(sel).bounding_box())
                    side_before, top_before = pg.locator('.sidebar').is_visible(), pg.locator('.topbar').is_visible()
                    assert side_before and top_before, 'the sidebar and top bar should show before Presentation'
                    map0, phone0 = size('#demo-map'), size('#demo-phone')
                    pg.click('#demo-present')
                    wait_for(pg, lambda: not pg.locator('.sidebar').is_visible(), 'the sidebar hidden in Presentation', 5)
                    pg.wait_for_timeout(800)
                    assert not pg.locator('.topbar').is_visible(), 'the top bar should be hidden in Presentation'
                    assert pg.get_attribute('#demo-present', 'aria-pressed') == 'true'
                    map1, phone1 = size('#demo-map'), size('#demo-phone')
                    assert map1[0] > map0[0] or map1[1] > map0[1], 'the map did not grow: %r -> %r' % (map0, map1)
                    assert phone1[1] > phone0[1], 'the phone did not grow: %r -> %r' % (phone0, phone1)
                    assert pg.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'horizontal overflow in Presentation'
                    report['presentation_1920x1080'] = {'map_before': map0, 'map_after': map1, 'phone_before': phone0, 'phone_after': phone1}
                    shot(pg, 'presentation-1920x1080.png')
                    pg.click('#demo-present')                                   # the same button leaves
                    wait_for(pg, lambda: pg.locator('.sidebar').is_visible() and pg.locator('.topbar').is_visible(), 'the dashboard back after leaving', 5)
                    pg.wait_for_timeout(800)
                    map2 = size('#demo-map')
                    assert abs(map2[0] - map0[0]) < 3 and abs(map2[1] - map0[1]) < 3, 'the map did not return to its size: %r vs %r' % (map2, map0)
                    pg.click('#demo-present')                                   # Esc leaves too
                    wait_for(pg, lambda: not pg.locator('.sidebar').is_visible(), 'Presentation again', 5)
                    pg.keyboard.press('Escape')
                    wait_for(pg, lambda: pg.locator('.sidebar').is_visible(), 'Esc leaving Presentation', 5)
                    pg.click('#demo-present')                                   # leaving #demo leaves
                    wait_for(pg, lambda: not pg.locator('.sidebar').is_visible(), 'Presentation a third time', 5)
                    pg.evaluate("location.hash = 'live'")
                    wait_for(pg, lambda: pg.locator('.sidebar').is_visible(), 'leaving #demo ending Presentation', 5)
                finally:
                    context2.close()
            group('presentation', presentation)

            # 9. Noise switch (Simulation): the toolbar sends the control, the snapshot says noise false, followed dots match the truth, Reset puts it back on
            def noise():
                set_mode(page, 'simulation', actual=False, simulated=True)
                control(base, 'noise', on=True)
                wait_for(page, lambda: page.get_attribute('#demo-noise [data-noise="on"]', 'aria-pressed') == 'true', 'Noise shown On', 10)
                with page.expect_request(lambda r: r.url.endswith('/api/demo/control') and 'noise' in (r.post_data or '')) as sent:
                    page.click('#demo-noise [data-noise="off"]')
                body = json.loads(sent.value.post_data)
                assert body == {'action': 'noise', 'on': False}, body
                wait_for(page, lambda: ws_snapshot(base, 'simulation').get('noise') is False, 'the snapshot showing noise: false', 5)
                assert page.get_attribute('#demo-noise [data-noise="off"]', 'aria-pressed') == 'true'
                page.wait_for_timeout(2500)                                      # in-flight delayed readings drain
                exact = total = 0
                for _ in range(6):
                    snap = ws_snapshot(base, 'simulation')
                    truth = {t['tag']: (t['x'], t['y']) for t in snap['truth']}
                    for t in snap['tags']:
                        if t['kind'] == 'simulated' and t['x'] is not None and t['tag'] in truth:
                            total += 1
                            exact += abs(t['x'] - truth[t['tag']][0]) < 0.001 and abs(t['y'] - truth[t['tag']][1]) < 0.001
                    page.wait_for_timeout(500)
                assert total >= 10 and exact >= 0.8 * total, 'with Noise off only %d of %d followed positions equal the truth' % (exact, total)
                control(base, 'reset')                                           # the hub's Reset puts the noise back on
                wait_for(page, lambda: ws_snapshot(base, 'simulation').get('noise') is True, 'Reset putting Noise back on', 5)
                wait_for(page, lambda: page.get_attribute('#demo-noise [data-noise="on"]', 'aria-pressed') == 'true', 'the toolbar showing Noise On again', 5)
            group('noise switch', noise)

            # 9b. The browser's test tag sends exact positions while Noise is Off (and jittered ones while it is On)
            def test_tag_noise():
                set_mode(page, 'realtime', actual=True, simulated=False)
                control(base, 'noise', on=False)
                wait_for(page, lambda: page.get_attribute('#demo-noise [data-noise="off"]', 'aria-pressed') == 'true', 'Noise shown Off', 10)
                posts = []
                name = None

                def on_post(req):
                    if req.url.endswith('/api/positions/ingest') and req.method == 'POST':
                        try:
                            body = json.loads(req.post_data or '{}')
                        except ValueError:
                            return
                        if body.get('source') == 'test':
                            posts.append([(p['tag'], p['x'], p['y']) for p in body['positions']])
                page.on('request', on_post)
                try:
                    page.click('#demo-add-test')
                    wait_for(page, lambda: page.locator('[data-tt-rm]').count() == 1, 'a test tag chip', 10)
                    name = page.locator('[data-tt-rm]').first.get_attribute('data-tt-rm')

                    def positions():
                        return {(x, y) for batch in posts for (t, x, y) in batch if t == name}
                    page.wait_for_timeout(1500)
                    off = positions()
                    assert len(off) == 1, 'Noise Off: the test tag posted %d different positions for a still tag, expected 1' % len(off)
                    del posts[:]
                    control(base, 'noise', on=True)
                    wait_for(page, lambda: len(positions()) >= 3, 'jittered test positions with Noise On', 8)
                finally:
                    page.remove_listener('request', on_post)
                    control(base, 'noise', on=True)
                    if name:
                        page.click('[data-tt-rm="%s"]' % name)
                        wait_for(page, lambda: page.locator('.demo-tt').count() == 0, 'the test tag chip removed', 5)
            group('test tag noise', test_tag_noise)

            # 10. Real-time with a real tag plus the simulated crowd layer: the actual tag is auto-followed, the layer can be turned off
            def crowd_layer():
                set_mode(page, 'realtime', actual=True, simulated=True)
                control(base, 'follow', tag=None)
                sender = Sender(base, 'TEST1', EDGEMIND_XY)
                senders.append(sender)
                sender.start()
                try:
                    wait_for(page, lambda: page.locator('#demo-map .dm-tag.is-sim').count() >= 3, 'simulated people as a layer in Real-time', 60)
                    wait_for(page, lambda: ws_snapshot(base, 'realtime').get('follow') == 'TEST1', 'TEST1 auto-followed with the crowd present', 10)
                    assert 'Simulated crowd' in page.inner_text('#demo-sources'), 'the Simulated checkbox should read as a crowd layer'
                    page.uncheck('#demo-src-sim')
                    wait_for(page, lambda: page.locator('#demo-map .dm-tag.is-sim').count() == 0, 'the hollow dots gone after turning Simulated off', 6)
                    assert page.locator('#demo-map .dm-tag.is-actual').count() >= 1, 'the real tag should stay'
                finally:
                    sender.stop.set()
            group('real-time crowd layer', crowd_layer)

            # 11. Density method picker: each method reaches the hub; the Crowd heatmap draws its field
            def density_picker():
                set_mode(page, 'simulation')
                # the simulated crowd restarts on a mode switch: wait until it is back before reading the heatmap
                wait_for(page, lambda: page.locator('#demo-map .dm-tag.is-sim').count() >= 5, '>= 5 simulated people', 60)
                try:
                    for m in DENSITY_METHODS:
                        page.click('#demo-tab-density')                   # the method row is in the side panel's Density tab
                        page.click('#demo-method [data-method=%s]' % m)   # a segmented button row in that tab
                        wait_for(page, lambda m=m: ws_snapshot(base, 'simulation')['density']['method'] == m,
                                 'the hub using method ' + m, 10)
                        if m == 'kde':
                            page.click('[data-heat="crowd"]')
                            wait_for(page, lambda: page.locator('#demo-l-heat *').count() > 0, 'the KDE crowd heatmap', 10)
                            shot(page, 'density-kde.png')
                finally:
                    control(base, 'density', method='grid', threshold=2)
            group('density method picker', density_picker)

            # 12. Density alert: six tags at RoboForge raise an outline and a feed item; the outline clears when they go
            def density_alert():
                set_mode(page, 'realtime', actual=True, simulated=False)
                group_senders = [Sender(base, 'TESTD%d' % (i + 1), xy) for i, xy in enumerate(RF6)]
                senders.extend(group_senders)
                for sd in group_senders:
                    sd.start()
                try:
                    wait_for(page, lambda: page.locator('#demo-l-alerts .dm-alert').count() >= 1, 'an alert outline', 10)
                    wait_for(page, lambda: 'Crowded near RoboForge' in feed_text(page), 'the Crowded near RoboForge feed item', 10)
                    shot(page, 'density-alert.png')
                finally:
                    for sd in group_senders:
                        sd.stop.set()
                wait_for(page, lambda: page.locator('#demo-l-alerts .dm-alert').count() == 0, 'the alert outline clearing', 10)
            group('density alert', density_alert)

            # 13. End event: two tags at EdgeMind, End event builds the reports; the event JSON holds no tag ids
            def end_event_reports():
                set_mode(page, 'realtime', actual=True, simulated=False)
                pair = [Sender(base, 'TESTE%d' % (i + 1), EDGEMIND_XY) for i in range(2)]
                senders.extend(pair)
                for sd in pair:
                    sd.start()
                try:
                    now_cell = page.locator('#demo-booth-rows tr', has_text='EdgeMind AI').locator('td').nth(1)
                    wait_for(page, lambda: (now_cell.text_content() or '').strip() == '2', 'EdgeMind Now to read 2', 10)
                    page.wait_for_timeout(5500)   # a visit counts after 5 s
                    # the dialog handler from the reset group accepts the confirm; add one only if that group did not run
                    if 'reset' not in report['groups']:
                        page.on('dialog', lambda d: d.accept())
                    page.click('#demo-end-event')
                    page.wait_for_selector('#demo-ended', state='visible', timeout=10000)
                    link = page.get_attribute('#demo-ended-link', 'href')
                    assert link and link.endswith('.html'), 'no event report link: %r' % link
                    req = urllib.request.Request(base + link[:-5] + '.json')
                    with urllib.request.urlopen(req, timeout=10) as r:
                        raw = r.read().decode('utf-8')
                    data = json.loads(raw)
                    assert data['attendance']['total_visitors'] >= 2, data['attendance']
                    assert 'TESTE1' not in raw and 'TESTE2' not in raw, 'the event report names a tag'
                    shot(page, 'end-event.png')
                finally:
                    for sd in pair:
                        sd.stop.set()
                    control(base, 'reset')
            group('end event reports', end_event_reports)

            # 14. Exhibitor app: a wrong code gets a 403 page and a refused socket; the right code shows the booth
            def exhibitor_wrong_code():
                try:
                    urllib.request.urlopen(base + '/exhibitor?booth=edgemind&code=ZZZZZZ', timeout=10)
                    raise AssertionError('a wrong exhibitor code was served the page')
                except urllib.error.HTTPError as error:
                    assert error.code == 403, error.code
                    assert 'not valid' in error.read().decode('utf-8'), 'the 403 page does not say "not valid"'
                from websockets.sync.client import connect
                refused = False
                try:
                    with connect('ws' + base[4:] + '/ws/exhibitor?booth=edgemind&code=ZZZZZZ', open_timeout=5) as ws:
                        ws.recv(timeout=3)
                except Exception:
                    refused = True
                assert refused, 'the exhibitor socket accepted a wrong code'
                links = api(base, '/api/demo/links')
                path = next(e['path'] for e in links['exhibitors'] if e['booth_id'] == 'edgemind')
                ex = browser.new_page(viewport={'width': 768, 'height': 1024})
                errors = []
                ex.on('pageerror', lambda e: errors.append(str(e)))
                try:
                    ex.goto(base + path, wait_until='domcontentloaded', timeout=30000)
                    ex.wait_for_function("document.getElementById('ex-name') && "
                                         "document.getElementById('ex-name').textContent === 'EdgeMind AI'", timeout=10000)
                    ex.wait_for_timeout(500)
                    assert not errors, 'page errors on the exhibitor app: %s' % errors
                    shot(ex, 'exhibitor.png')
                finally:
                    ex.close()
            group('exhibitor wrong code', exhibitor_wrong_code)

            # 15. Attendee app: the phone's own stream carries no one else's position and no /ws/demo socket opens
            def attendee_no_other_positions():
                set_mode(page, 'realtime', actual=True, simulated=False)
                pair = [Sender(base, 'TESTA1', (2.5, 5.0)), Sender(base, 'TESTB1', (6.4321, 4.5678))]
                senders.extend(pair)
                for sd in pair:
                    sd.start()
                ph = browser.new_page(viewport={'width': 390, 'height': 844})
                frames, sockets = [], []
                try:
                    ph.on('pageerror', lambda e: report['page_errors'].append('phone.html: %s' % e))
                    ph.on('websocket', lambda ws: (sockets.append(ws.url), ws.on('framereceived', lambda p: frames.append(
                        p if isinstance(p, str) else p.decode('utf-8', 'replace')))))
                    ph.goto(base + '/phone.html?tag=TESTA1', wait_until='domcontentloaded', timeout=30000)
                    ph.wait_for_timeout(3000)
                    assert frames, 'no attendee frames arrived'
                    for f in frames:
                        assert 'TESTB1' not in f and '6.432' not in f and '4.568' not in f, 'another tag reached the phone'
                    assert not any('/ws/demo' in u for u in sockets), 'the phone opened /ws/demo: %s' % sockets
                    ph.locator('.ph-tabs [data-tab="room"]').click()
                    ph.wait_for_selector('.ph-v-room .ph-busy', timeout=5000)
                    shot(ph, 'attendee-room.png')
                finally:
                    ph.close()
                    for sd in pair:
                        sd.stop.set()
            group('attendee no other positions', attendee_no_other_positions)

            # 16. Attendee app: a person who walks out by the door gets the personal summary on the phone
            def personal_summary():
                set_mode(page, 'realtime', actual=True, simulated=False)
                ph = browser.new_page(viewport={'width': 390, 'height': 844})
                sd = Sender(base, 'TESTL1', EDGEMIND_XY)
                senders.append(sd)
                try:
                    ph.on('pageerror', lambda e: report['page_errors'].append('phone.html: %s' % e))
                    ph.goto(base + '/phone.html?tag=TESTL1', wait_until='domcontentloaded', timeout=30000)
                    sd.start()
                    ph.wait_for_timeout(6000)
                    sd.xy = (8.0, 0.5)   # just inside the door (right of the desk)
                    ph.wait_for_timeout(1000)
                    sd.stop.set()
                    ph.wait_for_selector('.ph-v-summary', state='visible', timeout=12000)
                    ph.wait_for_selector('.ph-v-summary a.ph-summary-link', timeout=5000)
                    href = ph.get_attribute('.ph-v-summary a.ph-summary-link', 'href')
                    with urllib.request.urlopen(base + href, timeout=10) as r:
                        assert r.status == 200
                        assert 'EdgeMind AI' in r.read().decode('utf-8'), 'the summary does not list EdgeMind AI'
                    wait_for(ph, lambda: 'EdgeMind AI' in ph.locator('.ph-v-summary').inner_text(), 'the summary on the phone', 5)
                    shot(ph, 'attendee-summary.png')
                finally:
                    sd.stop.set()
                    ph.close()
                    control(base, 'reset')
            group('personal summary after leaving', personal_summary)

            # 17. Booth card (Startup Alley: Now speaking, demo captions) and Open as this visitor; the phone lists nobody
            def booth_card_and_visitor():
                set_mode(page, 'simulation', actual=False, simulated=True)
                control(base, 'reset')
                sd = Sender(base, 'TESTS1', (4.0, 3.0), kind='simulated')
                senders.append(sd)
                sd.start()
                ph = browser.new_page(viewport={'width': 390, 'height': 844})
                try:
                    wait_for(page, lambda: page.locator('#demo-visitor-random').is_enabled(), 'Open as a random visitor enabled', 15)
                    page.click('#demo-tab-booths')
                    page.locator('#demo-booth-rows tr[data-booth-row="startup"]').click()
                    page.wait_for_selector('#demo-booth-card .lb-now', state='visible', timeout=5000)
                    assert 'Demo captions' in page.locator('#demo-booth-card').inner_text()
                    shot(page, 'booth-card.png')
                    page.click('#demo-tab-overview')                 # the visitor buttons are on the Overview tab
                    with page.expect_popup() as pop:
                        page.locator('#demo-visitor-random').click()
                    assert '/phone.html?tag=' in pop.value.url, pop.value.url
                    pop.value.close()
                    ph.on('pageerror', lambda e: report['page_errors'].append('phone.html: %s' % e))
                    ph.goto(base + '/phone.html', wait_until='domcontentloaded', timeout=30000)
                    ph.wait_for_selector('.ph-v-picker #ph-tag-id', timeout=5000)
                    assert ph.locator('.ph-v-picker [data-pick]').count() == 0, 'the phone lists people'
                    assert 'TESTS1' not in ph.locator('.ph-v-picker').inner_text()
                    ph.goto(base + '/phone.html?tag=TESTS1', wait_until='domcontentloaded', timeout=30000)
                    ph.wait_for_selector('.pm-booth[data-booth="startup"]', state='attached', timeout=10000)
                    ph.locator('.pm-booth[data-booth="startup"]').dispatch_event('click')
                    ph.wait_for_selector('.ph-v-booth .lb-now', state='visible', timeout=5000)
                    ph.locator('.lb-lang').select_option('zh')
                    shot(ph, 'phone-startup-captions.png')
                finally:
                    sd.stop.set()
                    ph.close()
                    control(base, 'reset')
            group('booth card and open as visitor', booth_card_and_visitor)

            # 18. Edit layout: drag a booth, see the checks (an overlap is refused, red), leave without saving. It never
            # saves or switches: a server's layouts may live in venues/, and this check must not write there.
            def edit_layout():
                page.locator('#demo-edit-layout').click()
                table = page.locator('#demo-l-plan [data-part="table"][data-id="chipcraft"]')
                table.wait_for(state='visible', timeout=10000)
                wait_for(page, lambda: page.locator('#lp-issues .lp-ok').count() == 1, 'no problems in the classroom', 10)
                box = table.bounding_box()
                floor = page.locator('#demo-l-plan [data-part="floor"]').bounding_box()
                m = floor['width'] / 9.0
                x, y = box['x'] + box['width'] / 2, box['y'] + box['height'] / 2
                page.mouse.move(x, y)
                page.mouse.down()
                page.mouse.move(x - 1.0 * m, y, steps=4)   # its visitor area now overlaps Immersa XR's
                page.mouse.up()
                b = page.evaluate("LocusLayoutPlanner.plan.booths.find(b => b.id === 'chipcraft')")
                assert b['table'][0] < 5.2, b
                wait_for(page, lambda: page.locator('#lp-issues .lp-error').count() > 0, 'an overlap refused', 10)
                assert page.locator('#lp-save').is_disabled(), 'Save is enabled with an overlap'
                shot(page, 'edit-layout.png')
                page.locator('#lp-done').click()
                assert page.locator('#lp-panel').is_hidden()
                assert api(base, '/api/layouts')['active'] == 'classroom_9x7'
            group('edit layout', edit_layout)

            browser.close()
        # a page or console error anywhere in the run is a failure
        if report['page_errors'] or report['console_errors']:
            report['failed'].append('page/console errors')
            print('FAIL page/console errors:', report['page_errors'] + report['console_errors'], flush=True)
    except Exception as error:   # browser launch failure, control() failure, ...
        report['fatal'] = '%s: %s' % (type(error).__name__, error)
        print('FATAL', report['fatal'], flush=True)
    finally:
        for sender in senders:
            sender.stop.set()
        try:  # leave the server in Simulation, actual on / simulated off
            control(base, 'mode', mode='simulation')
            control(base, 'sources', actual=True, simulated=False)
        except Exception as error:
            print('Could not restore the server state:', error, file=sys.stderr)
        report['place_requests_last'] = place_requests[-3:]
        report['finished_at'] = datetime.now(timezone.utc).isoformat()
        report['all_passed'] = not report['failed'] and not report['fatal'] and len(report['groups']) == 17
        (output / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        print('Report:', output / 'report.json')
    return 0 if report['all_passed'] else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--base-url', default='http://127.0.0.1:8000')
    parser.add_argument('--output', type=Path, default=ROOT / 'verification' / 'demo')
    parser.add_argument('--allow-nonempty', action='store_true',
                        help='skip the safety guard (non-loopback URL, existing reviews/photos, auto-reset on)')
    args = parser.parse_args()
    refusal = guard(args.base_url.rstrip('/'), args.allow_nonempty)
    if refusal:
        print(refusal, file=sys.stderr)
        sys.exit(2)
    sys.exit(run(args.base_url, args.output))
