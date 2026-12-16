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

Restart the server (with a fresh empty folder) for a clean run. Groups: layout
(4 viewports), simulation crowd, review flow, drag release, reset. The JSON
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
import urllib.request
import uuid

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
VIEWPORTS = [(1920, 1080), (1280, 800), (1024, 768), (390, 844)]
EDGEMIND_XY = (1.3, 2.8)          # the middle of EdgeMind AI's presence strip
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


class Sender(threading.Thread):
    """Posts one actual test tag every 0.2 s (positions count for 1 s)."""

    def __init__(self, base, tag, xy):
        super().__init__(daemon=True)
        self.base, self.tag, self.xy, self.stop = base, tag, xy, threading.Event()

    def run(self):
        while not self.stop.is_set():
            try:
                api(self.base, '/api/positions/ingest', {'source': 'test', 'kind': 'actual',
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


def run(base_url, output):
    base = base_url.rstrip('/')
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    report = {'started_at': datetime.now(timezone.utc).isoformat(), 'base_url': base, 'groups': {},
              'screenshots': [], 'page_errors': [], 'console_errors': [], 'failed': []}
    place_requests = []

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
        page.goto(base + '/#demo', wait_until='load')
        page.wait_for_selector('#demo-map .dm-floor', state='attached', timeout=15000)
        page.wait_for_selector('#demo-phone .ph', state='attached', timeout=15000)

    def set_mode(page, mode, actual=None, simulated=None):
        control(base, 'mode', mode=mode)
        if actual is not None:
            control(base, 'sources', actual=actual, simulated=simulated)
        sel = '#demo-mode-sim' if mode == 'simulation' else '#demo-mode-rt'
        wait_for(page, lambda: page.get_attribute(sel, 'aria-pressed') == 'true', 'UI to show mode ' + mode, 10)

    def show_feed(page):
        # wide layouts show the feed next to the booths; narrow ones hide it behind a tab
        if page.locator('#demo-tab-feed').is_visible():
            page.click('#demo-tab-feed')

    def feed_items(page):
        show_feed(page)
        return page.locator(FEED).count()

    def feed_text(page):
        show_feed(page)
        return page.locator('#demo-feed').inner_text()

    sender = None
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=shutil.which('chromium') or shutil.which('chromium-browser'), headless=True,
                args=['--no-sandbox', '--disable-dev-shm-usage'])
            report['browser_version'] = browser.version
            context = browser.new_context(viewport={'width': 1440, 'height': 1000})
            page = context.new_page()
            page.on('pageerror', lambda e: report['page_errors'].append(str(e)))
            page.on('console', lambda m: report['console_errors'].append(m.text) if m.type == 'error' else None)

            def on_request(req):
                if req.url.endswith('/api/demo/control') and req.method == 'POST':
                    try:
                        body = json.loads(req.post_data or '{}')
                    except ValueError:
                        return
                    if body.get('action') == 'place':
                        place_requests.append(body)
            page.on('request', on_request)

            # Start from a known state: Simulation, simulated crowd only.
            control(base, 'mode', mode='simulation')
            control(base, 'sources', actual=False, simulated=True)

            # 1. layout x 4 viewports
            def layout():
                problems = []
                for w, h in VIEWPORTS:
                    page.set_viewport_size({'width': w, 'height': h})
                    errs_before = len(report['page_errors']) + len(report['console_errors'])
                    open_demo(page)
                    page.wait_for_timeout(1500)
                    tag = '%dx%d' % (w, h)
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
                    shot(page, 'layout-%s.png' % tag)
                page.set_viewport_size({'width': 1440, 'height': 1000})
                assert not problems, '; '.join(problems)
            group('layout', layout)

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
            unique = 'verify-demo review ' + uuid.uuid4().hex[:8]

            def review():
                nonlocal sender
                set_mode(page, 'realtime', actual=True, simulated=False)
                sender = Sender(base, 'TEST1', EDGEMIND_XY)
                sender.start()
                wait_for(page, lambda: page.locator('#demo-map .dm-tag.is-actual').count() >= 1,
                         'TEST1 drawn solid on the map', 10)
                control(base, 'follow', tag='TEST1')
                phone = page.locator('#demo-phone')
                wait_for(page, lambda: "You're at" in phone.locator('.ph-v-booth').inner_text()
                         and phone.locator('.ph-v-booth').is_visible() and 'EdgeMind' in phone.locator('.ph-v-booth').inner_text(),
                         "phone card 'You're at EdgeMind'", 10)
                phone.locator('.ph-rate').click()
                phone.locator('[data-star="5"]').click()
                phone.locator('.ph-text').fill(unique)
                phone.locator('.ph-post').click()
                wait_for(page, lambda: unique in feed_text(page), 'the review in the monitor Live feed', 5)
                shot(page, 'review-flow.png')
            group('review flow', review)

            # 4. drag release
            def drag():
                set_mode(page, 'simulation', actual=False, simulated=True)
                wait_for(page, lambda: page.locator('#demo-map .dm-tag.is-sim').count() >= 1, 'a simulated tag', 30)
                tag = page.locator('#demo-map .dm-tag.is-sim').first.get_attribute('data-tag')
                control(base, 'follow', tag=tag)
                wait_for(page, lambda: page.locator('#demo-map .dm-tag.is-followed').count() == 1, 'followed tag', 10)
                page.locator('#demo-map').scroll_into_view_if_needed()
                del place_requests[:]
                box = page.locator('#demo-map .dm-tag.is-followed .dm-dot').bounding_box()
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

            # 5. reset
            def reset():
                if sender:
                    sender.stop.set()
                set_mode(page, 'simulation', actual=False, simulated=True)
                # Simulation has feed items from group 2 (visits; a canned review if one arrived).
                wait_for(page, lambda: feed_items(page) >= 1, 'a Simulation feed item before reset', 120)
                page.once('dialog', lambda d: d.accept())
                page.click('#demo-reset')
                wait_for(page, lambda: feed_items(page) >= 0 and page.locator(FEED + '.is-review, ' + FEED + '.is-photo').count() == 0,
                         'Simulation feed without review/photo items after reset', 5)
                # Real-time is untouched: its review is still there.
                set_mode(page, 'realtime', actual=True, simulated=False)
                assert unique in feed_text(page), 'Real-time review vanished after resetting Simulation'
                # Reset Real-time: its feed empties (the test sender is stopped).
                page.once('dialog', lambda d: d.accept())
                page.click('#demo-reset')
                wait_for(page, lambda: feed_items(page) == 0, 'empty Real-time feed after reset', 5)
                # Simulation still runs and fills again.
                set_mode(page, 'simulation', actual=False, simulated=True)
                wait_for(page, lambda: feed_items(page) >= 1, 'Simulation feed refilling', 120)
                shot(page, 'reset.png')
            group('reset', reset)

            browser.close()
    finally:
        if sender:
            sender.stop.set()
        try:  # leave the server in Simulation, actual on / simulated off
            control(base, 'mode', mode='simulation')
            control(base, 'sources', actual=True, simulated=False)
        except Exception as error:
            print('Could not restore the server state:', error, file=sys.stderr)

    report['place_requests_last'] = place_requests[-3:]
    report['finished_at'] = datetime.now(timezone.utc).isoformat()
    report['all_passed'] = not report['failed']
    (output / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print('Report:', output / 'report.json')
    return 0 if report['all_passed'] else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--base-url', default='http://127.0.0.1:8000')
    parser.add_argument('--output', type=Path, default=ROOT / 'verification' / 'demo')
    args = parser.parse_args()
    sys.exit(run(args.base_url, args.output))
