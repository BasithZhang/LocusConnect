#!/usr/bin/env python3
"""Browser recovery after a real local backend restart and a delayed old reply."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import time

import httpx
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parent.parent


def main():
    runtime = ROOT / '.runtime'
    runtime.mkdir(exist_ok=True)
    report = {'started_at': datetime.now(timezone.utc).isoformat(), 'passed': [], 'failed': None}
    process = None
    with socket.socket() as reservation:
        reservation.bind(('127.0.0.1', 0))
        port = reservation.getsockname()[1]
    base = f'http://127.0.0.1:{port}'
    # The virtual environment's interpreter: Scripts/python.exe on Windows, bin/python elsewhere.
    venv_python = ROOT / ('.venv/Scripts/python.exe' if os.name == 'nt' else '.venv/bin/python')
    command = [str(venv_python), '-m', 'uvicorn', 'backend.app:app',
               '--host', '127.0.0.1', '--port', str(port), '--workers', '1']
    log = (runtime / 'restart-qa.log').open('w')

    def start():
        nonlocal process
        process = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError('Restart QA backend failed to start; see .runtime/restart-qa.log')
            try:
                if httpx.get(base + '/api/health', timeout=.5).status_code == 200:
                    break
            except httpx.TransportError:
                pass
            time.sleep(.1)
        else:
            raise RuntimeError('Restart QA health timeout')
        # /api/validation is computed once per process (about 45 s cold) and blocks the single worker:
        # do it here, before the page and its 15 s waits depend on the server.
        httpx.get(base + '/api/validation', timeout=300)

    def stop():
        nonlocal process
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        process = None

    try:
        start()
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=shutil.which('chromium') or shutil.which('chromium-browser'),
                args=['--no-sandbox', '--disable-dev-shm-usage'])
            page = browser.new_page(viewport={'width': 1440, 'height': 1000})
            page.goto(base.rstrip('/') + '/#live', wait_until='networkidle')
            expect(page.locator('#fog-status')).to_have_text('Connected')
            for _ in range(12):
                response = page.request.post(base + '/api/control', data={'action': 'reset'})
                assert response.ok
            old = page.request.get(base + '/api/state').json()
            expect(page.locator('#start-button')).to_be_enabled()
            held = {}

            def hold_reply(route):
                response = route.fetch()
                held['route'] = route
                held['status'] = response.status
                held['body'] = response.body()
                held['headers'] = response.headers

            page.route('**/api/control', hold_reply)
            page.locator('#start-button').click()
            expect(page.locator('#control-feedback')).to_contain_text('Waiting for backend')
            # Pump Playwright events until the HTTP response has been received and held.
            deadline = time.monotonic() + 5
            while 'body' not in held and time.monotonic() < deadline:
                page.wait_for_timeout(50)
            assert 'body' in held, 'The old-process response was not captured'
            assert json.loads(held['body'])['instance_id'] == old['instance_id']
            stop()
            expect(page.locator('#connection-badge')).to_have_text('DISCONNECTED')
            start()
            expect(page.locator('#fog-status')).to_have_text('Connected', timeout=15000)
            fresh = page.request.get(base + '/api/state').json()
            assert fresh['instance_id'] != old['instance_id']
            assert fresh['revision'] < old['revision']
            expect(page.locator('#elapsed-time')).to_have_text('00:00.0')
            expect(page.locator('#playback-state')).to_have_text('Ready')
            report['passed'].append('Real process restart accepts new instance with lower revision without a page reload')
            held['route'].fulfill(status=held['status'], headers=held['headers'], body=held['body'])
            expect(page.locator('#control-feedback')).to_contain_text('Action not confirmed')
            expect(page.locator('#playback-state')).to_have_text('Ready')
            expect(page.locator('#start-button')).to_be_enabled()
            report['passed'].append('Delayed old-instance HTTP success cannot overwrite or falsely confirm new-instance state')
            page.unroute('**/api/control', hold_reply)
            page.locator('#start-button').click()
            page.wait_for_function('Number(document.querySelector("#frame-id").textContent) >= 2')
            page.locator('#pause-button').click()
            expect(page.locator('#playback-state')).to_have_text('Paused')
            report['passed'].append('Controls operate on the new Python source after recovery')
            browser.close()
        print('\n'.join('PASS ' + name for name in report['passed']))
    except Exception as error:
        report['failed'] = str(error)
        raise
    finally:
        stop()
        log.close()
        report['completed_at'] = datetime.now(timezone.utc).isoformat()
        (ROOT / 'verification/restart-report.json').write_text(json.dumps(report, indent=2) + '\n')


if __name__ == '__main__':
    main()
