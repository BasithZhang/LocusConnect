#!/usr/bin/env python3
"""Run the fixed 20-case study through a real, visible Chromium dashboard.

The backend performs classification/statistics and stores immutable run artifacts.
This client supplies actual double-rAF acknowledgements through the application,
then checks rendering/provenance; it does not generate success acknowledgements.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import time

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parent.parent


def run(base_url, output, timeout_s, headed):
    output.mkdir(parents=True, exist_ok=True)
    report = {'started_at': datetime.now(timezone.utc).isoformat(),
              'base_url': base_url, 'viewport': {'width':1440, 'height':1000},
              'headless':not headed, 'page_errors':[], 'passed':[], 'failed':None}
    page = None
    run_id = None
    completed = False

    def capture(name):
        page.evaluate('window.scrollTo(0,0)')
        page.screenshot(path=str(output / name), full_page=True)

    try:
        with sync_playwright() as p:
            executable = shutil.which('chromium') or shutil.which('chromium-browser')
            if not executable:
                raise RuntimeError('Chromium required. Install using the OS package manager.')
            browser = p.chromium.launch(executable_path=executable, headless=not headed,
                args=['--no-sandbox', '--disable-dev-shm-usage'])
            report['browser_version'] = browser.version
            page = browser.new_page(viewport=report['viewport'])
            page.on('pageerror', lambda error: report['page_errors'].append(str(error)))
            page.goto(base_url, wait_until='networkidle')
            expect(page.locator('#fog-status')).to_have_text('Connected')
            page.locator('[data-page="experiments"]').click()
            expect(page.locator('#evaluation-start')).to_be_enabled(timeout=10000)
            page.locator('#evaluation-start').click()
            expect(page.locator('#page-live')).to_be_visible()
            deadline = time.monotonic() + timeout_s
            last_case = None
            viewport_checked = False
            while time.monotonic() < deadline:
                response = page.request.get(base_url + '/api/evaluation/status')
                if not response.ok:
                    raise RuntimeError('Evaluation status HTTP ' + str(response.status))
                status = response.json()
                if status.get('run_id'):
                    run_id = status['run_id']
                    report['run_id'] = run_id
                case = status.get('case_id')
                if case and case != last_case:
                    print('RUN', run_id, 'case', case, flush=True)
                    last_case = case
                if status['status'] == 'running' and not viewport_checked:
                    page.wait_for_timeout(500)
                    rect = page.locator('#active-alert').bounding_box()
                    assert rect and rect['y'] >= 0 and rect['y']+rect['height'] <=1000, 'Measured alert is outside viewport'
                    assert page.evaluate('document.visibilityState')=='visible'
                    viewport_checked = True
                    report['passed'].append('Selected real browser keeps the threshold alert within visible viewport')
                if status['status'] == 'completed':
                    completed = True
                    break
                if status['status'] in ('cancelled','failed'):
                    raise RuntimeError('Evaluation did not complete: ' + json.dumps(status))
                page.wait_for_timeout(500)
            if not completed:
                raise RuntimeError('Evaluation timed out after '+str(timeout_s)+' seconds')
            result_response = page.request.get(base_url+'/api/evaluation/runs/'+run_id)
            assert result_response.ok
            result = result_response.json()
            metrics = result['metrics']
            assert result['status']=='completed' and len(result['cases'])==20
            assert metrics['case_count']==20 and metrics['normal_count']==metrics['congested_count']==10
            assert metrics['TP']+metrics['TN']+metrics['FP']+metrics['FN']==20
            assert metrics['crossings_total']==metrics['alerts_within_2s']+metrics['alerts_late']+metrics['alerts_missing']
            report['metrics'] = metrics
            report['passed'].append('Completed all20 real controlled cases; confusion/alert denominators conserve cases/events')
            # Actual achieved targets may fail. Do not assert target attainment.
            page.locator('[data-page="experiments"]').click()
            expect(page.locator('#evaluation-run-id')).to_contain_text(run_id)
            expect(page.locator('#test-catalog tr')).to_have_count(20)
            expect(page.locator('#metric-accuracy')).to_contain_text('20')
            assert page.locator('#test-catalog .not-run').count()==0
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            capture('results-desktop.png')
            report['passed'].append('Existing Experiments page renders the actual completed run and20 measured cases')
            for route in ['configuration','live']:
                page.locator('[data-page="'+route+'"]').click()
                expect(page.locator('#page-'+route)).to_be_visible()
                capture(route+'-desktop.png')
            page.set_viewport_size({'width':390,'height':1000})
            for route in ['live','experiments','configuration']:
                page.locator('[data-page="'+route+'"]').click()
                expect(page.locator('#page-'+route)).to_be_visible()
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), route+' mobile overflow'
                capture(route+'-mobile.png')
            report['passed'].append('Desktop1440 and phone390 preserve three pages without document horizontal overflow')
            for name,url in result.get('artifacts',{}).items():
                artifact=page.request.get(base_url+url if url.startswith('/') else url)
                assert artifact.ok, name+' artifact unavailable'
            report['passed'].append('All declared immutable run artifact links are readable')
            assert not report['page_errors'], report['page_errors']
            report['passed'].append('Zero uncaught browser errors')
            (output/'run-result.json').write_text(json.dumps(result,indent=2)+'\n')
            print('COMPLETED',run_id,json.dumps(metrics,sort_keys=True),flush=True)
            browser.close()
    except Exception as error:
        report['failed']=str(error)
        if page:
            try:
                capture('failure.png')
                if run_id and not completed:
                    page.request.post(base_url+'/api/evaluation/cancel',data={'run_id':run_id})
            except Exception:
                pass
        raise
    finally:
        report['completed_at']=datetime.now(timezone.utc).isoformat()
        (output/'evaluation-browser-report.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url',default='http://127.0.0.1:8000')
    parser.add_argument('--output',type=Path,default=ROOT/'verification/phase3')
    parser.add_argument('--timeout-seconds',type=float,default=240)
    parser.add_argument('--headed',action='store_true')
    args=parser.parse_args()
    run(args.base_url.rstrip('/'),args.output,args.timeout_seconds,args.headed)
