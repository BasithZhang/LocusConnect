import subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent

def test_fog_node_never_imports_jupedsim_or_numpy():
    code = ("import sys, backend.app, backend.crowd_rules, backend.crowd_metrics, backend.demo_venue, backend.density_geom, backend.density, backend.density_alerts, backend.density_score, backend.environment, backend.event_stats, backend.reports, backend.svg_charts, backend.report_html, backend.report_archive, backend.roles, backend.role_api;"
            "bad = {'jupedsim', 'numpy'} & set(sys.modules); assert not bad, bad")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
