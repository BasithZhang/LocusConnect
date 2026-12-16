#!/usr/bin/env python3
"""Real Chromium/HTTP/WS engineering QA, not an HW3 evaluation harness.

Run against an otherwise idle development server started with
LOCUSCONNECT_EVALUATION_DIR set to a new empty folder (the "All 20 CSV cases ...
remain unexecuted" step needs no completed run; the committed
evaluation/latest.json would otherwise fill the catalog) and
LOCUSCONNECT_ATTENDEE_DIR set to a new empty folder. Uses a system chromium if
found, otherwise Playwright's own. Each keyframe uses real 2 Hz
playback. Controlled relay faults exercise freshness/disconnect presentation.
"""
import argparse
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import json
from pathlib import Path
import shutil
import socket
import sys
import time
import urllib.request

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parent.parent


def display_density(value):
    return str(Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def wait_for_stream_snapshot(page, relay, snapshot, timeout_s=2):
    """Wait for the actual WS heartbeat to catch up with confirmed HTTP state."""
    keys = ('instance_id', 'session_id', 'frame_id', 'revision')
    expected = tuple(snapshot[key] for key in keys)
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        streamed = relay['snapshot']
        if streamed and tuple(streamed[key] for key in keys) == expected:
            return
        page.wait_for_timeout(20)
    raise AssertionError('Confirmed paused state was not delivered over WebSocket')


def run(base_url, output):
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    report = {'started_at': datetime.now(timezone.utc).isoformat(), 'base_url': base_url,
              'research_experiments_executed': 0, 'passed': [], 'screenshots': [],
              'page_errors': [], 'failed': None}
    mode = {'value': 'normal'}
    relay = {'snapshot': None, 'client': None, 'frozen': None}
    page = None

    def passed(name):
        report['passed'].append(name)
        print('PASS', name, flush=True)

    def screenshot(page, name):
        path = output / name
        page.evaluate('window.scrollTo(0, 0)')
        page.wait_for_timeout(100)
        page.screenshot(path=str(path), full_page=True)
        report['screenshots'].append(str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path))

    def route_ws(client):
        relay['client'] = client
        if mode['value'] == 'disconnect':
            client.close(code=1012, reason='Engineering QA: unavailable backend')
            return
        server = client.connect_to_server()

        def receive(raw):
            incoming = json.loads(raw)
            if mode['value'] == 'drop':
                return
            if incoming.get('type') != 'state':
                client.send(raw)
                return
            if mode['value'] == 'freeze-source':
                frozen = dict(relay['frozen'])
                frozen['emitted_at'] = incoming['emitted_at']
                raw = json.dumps(frozen)
                incoming = frozen
            relay['snapshot'] = incoming
            client.send(raw)

        server.on_message(receive)

    def counts(page, expected):
        """expected: the fullest cell and its count, e.g. ('3,2', 5); the KPI and the cell list must show it."""
        cell, count = expected
        x, y = cell.split(',')
        expect(page.locator('#kpi-peak-zone')).to_contain_text(f'Cell ({x}, {y})')
        expect(page.locator('#kpi-peak')).to_contain_text(str(count))
        expect(page.locator('#cell-list .cell-card').first).to_have_attribute('data-cell', cell)
        expect(page.locator('#cell-list .cell-card').first.locator('.cell-occupancy')).to_have_text(str(count))

    def matches_snapshot(page):
        snapshot = relay['snapshot']
        assert snapshot is not None
        assert page.locator('#frame-id').inner_text() == str(snapshot['frame_id'])
        shades = {node.get_attribute('data-cell'): node for node in page.locator('#cell-layer rect').all()}
        assert set(shades) == {cell['id'] for cell in snapshot['cells']}
        for cell in snapshot['cells']:
            shade = shades[cell['id']]
            assert shade.get_attribute('x') == str(60 + cell['x'] * 70) and shade.get_attribute('y') == str(64 + cell['y'] * 70)
            assert ('is-exceeded' in shade.get_attribute('class')) == cell['exceeded']
        expect(page.locator('#kpi-exceeded')).to_contain_text(str(snapshot['exceeded']))
        visible = page.locator('#tag-markers .tag-point:visible')
        assert visible.count() == sum(tag['cell'] not in ('outside', 'invalid') for tag in snapshot['tags'])
        for tag in snapshot['tags']:
            if tag['cell'] in ('outside', 'invalid'):
                continue
            marker = page.locator('.tag-point').filter(has=page.locator('title', has_text=tag['id']))
            assert marker.count() == 1
            transform = marker.get_attribute('transform')
            assert transform == f"translate({60 + tag['x']*70:.2f} {64 + tag['y']*70:.2f})"

    def no_overflow(page):
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Document horizontal overflow'

    # /api/validation is computed once per server process (about 45 s cold) and the
    # page loads it on start; wait for it so the first page load can reach networkidle.
    try:
        urllib.request.urlopen(base_url.rstrip('/') + '/api/validation', timeout=300).read()
    except Exception:  # no data/ folder: the page then shows its own message
        pass
    try:
        with sync_playwright() as playwright:
            # A system chromium if present, else None: Playwright's own Chromium.
            executable = shutil.which('chromium') or shutil.which('chromium-browser')
            browser = playwright.chromium.launch(executable_path=executable, headless=True,
                args=['--no-sandbox', '--disable-dev-shm-usage'])
            report['browser_version'] = browser.version
            context = browser.new_context(viewport={'width': 1440, 'height': 1000})
            context.route_web_socket('**/ws', route_ws)
            page = context.new_page()
            page.on('pageerror', lambda error: report['page_errors'].append(str(error)))
            page.goto(base_url.rstrip('/') + '/#live', wait_until='networkidle')
            expect(page.locator('#fog-status')).to_have_text('Connected')
            expect(page.locator('#start-button')).to_be_enabled()
            page.locator('#reset-button').click()
            expect(page.locator('#elapsed-time')).to_have_text('00:00.0')
            counts(page, ('5,1', 1))
            expect(page.locator('#tag-markers .tag-point:visible')).to_have_count(5)
            assert page.locator('script[src="model.js"]').count() == 0
            no_overflow(page)
            passed('Live server, real WebSocket, five received markers, and no browser simulator')

            # Native form validation and applied backend reset, not a JS model.
            page.locator('[data-page="configuration"]').click()
            page.locator('#threshold-input').fill('4.5')
            page.locator('#threshold-submit').click()
            expect(page.locator('#threshold-input')).to_have_attribute('aria-invalid', 'true')
            page.locator('#threshold-input').fill('4')
            page.locator('#threshold-submit').click()
            expect(page.locator('#threshold-feedback')).to_contain_text('Applied 4 persons/m²')
            assert page.request.get(base_url + '/api/state').json()['threshold'] == 4
            page.locator('#threshold-input').fill('5')
            page.locator('#threshold-submit').click()
            expect(page.locator('#threshold-feedback')).to_contain_text('Applied 5 persons/m²')
            no_overflow(page)
            screenshot(page, 'configuration-desktop.png')
            passed('Threshold form rejects invalid step and applies/reset through Python')
            page.locator('[data-page="live"]').click()

            for scenario, expected in [('dispersed', ('5,1', 1)), ('convergence', ('3,2', 5)), ('narrow', ('11,2', 5))]:
                if page.locator('#scenario-select').input_value() == scenario:
                    page.locator('#reset-button').click()
                else:
                    page.locator('#scenario-select').select_option(scenario)
                expect(page.locator('#elapsed-time')).to_have_text('00:00.0')
                expect(page.locator('#event-counter')).to_have_text('0 events')
                expect(page.locator('#start-button')).to_be_enabled()
                initial = [node.get_attribute('transform') for node in page.locator('.tag-point').all()]
                started = time.monotonic()
                page.locator('#start-button').click()
                page.wait_for_function("Number(document.querySelector('#frame-id').textContent) >= 48", timeout=30000)
                page.locator('#pause-button').click()
                expect(page.locator('#playback-state')).to_have_text('Paused')
                expect(page.locator('#fog-status')).to_have_text('Connected')
                snapshot = page.request.get(base_url + '/api/state').json()
                assert 24 <= snapshot['elapsed'] <= 25, snapshot['elapsed']
                assert time.monotonic() - started >= 23, 'Playback was not real-time 2 Hz'
                counts(page, expected)
                wait_for_stream_snapshot(page, relay, snapshot)
                matches_snapshot(page)
                assert initial != [node.get_attribute('transform') for node in page.locator('.tag-point').all()]
                before = (snapshot['frame_id'], snapshot['event_time'], snapshot['received_at'])
                page.wait_for_timeout(1200)
                after = page.request.get(base_url + '/api/state').json()
                assert before == (after['frame_id'], after['event_time'], after['received_at'])
                expect(page.locator('#freshness')).to_contain_text('Paused')
                if scenario == 'convergence':
                    expect(page.locator('#active-alert')).to_contain_text('Cell (3, 2) holds 5')
                    assert any(e['cell'] == '3,2' and e['kind'] == 'EXCEEDED' for e in after['events'])
                elif scenario == 'narrow':
                    expect(page.locator('#active-alert')).to_contain_text('Cell (11, 2) holds 5')
                    assert any(e['cell'] == '11,2' and e['kind'] == 'EXCEEDED' for e in after['events'])
                else:
                    expect(page.locator('#active-alert')).to_contain_text('No 1 m² cell holds 5 or more people')
                    assert after['events'] == []
                screenshot(page, 'live-' + scenario + '-desktop.png')
                passed(scenario + ' real 24s replay/keyframe, rendering equals backend, pause preserves source timestamps')

            # Resume and reset semantics.
            previous_frame = page.request.get(base_url + '/api/state').json()['frame_id']
            page.locator('#start-button').click()
            page.wait_for_function('Number(document.querySelector("#frame-id").textContent) > ' + str(previous_frame))
            page.locator('#reset-button').click()
            expect(page.locator('#elapsed-time')).to_have_text('00:00.0')
            expect(page.locator('#event-counter')).to_have_text('0 events')
            counts(page, ('5,1', 1))
            marker = page.locator('.tag-point:visible').nth(2)
            marker.focus()
            marker.press('Enter')
            expect(page.locator('#tag-detail')).to_contain_text('tag_03')
            expect(marker).to_have_attribute('aria-pressed', 'true')
            passed('Resume advances Python; Reset clears history; keyboard marker selection works')

            page.locator('[data-page="experiments"]').click()
            expect(page.locator('#test-catalog tr')).to_have_count(20)
            expect(page.locator('#test-catalog .not-run')).to_have_count(20)
            catalog = page.request.get(base_url + '/api/catalog').json()
            assert len(catalog) == 20 and all(row['execution_status'] == 'Not run yet' for row in catalog)
            expect(page.locator('#metric-accuracy')).to_contain_text('n = 0')
            screenshot(page, 'experiments-desktop.png')
            no_overflow(page)
            passed('All 20 CSV cases and research metrics remain unexecuted')
            page.locator('[data-page="live"]').click()

            # Drop all stream traffic while paused; heartbeat watchdog must work.
            mode['value'] = 'drop'
            expect(page.locator('#connection-badge')).to_have_text('STALE STREAM', timeout=5000)
            expect(page.locator('#start-button')).to_be_disabled()
            expect(page.locator('#connection-notice')).to_contain_text('last received')
            mode['value'] = 'normal'
            expect(page.locator('#fog-status')).to_have_text('Connected')
            passed('Missing paused heartbeat becomes Stale and disables controls, then recovers')

            # Preserve real transport heartbeats but freeze the delivered source frame.
            page.locator('#start-button').click()
            page.wait_for_function("Number(document.querySelector('#frame-id').textContent) >= 2")
            relay['frozen'] = dict(relay['snapshot'])
            mode['value'] = 'freeze-source'
            expect(page.locator('#connection-badge')).to_have_text('STALE STREAM', timeout=5000)
            expect(page.locator('#freshness')).to_contain_text('Stale')
            expect(page.locator('#pause-button')).to_be_disabled()
            screenshot(page, 'stale-desktop.png')
            mode['value'] = 'normal'
            expect(page.locator('#fog-status')).to_have_text('Connected')
            page.locator('#pause-button').click()
            passed('Source-frame stall becomes Stale despite continuing heartbeats (relay fault injection)')

            mode['value'] = 'disconnect'
            relay['client'].close(code=1012, reason='Engineering QA disconnect')
            expect(page.locator('#connection-badge')).to_have_text('DISCONNECTED')
            expect(page.locator('#reset-button')).to_be_disabled()
            expect(page.locator('#connection-notice')).to_contain_text('current positions and alerts are unknown')
            screenshot(page, 'disconnected-desktop.png')
            mode['value'] = 'normal'
            expect(page.locator('#fog-status')).to_have_text('Connected', timeout=15000)
            expect(page.locator('#reset-button')).to_be_enabled()
            passed('Closed WebSocket is Disconnected and reconnect restores authoritative state')

            # Responsive checks use the same actual backend, without inlining source.
            page.locator('#reset-button').click()
            page.set_viewport_size({'width': 390, 'height': 1000})
            for route in ['live', 'experiments', 'configuration']:
                page.locator('[data-page="' + route + '"]').click()
                expect(page.locator('#page-' + route)).to_be_visible()
                no_overflow(page)
                screenshot(page, route + '-mobile.png')
            page.locator('[data-page="live"]').click()
            expect(page.locator('#page-live')).to_be_visible()
            assert page.locator('.map-wrap').evaluate('(e) => e.scrollWidth > e.clientWidth'), 'Map should scroll on phone'
            page.locator('.map-wrap').evaluate('(e) => e.scrollLeft = e.scrollWidth')
            assert page.locator('.map-wrap').evaluate('(e) => e.scrollLeft > 0')
            expect(page.locator('#start-button')).to_be_visible()
            passed('1440×1000 and 390px pages: no document overflow; map intentionally scrolls')

            # No initial API/stream state: UI must not invent a populated floor plan.
            unavailable = browser.new_context(viewport={'width': 390, 'height': 1000})
            unavailable.route('**/api/**', lambda route: route.abort())
            # Use a real refused socket. Closing an unopened mock WS in the
            # installed Playwright can deadlock its synchronous routing callback.
            with socket.socket() as reservation:
                reservation.bind(('127.0.0.1', 0))
                refused_port = reservation.getsockname()[1]
            unavailable.add_init_script(
                'window.WebSocket = class extends WebSocket { constructor() { super(' +
                json.dumps('ws://127.0.0.1:' + str(refused_port) + '/ws') + '); } };')
            offline_page = unavailable.new_page()
            offline_page.on('pageerror', lambda error: report['page_errors'].append(str(error)))
            offline_page.goto(base_url.rstrip('/') + '/#live', wait_until='networkidle')
            expect(offline_page.locator('#connection-badge')).to_have_text('DISCONNECTED')
            expect(offline_page.locator('#kpi-peak')).to_contain_text('—')
            expect(offline_page.locator('#tag-markers .tag-point:visible')).to_have_count(0)
            expect(offline_page.locator('#start-button')).to_be_disabled()
            screenshot(offline_page, 'unavailable-mobile.png')
            passed('Unavailable backend on first load leaves unknown values and no invented markers')
            unavailable.close()
            assert not report['page_errors'], report['page_errors']
            passed('Zero uncaught page errors')
            page.request.post(base_url + '/api/control', data={'action': 'reset'})
            browser.close()
    except Exception as error:
        report['failed'] = str(error)
        if page:
            try:
                screenshot(page, 'failure.png')
            except Exception:
                pass
        raise
    finally:
        report['completed_at'] = datetime.now(timezone.utc).isoformat()
        (output / 'browser-report.json').write_text(json.dumps(report, indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', default='http://127.0.0.1:8000')
    parser.add_argument('--output', type=Path, default=ROOT / 'verification/screenshots')
    options = parser.parse_args()
    run(options.base_url.rstrip('/'), options.output)
