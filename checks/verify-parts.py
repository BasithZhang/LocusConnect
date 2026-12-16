#!/usr/bin/env python3
"""Every page of every part at 1920x1080 and 1280x800: no page errors, no horizontal overflow, a tooltip on every
visible control (the rule in dist/ui-help.js). Writes <part>-<page>-<w>x<h>.png and report.json.

Start a server first, as for checks/verify-demo.py (empty LOCUSCONNECT_ATTENDEE_DIR), then:
    .venv\\Scripts\\python.exe checks/verify-parts.py --base-url http://127.0.0.1:8016
Keeps an existing "usability_pass" entry of report.json (written by hand after looking at the screenshots)."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys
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
        browser.close()
    report['finished_at'] = datetime.now(timezone.utc).isoformat()
    report['all_passed'] = not report['failed'] and len(report['results']) == 2 * sum(len(p['pages']) for p in parts)
    if 'usability_pass' in previous:
        report['usability_pass'] = previous['usability_pass']
    (output / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print('Report:', output / 'report.json')
    return 0 if report['all_passed'] else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--base-url', default='http://127.0.0.1:8000')
    parser.add_argument('--output', type=Path, default=ROOT / 'verification' / 'parts')
    args = parser.parse_args()
    sys.exit(run(args.base_url, args.output))
