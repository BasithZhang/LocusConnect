#!/usr/bin/env python3
"""Every page of every part at 1920x1080 and 1280x800: no page errors, no horizontal overflow, a tooltip on every
visible control (the rule in dist/ui-help.js). Writes <part>-<page>-<w>x<h>.png and report.json.
Then the stand-alone role-app pages, with the same checks: /phone.html (picker and one present tag, also at 390x844),
the Exhibitor app of the first booth, and the event report after two TESTV* tags visit a booth and End event is
pressed through the API (Reset at the end). Writes <app>-<w>x<h>.png.

Start a server first, as for checks/verify-demo.py (empty LOCUSCONNECT_ATTENDEE_DIR), then:
    .venv\\Scripts\\python.exe checks/verify-parts.py --base-url http://127.0.0.1:8016
Keeps an existing "usability_pass" entry of report.json (written by hand after looking at the screenshots)."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys
import threading
import time
import urllib.parse
import urllib.request

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
VIEWPORTS = [(1920, 1080), (1280, 800)]
BENIGN_CONSOLE = ('favicon',)


def get_json(base, path):
    try:
        with urllib.request.urlopen(base + path, timeout=60) as response:
            return json.load(response)
    except Exception:
        return None


def post_json(base, path, body):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method='POST',
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=20) as response:
        return json.load(response)


class Sender(threading.Thread):
    """Posts actual positions for a few test tags every 0.25 s until stopped."""

    def __init__(self, base, where):
        super().__init__(daemon=True)
        self.base, self.where, self.stop = base, where, threading.Event()

    def run(self):
        while not self.stop.is_set():
            try:
                post_json(self.base, '/api/positions/ingest', {'source': 'test', 'kind': 'actual', 'positions': [
                    {'tag': t, 'x': x, 'y': y} for t, (x, y) in self.where.items()]})
            except Exception:
                pass
            self.stop.wait(0.25)


# The control-title rule for pages without ui-help.js (the self-contained report page): every visible control has a
# title on itself, its <label> or its nearest [role=group].
UNTITLED_JS = """() => [...document.querySelectorAll('button, select, input:not([type=hidden]), textarea, a.button')]
  .filter(el => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden')
  .filter(el => ![el, el.closest('label'), el.closest('[role=group]'), ...(el.labels ? [...el.labels] : [])]
    .some(x => x && (x.getAttribute('title') || '').trim()))
  .map(el => el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + ' "' + (el.textContent || '').trim().slice(0, 30) + '"')"""


def portal_hash(base):
    """A run and booth for the exhibitor portal, from the first insights run that has booths; None without data/."""
    for run in get_json(base, '/api/venue/insights/runs') or []:
        data = get_json(base, '/api/venue/insights?run=' + urllib.parse.quote(run['id'])) or {}
        for source in (data.get('sources') or {}).values():
            if source.get('booths'):
                return '#portal?run=%s&booth=%s' % (urllib.parse.quote(run['id']), urllib.parse.quote(source['booths'][0]['id']))
    return '#portal'


def run(base, output):
    base = base.rstrip('/')
    output.mkdir(parents=True, exist_ok=True)
    previous = {}
    if (output / 'report.json').exists():
        try:
            previous = json.loads((output / 'report.json').read_text(encoding='utf-8'))
        except ValueError:
            previous = {}
    report = {'started_at': datetime.now(timezone.utc).isoformat(), 'base_url': base, 'results': [], 'failed': []}
    # /api/validation is computed once per server process (about 45 s cold); load it before the first page.
    try:
        urllib.request.urlopen(base + '/api/validation', timeout=300).read()
    except Exception:
        pass  # an error status still means the server answered
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=shutil.which('chromium') or shutil.which('chromium-browser'),
                                             headless=True, args=['--no-sandbox', '--disable-dev-shm-usage'])
        probe = browser.new_page()
        probe.goto(base + '/')
        probe.wait_for_function('window.LocusParts && window.LocusHelp')
        parts = probe.evaluate('LocusParts.PARTS')
        probe.close()
        for width, height in VIEWPORTS:
            for part in parts:
                for name in part['pages']:
                    context = browser.new_context(viewport={'width': width, 'height': height})
                    page = context.new_page()
                    errors = []
                    page.on('pageerror', lambda e: errors.append('page error: ' + str(e)))
                    page.on('console', lambda m: errors.append('console error: ' + m.text)
                            if m.type == 'error' and not any(b in (m.location.get('url') or '') for b in BENIGN_CONSOLE) else None)
                    target = portal_hash(base) if name == 'portal' else '#' + name
                    page.goto(base + '/' + target)
                    page.locator('#page-' + name).wait_for(state='visible', timeout=20000)
                    page.wait_for_function('window.LocusHelp !== undefined')
                    page.wait_for_timeout(3000)  # let the page render its controls and the glossary pass run
                    overflow = page.evaluate('document.documentElement.scrollWidth - innerWidth')
                    untitled = page.evaluate('LocusHelp.untitledControls()')
                    shot = '%s-%s-%dx%d.png' % (part['id'], name, width, height)
                    page.screenshot(path=str(output / shot), full_page=True)
                    problems = list(errors)
                    if overflow > 0:
                        problems.append('document overflows horizontally by %d px' % overflow)
                    if untitled:
                        problems.append('controls without a title: ' + '; '.join(untitled))
                    entry = {'part': part['id'], 'page': name, 'viewport': '%dx%d' % (width, height),
                             'screenshot': shot, 'passed': not problems, 'problems': problems}
                    report['results'].append(entry)
                    print(('PASS ' if entry['passed'] else 'FAIL ') + shot + ''.join('\n   ' + p for p in problems))
                    if problems:
                        report['failed'].append(shot)
                    context.close()
        standalone = check_role_apps(base, browser, output, report)
        browser.close()
    report['finished_at'] = datetime.now(timezone.utc).isoformat()
    report['all_passed'] = (not report['failed'] and not report.get('fatal')
                            and len(report['results']) == 2 * sum(len(p['pages']) for p in parts) + standalone)
    for key in ('usability_pass', 'usability_pass_role_apps'):
        if key in previous:
            report[key] = previous[key]
    (output / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print('Report:', output / 'report.json')
    return 0 if report['all_passed'] else 1


def shoot(browser, output, report, app, url, width, height, ready):
    context = browser.new_context(viewport={'width': width, 'height': height})
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda e: errors.append('page error: ' + str(e)))
    page.on('console', lambda m: errors.append('console error: ' + m.text)
            if m.type == 'error' and not any(b in (m.location.get('url') or '') for b in BENIGN_CONSOLE) else None)
    problems = []
    try:
        page.goto(url)
        page.wait_for_selector(ready, timeout=20000)
        page.wait_for_timeout(2500)  # live frames, the hint and the glossary pass
        overflow = page.evaluate('document.documentElement.scrollWidth - innerWidth')
        untitled = page.evaluate('window.LocusHelp ? LocusHelp.untitledControls() : (%s)()' % UNTITLED_JS)
        if overflow > 0:
            problems.append('document overflows horizontally by %d px' % overflow)
        if untitled:
            problems.append('controls without a title: ' + '; '.join(untitled))
    except Exception as error:
        problems.append('%s: %s' % (type(error).__name__, error))
    shot = '%s-%dx%d.png' % (app, width, height)
    try:
        page.screenshot(path=str(output / shot), full_page=True)
    except Exception as error:
        problems.append('screenshot: %s' % error)
    problems = errors + problems
    entry = {'part': 'demo', 'page': app, 'viewport': '%dx%d' % (width, height), 'screenshot': shot,
             'passed': not problems, 'problems': problems}
    report['results'].append(entry)
    print(('PASS ' if entry['passed'] else 'FAIL ') + shot + ''.join('\n   ' + p for p in problems))
    if problems:
        report['failed'].append(shot)
    context.close()


PHONE_TAG_READY = '.ph-v-map:not([hidden]) .pm-booth, .ph-v-booth:not([hidden]) .ph-back'


def check_role_apps(base, browser, output, report):
    """The stand-alone role-app pages. Returns how many results it adds."""
    phone_sizes = VIEWPORTS + [(390, 844)]
    pages = 2 * len(phone_sizes) + 2 * len(VIEWPORTS)
    control = lambda **body: post_json(base, '/api/demo/control', body)
    sender = Sender(base, {'TESTV1': (1.3, 2.8), 'TESTV2': (1.3, 3.05)})   # two people at EdgeMind AI
    try:
        control(action='mode', mode='realtime')
        control(action='sources', actual=True, simulated=False)
        control(action='reset')
        sender.start()
        started = time.monotonic()
        for width, height in phone_sizes:
            shoot(browser, output, report, 'phone', base + '/phone.html', width, height, '.ph-v-picker #ph-tag-id')   # Real-time: enter your tag id
            # TESTV1 stands at a booth: once its visit has started, the phone opens that booth's card on its first frame
            # (by design), which hides the map. Whether the map shows first is a race with the 4 s visit rule, so either
            # view is ready.
            shoot(browser, output, report, 'phone-tag', base + '/phone.html?tag=TESTV1', width, height,
                  PHONE_TAG_READY)
        time.sleep(max(0.0, 6.0 - (time.monotonic() - started)))   # a visit counts after 4 s in front of a booth
        event = control(action='end_event')['event']
        sender.stop.set()
        links = get_json(base, '/api/demo/links')
        first = links['exhibitors'][0]
        for width, height in VIEWPORTS:
            shoot(browser, output, report, 'exhibitor', base + first['path'], width, height, '#ex-name')
            shoot(browser, output, report, 'report', base + event['report'], width, height, 'h1')
    except Exception as error:   # the counts then fall short and all_passed is false
        report['fatal'] = 'role apps: %s: %s' % (type(error).__name__, error)
        print('FATAL', report['fatal'])
    finally:
        sender.stop.set()
        try:
            control(action='reset')
            control(action='mode', mode='simulation')
        except Exception as error:
            print('Could not restore the server state:', error, file=sys.stderr)
    return pages


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--base-url', default='http://127.0.0.1:8000')
    parser.add_argument('--output', type=Path, default=ROOT / 'verification' / 'parts')
    args = parser.parse_args()
    sys.exit(run(args.base_url, args.output))
